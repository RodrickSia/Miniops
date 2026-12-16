"""FR-5: training jobs. Submit, list, cancel, re-run, and read or stream logs live."""

import contextlib
import hashlib
import io
import json
import re
import tarfile
import time
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.backends import get_serverless_backend
from app.config import SIZE_TIERS, get_settings
from app.db import get_db, session_scope, utcnow
from app.deps import ProjectAccess, project_access
from app.models import Dataset, DatasetVersion, Environment, Machine, Project, Run, RunLog
from app.models.compute import ENV_READY, MACHINE_TERMINATED
from app.models.runs import (
    ACTIVE_STATUSES,
    CANCELLED,
    COMPUTE_MACHINE,
    COMPUTE_SERVERLESS,
    KIND_JOB,
    QUEUED,
    TERMINAL_STATUSES,
)
from app.schemas import LogLine, Page, RunOut
from app.services.lifecycle import mask, secret_values
from app.services.storage import get_storage

router = APIRouter(prefix="/api/projects/{project}", tags=["jobs"])

MAX_SOURCE_BYTES = 50 * 1024 * 1024
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ComputeIn(BaseModel):
    type: str = Field(default=COMPUTE_SERVERLESS, pattern="^(serverless|machine)$")
    machine_id: uuid.UUID | None = None
    size: str = "small"


class SourceIn(BaseModel):
    type: str = Field(default="inline", pattern="^(git|bundle|inline)$")
    git_url: str | None = None
    git_ref: str | None = None
    bundle_key: str | None = None
    code: str | None = Field(default=None, max_length=200_000)


class DatasetRef(BaseModel):
    name: str
    version: int | None = None  # latest when omitted


class JobIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    source: SourceIn
    entrypoint: str = Field(default="python main.py", max_length=1000)
    environment: str = "py311-sklearn"
    compute: ComputeIn = Field(default_factory=ComputeIn)
    env: dict[str, str] = Field(default_factory=dict)
    secrets: list[str] = Field(default_factory=list)
    params: dict[str, str | int | float | bool] = Field(default_factory=dict)
    requirements: str = Field(default="", max_length=20_000)
    dataset: DatasetRef | None = None
    experiment: str | None = Field(default=None, max_length=100)
    timeout_seconds: int | None = Field(default=None, ge=60, le=7 * 86_400)


def resolve_environment(db: Session, project: Project, name_or_id: str) -> Environment:
    env = None
    with contextlib.suppress(ValueError):
        env = db.get(Environment, uuid.UUID(name_or_id))
    if env is None:
        env = db.scalar(
            select(Environment)
            .where(
                Environment.name == name_or_id,
                or_(Environment.project_id == project.id, Environment.project_id.is_(None)),
            )
            .order_by(Environment.project_id.is_(None))  # a project environment wins over a base one
            .limit(1)
        )
    if env is None or env.project_id not in (None, project.id):
        raise HTTPException(422, f"Unknown environment '{name_or_id}'.")
    if env.status != ENV_READY:
        raise HTTPException(409, f"Environment '{env.name}' is {env.status}; wait until it is ready.")
    return env


def resolve_compute(
    db: Session, project: Project, compute: ComputeIn, label: str
) -> tuple[str, uuid.UUID | None]:
    if compute.size not in SIZE_TIERS:
        raise HTTPException(422, f"Size must be one of: {', '.join(SIZE_TIERS)}.")
    if compute.type == COMPUTE_SERVERLESS:
        if get_serverless_backend() is None:
            raise HTTPException(409, "Serverless compute is not available here. Choose one of your machines.")
        return COMPUTE_SERVERLESS, None
    if compute.machine_id is None:
        return COMPUTE_MACHINE, None  # any project machine with the right label
    machine = db.get(Machine, compute.machine_id)
    if machine is None or machine.project_id != project.id or machine.status == MACHINE_TERMINATED:
        raise HTTPException(422, "That machine does not exist in this project.")
    if label not in (machine.labels or []):
        raise HTTPException(422, f"Machine {machine.name} does not have the '{label}' label.")
    return COMPUTE_MACHINE, machine.id


