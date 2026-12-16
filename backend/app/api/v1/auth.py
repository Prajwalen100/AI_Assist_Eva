"""Authentication endpoints."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_request_context
from app.core.config import get_settings
from app.core.errors import AuthenticationError
from app.core.security import create_access_token, verify_password
from app.db.enums import is_sign_in_role
from app.db.models import College, User
from app.db.session import authenticating_scope, get_db, set_tenant
from app.schemas.auth import (
    CollegeContext, CurrentUser, LoginRequest, MeResponse, TokenResponse,
)
from app.services import audit

router = APIRouter(tags=["auth"])


def permissions_for(user: User) -> dict:
    """Capability flags, so the UI and the API agree on one permission model.

    Every account on this platform is a teacher, and a teacher may do
    everything. The flags are kept rather than collapsed to a single boolean
    because the frontend reads them per control, and because a future
    deployment that wants to restrict, say, publication to a head of
    department should change this function and nothing else.

    `publish_results` is the one flag still driven by data: it follows the
    user's own `can_publish_results` column, so a college can withhold the
    final step from an account without inventing a second role for it.
    """
    return {
        "manage_colleges": True,
        "manage_platform_users": True,
        "manage_ai_configuration": True,
        "manage_departments": True,
        "manage_students": True,
        "create_examinations": True,
        "approve_examinations": True,
        "configure_rubrics": True,
        "upload_answer_sheets": True,
        "review_evaluations": True,
        "override_marks": True,
        "publish_results": bool(user.can_publish_results),
        "view_cost_dashboard": True,
    }


@router.post("/auth/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    settings = get_settings()
    # An email does not say which college it belongs to, so this one lookup
    # runs before a tenant is known. See authenticating_scope's docstring.
    with authenticating_scope(db):
        user = db.scalars(
            select(User).where(
                func.lower(User.email) == payload.email.strip().lower()
            )
        ).first()

    # Same message and roughly the same work for both failure modes, so the
    # response cannot be used to enumerate registered addresses.
    if user is None or not verify_password(payload.password, user.password_hash):
        raise AuthenticationError("Incorrect email or password")
    if not user.is_active:
        raise AuthenticationError("This account has been deactivated")
    # A database created before the platform became teaching-staff-only may
    # still hold student or administrator rows. They are kept, but they are
    # not accounts here any more. The message says so plainly rather than
    # pretending the password was wrong.
    if not is_sign_in_role(user.role):
        raise AuthenticationError(
            "This platform is for teaching staff. This account is not a "
            "teacher account and can no longer sign in."
        )

    # Credentials check out, so the user's own college becomes the tenant for
    # the rest of this request: the audit row below is written under it.
    set_tenant(db, user.college_id, user.role)

    user.last_login_at = datetime.now(timezone.utc)
    audit.record(
        db,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        actor=user,
        summary="Signed in",
        request_context=get_request_context(request),
    )
    db.commit()

    token = create_access_token(
        user_id=user.id, role=user.role, college_id=user.college_id, email=user.email,
    )
    return TokenResponse(
        access_token=token,
        expires_in_seconds=settings.ACCESS_TOKEN_TTL_MINUTES * 60,
        user=CurrentUser.model_validate(user),
        permissions=permissions_for(user),
    )


@router.get("/auth/me", response_model=MeResponse)
def me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeResponse:
    college = db.get(College, user.college_id) if user.college_id else None
    return MeResponse(
        user=CurrentUser.model_validate(user),
        college=(
            CollegeContext(id=college.id, name=college.name, code=college.code)
            if college else None
        ),
        permissions=permissions_for(user),
    )
