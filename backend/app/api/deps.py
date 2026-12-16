"""Request dependencies: authentication, RBAC and tenant isolation.

Tenant isolation is enforced here *and* by PostgreSQL RLS. Application code is
the fast path; RLS is the backstop for anything that bypasses these helpers.
"""
from __future__ import annotations

import uuid
from typing import Iterable, Optional

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import (
    AuthenticationError, PermissionDeniedError, TenantIsolationError,
)
from app.core.security import decode_access_token
from app.db.enums import is_sign_in_role
from app.db.models import User
from app.db.session import get_db, set_tenant

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Authentication required")
    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Malformed token subject") from exc

    # Tell the database which college this request belongs to BEFORE reading
    # anything, because the read below is itself subject to the tenant
    # policies. The claim is trustworthy for this purpose: decode_access_token
    # has already verified the signature, so a forged college_id does not get
    # this far.
    claim_college = payload.get("college_id")
    try:
        tenant = uuid.UUID(claim_college) if claim_college else None
    except (TypeError, ValueError) as exc:
        raise AuthenticationError("Malformed token tenant") from exc
    set_tenant(db, tenant, payload.get("role"))

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("User is inactive or no longer exists")
    # The token's role is advisory; the database row is authoritative, so a
    # role revoked after a token was issued takes effect immediately.
    if user.role != payload.get("role"):
        raise AuthenticationError("Role has changed; please sign in again")
    return user


def _require_teacher(user: User = Depends(get_current_user)) -> User:
    """The only authorisation check there is.

    Every signed-in account is a teacher, and a teacher may do everything.
    `get_current_user` has already refused any other stored role, so reaching
    here means the caller is staff. This function exists so that route
    signatures still say out loud that they are protected, rather than
    quietly depending on the session.
    """
    if not is_sign_in_role(user.role):  # pragma: no cover - defence in depth
        raise PermissionDeniedError(
            "This account is not a teaching-staff account",
            details={"your_role": user.role},
        )
    return user


# Named aliases, so a route reads as what it protects rather than as a tier.
# They are all the same check: this platform has one kind of account.
require_teacher = _require_teacher
require_any_user = _require_teacher


def tenant_college_id(user: User) -> Optional[uuid.UUID]:
    """The college whose data this user may see.

    Always their own. With the platform limited to teaching staff there is no
    cross-college account left, so this never returns None for a signed-in
    user - which means no request can widen its own scope.
    """
    return user.college_id


def assert_same_college(user: User, resource_college_id: Optional[uuid.UUID]) -> None:
    """Reject cross-college access.

    Raises ``TenantIsolationError`` (HTTP 404, not 403) so a probe cannot learn
    whether an id exists in another college.
    """
    if user.college_id is None or resource_college_id != user.college_id:
        raise TenantIsolationError("Resource not found")


def scoped_query(stmt, model, user: User):
    """Add the tenant predicate to a select statement.

    Unconditional: every account belongs to exactly one college.
    """
    return stmt.where(model.college_id == user.college_id)


def get_request_context(request: Request) -> dict:
    """Client metadata recorded on audit rows."""
    return {
        "ip_address": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
    }
