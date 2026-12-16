"""The scheduler and reconcilers. Every API replica runs this thread; only the elected leader acts."""

import logging
import threading
import time
import uuid

from prometheus_client import Counter, Gauge
from sqlalchemy import select

from app.backends import get_serverless_backend
from app.backends.base import PHASE_FAILED, PHASE_MISSING, PHASE_PENDING, PHASE_RUNNING, PHASE_SUCCEEDED
from app.config import get_settings
from app.db import session_scope, utcnow
from app.models import Deployment, Machine, Project, Run
from app.models.compute import MACHINE_ERROR, MACHINE_PROVISIONING
from app.models.runs import (
    ACTIVE_STATUSES,
    CANCELLED,
    COMPUTE_SERVERLESS,
    FAILED,
    KIND_BUILD,
    KIND_JOB,
    KIND_NOTEBOOK,
    RUNNING,
    SCHEDULED,
    SUCCEEDED,
)
from app.models.serving import DEPLOY_DEPLOYING, DEPLOY_FAILED, DEPLOY_PENDING, DEPLOY_READY
from app.scheduler.leader import make_elector
from app.scheduler.queue import lock_queued_serverless, mark_offline_machines, quota_block_reason
from app.services import drift, platform_metrics
from app.services.lifecycle import on_run_finished, secret_values, store_logs
from app.services.runctx import build_payload

log = logging.getLogger(__name__)

LEADER = Gauge("minibricks_scheduler_leader", "1 when this replica is the scheduler leader")
TICKS = Counter("minibricks_scheduler_ticks_total", "Scheduler loop iterations run as leader")
DISPATCHED = Counter("minibricks_runs_dispatched_total", "Runs handed to the serverless backend", ["kind"])
QUEUE_DEPTH = Gauge("minibricks_queue_depth", "Queued runs", ["compute_type"])


class SchedulerService:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.is_leader = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._elector = None
        self._last_slow = 0.0

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10)
        if self._elector is not None:
            self._elector.release()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self._elector is None:
                    self._elector = make_elector()
                leader = self._elector.acquire_or_renew()
            except Exception:
                log.exception("leader election failed")
                leader = False
            if leader != self.is_leader:
                log.info("scheduler leadership %s", "acquired" if leader else "lost")
            self.is_leader = leader
            LEADER.set(1 if leader else 0)
            platform_metrics.set_leader(leader)
            if leader:
                try:
                    now = time.monotonic()
                    slow = now - self._last_slow > 10
                    if slow:
                        self._last_slow = now
                    tick(slow=slow)
                    TICKS.inc()
                except Exception:
                    log.exception("scheduler tick failed")
            self._stop.wait(self.settings.scheduler_interval_seconds)


_last_drift = {"at": 0.0}


def tick(slow: bool = True) -> None:
    backend = get_serverless_backend()
    with session_scope() as db:
        mark_offline_machines(db)
        db.commit()
    with session_scope() as db:
        dispatch_serverless(db, backend)
    if backend is not None:
        with session_scope() as db:
            reconcile_serverless(db, backend)
    with session_scope() as db:
        reconcile_deployments(db, backend, check_ready=slow)
    if slow:
        with session_scope() as db:
            expire_stuck_machines(db)
            update_queue_metrics(db)
            platform_metrics.refresh(db)
        if time.monotonic() - _last_drift["at"] > 60:
            _last_drift["at"] = time.monotonic()
            with session_scope() as db:
                drift.schedule(db)
        if backend is not None:
            with session_scope() as db:
                gc_namespaces(db, backend)


def _precreate_mlflow_run(db, run: Run, project: Project) -> None:
    """Create the MLflow run up front and hand its ID to the job (MLFLOW_RUN_ID), so the job is linked to
    exactly one MLflow run even if the training code never mentions MLflow (FR-5.3)."""
    from app.services.mlflow_svc import get_mlflow

    spec = run.spec or {}
    source = spec.get("source") or {}
    tags = {"mb.run_id": str(run.id), "mb.image": run.image}
    if source.get("git_url"):
        tags["mlflow.source.git.repoURL"] = source["git_url"]
    if run.dataset_version_id:
        tags["mb.dataset_version_id"] = str(run.dataset_version_id)
    try:
        run.mlflow_run_id = get_mlflow().create_run(
            project.slug, spec.get("experiment") or run.name, run.name, tags
        )
    except Exception as exc:  # MLflow down: the job still runs; autolog creates its own run
        log.warning("could not pre-create the MLflow run for %s: %s", run.id, exc)


def dispatch_serverless(db, backend) -> None:
    now = utcnow()
    for run in lock_queued_serverless(db):
        if run.cancel_requested:
            run.status = CANCELLED
            run.finished_at = now
            continue
        if backend is None:
            run.status = FAILED
            run.finished_at = now
            run.message = (
                "Serverless compute is not available in this installation. Choose a machine instead."
            )
            continue
        project = db.get(Project, run.project_id)
        reason = quota_block_reason(db, project, run)
        if reason:
            run.message = reason
            continue
        try:
            if run.kind == KIND_JOB and not run.mlflow_run_id:
                _precreate_mlflow_run(db, run, project)
            payload = build_payload(db, run)
            run.backend_ref = backend.submit(payload, project.slug)
            run.status = SCHEDULED
            run.scheduled_at = now
            run.attempt += 1
            run.message = None
            DISPATCHED.labels(run.kind).inc()
        except Exception as exc:
            log.exception("could not submit run %s", run.id)
            run.status = FAILED
            run.finished_at = now
            run.message = f"Could not start the run: {exc}"
            on_run_finished(db, run)
        db.flush()
    db.commit()


