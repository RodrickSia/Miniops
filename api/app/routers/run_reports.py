"""Endpoints that code running inside a run calls with its MB_TOKEN (lineage and Terraform outputs)."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import RunPrincipal, get_run_principal
from app.services.storage import get_storage

router = APIRouter(prefix="/api/run", tags=["run-token"])


class ReportIn(BaseModel):
    git_commit: str | None = Field(default=None, max_length=64)
    mlflow_run_id: str | None = Field(default=None, max_length=64)
    outputs: dict | None = None


@router.get("")
def whoami(principal: RunPrincipal = Depends(get_run_principal)):
    run = principal.run
    return {"run_id": str(run.id), "name": run.name, "kind": run.kind, "project": principal.project.slug}


@router.post("/report")
def report(
    body: ReportIn, principal: RunPrincipal = Depends(get_run_principal), db: Session = Depends(get_db)
):
    run = db.merge(principal.run)
    if body.git_commit:
        run.git_commit = body.git_commit
    if body.mlflow_run_id and not run.mlflow_run_id:
        run.mlflow_run_id = body.mlflow_run_id
    if body.outputs:
        run.outputs = {**(run.outputs or {}), **body.outputs}
    db.commit()
    return {"ok": True}


@router.get("/dvc-remote")
def dvc_remote(principal: RunPrincipal = Depends(get_run_principal)):
    return {"remote": get_storage().dvc_remote(principal.project.slug)}
