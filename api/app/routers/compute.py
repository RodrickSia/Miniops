"""FR-2: serverless tiers and quotas, self-hosted machine registration, BYO EC2 provisioning."""

import re
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backends import get_serverless_backend
from app.config import SIZE_TIERS, get_settings
from app.db import get_db, utcnow
from app.deps import ProjectAccess, project_access, project_admin
from app.models import Machine, Run
from app.models.compute import (
    MACHINE_ERROR,
    MACHINE_LABELS,
    MACHINE_PROVISIONING,
    MACHINE_TERMINATED,
    MACHINE_TERMINATING,
)
from app.models.runs import ACTIVE_STATUSES, QUEUED
from app.scheduler.queue import project_usage
from app.schemas import MachineOut
from app.security import PREFIX_REGISTRATION, encrypt, new_opaque_token
from app.services.lifecycle import enqueue_terraform

router = APIRouter(prefix="/api/projects/{project}", tags=["compute"])

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
EC2_TYPES = (
    "t3.small",
    "t3.medium",
    "t3.large",
    "t3.xlarge",
    "c6i.large",
    "c6i.xlarge",
    "m6i.large",
    "m6i.xlarge",
)
REGISTRATION_TTL = timedelta(hours=24)


class SizeOut(BaseModel):
    name: str
    cpu: float
    memory_mb: int


class ComputeOverview(BaseModel):
    serverless_enabled: bool
    sizes: list[SizeOut]
    quota: dict
    usage: dict
    machines: list[MachineOut]
    ec2_instance_types: list[str]


class MachineIn(BaseModel):
    name: str
    type: str = Field(pattern="^(self_hosted|ec2)$")
    labels: list[str] = Field(default_factory=lambda: ["runner"])
    instance_type: str | None = None
    region: str | None = None


class RegistrationOut(BaseModel):
    machine: MachineOut
    registration_token: str | None = None
    install_command: str | None = None
    expires_at: str | None = None


def install_command(token: str) -> str:
    s = get_settings()
    # Real machines use host networking, so published run ports are reachable at the machine's address.
    # In local development the agent and its runs join the compose network instead.
    network = (
        f"--network {s.agent_docker_network} -e MB_AGENT_NETWORK={s.agent_docker_network}"
        if s.agent_docker_network
        else "--network host"
    )
    return (
        f"docker run -d --name minibricks-agent --restart=always {network} "
        "-v /var/run/docker.sock:/var/run/docker.sock -v minibricks-agent:/var/lib/minibricks "
        f"{s.agent_image_ref} --url {s.machine_base_url} --token {token}"
    )


def _get_machine(db: Session, access: ProjectAccess, machine_id: uuid.UUID) -> Machine:
    machine = db.get(Machine, machine_id)
    if machine is None or machine.project_id != access.project.id:
        raise HTTPException(404, "Machine not found.")
    return machine


