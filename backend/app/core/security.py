"""Password hashing and JWT issuing/verification."""
from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.errors import AuthenticationError

_SUBJECT_CLAIM = "sub"


def _prehash(password: str) -> bytes:
    """Work around bcrypt's 72-byte input limit.

    bcrypt silently truncates beyond 72 bytes, which would make two long
    passwords sharing a prefix equivalent. SHA-256 + base64 normalises every
    input to 44 bytes first. Devanagari names/passwords are multi-byte, so this
    matters here more than in an ASCII-only system.
    """
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.b64encode(digest)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(_prehash(password), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(
    *,
    user_id: uuid.UUID,
    role: str,
    college_id: Optional[uuid.UUID],
    email: str,
    expires_minutes: Optional[int] = None,
) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    ttl = expires_minutes if expires_minutes is not None else settings.ACCESS_TOKEN_TTL_MINUTES
    payload: Dict[str, Any] = {
        _SUBJECT_CLAIM: str(user_id),
        "email": email,
        "role": role,
        "college_id": str(college_id) if college_id else None,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl)).timestamp()),
        "jti": str(uuid.uuid4()),
        "typ": "access",
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Session expired", code="TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid authentication token") from exc
    if payload.get("typ") != "access":
        raise AuthenticationError("Invalid token type")
    return payload
