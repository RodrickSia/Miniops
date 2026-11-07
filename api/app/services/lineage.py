"""Lineage graph: dataset version -> run -> model version -> deployment (FR-7.2, NFR reproducibility)."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dataset, DatasetVersion, Deployment, Project, Run
from app.models.runs import KIND_JOB
from app.services.mlflow_svc import get_mlflow, model_short_name

log = logging.getLogger(__name__)


def project_lineage(db: Session, project: Project, focus_dataset_version: uuid.UUID | None = None) -> dict:
    nodes: dict[str, dict] = {}
    edges: set[tuple[str, str]] = set()

    versions = db.execute(
        select(DatasetVersion, Dataset.name)
        .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(Dataset.project_id == project.id)
    ).all()
    for v, ds_name in versions:
        nodes[f"data:{v.id}"] = {
            "id": f"data:{v.id}",
            "type": "dataset",
            "label": f"{ds_name} v{v.version}",
            "dataset": ds_name,
            "version": v.version,
            "md5": v.md5,
        }

    runs = db.scalars(
        select(Run)
        .where(Run.project_id == project.id, Run.kind == KIND_JOB)
        .order_by(Run.created_at.desc())
        .limit(500)
    ).all()
    by_mlflow: dict[str, str] = {}
    for run in runs:
        rid = f"run:{run.id}"
        nodes[rid] = {
            "id": rid,
            "type": "run",
            "label": run.name,
            "status": run.status,
            "run_id": str(run.id),
            "git_commit": run.git_commit,
            "image_digest": run.image_digest,
            "mlflow_run_id": run.mlflow_run_id,
            "created_at": run.created_at.isoformat(),
        }
        if run.dataset_version_id:
            edges.add((f"data:{run.dataset_version_id}", rid))
        if run.mlflow_run_id:
            by_mlflow[run.mlflow_run_id] = rid

    try:
        model_versions = get_mlflow().project_model_versions(project.slug)
    except Exception as exc:
        log.warning("lineage without models: %s", exc)
        model_versions = []
    for mv in model_versions:
        short = model_short_name(project.slug, mv["name"])
        mid = f"model:{short}:{mv['version']}"
        nodes[mid] = {
            "id": mid,
            "type": "model",
            "label": f"{short} v{mv['version']}",
            "model": short,
            "version": mv["version"],
        }
        if mv.get("run_id") in by_mlflow:
            edges.add((by_mlflow[mv["run_id"]], mid))

    for dep in db.scalars(select(Deployment).where(Deployment.project_id == project.id)):
        did = f"deployment:{dep.name}"
        nodes[did] = {"id": did, "type": "deployment", "label": dep.name, "status": dep.status}
        edges.add((f"model:{dep.model_name}:{dep.model_version}", did))

    edges = {(a, b) for a, b in edges if a in nodes and b in nodes}
    if focus_dataset_version is not None:
        keep = {f"data:{focus_dataset_version}"}
        frontier = set(keep)
        while frontier:  # walk downstream from the focused dataset version
            nxt = {b for a, b in edges if a in frontier} - keep
            keep |= nxt
            frontier = nxt
        nodes = {k: v for k, v in nodes.items() if k in keep}
        edges = {(a, b) for a, b in edges if a in keep and b in keep}
    else:
        connected = {a for a, _ in edges} | {b for _, b in edges}
        nodes = {k: v for k, v in nodes.items() if k in connected or v["type"] in ("dataset", "deployment")}
    return {"nodes": list(nodes.values()), "edges": [{"source": a, "target": b} for a, b in sorted(edges)]}
