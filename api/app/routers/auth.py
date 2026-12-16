"""FR-1.1 / FR-1.3: sign up, sign in (JWT sessions), personal API tokens, ForwardAuth check."""

import re
import uuid
from datetime import datetime, timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, utcnow
from app.deps import SESSION_COOKIE, extract_token, get_current_user, user_from_token
from app.models import ApiToken, Membership, Project, User
from app.schemas import ORM, UserOut
from app.security import (
    PREFIX_API_TOKEN,
    TOKEN_RUN,
    create_user_token,
    decode_token,
    hash_password,
    new_opaque_token,
    verify_password,
)

router = APIRouter(prefix="/api", tags=["auth"])

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,62}$")


class SignupIn(BaseModel):
    username: str = Field(min_length=2, max_length=63)
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(default="", max_length=128)


class LoginIn(BaseModel):
    username: str
    password: str


class SessionOut(BaseModel):
    token: str
    user: UserOut


class MembershipOut(BaseModel):
    slug: str
    name: str
    role: str


class MeOut(UserOut):
    projects: list[MembershipOut]


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.jwt_ttl_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post("/auth/signup", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    username = body.username.strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(422, "Use 2-63 lowercase letters, digits, dots, dashes or underscores.")
    first_user = db.scalar(select(func.count()).select_from(User)) == 0
    if not settings.allow_signup and not first_user:
        raise HTTPException(403, "Sign-up is turned off. Ask an admin for an account.")
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(409, f"The username '{username}' is taken.")
    user = User(
        username=username,
        display_name=body.display_name or username,
        password_hash=hash_password(body.password),
        is_org_admin=first_user,  # the first account administers the organization
    )
    db.add(user)
    db.commit()
    token = create_user_token(user.id)
    _set_session_cookie(response, token)
    return SessionOut(token=token, user=UserOut.model_validate(user))


@router.post("/auth/login", response_model=SessionOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username.strip().lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "The username or password is incorrect.")
    token = create_user_token(user.id)
    _set_session_cookie(response, token)
    return SessionOut(token=token, user=UserOut.model_validate(user))


@router.post("/auth/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/auth/me", response_model=MeOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.is_org_admin:
        rows = db.execute(select(Project).order_by(Project.name)).scalars().all()
        roles = {
            m.project_id: m.role for m in db.scalars(select(Membership).where(Membership.user_id == user.id))
        }
        projects = [MembershipOut(slug=p.slug, name=p.name, role=roles.get(p.id, "admin")) for p in rows]
    else:
        rows = db.execute(
            select(Project, Membership.role)
            .join(Membership, Membership.project_id == Project.id)
            .where(Membership.user_id == user.id)
            .order_by(Project.name)
        ).all()
        projects = [MembershipOut(slug=p.slug, name=p.name, role=role) for p, role in rows]
    return MeOut(**UserOut.model_validate(user).model_dump(), projects=projects)


@router.get("/auth/verify", include_in_schema=False)
def verify(request: Request, response: Response, db: Session = Depends(get_db)):
    """Traefik ForwardAuth endpoint protecting /mlflow: accepts sessions, API tokens and run tokens."""
    token = extract_token(request)
    user = user_from_token(db, token)
    if user is not None:
        response.headers["X-MB-User"] = user.username
        return {"ok": True}
    claims = decode_token(token or "")
    if claims and claims.get("typ") == TOKEN_RUN:
        response.headers["X-MB-Run"] = claims["sub"]
        return {"ok": True}
    # Traefik hands this response to the client, so a signed-out browser is sent to the sign-in page.
    # Only Traefik sets X-Forwarded-Uri: nginx's auth_request (local stack) accepts nothing but 2xx, 401
    # and 403, and redirects on 401 itself.
    forwarded_uri = request.headers.get("x-forwarded-uri")
    if forwarded_uri and "text/html" in request.headers.get("accept", ""):
        return RedirectResponse(_sign_in_url(request, forwarded_uri), status_code=302)
    raise HTTPException(401, "Sign in to continue.")


@router.get("/auth/verify-admin", include_in_schema=False)
def verify_admin(request: Request, response: Response, db: Session = Depends(get_db)):
    """ForwardAuth for operator tools (Grafana): org admins only. Grafana trusts X-MB-User (auth proxy)."""
    user = user_from_token(db, extract_token(request))
    if user is not None and user.is_org_admin:
        response.headers["X-MB-User"] = user.username
        return {"ok": True}
    forwarded_uri = request.headers.get("x-forwarded-uri")
    if user is None and forwarded_uri and "text/html" in request.headers.get("accept", ""):
        return RedirectResponse(_sign_in_url(request, forwarded_uri), status_code=302)
    raise HTTPException(403 if user is not None else 401, "Only organization admins can open Grafana.")


_FORWARDED_HOST_RE = re.compile(r"^[A-Za-z0-9.\-]+(:\d{1,5})?$")


def _sign_in_url(request: Request, next_path: str) -> str:
    """Absolute, because Traefik resolves a relative Location against the auth server's own address."""
    path = f"/login?{urlencode({'next': next_path})}"
    proto = request.headers.get("x-forwarded-proto", "")
    host = request.headers.get("x-forwarded-host", "")
    if proto in ("http", "https") and _FORWARDED_HOST_RE.match(host):
        return f"{proto}://{host}{path}"
    return path


@router.get("/users", response_model=list[UserOut])
def search_users(q: str = "", _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stmt = select(User).order_by(User.username).limit(20)
    if q:
        stmt = stmt.where(User.username.ilike(f"%{q.lower()}%"))
    return db.scalars(stmt).all()


# --- personal API tokens --------------------------------------------------------------------


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class TokenOut(ORM):
    id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None


class TokenCreated(TokenOut):
    token: str


@router.get("/tokens", response_model=list[TokenOut], tags=["tokens"])
def list_tokens(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(
        select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.created_at.desc())
    )


@router.post("/tokens", response_model=TokenCreated, status_code=201, tags=["tokens"])
def create_token(body: TokenIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    token, token_hash, prefix = new_opaque_token(PREFIX_API_TOKEN)
    expires = utcnow() + timedelta(days=body.expires_in_days) if body.expires_in_days else None
    row = ApiToken(user_id=user.id, name=body.name, token_hash=token_hash, prefix=prefix, expires_at=expires)
    db.add(row)
    db.commit()
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=token)


@router.delete("/tokens/{token_id}", status_code=204, tags=["tokens"])
def revoke_token(token_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(ApiToken, token_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(404, "Token not found.")
    db.delete(row)
    db.commit()