def resolve_dataset(db: Session, project: Project, ref: DatasetRef | None) -> uuid.UUID | None:
    if ref is None:
        return None
    dataset = db.scalar(select(Dataset).where(Dataset.project_id == project.id, Dataset.name == ref.name))
    if dataset is None:
        raise HTTPException(422, f"No dataset is called '{ref.name}'.")
    stmt = select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id)
    stmt = (
        stmt.where(DatasetVersion.version == ref.version)
        if ref.version
        else stmt.order_by(DatasetVersion.version.desc())
    )
    version = db.scalar(stmt.limit(1))
    if version is None:
        raise HTTPException(
            422, f"Dataset '{ref.name}' has no version {ref.version or ''}.".replace("  ", " ")
        )
    return version.id


def _get_run(db: Session, access: ProjectAccess, run_id: uuid.UUID) -> Run:
    run = db.get(Run, run_id)
    if run is None or run.project_id != access.project.id:
        raise HTTPException(404, "Run not found.")
    return run


@router.post("/sources", tags=["jobs"])
async def upload_source(file: UploadFile = File(...), access: ProjectAccess = Depends(project_access)):
    """Upload a script (.py) or a project folder (.tar.gz) to run as a job."""
    data = await file.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise HTTPException(413, "Sources are limited to 50 MB. Use a Git repository for larger projects.")
    filename = file.filename or "main.py"
    if not filename.endswith((".tar.gz", ".tgz")):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            info = tarfile.TarInfo(filename.rsplit("/", 1)[-1])
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        data = buf.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    key = f"{access.project.slug}/sources/{digest}.tar.gz"
    get_storage().put_bytes(get_settings().s3_artifacts_bucket, key, data)
    return {"bundle_key": key, "filename": filename, "size": len(data)}


