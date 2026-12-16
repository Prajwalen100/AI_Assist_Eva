"""College-level data isolation over HTTP (Phase 2).

Every test here uses two colleges and asserts that a user of college A cannot
see, name or infer the existence of anything belonging to college B. Access to
another college's row answers 404, not 403: a 403 would confirm the id exists.
"""
from __future__ import annotations

import uuid

import pytest

from app.db.enums import UserRole
from tests.conftest import (
    auth_headers, make_college, make_department, make_examination,
    make_question, make_student, make_subject, make_user,
)


@pytest.fixture()
def two_colleges(db):
    """Two fully-populated colleges that must never see each other."""
    out = {}
    for key, name in (("a", "Shri Vikram College"), ("b", "Rani Durgavati College")):
        college = make_college(db, name=name)
        admin = make_user(db, college, can_publish=True)
        teacher = make_user(db, college, role=UserRole.TEACHER)
        dept = make_department(db, college)
        subject = make_subject(db, college, dept, code=f"SOC-{key.upper()}")
        student = make_student(db, college, dept, roll=f"ROLL-{key.upper()}-1")
        exam = make_examination(db, college, dept, subject, teacher)
        make_question(db, exam)
        out[key] = {
            "college": college, "admin": admin, "teacher": teacher,
            "department": dept, "subject": subject, "student": student,
            "examination": exam,
        }
    db.commit()
    return out


def test_student_list_is_scoped_to_the_callers_college(client, two_colleges):
    response = client.get(
        "/api/v1/students", headers=auth_headers(two_colleges["a"]["admin"])
    )
    assert response.status_code == 200
    rolls = {item["roll_number"] for item in response.json()["items"]}
    assert rolls == {"ROLL-A-1"}


def test_subject_list_is_scoped_to_the_callers_college(client, two_colleges):
    response = client.get(
        "/api/v1/subjects", headers=auth_headers(two_colleges["a"]["admin"])
    )
    assert response.status_code == 200
    codes = {item["code"] for item in response.json()}
    assert codes == {"SOC-A"}


def test_examination_list_is_scoped_to_the_callers_college(client, two_colleges):
    response = client.get(
        "/api/v1/exams", headers=auth_headers(two_colleges["a"]["teacher"])
    )
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["items"]}
    assert ids == {str(two_colleges["a"]["examination"].id)}


def test_reading_another_colleges_examination_answers_404_not_403(
    client, two_colleges
):
    """404 so a probe cannot confirm that the id exists."""
    response = client.get(
        f"/api/v1/exams/{two_colleges['b']['examination'].id}",
        headers=auth_headers(two_colleges["a"]["teacher"]),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_a_real_and_a_nonexistent_id_are_indistinguishable(client, two_colleges):
    """The cross-tenant response must match the genuinely-missing response."""
    headers = auth_headers(two_colleges["a"]["teacher"])
    other = client.get(
        f"/api/v1/exams/{two_colleges['b']['examination'].id}", headers=headers
    )
    missing = client.get(f"/api/v1/exams/{uuid.uuid4()}", headers=headers)
    assert other.status_code == missing.status_code == 404
    assert other.json()["error"]["code"] == missing.json()["error"]["code"]


def test_cannot_read_another_colleges_examination_report(client, two_colleges):
    response = client.get(
        f"/api/v1/exams/{two_colleges['b']['examination'].id}/report",
        headers=auth_headers(two_colleges["a"]["teacher"]),
    )
    assert response.status_code == 404


def test_cannot_create_a_student_inside_another_college(client, two_colleges):
    """A forged college_id in the body must not place a row elsewhere."""
    response = client.post(
        "/api/v1/students",
        headers=auth_headers(two_colleges["a"]["admin"]),
        json={
            "department_id": str(two_colleges["b"]["department"].id),
            "roll_number": "INJECTED-1",
            "full_name": "Injected Student",
            "semester": 3,
        },
    )
    assert response.status_code == 404

    listing = client.get(
        "/api/v1/students", headers=auth_headers(two_colleges["b"]["admin"])
    ).json()
    assert "INJECTED-1" not in {i["roll_number"] for i in listing["items"]}


def test_cannot_create_an_examination_against_another_colleges_subject(
    client, two_colleges
):
    response = client.post(
        "/api/v1/exams",
        headers=auth_headers(two_colleges["a"]["teacher"]),
        json={
            "department_id": str(two_colleges["a"]["department"].id),
            "subject_id": str(two_colleges["b"]["subject"].id),
            "title": "Cross-tenant exam",
            "semester": 3,
            "academic_year": "2026-27",
            "maximum_marks": 20,
        },
    )
    assert response.status_code == 404


def test_no_account_can_see_another_college(client, db, two_colleges):
    """A tightening, asserted so it cannot be undone by accident.

    The multi-role version had a super administrator who read every college.
    Teaching-staff-only has no such account: `tenant_college_id` always
    returns the caller's own college, so there is no longer any request that
    can widen its own scope.
    """
    for key in ("a", "b"):
        body = client.get(
            "/api/v1/colleges", headers=auth_headers(two_colleges[key]["admin"])
        ).json()
        assert len(body) == 1
        assert body[0]["code"] == two_colleges[key]["college"].code


def test_college_admin_sees_only_their_own_college(client, two_colleges):
    response = client.get(
        "/api/v1/colleges", headers=auth_headers(two_colleges["a"]["admin"])
    )
    assert response.status_code == 200
    names = {c["name"] for c in response.json()}
    assert names == {"Shri Vikram College"}
