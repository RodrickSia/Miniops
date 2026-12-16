"""Drift detection (FR-9.3): a scheduled job per endpoint compares recent inference data with the
dataset version the live model was trained on, using Evidently, and reports per-feature scores back."""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backends import get_serverless_backend
from app.config import get_settings
from app.db import utcnow
from app.models import (
    Dataset,
    DatasetVersion,
    Deployment,
    DeploymentMonitoring,
    DriftReport,
    InferenceBatch,
    Machine,
    Project,
    Run,
)
from app.models.compute import MACHINE_LIVE
from app.models.runs import ACTIVE_STATUSES, COMPUTE_MACHINE, COMPUTE_SERVERLESS, KIND_DRIFT, QUEUED
from app.models.serving import DEPLOY_READY
from app.services.mlflow_svc import get_mlflow, model_full_name
from app.services.storage import get_storage

log = logging.getLogger(__name__)

MAX_CURRENT_FILES = 200
REPORT_MAX_BYTES = 30_000_000


class DriftUnavailable(Exception):
    """A drift job cannot run for this endpoint (the message says why)."""


def drift_options(db: Session, dep: Deployment) -> DeploymentMonitoring:
    opts = db.get(DeploymentMonitoring, dep.id)
    return opts or DeploymentMonitoring(
        deployment_id=dep.id, sample_rate=1.0, pii_fields=[], drift_enabled=True
    )


def reference_version(db: Session, project: Project, dep: Deployment) -> DatasetVersion | None:
    """The dataset version the deployed model version was trained on: model version -> MLflow run -> job."""
    try:
        info = get_mlflow().get_version(model_full_name(project.slug, dep.model_name), dep.model_version)
    except Exception:  # noqa: BLE001
        log.warning("could not read %s v%s from MLflow", dep.model_name, dep.model_version)
        return None
    if not info.run_id:
        return None
    run = db.scalar(
        select(Run).where(Run.project_id == project.id, Run.mlflow_run_id == info.run_id).limit(1)
    )
    if run is None or run.dataset_version_id is None:
        return None
    return db.get(DatasetVersion, run.dataset_version_id)


def recent_batches(db: Session, project: Project, dep: Deployment) -> list[InferenceBatch]:
    since = utcnow() - timedelta(hours=get_settings().drift_window_hours)
    return list(
        db.scalars(
            select(InferenceBatch)
            .where(
                InferenceBatch.project_id == project.id,
                InferenceBatch.deployment == dep.name,
                InferenceBatch.model_version == dep.model_version,
                InferenceBatch.created_at >= since,
            )
            .order_by(InferenceBatch.created_at.desc())
            .limit(MAX_CURRENT_FILES)
        )
    )


def create_drift_run(db: Session, project: Project, dep: Deployment, user_id=None) -> Run:
    s = get_settings()
    if dep.status != DEPLOY_READY:
        raise DriftUnavailable("The endpoint is not ready.")
    if reference_version(db, project, dep) is None:
        raise DriftUnavailable(
            "No training dataset is linked to this model version. Train it as a job with a dataset version."
        )
    rows = sum(b.rows for b in recent_batches(db, project, dep))
    if rows < s.drift_min_rows:
        raise DriftUnavailable(
            f"Only {rows} logged requests in the last {s.drift_window_hours} h; drift needs {s.drift_min_rows}."
        )
    active = db.scalar(
        select(Run)
        .where(
            Run.project_id == project.id,
            Run.kind == KIND_DRIFT,
            Run.name == f"drift-{dep.name}",
            Run.status.in_((QUEUED, *ACTIVE_STATUSES)),
        )
        .limit(1)
    )
    if active is not None:
        return active
    run = Run(
        project_id=project.id,
        kind=KIND_DRIFT,
        name=f"drift-{dep.name}",
        size="small",
        image=s.image("monitor"),
        spec={"deployment": dep.name, "model_version": dep.model_version},
        created_by=user_id,
    )
    if get_serverless_backend() is not None:
        run.compute_type = COMPUTE_SERVERLESS
    else:
        machine = db.scalar(
            select(Machine).where(Machine.project_id == project.id, Machine.status.in_(MACHINE_LIVE)).limit(1)
        )
        if machine is None:
            raise DriftUnavailable(
                "No compute can run the drift job: serverless is off and no machine is online."
            )
        run.compute_type = COMPUTE_MACHINE
        run.required_label = "runner"
    db.add(run)
    db.flush()
    return run


