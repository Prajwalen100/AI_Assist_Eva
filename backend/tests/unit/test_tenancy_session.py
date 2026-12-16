"""The session-level tenant plumbing that PostgreSQL RLS depends on.

These run on SQLite, where there is no RLS, so what they can prove is that
the plumbing records and re-applies the right tenant and that it is inert off
PostgreSQL. The proof that the *policies* isolate colleges needs a real
PostgreSQL instance and is documented in docs/12-SUPABASE.md.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from app.db.session import (
    TENANT_KEY, authenticating_scope, set_tenant,
)


def test_tenant_is_recorded_on_the_session(db):
    college = uuid.uuid4()
    set_tenant(db, college, "teacher")
    assert db.info[TENANT_KEY] == (college, "teacher", False)


def test_tenant_survives_a_commit(db):
    """The settings are transaction-scoped, so a commit drops them.

    The listener has to put them back, or the second half of any request that
    commits midway would run with no tenant and read nothing.
    """
    college = uuid.uuid4()
    set_tenant(db, college, "teacher")
    db.commit()
    assert db.info[TENANT_KEY] == (college, "teacher", False)


def test_set_tenant_is_inert_on_sqlite(db):
    """No PostgreSQL, no set_config - and no crash either.

    The whole test suite runs on SQLite; if this raised, nothing would work.
    """
    set_tenant(db, uuid.uuid4(), "teacher")
    assert db.execute(text("select 1")).scalar() == 1


def test_no_tenant_is_representable(db):
    """`None` is a real state: it means the policies should match nothing."""
    set_tenant(db, None, None)
    assert db.info[TENANT_KEY] == (None, None, False)


def test_authenticating_scope_opens_and_closes(db):
    with authenticating_scope(db):
        assert db.info[TENANT_KEY] == (None, None, True)
    # Closed again: the window does not stay open for the rest of the request.
    assert db.info.get(TENANT_KEY) is None


def test_authenticating_scope_restores_a_previous_tenant(db):
    college = uuid.uuid4()
    set_tenant(db, college, "college_admin")
    with authenticating_scope(db):
        assert db.info[TENANT_KEY][2] is True
    assert db.info[TENANT_KEY] == (college, "college_admin", False)


def test_authenticating_scope_closes_on_an_exception(db):
    """A failed login must not leave the window open."""
    college = uuid.uuid4()
    set_tenant(db, college, "teacher")
    with pytest.raises(RuntimeError):
        with authenticating_scope(db):
            raise RuntimeError("bad password")
    assert db.info[TENANT_KEY] == (college, "teacher", False)


def test_login_sets_the_tenant_for_the_rest_of_the_request(client, db, exam_setup):
    """After sign-in the audit row is written under the user's own college.

    This is the step that makes the login endpoint work at all once the
    database enforces RLS: the write that follows the lookup needs a tenant.
    """
    from app.core.security import hash_password

    user = exam_setup["admin"]
    user.password_hash = hash_password("ChangeMe-Demo-123")
    db.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "ChangeMe-Demo-123"},
    )

    assert response.status_code == 200, response.text
    assert db.info[TENANT_KEY][0] == user.college_id
    assert db.info[TENANT_KEY][2] is False, "the login window must be closed"


def test_authenticated_request_sets_the_tenant_from_the_token(
    client, db, exam_setup
):
    """The tenant is set before the user row is read, not after.

    With RLS on, reading `users` is itself subject to the policies, so the
    order matters: claim first, then query.
    """
    from tests.conftest import auth_headers

    db.info.pop(TENANT_KEY, None)
    response = client.get(
        "/api/v1/auth/me", headers=auth_headers(exam_setup["teacher"])
    )

    assert response.status_code == 200
    assert db.info[TENANT_KEY][0] == exam_setup["teacher"].college_id
    assert db.info[TENANT_KEY][1] == exam_setup["teacher"].role


# --------------------------------------------------------------- scope exit

def test_session_scope_does_not_commit_after_a_handled_flush_error(db):
    """A caught database error must not become a different, unhandled one.

    The pipeline tasks catch their own exceptions and return an error payload
    instead of re-raising. A failed ORM flush leaves the Session needing a
    rollback, so a context manager that commits unconditionally raises
    PendingRollbackError on the way out - turning a handled per-answer
    failure into a 500 that kills the whole sheet, discarding a completed and
    billed evaluation with it.
    """
    from sqlalchemy.exc import IntegrityError

    from app.db.models import College
    from app.db.session import session_scope

    # No exception may escape the scope: the body handled its own.
    with session_scope() as session:
        college = College(name="Scope A", code="SCOPEA", settings={})
        session.add(college)
        session.flush()
        try:
            duplicate = College(name="Scope B", code="SCOPEA", settings={})
            session.add(duplicate)
            session.flush()
        except IntegrityError:
            pass
        assert session.is_active is False, (
            "a failed ORM flush should mark the session as needing rollback"
        )
    # Reaching here at all is the assertion: previously this raised
    # PendingRollbackError from the commit on the way out.


def test_session_scope_still_commits_a_healthy_transaction(db):
    from sqlalchemy import select

    from app.db.models import College
    from app.db.session import session_scope

    with session_scope() as session:
        session.add(College(name="Scope OK", code="SCOPEOK", settings={}))

    with session_scope() as session:
        found = session.scalars(
            select(College).where(College.code == "SCOPEOK")
        ).first()
        assert found is not None, "a clean transaction must still commit"


def test_session_scope_re_raises_an_unhandled_error(db):
    from app.db.session import session_scope

    with pytest.raises(RuntimeError):
        with session_scope():
            raise RuntimeError("boom")
