"""Project monitoring (FR-9): jobs, endpoints, models, compute, drift, logs and alert rules.

Metrics and logs come from Prometheus and Loki through fixed query templates scoped to the project's
namespace (app.services.telemetry). Job statistics, drift reports and machine state come from the database.
"""

from __future__ import annotations

import statistics
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, utcnow
from app.deps import ProjectAccess, project_access, project_admin
from app.models import AlertRule, Deployment, DeploymentMonitoring, DriftReport, InferenceBatch, Machine, Run
from app.models.compute import MACHINE_TERMINATED
from app.models.monitoring import ALERT_KINDS, CHANNELS, ENDPOINT_ALERT_KINDS
from app.models.runs import FAILED, KIND_JOB, SUCCEEDED, TERMINAL_STATUSES
from app.models.serving import DEPLOY_DEPLOYING, DEPLOY_READY
from app.security import encrypt
from app.services import alerts, drift
from app.services.mlflow_svc import get_mlflow
from app.services.storage import get_storage
from app.services.telemetry import (
    NAME_RE,
    TelemetryUnavailable,
    drift_query,
    endpoint_queries,
    firing_alerts_query,
    get_telemetry,
    logs_query,
    machine_queries,
    prediction_queries,
    workload_queries,
)

router = APIRouter(prefix="/api/projects/{project}/monitoring", tags=["monitoring"])


def _ns(access: ProjectAccess) -> str:
    return f"{get_settings().namespace_prefix}{access.project.slug}"


def _series(promql: str, seconds: int) -> tuple[list[dict], str | None]:
    """Range query as JSON, or an empty list and the reason metrics are unavailable."""
    try:
        rows = get_telemetry().query_range(promql, seconds)
    except TelemetryUnavailable as exc:
        return [], str(exc)
    return [{"labels": r.labels, "points": [[t, v] for t, v in r.values]} for r in rows], None


def _instant(promql: str) -> tuple[list[dict], str | None]:
    try:
        rows = get_telemetry().query(promql)
    except TelemetryUnavailable as exc:
        return [], str(exc)
    return [{"labels": r.labels, "value": r.values[0][1] if r.values else 0.0} for r in rows], None


def _deployment(db: Session, access: ProjectAccess, name: str) -> Deployment:
    dep = db.scalar(
        select(Deployment).where(Deployment.project_id == access.project.id, Deployment.name == name)
    )
    if dep is None:
        raise HTTPException(404, f"Endpoint '{name}' was not found.")
    return dep


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def job_stats(db: Session, access: ProjectAccess, hours: int) -> dict:
    since = utcnow() - timedelta(hours=hours)
    runs = db.scalars(
        select(Run).where(Run.project_id == access.project.id, Run.kind == KIND_JOB, Run.created_at >= since)
    ).all()
    by_status: dict[str, int] = {}
    durations, waits = [], []
    buckets: dict[str, dict[str, int]] = {}
    for run in runs:
        by_status[run.status] = by_status.get(run.status, 0) + 1
        if run.started_at and run.finished_at:
            durations.append((run.finished_at - run.started_at).total_seconds())
        if run.started_at:
            waits.append((run.started_at - run.created_at).total_seconds())
        hour = run.created_at.replace(minute=0, second=0, microsecond=0).isoformat()
        bucket = buckets.setdefault(hour, {"succeeded": 0, "failed": 0, "other": 0})
        bucket[run.status if run.status in (SUCCEEDED, FAILED) else "other"] += 1
    finished = sum(by_status.get(st, 0) for st in TERMINAL_STATUSES)
    return {
        "hours": hours,
        "total": len(runs),
        "by_status": by_status,
        "failure_rate": (by_status.get(FAILED, 0) / finished) if finished else None,
        "duration_seconds": {
            "mean": statistics.fmean(durations) if durations else None,
            "p95": _percentile(durations, 0.95),
        },
        "queue_wait_seconds": {
            "mean": statistics.fmean(waits) if waits else None,
            "p95": _percentile(waits, 0.95),
        },
        "per_hour": [{"hour": h, **v} for h, v in sorted(buckets.items())],
    }


