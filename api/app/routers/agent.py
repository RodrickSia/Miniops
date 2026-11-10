"""Agent protocol (spec 3.5). Agents on BYO machines only ever make outbound HTTPS calls to these endpoints."""

import asyncio
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backends.agent import cancelled_runs, claim_payload, unknown_runs
from app.db import get_db, session_scope, utcnow
from app.deps import extract_token
from app.models import Machine, Run
from app.models.compute import (
    MACHINE_BUSY,
    MACHINE_LIVE,
    MACHINE_OFFLINE,
    MACHINE_ONLINE,
    MACHINE_PROVISIONING,
    MACHINE_TERMINATED,
    MACHINE_TERMINATING,
)
from app.models.runs import CANCELLED, FAILED, KIND_JOB, RUNNING, SUCCEEDED, TERMINAL_STATUSES
from app.scheduler.queue import claim_for_machine, release_machine_if_idle
from app.security import PREFIX_AGENT, new_opaque_token, sha256
from app.services.lifecycle import on_run_finished, secret_values, store_logs
from app.services.registry import registry_auth

router = APIRouter(prefix="/agent/v1", tags=["agent"])

HEARTBEAT_INTERVAL = 15
CLAIM_WAIT_SECONDS = 30


class RegisterIn(BaseModel):
    registration_token: str
    specs: dict = Field(default_factory=dict)
    address: str | None = Field(default=None, max_length=255)


class RegisterOut(BaseModel):
    machine_id: uuid.UUID
    name: str
    project: str
    agent_token: str
    labels: list[str]
    heartbeat_interval: int = HEARTBEAT_INTERVAL


class HeartbeatIn(BaseModel):
    running_runs: list[str] = Field(default_factory=list)
    metrics: dict = Field(default_factory=dict)
    address: str | None = None


class LogIn(BaseModel):
    stream: str = "stdout"
    line: str
    ts: datetime | None = None


class LogsIn(BaseModel):
    lines: list[LogIn] = Field(max_length=5000)


class StatusIn(BaseModel):
    status: str = Field(pattern="^(running|succeeded|failed|cancelled)$")
    exit_code: int | None = None
    message: str | None = Field(default=None, max_length=4000)
    image_digest: str | None = None
    address: str | None = None
    outputs: dict | None = None


def get_machine(request: Request, db: Session = Depends(get_db)) -> Machine:
    token = extract_token(request) or ""
    if not token.startswith(PREFIX_AGENT):
        raise HTTPException(401, "An agent token is required.")
    machine = db.scalar(select(Machine).where(Machine.agent_token_hash == sha256(token)))
    if machine is None or machine.status in (MACHINE_TERMINATED, MACHINE_TERMINATING):
        raise HTTPException(401, "This agent token was revoked. Register the machine again.")
    return machine


def _touch(machine: Machine) -> None:
    machine.last_heartbeat_at = utcnow()
    if machine.status in (MACHINE_OFFLINE, MACHINE_PROVISIONING):
        machine.status = MACHINE_ONLINE
        machine.error = None


@router.post("/register", response_model=RegisterOut)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    machine = db.scalar(
        select(Machine)
        .where(Machine.registration_token_hash == sha256(body.registration_token))
        .with_for_update()
    )
    if machine is None or machine.status in (MACHINE_TERMINATED, MACHINE_TERMINATING):
        raise HTTPException(401, "This registration token is not valid. Create a new one in the UI.")
    if machine.registration_expires_at and machine.registration_expires_at < utcnow():
        raise HTTPException(401, "This registration token expired. Create a new one in the UI.")
    token, token_hash, _ = new_opaque_token(PREFIX_AGENT)
    machine.agent_token_hash = token_hash
    machine.registration_token_hash = None  # one-time token
    machine.specs = body.specs
    machine.address = body.address or machine.address
    _touch(machine)
    db.commit()
    from app.models import Project

    project = db.get(Project, machine.project_id)
    return RegisterOut(
        machine_id=machine.id,
        name=machine.name,
        project=project.slug,
        agent_token=token,
        labels=machine.labels,
    )