@router.get("/compute", response_model=ComputeOverview)
def overview(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    project = access.project
    machines = db.scalars(
        select(Machine)
        .where(Machine.project_id == project.id, Machine.status != MACHINE_TERMINATED)
        .order_by(Machine.created_at)
    ).all()
    return ComputeOverview(
        serverless_enabled=get_serverless_backend() is not None,
        sizes=[SizeOut(name=k, cpu=v["cpu"], memory_mb=v["memory_mb"]) for k, v in SIZE_TIERS.items()],
        quota={
            "max_concurrent_runs": project.max_concurrent_runs,
            "max_cpu_hours_per_day": project.max_cpu_hours_per_day,
        },
        usage=project_usage(db, project.id),
        machines=[MachineOut.model_validate(m) for m in machines],
        ec2_instance_types=list(EC2_TYPES),
    )


@router.get("/machines", response_model=list[MachineOut])
def list_machines(
    include_terminated: bool = False,
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    stmt = select(Machine).where(Machine.project_id == access.project.id).order_by(Machine.created_at)
    if not include_terminated:
        stmt = stmt.where(Machine.status != MACHINE_TERMINATED)
    return db.scalars(stmt).all()


@router.post("/machines", response_model=RegistrationOut, status_code=201)
def create_machine(
    body: MachineIn, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    project = access.project
    if not NAME_RE.match(body.name):
        raise HTTPException(422, "Machine names are 3-32 lowercase letters, digits or dashes.")
    labels = sorted(set(body.labels)) or ["runner"]
    if any(label not in MACHINE_LABELS for label in labels):
        raise HTTPException(422, f"Labels must be from: {', '.join(MACHINE_LABELS)}.")
    existing = db.scalar(select(Machine).where(Machine.project_id == project.id, Machine.name == body.name))
    if existing is not None and existing.status != MACHINE_TERMINATED:
        raise HTTPException(409, f"A machine called '{body.name}' already exists in this project.")
    if existing is not None:
        db.delete(existing)
        db.flush()
    token, token_hash, _ = new_opaque_token(PREFIX_REGISTRATION)
    machine = Machine(
        project_id=project.id,
        name=body.name,
        type=body.type,
        labels=labels,
        status=MACHINE_PROVISIONING,
        registration_token_hash=token_hash,
        registration_expires_at=utcnow() + REGISTRATION_TTL,
        created_by=access.user.id,
    )
    if body.type == "ec2":
        if not project.aws_role_arn:
            raise HTTPException(
                409,
                "Connect an AWS account first: deploy the access role and save its ARN in project settings.",
            )
        if body.instance_type not in EC2_TYPES:
            raise HTTPException(422, f"Instance type must be one of: {', '.join(EC2_TYPES)}.")
        machine.instance_type = body.instance_type
        machine.region = body.region or get_settings().s3_region
        machine.registration_expires_at = utcnow() + timedelta(hours=2)
        db.add(machine)
        db.flush()
        enqueue_terraform(
            db, machine, "apply", created_by=access.user.id, registration_token_enc=encrypt(token).hex()
        )
        db.commit()
        return RegistrationOut(machine=MachineOut.model_validate(machine))
    db.add(machine)
    db.commit()
    return RegistrationOut(
        machine=MachineOut.model_validate(machine),
        registration_token=token,
        install_command=install_command(token),
        expires_at=machine.registration_expires_at.isoformat(),
    )


@router.get("/machines/{machine_id}", response_model=MachineOut)
def get_machine(
    machine_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    return _get_machine(db, access, machine_id)


@router.post("/machines/{machine_id}/registration-token", response_model=RegistrationOut)
def new_registration_token(
    machine_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    machine = _get_machine(db, access, machine_id)
    if machine.type != "self_hosted" or machine.status == MACHINE_TERMINATED:
        raise HTTPException(409, "Only active self-hosted machines can get a new registration token.")
    token, token_hash, _ = new_opaque_token(PREFIX_REGISTRATION)
    machine.registration_token_hash = token_hash
    machine.registration_expires_at = utcnow() + REGISTRATION_TTL
    db.commit()
    return RegistrationOut(
        machine=MachineOut.model_validate(machine),
        registration_token=token,
        install_command=install_command(token),
        expires_at=machine.registration_expires_at.isoformat(),
    )


class LabelsIn(BaseModel):
    labels: list[str]


@router.put("/machines/{machine_id}/labels", response_model=MachineOut)
def set_labels(
    machine_id: uuid.UUID,
    body: LabelsIn,
    access: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
):
    machine = _get_machine(db, access, machine_id)
    labels = sorted(set(body.labels))
    if not labels or any(label not in MACHINE_LABELS for label in labels):
        raise HTTPException(422, f"Pick at least one label from: {', '.join(MACHINE_LABELS)}.")
    machine.labels = labels
    db.commit()
    return machine


@router.delete("/machines/{machine_id}", response_model=MachineOut)
def delete_machine(
    machine_id: uuid.UUID, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)
):
    """Self-hosted: revoke its token now. EC2: run `terraform destroy` (FR-2.3)."""
    machine = _get_machine(db, access, machine_id)
    if machine.status in (MACHINE_TERMINATED, MACHINE_TERMINATING):
        return machine
    # cancel what is queued for this machine and re-queue nothing onto it
    stmt = select(Run).where(
        ((Run.machine_id == machine.id) & (Run.status == QUEUED))
        | ((Run.claimed_by == machine.id) & Run.status.in_(ACTIVE_STATUSES))
    )
    for run in db.scalars(stmt):
        run.status = "cancelled"
        run.cancel_requested = True
        run.finished_at = utcnow()
        run.message = f"Machine {machine.name} was removed."
    machine.agent_token_hash = None
    machine.registration_token_hash = None
    if machine.type == "ec2" and (
        machine.tf_outputs or machine.status in (MACHINE_PROVISIONING, MACHINE_ERROR)
    ):
        machine.status = MACHINE_TERMINATING
        enqueue_terraform(db, machine, "destroy", created_by=access.user.id)
    else:
        machine.status = MACHINE_TERMINATED
        machine.terminated_at = utcnow()
    db.commit()
    return machine
