"""Password and token primitives shared by REST and future MCP adapters."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from secrets import token_urlsafe
from threading import BoundedSemaphore
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import User, WebSession

password_hasher = PasswordHasher()
DUMMY_PASSWORD_HASH = password_hasher.hash(token_urlsafe(32))
password_slots = BoundedSemaphore(2)


class TokenPurpose(StrEnum):
    WEB = "web"
    EVALUATOR = "eval"

    @property
    def audience(self) -> str:
        return "twiggy:web" if self is TokenPurpose.WEB else "twiggy:mcp"


class TokenRejected(ValueError):
    """A credential is invalid for this consumer or is no longer active."""


@dataclass(frozen=True)
class TokenIdentity:
    user_id: UUID
    session_id: UUID | None


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        with password_slots:
            return password_hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def hash_password(password: str) -> str:
    with password_slots:
        return password_hasher.hash(password)


def refresh_digest(raw: str) -> str:
    return sha256(raw.encode("utf-8")).hexdigest()


def signing_key(settings: Settings) -> str:
    if settings.jwt_secret is None:
        raise RuntimeError("JWT_SECRET is not configured")
    return settings.jwt_secret.get_secret_value()


def issue_token(
    settings: Settings,
    purpose: TokenPurpose,
    user_id: UUID,
    session_id: UUID | None = None,
) -> str:
    now = datetime.now(UTC)
    ttl = (
        settings.web_access_token_ttl_seconds
        if purpose is TokenPurpose.WEB
        else settings.eval_token_ttl_seconds
    )
    claims = {
        "sub": str(user_id),
        "iss": settings.jwt_issuer,
        "aud": purpose.audience,
        "iat": now,
        "exp": now + timedelta(seconds=ttl),
        "purpose": purpose.value,
    }
    if session_id is not None:
        claims["sid"] = str(session_id)
    return jwt.encode(claims, signing_key(settings), algorithm="HS256")


def decode_token(settings: Settings, raw: str, purpose: TokenPurpose) -> TokenIdentity:
    if len(raw) > 2048:
        raise TokenRejected
    try:
        claims = jwt.decode(
            raw,
            signing_key(settings),
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            audience=purpose.audience,
            options={"require": ["sub", "iss", "aud", "iat", "exp", "purpose"], "strict_aud": True},
        )
        if claims["purpose"] != purpose.value:
            raise TokenRejected
        sid = claims.get("sid")
        if purpose is TokenPurpose.WEB and not isinstance(sid, str):
            raise TokenRejected
        if purpose is TokenPurpose.EVALUATOR and sid is not None:
            raise TokenRejected
        return TokenIdentity(UUID(claims["sub"]), UUID(sid) if sid is not None else None)
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise TokenRejected from None


def authenticate_token(
    db: Session,
    settings: Settings,
    raw: str,
    purpose: TokenPurpose,
) -> User:
    identity = decode_token(settings, raw, purpose)
    user = db.get(User, identity.user_id)
    if user is None or user.kind != purpose.value:
        raise TokenRejected
    if purpose is TokenPurpose.WEB:
        session = db.get(WebSession, identity.session_id)
        if (
            session is None
            or session.user_id != user.id
            or session.revoked_at is not None
            or session.expires_at <= datetime.now(UTC)
        ):
            raise TokenRejected
    return user
