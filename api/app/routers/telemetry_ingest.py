"""Endpoints that platform workloads call with their injected MB_TOKEN: serving pods send sampled inference
data (FR-9.2) and drift jobs fetch their inputs and report results (FR-9.3)."""

import io
import json
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, utcnow
from app.deps import RunPrincipal, extract_token, get_run_principal
from app.models import Deployment, InferenceBatch, Project, Run
from app.models.runs import KIND_DRIFT, KIND_SERVING
from app.security import TOKEN_DEPLOYMENT, TOKEN_RUN, decode_token
from app.services import drift
from app.services.storage import get_storage

router = APIRouter(tags=["workloads"])

PARQUET_MAGIC = b"PAR1"


def serving_principal(request: Request, db: Session = Depends(get_db)) -> tuple[Project, Deployment]:
    """A serverless endpoint's deployment token, or the run token of a serving run on a BYO machine."""
    claims = decode_token(extract_token(request) or "") or {}
    dep = None
    if claims.get("typ") == TOKEN_DEPLOYMENT:
        dep = db.get(Deployment, uuid.UUID(claims["sub"]))
    elif claims.get("typ") == TOKEN_RUN:
        run = db.get(Run, uuid.UUID(claims["sub"]))
        if run is not None and run.kind == KIND_SERVING:
            dep = db.scalar(select(Deployment).where(Deployment.run_id == run.id))
    if dep is None or str(dep.project_id) != claims.get("prj"):
        raise HTTPException(401, "A serving token is required.")
    return db.get(Project, dep.project_id), dep


@router.post("/api/serving/inference")
async def ingest_inference(
    request: Request,
    principal: tuple[Project, Deployment] = Depends(serving_principal),
    x_mb_rows: int = Header(...),
    x_mb_model_version: str = Header(..., max_length=20),
    db: Session = Depends(get_db),
):
    project, dep = principal
    s = get_settings()
    body = await request.body()
    if len(body) > s.inference_max_batch_bytes:
        raise HTTPException(413, "The batch is too large.")
    if not (body.startswith(PARQUET_MAGIC) and body.endswith(PARQUET_MAGIC)):
        raise HTTPException(422, "Send one Parquet file.")
    if not 0 < x_mb_rows <= 1_000_000:
        raise HTTPException(422, "X-MB-Rows must be a positive row count.")
    now = utcnow()
    batch_id = uuid.uuid4()
    key = (
        f"{get_storage().project_folder(project.slug)}/inference/{dep.name}/"
        f"date={now:%Y-%m-%d}/{now:%H%M%S}-{batch_id.hex[:12]}.parquet"
    )
    get_storage().upload_fileobj(s.s3_data_bucket, key, io.BytesIO(body), "application/vnd.apache.parquet")
    db.add(
        InferenceBatch(
            id=batch_id,
            project_id=project.id,
            deployment=dep.name,
            model_version=x_mb_model_version,
            key=key,
            rows=x_mb_rows,
            size_bytes=len(body),
        )
    )
    db.commit()
    return {"key": key, "rows": x_mb_rows}


def drift_run(principal: RunPrincipal = Depends(get_run_principal)) -> RunPrincipal:
    if principal.run.kind != KIND_DRIFT:
        raise HTTPException(403, "Only drift jobs can call this.")
    return principal


@router.get("/api/run/drift/inputs")
def drift_inputs(principal: RunPrincipal = Depends(drift_run), db: Session = Depends(get_db)):
    try:
        return drift.job_inputs(db, principal.project, principal.run)
    except drift.DriftUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/api/run/drift/result")
async def drift_result(
    result: UploadFile,
    report: UploadFile | None = None,
    principal: RunPrincipal = Depends(drift_run),
    db: Session = Depends(get_db),
):
    try:
        body = json.loads(await result.read())
    except ValueError as exc:
        raise HTTPException(422, "result must be JSON.") from exc
    html = await report.read() if report is not None else None
    run = db.merge(principal.run)
    saved = drift.store_result(db, principal.project, run, body, html)
    return {"id": str(saved.id), "drift_share": saved.drift_share, "dataset_drift": saved.dataset_drift}
