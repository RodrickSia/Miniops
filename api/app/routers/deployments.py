"""FR-8: deploy a registered model version as a REST endpoint, update it, roll it back, call it."""

import asyncio
import re
import time
import uuid
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.backends import get_serverless_backend
from app.config import SIZE_TIERS, get_settings
from app.db import get_db, session_scope
from app.deps import ProjectAccess, project_access
from app.models import Deployment, DeploymentRevision, Project, Run
from app.models.runs import COMPUTE_SERVERLESS
from app.models.serving import DEPLOY_PENDING, DEPLOY_STOPPED
from app.routers.jobs import ComputeIn, resolve_compute
from app.schemas import ORM
from app.security import PREFIX_ENDPOINT_KEY, decrypt, encrypt, new_opaque_token
from app.services.mlflow_svc import get_mlflow, model_full_name
from app.services.serving import latest_serving_run, upstream_for

router = APIRouter(tags=["serving"])

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
HOP = {
    "connection",
    "keep-alive",
    "transfer-encoding",
    "upgrade",
    "host",
    "te",
    "trailer",
    "proxy-authorization",
}
_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0))
    return _client


class DeploymentIn(BaseModel):
    name: str
    model: str
    version: str | None = None
    alias: str | None = None
    compute: ComputeIn = Field(default_factory=ComputeIn)
    replicas: int = Field(default=2, ge=1, le=10)


class UpdateIn(BaseModel):
    version: str | None = None
    alias: str | None = None
    replicas: int | None = Field(default=None, ge=1, le=10)
    size: str | None = None


class RollbackIn(BaseModel):
    revision: int | None = None


class RevisionOut(ORM):
    revision: int
    model_name: str
    model_version: str
    reason: str
    rolled_back_from: int | None
    created_at: datetime


class DeploymentOut(ORM):
    id: uuid.UUID
    name: str
    model_name: str
    model_version: str
    status: str
    message: str | None
    compute_type: str
    machine_id: uuid.UUID | None
    size: str
    replicas: int
    image: str
    current_revision: int
    api_key_prefix: str
    created_at: datetime
    updated_at: datetime
    url: str = ""


class DeploymentCreated(BaseModel):
    deployment: DeploymentOut
    api_key: str


def _url(project: Project, dep: Deployment) -> str:
    return f"{get_settings().public_url.rstrip('/')}/serving/{project.slug}/{dep.name}/predict"


def _out(project: Project, dep: Deployment) -> DeploymentOut:
    out = DeploymentOut.model_validate(dep)
    out.url = _url(project, dep)
    return out


def _dep(db: Session, access: ProjectAccess, name: str) -> Deployment:
    dep = db.scalar(
        select(Deployment).where(Deployment.project_id == access.project.id, Deployment.name == name)
    )
    if dep is None:
        raise HTTPException(404, f"No endpoint is called '{name}'.")
    return dep


def _resolve_version(slug: str, model: str, version: str | None, alias: str | None) -> tuple[str, str | None]:
    """Return (version, run_id) for a version number or an alias such as 'production'."""
    mlflow = get_mlflow()
    full = model_full_name(slug, model)
    try:
        if alias and not version:
            version = mlflow.resolve_alias(full, alias)
        if not version:
            raise HTTPException(422, "Give a model version or an alias.")
        info = mlflow.get_version(full, version)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, f"Model '{model}' has no version or alias '{version or alias}'.") from exc
    return str(info.version), info.run_id


def _serving_image(db: Session, project: Project, run_id: str | None) -> str:
    """Serve with the image the model was trained in when we know it (base images include the server)."""
    if run_id:
        run = db.scalar(select(Run).where(Run.project_id == project.id, Run.mlflow_run_id == run_id))
        if run is not None and run.image:
            return run.image
    return get_settings().image("serving")