@router.post("/jobs", response_model=RunOut, status_code=201)
def submit_job(body: JobIn, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    project = access.project
    source = body.source
    if source.type == "git" and not source.git_url:
        raise HTTPException(422, "A Git source needs a repository URL.")
    if source.type == "bundle" and not (source.bundle_key or "").startswith(f"{project.slug}/sources/"):
        raise HTTPException(422, "Upload the source first (POST /sources) and pass its bundle_key.")
    if source.type == "inline" and not (source.code or "").strip():
        raise HTTPException(422, "Inline jobs need some code.")
    for key in body.env:
        if not ENV_NAME_RE.match(key) or key.startswith(("MB_", "MLFLOW_TRACKING")):
            raise HTTPException(422, f"'{key}' is not an allowed environment variable name.")
    env = resolve_environment(db, project, body.environment)
    compute_type, machine_id = resolve_compute(db, project, body.compute, "runner")
    spec = {
        "source": source.model_dump(exclude_none=True),
        "entrypoint": body.entrypoint,
        "env": body.env,
        "secrets": body.secrets,
        "params": body.params,
        "requirements": body.requirements,
        "experiment": body.experiment,
        "environment": env.name,
        "timeout_seconds": body.timeout_seconds,
    }
    if body.dataset:
        spec["dataset"] = body.dataset.model_dump()
    run = Run(
        project_id=project.id,
        kind=KIND_JOB,
        name=body.name,
        status=QUEUED,
        compute_type=compute_type,
        machine_id=machine_id,
        required_label="runner",
        size=body.compute.size,
        environment_id=env.id,
        image=env.image,
        image_digest=env.image_digest,
        spec=spec,
        dataset_version_id=resolve_dataset(db, project, body.dataset),
        created_by=access.user.id,
    )
    db.add(run)
    db.commit()
    return run


@router.get("/runs", response_model=Page)
def list_runs(
    kind: str | None = None,
    status: str | None = None,
    q: str | None = None,
    limit: int = Query(default=50, le=200),
    offset: int = 0,
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    stmt = select(Run).where(Run.project_id == access.project.id)
    if kind:
        stmt = stmt.where(Run.kind.in_(kind.split(",")))
    if status:
        stmt = stmt.where(Run.status.in_(status.split(",")))
    if q:
        stmt = stmt.where(Run.name.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Run.created_at.desc()).limit(limit).offset(offset)).all()
    return Page(items=[RunOut.model_validate(r) for r in rows], total=total)


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(
    run_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    return _get_run(db, access, run_id)


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
def cancel_run(
    run_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    run = _get_run(db, access, run_id)
    if run.status in TERMINAL_STATUSES:
        return run
    if run.status == QUEUED:
        run.status = CANCELLED
        run.finished_at = utcnow()
        run.message = "Cancelled before it started."
    run.cancel_requested = True
    db.commit()
    return run


@router.post("/runs/{run_id}/rerun", response_model=RunOut, status_code=201)
def rerun(run_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    old = _get_run(db, access, run_id)
    if old.kind != KIND_JOB:
        raise HTTPException(422, "Only jobs can be re-run.")
    # Base environment tags move with each platform release (the launcher inside them gets fixes):
    # run on the environment's current image, and record its digest again when the run starts.
    env = db.get(Environment, old.environment_id) if old.environment_id else None
    image = env.image if env is not None else old.image
    run = Run(
        project_id=old.project_id,
        kind=KIND_JOB,
        name=old.name,
        compute_type=old.compute_type,
        machine_id=old.machine_id,
        required_label=old.required_label,
        size=old.size,
        environment_id=old.environment_id,
        image=image,
        image_digest=old.image_digest if image == old.image else None,
        spec=old.spec,
        dataset_version_id=old.dataset_version_id,
        created_by=access.user.id,
    )
    db.add(run)
    db.commit()
    return run


@router.get("/runs/{run_id}/logs")
def get_logs(
    run_id: uuid.UUID,
    after: int = 0,
    limit: int = Query(default=2000, le=10_000),
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    run = _get_run(db, access, run_id)
    rows = db.scalars(
        select(RunLog).where(RunLog.run_id == run.id, RunLog.id > after).order_by(RunLog.id).limit(limit)
    ).all()
    return {
        "lines": [LogLine.model_validate(r).model_dump(mode="json") for r in rows],
        "next": rows[-1].id if rows else after,
        "complete": run.status in TERMINAL_STATUSES,
    }


def _sse(data: dict, event: str | None = None) -> str:
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(data)}\n\n"


@router.get("/runs/{run_id}/logs/stream")
def stream_logs(
    run_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    """Server-sent events with the run's log lines as they are produced (FR-5.2)."""
    run = _get_run(db, access, run_id)
    project_slug = access.project.slug

    def from_database(run_id: uuid.UUID):
        last = 0
        idle_since = time.monotonic()
        while True:
            with session_scope() as s:
                rows = s.scalars(
                    select(RunLog)
                    .where(RunLog.run_id == run_id, RunLog.id > last)
                    .order_by(RunLog.id)
                    .limit(1000)
                ).all()
                status = s.get(Run, run_id).status
            for row in rows:
                last = row.id
                yield _sse({"id": row.id, "line": row.line, "stream": row.stream})
            if rows:
                idle_since = time.monotonic()
            if status in TERMINAL_STATUSES and not rows:
                yield _sse({"status": status}, event="end")
                return
            if time.monotonic() - idle_since > 15:
                yield ": keep-alive\n\n"
                idle_since = time.monotonic()
            time.sleep(1)

    def from_kubernetes(run_id: uuid.UUID, kind: str, ref: str):
        backend = get_serverless_backend()
        with session_scope() as s:
            secrets = secret_values(s, s.get(Run, run_id).project_id)
        counter = 0
        while True:
            with session_scope() as s:
                current = s.get(Run, run_id)
                status, ref = current.status, current.backend_ref or ref
            if status not in ACTIVE_STATUSES:
                break
            if status == "running" and ref:
                for line in backend.read_logs(kind, ref, project_slug, follow=True):
                    counter += 1
                    yield _sse({"id": counter, "line": mask(line, secrets), "stream": "stdout"})
                time.sleep(1)
            else:
                yield ": waiting for the container to start\n\n"
                time.sleep(2)
        # the run finished: the scheduler copies the full log into the database; replay anything missed
        if counter == 0:
            yield from from_database(run_id)
        else:
            with session_scope() as s:
                yield _sse({"status": s.get(Run, run_id).status}, event="end")

    serverless_live = (
        run.compute_type == COMPUTE_SERVERLESS
        and run.status not in TERMINAL_STATUSES
        and get_serverless_backend() is not None
    )
    generator = (
        from_kubernetes(run.id, run.kind, run.backend_ref or "") if serverless_live else from_database(run.id)
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
