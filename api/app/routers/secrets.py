"""FR-14.1: project secrets, encrypted at rest, injected as env vars, never returned or logged."""

import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import ProjectAccess, project_access, project_admin
from app.models import ProjectSecret
from app.schemas import ORM
from app.security import encrypt

router = APIRouter(prefix="/api/projects/{project}/secrets", tags=["secrets"])

NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
RESERVED_PREFIXES = ("MB_", "MLFLOW_", "AWS_")


class SecretIn(BaseModel):
    value: str = Field(min_length=1, max_length=32_768)


class SecretOut(ORM):
    name: str
    created_at: datetime
    updated_at: datetime


@router.get("", response_model=list[SecretOut])
def list_secrets(access: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)):
    return db.scalars(
        select(ProjectSecret)
        .where(ProjectSecret.project_id == access.project.id)
        .order_by(ProjectSecret.name)
    ).all()


@router.put("/{name}", response_model=SecretOut)
def put_secret(
    name: str, body: SecretIn, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)
):
    if not NAME_RE.match(name):
        raise HTTPException(422, "Secret names are environment variable names: A-Z, 0-9 and _.")
    if name.startswith(RESERVED_PREFIXES):
        raise HTTPException(422, "Names starting with MB_, MLFLOW_ or AWS_ are reserved by the platform.")
    secret = db.scalar(
        select(ProjectSecret).where(ProjectSecret.project_id == access.project.id, ProjectSecret.name == name)
    )
    if secret is None:
        secret = ProjectSecret(
            project_id=access.project.id, name=name, created_by=access.user.id, value_encrypted=b""
        )
        db.add(secret)
    secret.value_encrypted = encrypt(body.value)
    db.commit()
    return secret


@router.delete("/{name}", status_code=204)
def delete_secret(name: str, access: ProjectAccess = Depends(project_admin), db: Session = Depends(get_db)):
    secret = db.scalar(
        select(ProjectSecret).where(ProjectSecret.project_id == access.project.id, ProjectSecret.name == name)
    )
    if secret is None:
        raise HTTPException(404, f"No secret is called {name}.")
    db.delete(secret)
    db.commit()