def schedule(db: Session) -> int:
    """Leader task: start a drift job for every ready endpoint whose last report is older than the interval."""
    s = get_settings()
    cutoff = utcnow() - timedelta(minutes=s.drift_interval_minutes)
    started = 0
    for dep in db.scalars(select(Deployment).where(Deployment.status == DEPLOY_READY)).all():
        if not drift_options(db, dep).drift_enabled:
            continue
        last = db.scalar(
            select(Run.created_at)
            .where(Run.project_id == dep.project_id, Run.kind == KIND_DRIFT, Run.name == f"drift-{dep.name}")
            .order_by(Run.created_at.desc())
            .limit(1)
        )
        if last is not None and last > cutoff:
            continue
        project = db.get(Project, dep.project_id)
        try:
            create_drift_run(db, project, dep)
            started += 1
        except DriftUnavailable:
            continue
    db.commit()
    return started


def job_inputs(db: Session, project: Project, run: Run) -> dict:
    """What the drift job downloads: the reference dataset file and the recent inference Parquet files."""
    s = get_settings()
    storage = get_storage()
    name = (run.spec or {}).get("deployment")
    dep = db.scalar(select(Deployment).where(Deployment.project_id == project.id, Deployment.name == name))
    if dep is None:
        raise DriftUnavailable(f"The endpoint '{name}' no longer exists.")
    version = reference_version(db, project, dep)
    if version is None:
        raise DriftUnavailable("No training dataset is linked to the deployed model version.")
    dataset = db.get(Dataset, version.dataset_id)
    ref_key = storage.dvc_key(project.slug, version.md5)
    batches = recent_batches(db, project, dep)
    return {
        "deployment": dep.name,
        "model_version": dep.model_version,
        "reference": {
            "name": f"{dataset.name}:v{version.version}",
            "filename": version.filename,
            "url": storage.presign_get(s.s3_data_bucket, ref_key, expires=3600),
        },
        "current": [storage.presign_get(s.s3_data_bucket, b.key, expires=3600) for b in batches],
        "current_rows": sum(b.rows for b in batches),
    }


def store_result(
    db: Session, project: Project, run: Run, body: dict, report_html: bytes | None
) -> DriftReport:
    s = get_settings()
    spec = run.spec or {}
    features = {
        str(k)[:200]: {
            "score": float(v.get("score", 0.0)),
            "drifted": bool(v.get("drifted", False)),
            "method": str(v.get("method", ""))[:60],
        }
        for k, v in (body.get("features") or {}).items()
        if isinstance(v, dict)
    }
    report = DriftReport(
        project_id=project.id,
        deployment=spec.get("deployment", "?"),
        model_version=spec.get("model_version", "?"),
        run_id=run.id,
        reference=str(body.get("reference", ""))[:300],
        reference_rows=int(body.get("reference_rows", 0)),
        current_rows=int(body.get("current_rows", 0)),
        drift_share=float(body.get("drift_share", 0.0)),
        dataset_drift=bool(body.get("dataset_drift", False)),
        features=features,
    )
    db.add(report)
    db.flush()
    if report_html:
        key = f"{get_storage().project_folder(project.slug)}/monitoring/drift/{report.deployment}/{report.id}.html"
        get_storage().put_bytes(
            s.s3_data_bucket, key, report_html[:REPORT_MAX_BYTES], "text/html; charset=utf-8"
        )
        report.report_key = key
    db.commit()
    return report
