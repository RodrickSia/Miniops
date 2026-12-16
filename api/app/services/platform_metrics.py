"""Metrics computed from the database, exported only by the scheduler leader.

Every API replica is scraped, so per-replica counters would be counted once per replica. The leader
refreshes one snapshot from the database and only the leader exports it; after a failover the next
leader exports the same numbers. Project and machine labels come from the database, never from the
agent (D16).
"""

from __future__ import annotations

import threading
from datetime import timedelta

from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import REGISTRY, Collector
from sqlalchemy import func, select

from app.db import utcnow
from app.models import Deployment, DriftReport, InferenceBatch, Machine, Project, Run
from app.models.compute import MACHINE_LIVE, MACHINE_TERMINATED
from app.models.runs import FAILED, KIND_JOB, QUEUED

RECENT_FAILURES_MINUTES = 15


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.leader = False
        self.families: list[GaugeMetricFamily] = []


state = _State()


def set_leader(leader: bool) -> None:
    with state.lock:
        state.leader = leader
        if not leader:
            state.families = []


def _family(name: str, doc: str, labels: list[str], rows: list[tuple[list[str], float]]) -> GaugeMetricFamily:
    fam = GaugeMetricFamily(name, doc, labels=labels)
    for values, value in rows:
        fam.add_metric(values, value)
    return fam


def snapshot(db) -> list[GaugeMetricFamily]:
    now = utcnow()
    slugs = dict(db.execute(select(Project.id, Project.slug)).all())

    runs = db.execute(
        select(Run.project_id, Run.kind, Run.status, func.count()).group_by(
            Run.project_id, Run.kind, Run.status
        )
    ).all()
    recent = dict(
        db.execute(
            select(Run.project_id, func.count())
            .where(
                Run.kind == KIND_JOB,
                Run.status == FAILED,
                Run.finished_at >= now - timedelta(minutes=RECENT_FAILURES_MINUTES),
            )
            .group_by(Run.project_id)
        ).all()
    )
    queued = dict(
        db.execute(
            select(Run.project_id, func.count()).where(Run.status == QUEUED).group_by(Run.project_id)
        ).all()
    )

    machines = db.scalars(select(Machine).where(Machine.status != MACHINE_TERMINATED)).all()
    up, cpu, mem, disk = [], [], [], []
    for m in machines:
        labels = [slugs.get(m.project_id, "?"), m.name]
        up.append((labels + [m.status], 1.0 if m.status in MACHINE_LIVE else 0.0))
        metrics = m.metrics or {}
        for key, rows in (("cpu_percent", cpu), ("memory_percent", mem), ("disk_percent", disk)):
            if isinstance(metrics.get(key), int | float) and m.status in MACHINE_LIVE:
                rows.append((labels, float(metrics[key])))

    deployments = db.scalars(select(Deployment)).all()
    ready = [
        (
            [slugs.get(d.project_id, "?"), d.name, d.model_version, d.status],
            1.0 if d.status == "ready" else 0.0,
        )
        for d in deployments
    ]

    logged = db.execute(
        select(InferenceBatch.project_id, InferenceBatch.deployment, func.sum(InferenceBatch.rows))
        .where(InferenceBatch.created_at >= now - timedelta(hours=24))
        .group_by(InferenceBatch.project_id, InferenceBatch.deployment)
    ).all()

    latest_ids = (
        select(func.max(DriftReport.created_at).label("at"), DriftReport.project_id, DriftReport.deployment)
        .group_by(DriftReport.project_id, DriftReport.deployment)
        .subquery()
    )
    reports = db.scalars(
        select(DriftReport).join(
            latest_ids,
            (DriftReport.project_id == latest_ids.c.project_id)
            & (DriftReport.deployment == latest_ids.c.deployment)
            & (DriftReport.created_at == latest_ids.c.at),
        )
    ).all()
    scores, shares, detected = [], [], []
    for r in reports:
        base = [slugs.get(r.project_id, "?"), r.deployment]
        shares.append((base, float(r.drift_share)))
        detected.append((base, 1.0 if r.dataset_drift else 0.0))
        for feature, info in (r.features or {}).items():
            if isinstance(info, dict) and isinstance(info.get("score"), int | float):
                scores.append((base + [feature], float(info["score"])))

    return [
        _family(
            "minibricks_runs",
            "Runs by project, kind and status",
            ["project", "kind", "status"],
            [([slugs.get(p, "?"), k, s], float(n)) for p, k, s, n in runs],
        ),
        _family(
            "minibricks_project_failed_jobs_recent",
            f"Jobs that failed in the last {RECENT_FAILURES_MINUTES} minutes",
            ["project"],
            [([slugs[p]], float(recent.get(p, 0))) for p in slugs],
        ),
        _family(
            "minibricks_project_queued_runs",
            "Runs waiting in the queue",
            ["project"],
            [([slugs[p]], float(queued.get(p, 0))) for p in slugs],
        ),
        _family(
            "minibricks_machine_up",
            "1 while a machine is online or busy",
            ["project", "machine", "status"],
            up,
        ),
        _family(
            "minibricks_machine_cpu_percent", "CPU use reported by the agent", ["project", "machine"], cpu
        ),
        _family(
            "minibricks_machine_memory_percent",
            "Memory use reported by the agent",
            ["project", "machine"],
            mem,
        ),
        _family(
            "minibricks_machine_disk_percent", "Disk use reported by the agent", ["project", "machine"], disk
        ),
        _family(
            "minibricks_deployment_ready",
            "1 while an endpoint is ready",
            ["project", "endpoint", "model_version", "status"],
            ready,
        ),
        _family(
            "minibricks_inference_rows_logged",
            "Rows of inference data logged in the last 24 hours",
            ["project", "endpoint"],
            [([slugs.get(p, "?"), d], float(n or 0)) for p, d, n in logged],
        ),
        _family(
            "minibricks_drift_score",
            "Drift score per feature from the latest drift report (method-specific, see the report)",
            ["project", "endpoint", "feature"],
            scores,
        ),
        _family(
            "minibricks_drift_share",
            "Share of features that drifted in the latest report",
            ["project", "endpoint"],
            shares,
        ),
        _family(
            "minibricks_drift_detected",
            "1 when the latest report found dataset drift",
            ["project", "endpoint"],
            detected,
        ),
    ]


def refresh(db) -> None:
    families = snapshot(db)
    with state.lock:
        if state.leader:
            state.families = families


class PlatformCollector(Collector):
    def collect(self):
        with state.lock:
            families = list(state.families) if state.leader else []
        yield from families

    def describe(self):
        return []


_registered = False


def register() -> None:
    global _registered
    if not _registered:
        REGISTRY.register(PlatformCollector())
        _registered = True
