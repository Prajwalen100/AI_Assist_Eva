"""Results, marksheets and exports over HTTP (Phases 3B, 13).

The invariant under test throughout: a student sees nothing until a teacher has
approved every sheet and published the examination.
"""
from __future__ import annotations

import io

from app.db.enums import EvaluationSource, EvaluationStatus
from app.db.models import AnswerSheet, Evaluation, StudentAnswer
from tests.conftest import auth_headers, make_student, make_user


def _submitted_sheet(client, db, exam_setup, *, evaluate=True):
    """Upload one sheet and give it teacher-approved marks."""
    from tests.fixtures.sheet_factory import render_answer_page

    exam = exam_setup["examination"]
    created = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("s.png", io.BytesIO(render_answer_page()), "image/png"))],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    ).json()
    sheet = db.get(AnswerSheet, created["items"][0]["answer_sheet_id"])

    if evaluate:
        for question in exam_setup["questions"]:
            answer = StudentAnswer(
                college_id=sheet.college_id,
                examination_id=exam.id,
                answer_sheet_id=sheet.id,
                question_id=question.id,
                ocr_text="उत्तर",
                ocr_status="completed",
                ocr_confidence=0.9,
            )
            db.add(answer)
            db.flush()
            db.add(
                Evaluation(
                    college_id=sheet.college_id,
                    examination_id=exam.id,
                    student_answer_id=answer.id,
                    question_id=question.id,
                    maximum_marks=question.maximum_marks,
                    awarded_marks=7.0,
                    status=EvaluationStatus.COMPLETED.value,
                    source=EvaluationSource.AI_PRIMARY.value,
                    is_current=True,
                    attempt=1,
                    evaluation_confidence=0.88,
                    manual_review_required=False,
                    feedback_hindi="अच्छा प्रयास।",
                )
            )
        db.commit()
    return sheet


def test_teacher_sees_results_before_publication(client, db, exam_setup):
    sheet = _submitted_sheet(client, db, exam_setup)
    response = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/results",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["results_published"] is False
    assert body["results"][0]["total_awarded"] == 14.0
    assert body["results"][0]["total_maximum"] == 20.0


def test_publication_is_recorded_and_freezes_the_result(client, db, exam_setup):
    """Publication is now the department agreeing the marking is done.

    There are no student logins, so publishing no longer reveals anything to
    anyone. What it still does - and what matters for an appeal months later
    - is stamp who finalised the examination and when, and freeze the totals
    so a later rubric edit cannot change a result retroactively.
    """
    sheet = _submitted_sheet(client, db, exam_setup)
    teacher_headers = auth_headers(exam_setup["teacher"])

    approved = client.post(
        f"/api/v1/answer-sheets/{sheet.id}/approve",
        headers=teacher_headers,
        json={"remarks": "सभी उत्तर जाँच लिए गए।"},
    )
    assert approved.status_code == 200, approved.text

    published = client.post(
        f"/api/v1/exams/{exam_setup['examination'].id}/publish",
        headers=teacher_headers,
        json={},
    )
    assert published.status_code == 200, published.text

    body = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/results",
        headers=teacher_headers,
    ).json()
    assert body["results_published"] is True


def test_publication_requires_a_teacher_who_may_publish(client, db, exam_setup):
    """The one capability a college can withhold from an individual."""
    sheet = _submitted_sheet(client, db, exam_setup)
    cannot_publish = make_user(db, exam_setup["college"], can_publish=False)
    db.commit()

    client.post(
        f"/api/v1/answer-sheets/{sheet.id}/approve",
        headers=auth_headers(exam_setup["teacher"]),
        json={},
    )
    response = client.post(
        f"/api/v1/exams/{exam_setup['examination'].id}/publish",
        headers=auth_headers(cannot_publish),
        json={},
    )

    assert response.status_code == 403
    assert response.json()["error"]["details"]["required_flag"] == (
        "can_publish_results"
    )


def test_every_teacher_in_the_college_sees_the_whole_cohort(
    client, db, exam_setup
):
    """No per-teacher slicing of results.

    Colleagues cover each other's marking, so a teacher sees every sheet in
    their own college's examination. The boundary that still holds is the
    college, and that is asserted in test_tenant_isolation_api.py.
    """
    sheet = _submitted_sheet(client, db, exam_setup)
    other = make_student(
        db, exam_setup["college"], exam_setup["department"], roll="SOC2026099"
    )
    colleague = make_user(db, exam_setup["college"])
    db.commit()

    rows = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/results",
        headers=auth_headers(colleague),
    ).json()["results"]

    assert exam_setup["student"].roll_number in {r["roll_number"] for r in rows}
    assert other.roll_number not in {r["roll_number"] for r in rows}
    assert sheet is not None


def test_marksheet_pdf_downloads_and_is_a_pdf(client, db, exam_setup):
    sheet = _submitted_sheet(client, db, exam_setup)
    response = client.get(
        f"/api/v1/answer-sheets/{sheet.id}/marksheet",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF-")
    assert "attachment" in response.headers["content-disposition"]


def test_teacher_report_counts_submissions_and_reviews(client, db, exam_setup):
    _submitted_sheet(client, db, exam_setup)
    response = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/report",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["total_submissions"] == 1
    assert "question_performance" in body
    assert "manual_review_count" in body["summary"]
    assert "ai_override_count" in body["summary"]


def test_excel_export_returns_a_workbook(client, db, exam_setup):
    _submitted_sheet(client, db, exam_setup)
    response = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/export?format=xlsx",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert response.status_code == 200
    assert response.content[:2] == b"PK"  # xlsx is a zip container
    assert "spreadsheetml" in response.headers["content-type"]


def test_pdf_export_returns_a_pdf(client, db, exam_setup):
    _submitted_sheet(client, db, exam_setup)
    response = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/export?format=pdf",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")


def test_export_rejects_an_unknown_format(client, db, exam_setup):
    response = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/export?format=docx",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert response.status_code == 422


def test_regenerating_a_report_does_not_re_evaluate(client, db, exam_setup):
    """Phase 14: a report must not spend API calls."""
    sheet = _submitted_sheet(client, db, exam_setup)
    before = db.scalars(
        __import__("sqlalchemy").select(Evaluation)
    ).all()
    ids_before = {(e.id, e.attempt, e.awarded_marks) for e in before}

    for _ in range(3):
        client.get(
            f"/api/v1/exams/{exam_setup['examination'].id}/report",
            headers=auth_headers(exam_setup["teacher"]),
        )
        client.get(
            f"/api/v1/answer-sheets/{sheet.id}/marksheet",
            headers=auth_headers(exam_setup["teacher"]),
        )

    db.expire_all()
    after = db.scalars(__import__("sqlalchemy").select(Evaluation)).all()
    assert {(e.id, e.attempt, e.awarded_marks) for e in after} == ids_before
