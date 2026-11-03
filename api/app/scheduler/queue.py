"""The run queue lives in Postgres (D5).

Concurrent claimers (API replicas, agents) take rows with `SELECT ... FOR UPDATE SKIP LOCKED`, so a run is
claimed exactly once and the claim happens in the same transaction that changes its status.
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.config import SIZE_TIERS, get_settings
from app.db import utcnow
from app.models import Machine, Project, Run
from app.models.compute import MACHINE_BUSY, MACHINE_LIVE, MACHINE_OFFLINE, MACHINE_ONLINE
from app.models.runs import (
    ACTIVE_STATUSES,
    COMPUTE_MACHINE,
    COMPUTE_SERVERLESS,
    FAILED,
    KIND_BUILD,
    KIND_JOB,
    QUEUED,
    RUNNING,
    SCHEDULED,
)

QUOTA_KINDS = (KIND_JOB, KIND_BUILD)  # long-running notebooks/serving do not hold a concurrency slot


def lock_queued_serverless(db: Session, limit: int = 20) -> list[Run]:
    stmt = (
        select(Run)
        .where(Run.status == QUEUED, Run.compute_type == COMPUTE_SERVERLESS)
        .order_by(Run.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(db.scalars(stmt))


def claim_for_machine(db: Session, machine: Machine) -> Run | None:
    """Atomically claim the oldest queued run this machine may execute. Caller commits."""
    labels = list(machine.labels or [])
    stmt = (
        select(Run)
        .where(
            Run.status == QUEUED,
            Run.compute_type == COMPUTE_MACHINE,
            Run.project_id == machine.project_id,
            Run.cancel_requested.is_(False),
            or_(
                Run.machine_id == machine.id,
                and_(Run.machine_id.is_(None), Run.required_label.in_(labels)),
            ),
        )
        .order_by(Run.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    run = db.scalar(stmt)
    if run is None:
        return None
    now = utcnow()
    run.status = SCHEDULED
    run.claimed_by = machine.id
    run.scheduled_at = now
    run.attempt += 1
    run.message = None
    machine.status = MACHINE_BUSY
    return run


def project_usage(db: Session, project_id: uuid.UUID, now: datetime | None = None) -> dict:
    """Concurrent serverless jobs and CPU-hours used since midnight UTC (FR-2.0 quotas)."""
    now = now or utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    runs = db.scalars(
        select(Run).where(
            Run.project_id == project_id,
            Run.compute_type == COMPUTE_SERVERLESS,
            or_(Run.status.in_(ACTIVE_STATUSES), Run.finished_at >= day_start),
        )
    ).all()
    concurrent = sum(1 for r in runs if r.status in ACTIVE_STATUSES and r.kind in QUOTA_KINDS)
    cpu_hours = 0.0
    for r in runs:
        if r.started_at is None:
            continue
        start = max(r.started_at, day_start)
        end = r.finished_at or now
        if end > start:
            cpu = float(SIZE_TIERS.get(r.size, SIZE_TIERS["small"])["cpu"])
            cpu_hours += cpu * (end - start).total_seconds() / 3600
    return {"concurrent_runs": concurrent, "cpu_hours_today": round(cpu_hours, 3)}


def quota_block_reason(db: Session, project: Project, run: Run) -> str | None:
    usage = project_usage(db, project.id)
    if run.kind in QUOTA_KINDS and usage["concurrent_runs"] >= project.max_concurrent_runs:
        return f"Waiting for a run slot: {usage['concurrent_runs']} of {project.max_concurrent_runs} in use."
    if usage["cpu_hours_today"] >= project.max_cpu_hours_per_day:
        return f"Daily CPU quota used up ({project.max_cpu_hours_per_day:g} CPU-hours). Runs resume at 00:00 UTC."
    return None


def mark_offline_machines(db: Session) -> list[uuid.UUID]:
    """Machines that missed 3 heartbeats go offline and their runs are re-queued (spec 3.5)."""
    settings = get_settings()
    cutoff = utcnow() - timedelta(seconds=settings.heartbeat_timeout_seconds)
    stale = db.scalars(
        select(Machine)
        .where(Machine.status.in_(MACHINE_LIVE), Machine.last_heartbeat_at < cutoff)
        .with_for_update(skip_locked=True)
    ).all()
    for machine in stale:
        machine.status = MACHINE_OFFLINE
        requeue_runs_of_machine(db, machine.id, reason=f"Machine {machine.name} went offline.")
    return [m.id for m in stale]


def requeue_runs_of_machine(db: Session, machine_id: uuid.UUID, reason: str) -> int:
    settings = get_settings()
    runs = db.scalars(
        select(Run)
        .where(Run.claimed_by == machine_id, Run.status.in_((SCHEDULED, RUNNING)))
        .with_for_update()
    ).all()
    for run in runs:
        if run.cancel_requested or run.attempt >= settings.max_run_attempts:
            run.status = FAILED
            run.finished_at = utcnow()
            run.message = f"{reason} Gave up after {run.attempt} attempt(s)."
            continue
        run.status = QUEUED
        run.claimed_by = None
        run.started_at = None
        run.address = None
        run.message = f"{reason} Re-queued."
    return len(runs)


def release_machine_if_idle(db: Session, machine: Machine) -> None:
    busy = db.scalar(
        select(Run.id).where(Run.claimed_by == machine.id, Run.status.in_(ACTIVE_STATUSES)).limit(1)
    )
    if busy is None and machine.status == MACHINE_BUSY:
        machine.status = MACHINE_ONLINE


def cancel_queued(db: Session, run: Run) -> None:
    db.execute(
        update(Run)
        .where(Run.id == run.id, Run.status == QUEUED)
        .values(status="cancelled", finished_at=utcnow())
    )
