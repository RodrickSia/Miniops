"""Request dependencies: the current user, project access checks and run tokens."""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, utcnow
from app.models import ApiToken, Membership, Project, Run, User
from app.models.identity import ROLE_ADMIN
from app.security import PREFIX_API_TOKEN, TOKEN_RUN, TOKEN_USER, decode_token, sha256

SESSION_COOKIE = "mb_session"


def extract_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get(SESSION_COOKIE)


def user_from_token(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    if token.startswith(PREFIX_API_TOKEN):
        api_token = db.scalar(select(ApiToken).where(ApiToken.token_hash == sha256(token)))
        if api_token is None:
            return None
        now = utcnow()
        if api_token.expires_at and api_token.expires_at < now:
            return None
        if api_token.last_used_at is None or now - api_token.last_used_at > timedelta(minutes=5):
            api_token.last_used_at = now
            db.commit()
        return api_token.user
    claims = decode_token(token)
    if not claims or claims.get("typ") != TOKEN_USER:
        return None
    try:
        return db.get(User, uuid.UUID(claims["sub"]))
    except (KeyError, ValueError):
        return None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = user_from_token(db, extract_token(request))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")
    return user


@dataclass
class ProjectAccess:
    project: Project
    user: User
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN


def resolve_access(db: Session, user: User, slug: str) -> ProjectAccess:
    project = db.scalar(select(Project).where(Project.slug == slug))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project '{slug}' was not found.")
    membership = db.get(Membership, (project.id, user.id))
    if membership is not None:
        return ProjectAccess(project, user, membership.role)
    if user.is_org_admin:
        return ProjectAccess(project, user, ROLE_ADMIN)
    # Do not reveal that the project exists to people outside it
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project '{slug}' was not found.")


def project_access(project: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return resolve_access(db, user, project)


def project_admin(access: ProjectAccess = Depends(project_access)) -> ProjectAccess:
    if not access.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only project admins can do this.")
    return access


@dataclass
class RunPrincipal:
    run: Run
    project: Project


def get_run_principal(request: Request, db: Session = Depends(get_db)) -> RunPrincipal:
    """Authenticate code running inside a run with its injected MB_TOKEN."""
    claims = decode_token(extract_token(request) or "")
    if not claims or claims.get("typ") != TOKEN_RUN:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A run token is required.")
    run = db.get(Run, uuid.UUID(claims["sub"]))
    if run is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown run.")
    project = db.get(Project, run.project_id)
    return RunPrincipal(run=run, project=project)