def _capture_logs(db, backend, run: Run, slug: str) -> None:
    try:
        lines = list(backend.read_logs(run.kind, run.backend_ref, slug, follow=False))
    except Exception:
        log.warning("could not read logs of %s", run.id, exc_info=True)
        return
    store_logs(db, run, lines, secrets=secret_values(db, run.project_id))


def reconcile_serverless(db, backend) -> None:
    runs = db.scalars(
        select(Run)
        .where(Run.compute_type == COMPUTE_SERVERLESS, Run.status.in_(ACTIVE_STATUSES))
        .with_for_update(skip_locked=True)
    ).all()
    now = utcnow()
    slugs: dict[uuid.UUID, str] = {}
    for run in runs:
        slug = slugs.get(run.project_id)
        if slug is None:
            slug = slugs[run.project_id] = db.get(Project, run.project_id).slug
        if run.cancel_requested:
            _capture_logs(db, backend, run, slug)
            backend.cancel(run.kind, run.backend_ref, slug)
            run.status = CANCELLED
            run.finished_at = now
            run.message = "Stopped." if run.kind == KIND_NOTEBOOK else "Cancelled."
            on_run_finished(db, run)
            continue
        try:
            st = backend.status(run.kind, run.backend_ref, slug)
        except Exception:
            log.exception("could not read the status of %s", run.id)
            continue
        if st.image_digest and run.kind != KIND_BUILD:
            run.image_digest = st.image_digest
        if st.phase == PHASE_RUNNING:
            if run.status != RUNNING:
                run.status = RUNNING
                run.started_at = st.started_at or now
            run.message = None
        elif st.phase == PHASE_PENDING:
            run.message = st.message
        elif st.phase in (PHASE_SUCCEEDED, PHASE_FAILED):
            _capture_logs(db, backend, run, slug)
            run.status = SUCCEEDED if st.phase == PHASE_SUCCEEDED else FAILED
            run.exit_code = st.exit_code
            run.started_at = run.started_at or st.started_at or now
            run.finished_at = st.finished_at or now
            run.message = st.message if run.status == FAILED else run.message
            if run.kind == KIND_NOTEBOOK and run.status == SUCCEEDED:
                run.message = "Stopped after being idle."
            if run.kind == KIND_BUILD and st.image_digest:
                run.outputs = {**(run.outputs or {}), "image_digest": st.image_digest}
            on_run_finished(db, run)
            backend.cancel(run.kind, run.backend_ref, slug)  # remove the Job (logs are stored)
        elif st.phase == PHASE_MISSING:
            run.status = FAILED
            run.finished_at = now
            run.message = st.message
            on_run_finished(db, run)
    db.commit()


def reconcile_deployments(db, backend, check_ready: bool) -> None:
    from app.services.serving import reconcile_deployment

    statuses = [DEPLOY_PENDING, DEPLOY_DEPLOYING] + ([DEPLOY_READY, DEPLOY_FAILED] if check_ready else [])
    deployments = db.scalars(
        select(Deployment).where(Deployment.status.in_(statuses)).with_for_update(skip_locked=True)
    ).all()
    for dep in deployments:
        try:
            reconcile_deployment(db, backend, dep)
        except Exception as exc:
            log.exception("could not reconcile deployment %s", dep.name)
            dep.status = DEPLOY_FAILED
            dep.message = str(exc)
    db.commit()


def expire_stuck_machines(db) -> None:
    """EC2 machines whose instance never registered an agent are marked as errors (reconciler, spec 3.3)."""
    settings = get_settings()
    cutoff = utcnow().timestamp() - settings.machine_provision_timeout_seconds
    machines = db.scalars(
        select(Machine).where(Machine.type == "ec2", Machine.status == MACHINE_PROVISIONING)
    ).all()
    for machine in machines:
        if machine.created_at.timestamp() < cutoff and machine.tf_outputs:
            machine.status = MACHINE_ERROR
            machine.error = (
                "The instance was created but its agent never registered. Check the instance logs."
            )
    db.commit()


def update_queue_metrics(db) -> None:
    from sqlalchemy import func

    from app.models.runs import QUEUED

    rows = db.execute(
        select(Run.compute_type, func.count()).where(Run.status == QUEUED).group_by(Run.compute_type)
    ).all()
    QUEUE_DEPTH.labels("serverless").set(0)
    QUEUE_DEPTH.labels("machine").set(0)
    for compute_type, count in rows:
        QUEUE_DEPTH.labels(compute_type).set(count)


def gc_namespaces(db, backend) -> None:
    """Delete the namespaces of projects that no longer exist."""
    settings = get_settings()
    slugs = set(db.scalars(select(Project.slug)).all())
    for ns in backend.list_project_namespaces():
        slug = ns.removeprefix(settings.namespace_prefix)
        if slug not in slugs:
            log.info("deleting namespace %s of a deleted project", ns)
            backend.delete_project(ns)
