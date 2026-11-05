"""FR-3: base images and custom environments built from requirements.txt or conda.yaml."""

import hashlib
import io
import re
import tarfile
import uuid

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.backends import get_serverless_backend
from app.config import get_settings
from app.db import get_db
from app.deps import ProjectAccess, project_access
from app.models import Environment, Machine, Run
from app.models.compute import ENV_BUILDING, ENV_READY, MACHINE_LIVE
from app.models.runs import COMPUTE_MACHINE, COMPUTE_SERVERLESS, KIND_BUILD
from app.schemas import EnvironmentOut
from app.services.storage import get_storage

router = APIRouter(prefix="/api/projects/{project}/environments", tags=["environments"])

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}[a-z0-9]$")


class EnvironmentIn(BaseModel):
    name: str
    base: str = "py311-sklearn"
    description: str = ""
    requirements: str = Field(default="", max_length=20_000)
    conda_yaml: str = Field(default="", max_length=20_000)


def conda_to_requirements(conda_yaml: str) -> list[str]:
    """Translate a conda.yaml into pip requirements. Base images are pip-based, so conda packages are
    installed by their PyPI names, which match for the common ML stack."""
    try:
        doc = yaml.safe_load(conda_yaml) or {}
    except yaml.YAMLError as exc:
        raise HTTPException(422, f"conda.yaml is not valid YAML: {exc}") from exc
    reqs: list[str] = []
    for dep in doc.get("dependencies") or []:
        if isinstance(dep, dict) and "pip" in dep:
            reqs.extend(str(p) for p in dep["pip"])
        elif isinstance(dep, str):
            name = dep.split("::")[-1].replace("=", "==", 1) if dep.count("=") == 1 else dep.split("::")[-1]
            if not name.startswith(("python", "pip")):
                reqs.append(name)
    return reqs


def build_context(base_image: str, requirements: list[str]) -> bytes:
    dockerfile = (
        f"FROM {base_image}\n"
        "COPY requirements.txt /tmp/requirements.txt\n"
        "RUN pip install --no-cache-dir -r /tmp/requirements.txt\n"
    )
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, content in (
            ("Dockerfile", dockerfile),
            ("requirements.txt", "\n".join(requirements) + "\n"),
        ):
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@router.get("", response_model=list[EnvironmentOut])
def list_environments(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    return db.scalars(
        select(Environment)
        .where(or_(Environment.project_id.is_(None), Environment.project_id == access.project.id))
        .order_by(Environment.kind, Environment.name)
    ).all()


@router.get("/{env_id}", response_model=EnvironmentOut)
def get_environment(
    env_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    env = db.get(Environment, env_id)
    if env is None or env.project_id not in (None, access.project.id):
        raise HTTPException(404, "Environment not found.")
    return env


@router.post("", response_model=EnvironmentOut, status_code=201)
def create_environment(
    body: EnvironmentIn, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    s = get_settings()
    project = access.project
    if not NAME_RE.match(body.name):
        raise HTTPException(422, "Environment names are 3-42 lowercase letters, digits or dashes.")
    if db.scalar(
        select(Environment).where(Environment.project_id == project.id, Environment.name == body.name)
    ):
        raise HTTPException(409, f"An environment called '{body.name}' already exists.")
    base = db.scalar(
        select(Environment).where(Environment.project_id.is_(None), Environment.name == body.base)
    )
    if base is None:
        raise HTTPException(422, f"Unknown base environment '{body.base}'.")
    requirements = [
        line.strip() for line in body.requirements.splitlines() if line.strip() and not line.startswith("#")
    ]
    if body.conda_yaml.strip():
        requirements += conda_to_requirements(body.conda_yaml)
    if not requirements:
        raise HTTPException(422, "Add at least one package in requirements.txt or conda.yaml.")
    content_hash = hashlib.sha256((base.image + "\n" + "\n".join(sorted(requirements))).encode()).hexdigest()
    image = f"{s.env_repository}:{content_hash[:20]}"
    env = Environment(
        project_id=project.id,
        name=body.name,
        kind="custom",
        description=body.description,
        base_environment=base.name,
        image=image,
        requirements=body.requirements,
        conda_yaml=body.conda_yaml,
        content_hash=content_hash,
        created_by=access.user.id,
    )
    # Same content already built (in any project): reuse the image, no build needed
    twin = db.scalar(
        select(Environment)
        .where(Environment.content_hash == content_hash, Environment.status == ENV_READY)
        .limit(1)
    )
    if twin is not None:
        env.status = ENV_READY
        env.image_digest = twin.image_digest
        db.add(env)
        db.commit()
        return env

    context_key = f"{project.slug}/build-contexts/{content_hash}.tar.gz"
    get_storage().put_bytes(s.s3_artifacts_bucket, context_key, build_context(base.image, requirements))
    run = Run(
        project_id=project.id,
        kind=KIND_BUILD,
        name=f"build-{body.name}",
        size="medium",
        image=s.kaniko_image,
        spec={"context_key": context_key, "destination": image, "environment": body.name},
        created_by=access.user.id,
    )
    if get_serverless_backend() is not None:
        run.compute_type = COMPUTE_SERVERLESS
    else:
        machine = db.scalar(
            select(Machine).where(Machine.project_id == project.id, Machine.status.in_(MACHINE_LIVE)).limit(1)
        )
        if machine is None:
            raise HTTPException(
                409, "No compute can build images: serverless is off and no machine is online."
            )
        run.compute_type = COMPUTE_MACHINE
        run.machine_id = machine.id
        run.required_label = "runner"
    db.add(run)
    db.flush()
    env.status = ENV_BUILDING
    env.build_run_id = run.id
    db.add(env)
    db.commit()
    return env


@router.delete("/{env_id}", status_code=204)
def delete_environment(
    env_id: uuid.UUID, access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
):
    env = db.get(Environment, env_id)
    if env is None or env.project_id != access.project.id:
        raise HTTPException(404, "Environment not found. Base environments cannot be deleted.")
    db.delete(env)
    db.commit()
