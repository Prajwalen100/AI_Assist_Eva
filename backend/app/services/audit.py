"""Audit logging.

Append-only: this module only ever inserts. Migration 0007 revokes UPDATE and
DELETE on ``audit_logs`` from the application role so the immutability is
enforced by the database, not just by convention here.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import AuditLog, User

logger = get_logger(__name__)

#: Keys scrubbed before a state snapshot is written to the audit trail.
_SENSITIVE_KEYS = {"password", "password_hash", "token", "api_key", "secret"}


def _scrub(state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not state:
        return {}
    return {
        k: ("[REDACTED]" if k.lower() in _SENSITIVE_KEYS else v)
        for k, v in state.items()
    }


def record(
    db: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: Optional[uuid.UUID] = None,
    actor: Optional[User] = None,
    college_id: Optional[uuid.UUID] = None,
    summary: Optional[str] = None,
    before_state: Optional[Dict[str, Any]] = None,
    after_state: Optional[Dict[str, Any]] = None,
    request_context: Optional[Dict[str, Any]] = None,
) -> AuditLog:
    """Append one audit entry. Never raises into the caller's workflow."""
    context = request_context or {}
    entry = AuditLog(
        college_id=college_id or (actor.college_id if actor else None),
        actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else None,
        actor_role=actor.role if actor else None,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        before_state=_scrub(before_state),
        after_state=_scrub(after_state),
        ip_address=context.get("ip_address"),
        user_agent=(context.get("user_agent") or "")[:512] or None,
        created_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    return entry