@router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, machine: Machine = Depends(get_machine), db: Session = Depends(get_db)):
    _touch(machine)
    if body.metrics:
        machine.metrics = {**body.metrics, "reported_at": utcnow().isoformat()}
    if body.address:
        machine.address = body.address
    cancel = cancelled_runs(db, machine) + unknown_runs(db, machine, body.running_runs)
    release_machine_if_idle(db, machine)
    db.commit()
    return {"cancel": sorted(set(cancel)), "labels": machine.labels, "status": machine.status}


@router.get("/claim")
async def claim(wait: int = CLAIM_WAIT_SECONDS, machine: Machine = Depends(get_machine)):
    """Long-poll for up to `wait` seconds for a run this machine may execute."""
    machine_id = machine.id
    deadline = asyncio.get_running_loop().time() + max(0, min(wait, 60))
    while True:
        payload = await asyncio.to_thread(_try_claim, machine_id)
        if payload is not None:
            return payload
        if asyncio.get_running_loop().time() >= deadline:
            return Response(status_code=204)
        await asyncio.sleep(1)


def _try_claim(machine_id: uuid.UUID) -> dict | None:
    with session_scope() as db:
        machine = db.get(Machine, machine_id)
        if machine is None or machine.status not in MACHINE_LIVE:
            return None
        _touch(machine)
        run = claim_for_machine(db, machine)
        if run is None:
            db.commit()
            return None
        if run.kind == KIND_JOB and not run.mlflow_run_id:
            from app.models import Project
            from app.scheduler.loop import _precreate_mlflow_run

            _precreate_mlflow_run(db, run, db.get(Project, run.project_id))
        payload = claim_payload(db, run)
        db.commit()
        auth = registry_auth(payload["image"]) or registry_auth(payload["extra"].get("destination", ""))
        if auth:
            payload["registry_auth"] = auth
        return {"run": payload}


def _machine_run(db: Session, machine: Machine, run_id: uuid.UUID) -> Run:
    run = db.get(Run, run_id)
    if run is None or run.claimed_by != machine.id:
        raise HTTPException(409, "This run is not assigned to this machine any more.")
    return run


@router.post("/runs/{run_id}/logs")
def push_logs(
    run_id: uuid.UUID, body: LogsIn, machine: Machine = Depends(get_machine), db: Session = Depends(get_db)
):
    run = _machine_run(db, machine, run_id)
    secrets = secret_values(db, run.project_id)
    by_stream: dict[str, list[str]] = {}
    for item in body.lines:
        by_stream.setdefault(item.stream if item.stream in ("stdout", "stderr") else "stdout", []).append(
            item.line
        )
    count = sum(
        store_logs(db, run, lines, stream=stream, secrets=secrets) for stream, lines in by_stream.items()
    )
    db.commit()
    return {"stored": count}


@router.post("/runs/{run_id}/status")
def push_status(
    run_id: uuid.UUID, body: StatusIn, machine: Machine = Depends(get_machine), db: Session = Depends(get_db)
):
    run = _machine_run(db, machine, run_id)
    now = utcnow()
    if run.status in TERMINAL_STATUSES:
        return {"status": run.status}
    if body.image_digest:
        run.image_digest = body.image_digest
    if body.outputs:
        run.outputs = {**(run.outputs or {}), **body.outputs}
    if body.address:
        run.address = body.address
    if body.status == RUNNING:
        run.status = RUNNING
        run.started_at = run.started_at or now
        run.message = body.message
        machine.status = MACHINE_BUSY
    else:
        run.status = {"succeeded": SUCCEEDED, "failed": FAILED, "cancelled": CANCELLED}[body.status]
        run.exit_code = body.exit_code
        run.finished_at = now
        run.started_at = run.started_at or now
        run.message = body.message
        on_run_finished(db, run)
        db.flush()
        release_machine_if_idle(db, machine)
    db.commit()
    return {"status": run.status}


class MetricsIn(BaseModel):
    samples: dict = Field(default_factory=dict)


@router.post("/metrics")
def push_metrics(body: MetricsIn, machine: Machine = Depends(get_machine), db: Session = Depends(get_db)):
    """Node metrics pushed by the agent. Labels (project, machine) are added here on the server side, so an
    agent cannot report under another project's name (D16)."""
    machine.metrics = {**body.samples, "reported_at": utcnow().isoformat()}
    _touch(machine)
    db.commit()
    return {"ok": True}
