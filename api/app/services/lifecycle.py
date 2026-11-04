"""What happens when a run finishes, whichever backend ran it."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import Environment, Machine, Project, ProjectSecret, Run, RunLog
from app.models.compute import (
    ENV_FAILED,
    ENV_READY,
    MACHINE_ERROR,
    MACHINE_TERMINATED,
)
from app.models.runs import COMPUTE_SERVERLESS, KIND_BUILD, KIND_TERRAFORM, QUEUED, SUCCEEDED
from app.security import decrypt

log = logging.getLogger(__name__)

MASK = "********"


def secret_values(db: Session, project_id: uuid.UUID, names: list[str] | None = None) -> list[str]:
    stmt = select(ProjectSecret).where(ProjectSecret.project_id == project_id)
    if names is not None:
        stmt = stmt.where(ProjectSecret.name.in_(names))
    values = []
    for row in db.scalars(stmt):
        try:
            value = decrypt(row.value_encrypted)
        except Exception:
            continue
        if len(value) >= 4:  # masking very short values would garble ordinary output
            values.append(value)
    return values


def mask(line: str, secrets: list[str]) -> str:
    for value in secrets:
        if value in line:
            line = line.replace(value, MASK)
    return line


def store_logs(db: Session, run: Run, lines, stream: str = "stdout", secrets: list[str] | None = None) -> int:
    """Persist log lines with project secrets masked (FR-14.1: secrets are never logged)."""
    if secrets is None:
        secrets = secret_values(db, run.project_id)
    count = 0
    now = utcnow()
    for line in lines:
        db.add(RunLog(run_id=run.id, ts=now, stream=stream, line=mask(line.rstrip("\r"), secrets)[:10_000]))
        count += 1
    return count


def on_run_finished(db: Session, run: Run) -> None:
    if run.kind == KIND_BUILD:
        _finish_build(db, run)
    elif run.kind == KIND_TERRAFORM:
        _finish_terraform(db, run)


def _finish_build(db: Session, run: Run) -> None:
    env = db.scalar(select(Environment).where(Environment.build_run_id == run.id))
    if env is None:
        return
    if run.status == SUCCEEDED:
        env.status = ENV_READY
        env.image_digest = run.outputs.get("image_digest") or env.image_digest
    else:
        env.status = ENV_FAILED


def _finish_terraform(db: Session, run: Run) -> None:
    spec = run.spec or {}
    machine = db.get(Machine, uuid.UUID(spec["machine_id"])) if spec.get("machine_id") else None
    if machine is None:
        return
    if spec.get("action") == "apply":
        if run.status == SUCCEEDED:
            machine.tf_outputs = run.outputs or {}
            machine.error = None
            log.info("machine %s created; waiting for its agent to register", machine.name)
        else:
            machine.status = MACHINE_ERROR
            machine.error = f"Terraform apply failed: {run.message or 'see the run logs'}. Cleaning up."
            enqueue_terraform(db, machine, "destroy", created_by=run.created_by)
    elif spec.get("action") == "destroy":
        if run.status == SUCCEEDED:
            machine.status = MACHINE_TERMINATED
            machine.terminated_at = utcnow()
        else:
            machine.status = MACHINE_ERROR
            machine.error = f"Terraform destroy failed: {run.message or 'see the run logs'}."


def enqueue_terraform(
    db: Session, machine: Machine, action: str, created_by=None, registration_token_enc=None
):
    """Queue a Terraform run for a BYO EC2 machine (D10: one Kubernetes Job and one state file per machine)."""
    from app.config import get_settings

    project = db.get(Project, machine.project_id)
    spec = {
        "action": action,
        "machine_id": str(machine.id),
        "machine_name": machine.name,
        "region": machine.region,
        "instance_type": machine.instance_type,
        "labels": machine.labels,
        "role_arn": project.aws_role_arn,
    }
    if registration_token_enc:
        spec["registration_token_enc"] = registration_token_enc
    run = Run(
        project_id=machine.project_id,
        kind=KIND_TERRAFORM,
        name=f"{action}-{machine.name}",
        status=QUEUED,
        compute_type=COMPUTE_SERVERLESS,
        size="small",
        image=get_settings().image("terraform-runner"),
        spec=spec,
        created_by=created_by,
    )
    db.add(run)
    return run
