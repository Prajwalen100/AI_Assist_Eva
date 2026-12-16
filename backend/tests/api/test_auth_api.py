"""Authentication and authorisation over HTTP (Phase 15)."""
from __future__ import annotations

from app.db.enums import UserRole
from app.core.security import hash_password
from app.db.models import User
from tests.conftest import auth_headers, make_college, make_user


def test_login_returns_token_and_permissions(client, db):
    college = make_college(db)
    user = make_user(db, college, role=UserRole.TEACHER, email="teacher@c.edu")
    db.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "teacher@c.edu", "password": "Test-Pass-123"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == "teacher@c.edu"
    assert body["user"]["role"] == UserRole.TEACHER.value
    # The UI reads capabilities from the same source the API enforces.
    assert body["permissions"]["review_evaluations"] is True


def test_login_does_not_reveal_whether_the_email_exists(client, db):
    college = make_college(db)
    make_user(db, college, email="real@c.edu")
    db.commit()

    wrong_password = client.post(
        "/api/v1/auth/login",
        json={"email": "real@c.edu", "password": "not-the-password"},
    )
    unknown_email = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@c.edu", "password": "not-the-password"},
    )
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_inactive_user_cannot_log_in(client, db):
    college = make_college(db)
    user = make_user(db, college, email="gone@c.edu")
    user.is_active = False
    db.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "gone@c.edu", "password": "Test-Pass-123"},
    )
    assert response.status_code == 401


def test_me_requires_a_token(client, db):
    assert client.get("/api/v1/auth/me").status_code in (401, 403)


def test_me_rejects_a_forged_token(client, db):
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not.a.jwt"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_ERROR"


def test_revoked_role_takes_effect_immediately(client, db):
    """The database row is authoritative, not the role baked into the token."""
    college = make_college(db)
    user = make_user(db, college)
    db.commit()
    headers = auth_headers(user)
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    user.is_active = False
    db.commit()
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_a_legacy_student_account_cannot_sign_in(client, db):
    """This platform is for teaching staff.

    A database migrated from the multi-role version still holds student rows
    (migration 0009 deactivates rather than deletes them). They must be
    refused, and told why rather than being shown "wrong password".
    """
    college = make_college(db)
    student_user = User(
        college_id=college.id,
        email="old.student@demo-college.example",
        password_hash=hash_password("Test-Pass-123"),
        full_name="Former Student",
        role="student",
    )
    db.add(student_user)
    db.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": student_user.email, "password": "Test-Pass-123"},
    )

    assert response.status_code == 401
    assert "teaching staff" in response.json()["error"]["message"]


def test_a_teacher_holds_every_capability(client, db, exam_setup):
    """One role, and it can do everything the workflow needs.

    Asserted explicitly because the UI hides controls from these flags: a
    flag the API silently refused would leave a visible button that 403s.
    """
    permissions = client.get(
        "/api/v1/auth/me", headers=auth_headers(exam_setup["teacher"])
    ).json()["permissions"]

    for flag in (
        "manage_departments", "manage_students", "create_examinations",
        "approve_examinations", "configure_rubrics", "upload_answer_sheets",
        "review_evaluations", "override_marks", "view_cost_dashboard",
    ):
        assert permissions[flag] is True, flag


def test_publishing_is_the_one_capability_that_still_varies(client, db):
    """A college can withhold the final step without a second role."""
    college = make_college(db)
    may = make_user(db, college, can_publish=True)
    may_not = make_user(db, college, can_publish=False)
    db.commit()

    def perms(user):
        return client.get(
            "/api/v1/auth/me", headers=auth_headers(user)
        ).json()["permissions"]

    assert perms(may)["publish_results"] is True
    assert perms(may_not)["publish_results"] is False
    # ... and nothing else differs between them.
    assert {k: v for k, v in perms(may).items() if k != "publish_results"} == {
        k: v for k, v in perms(may_not).items() if k != "publish_results"
    }
