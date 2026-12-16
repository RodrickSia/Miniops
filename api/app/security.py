"""Password hashing, JWTs, opaque tokens and Fernet encryption for secrets."""

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import bcrypt
import jwt
from cryptography.fernet import Fernet

from app.config import get_settings

JWT_ALGORITHM = "HS256"
TOKEN_USER = "user"
TOKEN_RUN = "run"
TOKEN_DEPLOYMENT = "deployment"  # serving pods of an endpoint: inference logging only

# Opaque token prefixes make leaked tokens easy to recognise (and to scan for)
PREFIX_API_TOKEN = "mbt_"
PREFIX_AGENT = "mba_"
PREFIX_REGISTRATION = "mbr_"
PREFIX_ENDPOINT_KEY = "mbk_"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_opaque_token(prefix: str) -> tuple[str, str, str]:
    """Return (token, sha256 hash to store, short display prefix)."""
    token = prefix + secrets.token_urlsafe(32)
    return token, sha256(token), token[: len(prefix) + 6]


def create_user_token(user_id: uuid.UUID) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "typ": TOKEN_USER,
        "iat": now,
        "exp": now + timedelta(hours=settings.jwt_ttl_hours),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def create_run_token(run_id: uuid.UUID, project_id: uuid.UUID) -> str:
    """Short-lived token injected into a run so its code can call the platform (lineage, datasets)."""
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(run_id),
        "prj": str(project_id),
        "typ": TOKEN_RUN,
        "iat": now,
        "exp": now + timedelta(hours=settings.run_token_ttl_hours),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def create_deployment_token(deployment_id: uuid.UUID, project_id: uuid.UUID) -> str:
    """Injected into an endpoint's pods so they can send sampled inference data (FR-9.2)."""
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(deployment_id),
        "prj": str(project_id),
        "typ": TOKEN_DEPLOYMENT,
        "iat": now,
        "exp": now + timedelta(days=settings.deployment_token_ttl_days),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return None


@lru_cache
def get_fernet() -> Fernet:
    settings = get_settings()
    key = settings.fernet_key
    if not key:
        if settings.env == "prod":
            raise RuntimeError("MB_FERNET_KEY must be set in prod")
        key = base64.urlsafe_b64encode(hashlib.sha256(settings.jwt_secret.encode()).digest()).decode()
    return Fernet(key.encode())


def encrypt(value: str) -> bytes:
    return get_fernet().encrypt(value.encode())


def decrypt(value: bytes) -> str:
    return get_fernet().decrypt(value).decode()
