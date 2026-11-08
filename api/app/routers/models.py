"""FR-6: experiments (hosted MLflow), the model registry, aliases and the promotion gate."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import ProjectAccess, project_access
from app.models import Deployment, ModelPromotion, Project, Run, User
from app.schemas import ORM
from app.services.mlflow_svc import get_mlflow, model_full_name, model_short_name

router = APIRouter(prefix="/api/projects/{project}", tags=["models"])

GATED_ALIASES = ("production",)
ALIAS_RE = r"^[a-z][a-z0-9_-]{0,31}$"


def mlflow_or_503():
    try:
        return get_mlflow()
    except Exception as exc:
        raise HTTPException(503, f"The experiment tracking service is unavailable: {exc}") from exc


class RegisterIn(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{1,60}$")
    run_id: str = Field(min_length=8, max_length=64)  # MLflow run ID
    artifact_path: str = "model"


class PromoteIn(BaseModel):
    alias: str = Field(pattern=ALIAS_RE)


class PromotionOut(ORM):
    id: uuid.UUID
    model_name: str
    version: str
    alias: str
    metric_name: str | None
    metric_value: float | None
    threshold: float | None
    direction: str | None
    passed: bool
    reason: str
    promoted_by: uuid.UUID | None
    created_at: datetime


# --- experiments --------------------------------------------------------------------------------


@router.get("/experiments")
def list_experiments(access: ProjectAccess = Depends(project_access)):
    s = get_settings()
    experiments = mlflow_or_503().list_experiments(access.project.slug)
    return {"experiments": experiments, "mlflow_ui": s.mlflow_public_path}


@router.get("/experiments/{experiment_id}/runs")
def experiment_runs(experiment_id: str, access: ProjectAccess = Depends(project_access)):
    mlflow = mlflow_or_503()
    if not mlflow.experiment_belongs(access.project.slug, experiment_id):
        raise HTTPException(404, "Experiment not found in this project.")
    return {"runs": mlflow.search_runs([experiment_id], max_results=200)}


@router.get("/mlflow-runs/{run_id}")
def mlflow_run(run_id: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    mlflow = mlflow_or_503()
    run = mlflow.get_run(run_id)
    if run is None or not mlflow.experiment_belongs(access.project.slug, run["experiment_id"]):
        raise HTTPException(404, "MLflow run not found in this project.")
    platform_run = db.scalar(
        select(Run).where(Run.mlflow_run_id == run_id, Run.project_id == access.project.id)
    )
    run["platform_run_id"] = str(platform_run.id) if platform_run else None
    run["models"] = mlflow.versions_for_run(run_id)
    return run


# --- registry -----------------------------------------------------------------------------------


@router.get("/models")
def list_models(access: ProjectAccess = Depends(project_access)):
    return {"models": mlflow_or_503().list_models(access.project.slug)}


@router.post("/models", status_code=201)
def register_model(
    body: RegisterIn, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    mlflow = mlflow_or_503()
    slug = access.project.slug
    run = mlflow.get_run(body.run_id)
    if run is None or not mlflow.experiment_belongs(slug, run["experiment_id"]):
        raise HTTPException(422, "That MLflow run is not in this project.")
    tags = {"mb.registered_by": access.user.username}
    platform_run = db.scalar(
        select(Run).where(Run.mlflow_run_id == body.run_id, Run.project_id == access.project.id)
    )
    if platform_run is not None:
        tags["mb.run_id"] = str(platform_run.id)
        if platform_run.dataset_version_id:
            tags["mb.dataset_version_id"] = str(platform_run.dataset_version_id)
        if platform_run.git_commit:
            tags["mb.git_commit"] = platform_run.git_commit
        if platform_run.image_digest:
            tags["mb.image_digest"] = platform_run.image_digest
    try:
        version = mlflow.register(model_full_name(slug, body.name), body.run_id, body.artifact_path, tags)
    except Exception as exc:
        raise HTTPException(422, f"Could not register the model: {exc}") from exc
    return {"name": model_short_name(slug, body.name), "version": version}


def _version_dict(slug: str, info) -> dict:
    return {
        "name": model_short_name(slug, info.name),
        "version": info.version,
        "run_id": info.run_id,
        "source": info.source,
        "status": info.status,
        "created_at": info.created_at,
        "aliases": info.aliases,
        "metrics": info.metrics,
        "params": info.params,
        "tags": info.tags,
    }


@router.get("/models/{name}")
def get_model(name: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    mlflow = mlflow_or_503()
    slug = access.project.slug
    full = model_full_name(slug, name)
    try:
        versions = mlflow.versions(full)
    except Exception as exc:
        raise HTTPException(404, f"No model is called '{name}'.") from exc
    promotions = db.scalars(
        select(ModelPromotion)
        .where(
            ModelPromotion.project_id == access.project.id,
            ModelPromotion.model_name == model_short_name(slug, name),
        )
        .order_by(ModelPromotion.created_at.desc())
        .limit(100)
    ).all()
    users = {
        u.id: u.username
        for u in db.scalars(select(User).where(User.id.in_({p.promoted_by for p in promotions})))
    }
    deployments = db.scalars(
        select(Deployment).where(
            Deployment.project_id == access.project.id, Deployment.model_name == model_short_name(slug, name)
        )
    ).all()
    project = access.project
    return {
        "name": model_short_name(slug, name),
        "full_name": full,
        "gate": {
            "metric": project.gate_metric,
            "threshold": project.gate_threshold,
            "direction": project.gate_direction,
        },
        "versions": [_version_dict(slug, v) for v in versions],
        "promotions": [
            {
                **PromotionOut.model_validate(p).model_dump(mode="json"),
                "promoted_by_name": users.get(p.promoted_by),
            }
            for p in promotions
        ],
        "deployments": [
            {"name": d.name, "version": d.model_version, "status": d.status} for d in deployments
        ],
    }


def evaluate_gate(project: Project, metrics: dict, alias: str) -> tuple[bool, str, float | None]:
    if alias not in GATED_ALIASES:
        return True, f"'{alias}' is not gated.", metrics.get(project.gate_metric)
    value = metrics.get(project.gate_metric)
    if value is None:
        return False, f"This version has no '{project.gate_metric}' metric. Log it during training.", None
    if project.gate_direction == "max":
        ok = value >= project.gate_threshold
        comparison = ">=" if ok else "<"
    else:
        ok = value <= project.gate_threshold
        comparison = "<=" if ok else ">"
    verdict = "passes" if ok else "fails"
    return (
        ok,
        f"{project.gate_metric} {value:.4g} {comparison} {project.gate_threshold:g}: {verdict} the gate.",
        value,
    )


@router.post("/models/{name}/versions/{version}/promote")
def promote(
    name: str,
    version: str,
    body: PromoteIn,
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    """Move an alias to a version. `production` only if the gate metric passes (FR-6.4); every attempt is recorded."""
    mlflow = mlflow_or_503()
    project = access.project
    full = model_full_name(project.slug, name)
    try:
        info = mlflow.get_version(full, version)
    except Exception as exc:
        raise HTTPException(404, f"Model '{name}' has no version {version}.") from exc
    passed, reason, value = evaluate_gate(project, info.metrics, body.alias)
    gated = body.alias in GATED_ALIASES
    record = ModelPromotion(
        project_id=project.id,
        model_name=model_short_name(project.slug, name),
        version=str(version),
        alias=body.alias,
        metric_name=project.gate_metric if gated else None,
        metric_value=value if gated else None,
        threshold=project.gate_threshold if gated else None,
        direction=project.gate_direction if gated else None,
        passed=passed,
        reason=reason,
        promoted_by=access.user.id,
    )
    db.add(record)
    if passed:
        mlflow.set_alias(full, body.alias, str(version))
    db.commit()
    out = PromotionOut.model_validate(record).model_dump(mode="json")
    if not passed:
        raise HTTPException(
            409, {"message": f"Promotion to {body.alias} blocked: {reason}", "promotion": out}
        )
    return out


@router.get("/models/{name}/aliases/{alias}")
def resolve_alias(name: str, alias: str, access: ProjectAccess = Depends(project_access)):
    try:
        version = mlflow_or_503().resolve_alias(model_full_name(access.project.slug, name), alias)
    except Exception as exc:
        raise HTTPException(404, f"Model '{name}' has no '{alias}' alias.") from exc
    return {"name": name, "alias": alias, "version": version}