@router.get("/api/projects/{project}/deployments", response_model=list[DeploymentOut])
def list_deployments(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    deps = db.scalars(
        select(Deployment).where(Deployment.project_id == access.project.id).order_by(Deployment.name)
    )
    return [_out(access.project, d) for d in deps]


@router.post("/api/projects/{project}/deployments", response_model=DeploymentCreated, status_code=201)
def create_deployment(
    body: DeploymentIn, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    project = access.project
    if not NAME_RE.match(body.name):
        raise HTTPException(422, "Endpoint names are 3-32 lowercase letters, digits or dashes.")
    if db.scalar(select(Deployment).where(Deployment.project_id == project.id, Deployment.name == body.name)):
        raise HTTPException(409, f"An endpoint called '{body.name}' already exists.")
    if body.compute.size not in SIZE_TIERS:
        raise HTTPException(422, f"Size must be one of: {', '.join(SIZE_TIERS)}.")
    compute_type, machine_id = resolve_compute(db, project, body.compute, "serving")
    version, run_id = _resolve_version(project.slug, body.model, body.version, body.alias)
    key, key_hash, key_prefix = new_opaque_token(PREFIX_ENDPOINT_KEY)
    dep = Deployment(
        project_id=project.id,
        name=body.name,
        model_name=body.model,
        model_version=version,
        status=DEPLOY_PENDING,
        compute_type=compute_type,
        machine_id=machine_id,
        size=body.compute.size,
        replicas=body.replicas if compute_type == COMPUTE_SERVERLESS else 1,
        image=_serving_image(db, project, run_id),
        current_revision=1,
        api_key_hash=key_hash,
        api_key_encrypted=encrypt(key),
        api_key_prefix=key_prefix,
        created_by=access.user.id,
    )
    db.add(dep)
    db.flush()
    db.add(
        DeploymentRevision(
            deployment_id=dep.id,
            revision=1,
            model_name=body.model,
            model_version=version,
            created_by=access.user.id,
        )
    )
    db.commit()
    return DeploymentCreated(deployment=_out(project, dep), api_key=key)


@router.get("/api/projects/{project}/deployments/{name}")
def get_deployment(name: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    dep = _dep(db, access, name)
    revisions = db.scalars(
        select(DeploymentRevision)
        .where(DeploymentRevision.deployment_id == dep.id)
        .order_by(DeploymentRevision.revision.desc())
    ).all()
    out = _out(access.project, dep).model_dump(mode="json")
    if dep.compute_type != COMPUTE_SERVERLESS:
        run = latest_serving_run(db, access.project, dep)
        out["machine_address"] = run.address if run else None
    return {
        "deployment": out,
        "revisions": [RevisionOut.model_validate(r).model_dump(mode="json") for r in revisions],
        "curl": (
            f"curl -X POST {_url(access.project, dep)} \\\n  -H 'Authorization: Bearer {dep.api_key_prefix}...' "
            "\\\n  -H 'Content-Type: application/json' \\\n  -d '{\"dataframe_records\": [{...}]}'"
        ),
    }


def _new_revision(
    db: Session, dep: Deployment, user_id, version: str, reason: str, rolled_back_from=None
) -> None:
    dep.current_revision += 1
    dep.model_version = version
    dep.status = DEPLOY_PENDING
    dep.message = None
    db.add(
        DeploymentRevision(
            deployment_id=dep.id,
            revision=dep.current_revision,
            model_name=dep.model_name,
            model_version=version,
            reason=reason,
            rolled_back_from=rolled_back_from,
            created_by=user_id,
        )
    )


@router.post("/api/projects/{project}/deployments/{name}/update", response_model=DeploymentOut)
def update_deployment(
    name: str, body: UpdateIn, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    """Rolling update to another model version (Kubernetes keeps old pods until new ones are ready)."""
    dep = _dep(db, access, name)
    version = dep.model_version
    if body.version or body.alias:
        version, run_id = _resolve_version(access.project.slug, dep.model_name, body.version, body.alias)
        dep.image = _serving_image(db, access.project, run_id)
    if body.replicas is not None and dep.compute_type == COMPUTE_SERVERLESS:
        dep.replicas = body.replicas
    if body.size is not None:
        if body.size not in SIZE_TIERS:
            raise HTTPException(422, f"Size must be one of: {', '.join(SIZE_TIERS)}.")
        dep.size = body.size
    _new_revision(db, dep, access.user.id, version, "update")
    db.commit()
    return _out(access.project, dep)


@router.post("/api/projects/{project}/deployments/{name}/rollback", response_model=DeploymentOut)
def rollback(
    name: str,
    body: RollbackIn,
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    """One-click rollback (FR-8.3): redeploy the model version of an earlier revision."""
    dep = _dep(db, access, name)
    revisions = db.scalars(
        select(DeploymentRevision)
        .where(DeploymentRevision.deployment_id == dep.id)
        .order_by(DeploymentRevision.revision.desc())
    ).all()
    if body.revision is not None:
        target = next((r for r in revisions if r.revision == body.revision), None)
        if target is None:
            raise HTTPException(404, f"Endpoint '{name}' has no revision {body.revision}.")
    else:
        target = next((r for r in revisions if r.model_version != dep.model_version), None)
        if target is None:
            raise HTTPException(409, "There is no earlier model version to roll back to.")
    _, run_id = _resolve_version(access.project.slug, dep.model_name, target.model_version, None)
    dep.image = _serving_image(db, access.project, run_id)
    _new_revision(
        db, dep, access.user.id, target.model_version, "rollback", rolled_back_from=dep.current_revision
    )
    db.commit()
    return _out(access.project, dep)


@router.post("/api/projects/{project}/deployments/{name}/rotate-key", response_model=DeploymentCreated)
def rotate_key(name: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    dep = _dep(db, access, name)
    key, key_hash, key_prefix = new_opaque_token(PREFIX_ENDPOINT_KEY)
    dep.api_key_hash = key_hash
    dep.api_key_encrypted = encrypt(key)
    dep.api_key_prefix = key_prefix
    _new_revision(db, dep, access.user.id, dep.model_version, "rotate-key")
    db.commit()
    return DeploymentCreated(deployment=_out(access.project, dep), api_key=key)


def _stop(db: Session, project: Project, dep: Deployment) -> None:
    if dep.compute_type == COMPUTE_SERVERLESS:
        backend = get_serverless_backend()
        if backend is not None:
            backend.delete_deployment(project.slug, dep.name)
    else:
        run = latest_serving_run(db, project, dep, statuses=("queued", "scheduled", "running"))
        while run is not None:
            run.cancel_requested = True
            if run.status == "queued":
                run.status = "cancelled"
            db.flush()
            run = latest_serving_run(db, project, dep, statuses=("queued",))


@router.post("/api/projects/{project}/deployments/{name}/stop", response_model=DeploymentOut)
def stop_deployment(
    name: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    dep = _dep(db, access, name)
    _stop(db, access.project, dep)
    dep.status = DEPLOY_STOPPED
    dep.message = None
    db.commit()
    return _out(access.project, dep)


@router.post("/api/projects/{project}/deployments/{name}/start", response_model=DeploymentOut)
def start_deployment(
    name: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    dep = _dep(db, access, name)
    if dep.status == DEPLOY_STOPPED:
        dep.status = DEPLOY_PENDING
        db.commit()
    return _out(access.project, dep)


@router.delete("/api/projects/{project}/deployments/{name}", status_code=204)
def delete_deployment(
    name: str, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    dep = _dep(db, access, name)
    _stop(db, access.project, dep)
    db.delete(dep)
    db.commit()


class TestIn(BaseModel):
    payload: dict


def _resolve_for_test(request: Request, project: str, name: str) -> tuple[str, str, str]:
    """Upstream address, API key and route prefix of a running endpoint the caller may use."""
    from app.deps import extract_token, resolve_access, user_from_token

    with session_scope() as db:
        user = user_from_token(db, extract_token(request))
        if user is None:
            raise HTTPException(401, "Sign in to continue.")
        access = resolve_access(db, user, project)
        dep = _dep(db, access, name)
        upstream = upstream_for(db, access.project, dep)
        if upstream is None:
            raise HTTPException(409, "The endpoint has no running replica yet.")
        return upstream, decrypt(dep.api_key_encrypted), f"/serving/{access.project.slug}/{dep.name}"


@router.get("/api/projects/{project}/deployments/{name}/example")
async def endpoint_example(name: str, project: str, request: Request):
    """The model's saved input example as a request body, to prefill the UI's test panel."""
    upstream, key, root = await asyncio.to_thread(_resolve_for_test, request, project, name)
    try:
        resp = await client().get(f"{upstream}{root}/example", headers={"Authorization": f"Bearer {key}"})
        return {"payload": resp.json().get("payload") if resp.status_code == 200 else None}
    except (httpx.HTTPError, ValueError, AttributeError):  # older serving images have no /example
        return {"payload": None}


@router.post("/api/projects/{project}/deployments/{name}/test")
async def test_endpoint(name: str, body: TestIn, project: str, request: Request):
    """Call the endpoint from the UI's test panel, server-side, with the endpoint's own key."""
    upstream, key, root = await asyncio.to_thread(_resolve_for_test, request, project, name)
    started = time.perf_counter()
    try:
        resp = await client().post(
            f"{upstream}{root}/predict", json=body.payload, headers={"Authorization": f"Bearer {key}"}
        )
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"The endpoint did not answer: {exc}") from exc
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    try:
        content = resp.json()
    except ValueError:
        content = resp.text
    return {"status_code": resp.status_code, "latency_ms": elapsed_ms, "response": content}


@router.api_route("/serving/{project}/{name}/{path:path}", methods=["GET", "POST"], tags=["serving"])
async def gateway(project: str, name: str, path: str, request: Request):
    """Public endpoint URL. The serving container checks the API key itself (FR-8.2)."""

    def resolve():
        with session_scope() as db:
            proj = db.scalar(select(Project).where(Project.slug == project))
            dep = (
                db.scalar(select(Deployment).where(Deployment.project_id == proj.id, Deployment.name == name))
                if proj
                else None
            )
            if dep is None:
                raise HTTPException(404, "No such endpoint.")
            upstream = upstream_for(db, proj, dep)
            if upstream is None:
                raise HTTPException(503, "The endpoint has no running replica.")
            return upstream

    upstream = await asyncio.to_thread(resolve)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
    req = client().build_request(
        request.method,
        f"{upstream}/serving/{project}/{name}/{path}",
        params=request.query_params,
        headers=headers,
        content=request.stream(),
    )
    try:
        resp = await client().send(req, stream=True)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"The endpoint did not answer: {exc}") from exc
    return StreamingResponse(
        resp.aiter_raw(),
        status_code=resp.status_code,
        headers={k: v for k, v in resp.headers.items() if k.lower() not in HOP},
        background=BackgroundTask(resp.aclose),
    )