@router.get("/overview")
def overview(
    hours: int = Query(24, ge=1, le=720),
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    telemetry = get_telemetry()
    project = access.project
    since = utcnow() - timedelta(hours=24)
    logged = dict(
        db.execute(
            select(InferenceBatch.deployment, func.sum(InferenceBatch.rows))
            .where(InferenceBatch.project_id == project.id, InferenceBatch.created_at >= since)
            .group_by(InferenceBatch.deployment)
        ).all()
    )
    endpoints = []
    for dep in db.scalars(
        select(Deployment).where(Deployment.project_id == project.id).order_by(Deployment.name)
    ):
        latest = db.scalar(
            select(DriftReport)
            .where(DriftReport.project_id == project.id, DriftReport.deployment == dep.name)
            .order_by(DriftReport.created_at.desc())
            .limit(1)
        )
        endpoints.append(
            {
                "name": dep.name,
                "model": dep.model_name,
                "version": dep.model_version,
                "status": dep.status,
                "logged_rows_24h": int(logged.get(dep.name) or 0),
                "drift_share": latest.drift_share if latest else None,
                "dataset_drift": latest.dataset_drift if latest else None,
                "drift_checked_at": latest.created_at if latest else None,
            }
        )
    machines = db.scalars(
        select(Machine).where(Machine.project_id == project.id, Machine.status != MACHINE_TERMINATED)
    ).all()
    firing, error = _instant(firing_alerts_query(_ns(access)))
    rules = db.scalar(select(func.count()).select_from(AlertRule).where(AlertRule.project_id == project.id))
    return {
        "metrics_enabled": telemetry.metrics_enabled,
        "logs_enabled": telemetry.logs_enabled,
        "metrics_error": error,
        "grafana_path": get_settings().grafana_public_path if access.user.is_org_admin else None,
        "jobs": job_stats(db, access, hours),
        "endpoints": endpoints,
        "machines": [_machine_out(m) for m in machines],
        "alerts": {"rules": rules or 0, "firing": len(firing)},
    }


def _machine_out(m: Machine) -> dict:
    metrics = m.metrics or {}
    return {
        "id": str(m.id),
        "name": m.name,
        "type": m.type,
        "status": m.status,
        "labels": m.labels,
        "last_heartbeat_at": m.last_heartbeat_at,
        "cpu_percent": metrics.get("cpu_percent"),
        "memory_percent": metrics.get("memory_percent"),
        "disk_percent": metrics.get("disk_percent"),
    }


@router.get("/jobs")
def jobs(
    hours: int = Query(24, ge=1, le=720),
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    seconds = min(hours, 48) * 3600
    queries = workload_queries(_ns(access))
    cpu, error = _series(queries["cpu"], seconds)
    memory, _ = _series(queries["memory"], seconds)
    quota, _ = _instant(queries["quota"])
    used: dict[str, dict] = {}
    for q in quota:
        resource = q["labels"].get("resource", "?")
        used.setdefault(resource, {})[q["labels"].get("type", "?")] = q["value"]
    return {
        **job_stats(db, access, hours),
        "cpu": cpu,
        "memory": memory,
        "quota": used,
        "metrics_error": error,
    }


@router.get("/endpoints/{name}")
def endpoint(
    name: str,
    minutes: int = Query(60, ge=5, le=10080),
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    dep = _deployment(db, access, name)
    ns = _ns(access)
    seconds = minutes * 60
    out: dict = {
        "name": dep.name,
        "model": dep.model_name,
        "version": dep.model_version,
        "status": dep.status,
    }
    error = None
    for key, promql in endpoint_queries(ns, dep.name).items():
        out[key], err = _series(promql, seconds)
        error = error or err
    window = f"{max(5, minutes)}m"
    predictions = prediction_queries(ns, dep.name, window)
    out["prediction_classes"], _ = _instant(predictions["classes"])
    out["prediction_buckets"], _ = _instant(predictions["buckets"])
    out["metrics_error"] = error
    since = utcnow() - timedelta(hours=24)
    out["logged_rows_24h"] = int(
        db.scalar(
            select(func.coalesce(func.sum(InferenceBatch.rows), 0)).where(
                InferenceBatch.project_id == access.project.id,
                InferenceBatch.deployment == dep.name,
                InferenceBatch.created_at >= since,
            )
        )
        or 0
    )
    opts = drift.drift_options(db, dep)
    out["settings"] = {
        "sample_rate": opts.sample_rate,
        "pii_fields": opts.pii_fields or [],
        "drift_enabled": opts.drift_enabled,
    }
    return out


class EndpointSettings(BaseModel):
    sample_rate: float = Field(1.0, ge=0.0, le=1.0)
    pii_fields: list[str] = Field(default_factory=list, max_length=50)
    drift_enabled: bool = True

    @field_validator("pii_fields")
    @classmethod
    def clean(cls, value: list[str]) -> list[str]:
        return sorted({v.strip()[:100] for v in value if v.strip()})


@router.put("/endpoints/{name}/settings")
def update_endpoint_settings(
    name: str,
    body: EndpointSettings,
    access: ProjectAccess = Depends(project_admin),
    db: Session = Depends(get_db),
):
    dep = _deployment(db, access, name)
    opts = db.get(DeploymentMonitoring, dep.id)
    if opts is None:
        opts = DeploymentMonitoring(deployment_id=dep.id)
        db.add(opts)
    changed_env = opts.sample_rate != body.sample_rate or list(opts.pii_fields or []) != body.pii_fields
    opts.sample_rate = body.sample_rate
    opts.pii_fields = body.pii_fields
    opts.drift_enabled = body.drift_enabled
    if changed_env and dep.compute_type == "serverless" and dep.status in (DEPLOY_READY, DEPLOY_DEPLOYING):
        dep.status = "pending"  # roll the pods so they pick up the new logging options
    db.commit()
    return {
        "sample_rate": opts.sample_rate,
        "pii_fields": opts.pii_fields,
        "drift_enabled": opts.drift_enabled,
    }


@router.get("/models")
def models(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    slug = access.project.slug
    mlflow = get_mlflow()
    live: dict[tuple[str, str], list[str]] = {}
    for dep in db.scalars(select(Deployment).where(Deployment.project_id == access.project.id)):
        if dep.status in (DEPLOY_READY, DEPLOY_DEPLOYING):
            live.setdefault((dep.model_name, dep.model_version), []).append(dep.name)
    out = []
    for model in mlflow.list_models(slug):
        versions = []
        for v in sorted(mlflow.versions(model["full_name"]), key=lambda x: int(x.version)):
            versions.append(
                {
                    "version": v.version,
                    "created_at": v.created_at,
                    "aliases": v.aliases,
                    "metrics": v.metrics,
                    "endpoints": live.get((model["name"], v.version), []),
                }
            )
        out.append({"name": model["name"], "aliases": model["aliases"], "versions": versions})
    return out


@router.get("/compute")
def compute(
    hours: int = Query(6, ge=1, le=168),
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    machines = db.scalars(
        select(Machine).where(Machine.project_id == access.project.id, Machine.status != MACHINE_TERMINATED)
    ).all()
    out: dict = {"machines": [_machine_out(m) for m in machines]}
    error = None
    for key, promql in machine_queries(access.project.slug).items():
        out[key], err = _series(promql, hours * 3600)
        error = error or err
    out["metrics_error"] = error
    return out


def _report_out(r: DriftReport, with_url: bool = False) -> dict:
    out = {
        "id": str(r.id),
        "endpoint": r.deployment,
        "model_version": r.model_version,
        "reference": r.reference,
        "reference_rows": r.reference_rows,
        "current_rows": r.current_rows,
        "drift_share": r.drift_share,
        "dataset_drift": r.dataset_drift,
        "features": r.features,
        "run_id": str(r.run_id) if r.run_id else None,
        "created_at": r.created_at,
        "has_report": bool(r.report_key),
    }
    if with_url and r.report_key:
        out["report_url"] = get_storage().presign_get(
            get_settings().s3_data_bucket, r.report_key, expires=900, public=True, content_type="text/html"
        )
    return out


@router.get("/drift")
def drift_reports(
    endpoint: str | None = None,
    limit: int = Query(20, ge=1, le=200),
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    stmt = select(DriftReport).where(DriftReport.project_id == access.project.id)
    if endpoint:
        stmt = stmt.where(DriftReport.deployment == endpoint)
    reports = db.scalars(stmt.order_by(DriftReport.created_at.desc()).limit(limit)).all()
    scores = []
    if endpoint and NAME_RE.match(endpoint):
        scores, _ = _instant(drift_query(access.project.slug, endpoint))
    return {"reports": [_report_out(r) for r in reports], "live_scores": scores}


@router.get("/drift/{report_id}")
def drift_report(
    report_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    report = db.get(DriftReport, report_id)
    if report is None or report.project_id != access.project.id:
        raise HTTPException(404, "Drift report not found.")
    return _report_out(report, with_url=True)


@router.post("/drift/{name}/run", status_code=202)
def run_drift(name: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    dep = _deployment(db, access, name)
    try:
        run = drift.create_drift_run(db, access.project, dep, user_id=access.user.id)
    except drift.DriftUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return {"run_id": str(run.id), "status": run.status}


@router.get("/logs")
def logs(
    q: str = Query("", max_length=200),
    run: str = "",
    endpoint: str = "",
    kind: str = "",
    minutes: int = Query(60, ge=1, le=10080),
    limit: int = Query(200, ge=1, le=1000),
    access: ProjectAccess = Depends(project_access),
):
    try:
        logql = logs_query(_ns(access), text=q, run=run, endpoint=endpoint, kind=kind)
    except ValueError as exc:
        raise HTTPException(422, "Filters must be run IDs, endpoint names or run kinds.") from exc
    try:
        lines = get_telemetry().logs(logql, minutes * 60, limit)
    except TelemetryUnavailable as exc:
        return {"lines": [], "error": str(exc), "enabled": get_telemetry().logs_enabled}
    return {"lines": lines, "error": None, "enabled": True}


# --- alert rules ----------------------------------------------------------------------------------


class AlertRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: str
    endpoint: str | None = None
    threshold: float = 0.0
    for_minutes: int = Field(5, ge=0, le=1440)
    channel: str = "none"
    target: str | None = Field(default=None, max_length=500)
    enabled: bool = True


class AlertRulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    threshold: float | None = None
    for_minutes: int | None = Field(default=None, ge=0, le=1440)
    channel: str | None = None
    target: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None


def _rule_out(rule: AlertRule) -> dict:
    return {
        "id": str(rule.id),
        "name": rule.name,
        "kind": rule.kind,
        "endpoint": rule.deployment,
        "threshold": rule.threshold,
        "for_minutes": rule.for_minutes,
        "channel": rule.channel,
        "target_hint": rule.target_hint,
        "enabled": rule.enabled,
        "sync_error": rule.sync_error,
        "created_at": rule.created_at,
        "description": alerts.describe(rule),
    }


def _set_target(rule: AlertRule, channel: str, target: str | None) -> None:
    if channel not in CHANNELS:
        raise HTTPException(422, f"Channel must be one of: {', '.join(CHANNELS)}.")
    target = (target or "").strip()
    if channel in ("slack", "discord", "webhook"):
        if not target.startswith(("https://", "http://")):
            raise HTTPException(422, "Give the webhook URL (https://...).")
    elif channel == "email":
        if "@" not in target or " " in target:
            raise HTTPException(422, "Give an email address.")
    else:
        target = ""
    rule.channel = channel
    rule.target_encrypted = encrypt(target) if target else None
    if channel == "email":
        rule.target_hint = target
    elif target:
        rule.target_hint = target.split("//", 1)[-1].split("/", 1)[0] + "/…"
    else:
        rule.target_hint = None


def _validate_threshold(kind: str, threshold: float) -> None:
    if kind in ("error_rate", "drift") and not 0 <= threshold <= 1:
        raise HTTPException(422, "Error rate and drift thresholds are shares between 0 and 1.")
    if threshold < 0:
        raise HTTPException(422, "Thresholds cannot be negative.")


@router.get("/alerts")
def list_alerts(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    rules = db.scalars(
        select(AlertRule).where(AlertRule.project_id == access.project.id).order_by(AlertRule.created_at)
    ).all()
    firing, error = _instant(firing_alerts_query(_ns(access)))
    return {
        "rules": [_rule_out(r) for r in rules],
        "firing": [
            {
                "alert": f["labels"].get("alertname"),
                "rule": f["labels"].get("mb_rule"),
                "endpoint": f["labels"].get("endpoint"),
                "machine": f["labels"].get("machine"),
                "value": f["value"],
            }
            for f in firing
        ],
        "metrics_error": error,
    }


@router.post("/alerts", status_code=201)
def create_alert(
    body: AlertRuleIn, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)
):
    if body.kind not in ALERT_KINDS:
        raise HTTPException(422, f"Kind must be one of: {', '.join(ALERT_KINDS)}.")
    if body.kind in ENDPOINT_ALERT_KINDS:
        if not body.endpoint:
            raise HTTPException(422, "Choose the endpoint this rule watches.")
        _deployment(db, access, body.endpoint)
    _validate_threshold(body.kind, body.threshold)
    rule = AlertRule(
        project_id=access.project.id,
        name=body.name.strip(),
        kind=body.kind,
        deployment=body.endpoint if body.kind in ENDPOINT_ALERT_KINDS else None,
        threshold=body.threshold,
        for_minutes=body.for_minutes,
        enabled=body.enabled,
        created_by=access.user.id,
    )
    _set_target(rule, body.channel, body.target)
    db.add(rule)
    db.commit()
    alerts.sync(db, access.project)
    db.refresh(rule)
    return _rule_out(rule)


def _rule(db: Session, access: ProjectAccess, rule_id: uuid.UUID) -> AlertRule:
    rule = db.get(AlertRule, rule_id)
    if rule is None or rule.project_id != access.project.id:
        raise HTTPException(404, "Alert rule not found.")
    return rule


@router.patch("/alerts/{rule_id}")
def update_alert(
    rule_id: uuid.UUID,
    body: AlertRulePatch,
    access: ProjectAccess = Depends(project_admin),
    db: Session = Depends(get_db),
):
    rule = _rule(db, access, rule_id)
    if body.name is not None:
        rule.name = body.name.strip()
    if body.threshold is not None:
        _validate_threshold(rule.kind, body.threshold)
        rule.threshold = body.threshold
    if body.for_minutes is not None:
        rule.for_minutes = body.for_minutes
    if body.enabled is not None:
        rule.enabled = body.enabled
    if body.channel is not None:
        _set_target(rule, body.channel, body.target)
    db.commit()
    alerts.sync(db, access.project)
    db.refresh(rule)
    return _rule_out(rule)


@router.delete("/alerts/{rule_id}", status_code=204)
def delete_alert(
    rule_id: uuid.UUID, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)
):
    db.delete(_rule(db, access, rule_id))
    db.commit()
    alerts.sync(db, access.project)
