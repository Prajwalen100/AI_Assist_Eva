"""Behaviour on a deployment with no AI and no OCR configured.

Every test here covers a defect found by actually running the application and
walking the workflow, not by the unit suite. The theme is the same throughout:
a platform that cannot call a model must still let a teacher do their job, and
must never claim progress it is not making.
"""
from __future__ import annotations

import io

import pytest
from sqlalchemy import select

from app.db.enums import EvaluationSource, SheetStatus
from app.db.models import AnswerSheet, Evaluation, StudentAnswer
from tests.conftest import auth_headers
from tests.fixtures.sheet_factory import render_answer_page


def _uploaded_sheet(client, exam_setup):
    created = client.post(
        f"/api/v1/exams/{exam_setup['examination'].id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("s.png", io.BytesIO(render_answer_page()), "image/png"))],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    ).json()
    return created["items"][0]["answer_sheet_id"]


def test_evaluate_reports_not_configured_instead_of_queuing(
    client, db, exam_setup
):
    """A 202 'queued' for a job that cannot run is a fake success response."""
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)

    answer = db.scalars(select(StudentAnswer)).first()
    response = client.post(
        f"/api/v1/answers/{answer.id}/evaluate", headers=headers
    )
    assert response.status_code == 503
    body = response.json()["error"]
    assert body["code"] == "AI_NOT_CONFIGURED"
    # The operator is told what to set - for the provider actually selected -
    # and the teacher where to go instead.
    assert body["details"]["provider"] == "deepseek"
    assert "DEEPSEEK_API_KEY" in body["details"]["required_env"]
    assert "/marks" in body["details"]["manual_marking_endpoint"]


def test_sheet_does_not_claim_to_be_evaluating_when_nothing_can_be(
    client, db, exam_setup
):
    """It must say it is waiting for a human, not show a phantom spinner."""
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)

    status = client.get(
        f"/api/v1/answer-sheets/{sheet_id}/status", headers=headers
    ).json()
    assert status["status"] == SheetStatus.OCR_REVIEW.value

    db.expire_all()
    sheet = db.get(AnswerSheet, sheet_id)
    assert sheet.progress.get("stage") == "awaiting_human_review"
    assert "Transcribe" in sheet.progress.get("reason", "")


def test_teacher_can_mark_an_answer_the_ai_never_evaluated(
    client, db, exam_setup
):
    """Without this the whole workflow dead-ends on an unconfigured host."""
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)
    answer = db.scalars(select(StudentAnswer)).first()

    client.patch(
        f"/api/v1/answers/{answer.id}/ocr-result", headers=headers,
        json={"corrected_text": "सामाजीकरण एक आजीवन प्रक्रिया है।",
              "mapping_confirmed": True},
    )
    response = client.post(
        f"/api/v1/answers/{answer.id}/marks", headers=headers,
        json={"criterion_marks": {"परिभाषा": 4.0, "उदाहरण": 3.0},
              "feedback_hindi": "अच्छा उत्तर।"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["awarded_marks"] == 7.0
    assert body["source"] == EvaluationSource.TEACHER_OVERRIDE.value
    assert body["evaluation_confidence"] == 1.0
    # No model produced this, so no model is recorded against it.
    assert body["model_id"] is None
    assert body["prompt_version"] is None


def test_manual_marks_cannot_exceed_the_question_maximum(client, db, exam_setup):
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)
    answer = db.scalars(select(StudentAnswer)).first()

    response = client.post(
        f"/api/v1/answers/{answer.id}/marks", headers=headers,
        json={"awarded_marks": 99},
    )
    assert response.status_code == 422
    assert "exceeds the question maximum" in response.json()["error"]["message"]


def test_manual_marks_reject_a_criterion_not_in_the_rubric(
    client, db, exam_setup
):
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)
    answer = db.scalars(select(StudentAnswer)).first()

    response = client.post(
        f"/api/v1/answers/{answer.id}/marks", headers=headers,
        json={"criterion_marks": {"मनगढ़ंत": 3.0}},
    )
    assert response.status_code == 422
    assert "Unknown criteria" in response.json()["error"]["message"]


def test_a_second_manual_entry_is_refused_so_history_is_kept(
    client, db, exam_setup
):
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)
    answer = db.scalars(select(StudentAnswer)).first()

    first = client.post(f"/api/v1/answers/{answer.id}/marks", headers=headers,
                        json={"awarded_marks": 6.0})
    assert first.status_code == 201
    second = client.post(f"/api/v1/answers/{answer.id}/marks", headers=headers,
                         json={"awarded_marks": 7.0})
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "INVALID_WORKFLOW_STATE"


def test_a_teacher_can_amend_the_same_mark_more_than_once(
    client, db, exam_setup
):
    """evaluations is unique on (answer, attempt, source).

    Reusing the superseded row's attempt number meant the second correction of
    any mark failed with an integrity error.
    """
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)
    answer = db.scalars(select(StudentAnswer)).first()

    created = client.post(f"/api/v1/answers/{answer.id}/marks",
                          headers=headers, json={"awarded_marks": 6.0}).json()
    current = created["id"]
    for marks in (7.0, 8.0, 9.0):
        response = client.patch(
            f"/api/v1/evaluations/{current}/marks", headers=headers,
            json={"awarded_marks": marks, "comment": f"Revised to {marks}"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["awarded_marks"] == marks
        current = response.json()["id"]

    history = client.get(f"/api/v1/evaluations/{current}/history",
                         headers=headers).json()
    assert [h["awarded_marks"] for h in history] == [6.0, 7.0, 8.0, 9.0]
    assert [h["attempt"] for h in history] == [1, 2, 3, 4]
    assert sum(1 for h in history if h["is_current"]) == 1


def test_report_does_not_count_manual_entries_as_ai_overrides(
    client, db, exam_setup
):
    """The override count measures teacher-model disagreement.

    Counting marks the teacher entered where no model ran would read as model
    inaccuracy while measuring nothing of the kind.
    """
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)

    for answer in db.scalars(select(StudentAnswer)).all():
        client.post(f"/api/v1/answers/{answer.id}/marks", headers=headers,
                    json={"awarded_marks": 6.0})

    report = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/report", headers=headers
    ).json()
    assert report["summary"]["ai_override_count"] == 0
    assert report["summary"]["manual_mark_entry_count"] == 2


def test_overriding_an_actual_ai_mark_does_count_as_an_override(
    client, db, exam_setup
):
    sheet_id = _uploaded_sheet(client, exam_setup)
    headers = auth_headers(exam_setup["teacher"])
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)
    answer = db.scalars(select(StudentAnswer)).first()

    # Stand in for a completed AI evaluation.
    ai = Evaluation(
        college_id=answer.college_id,
        examination_id=answer.examination_id,
        student_answer_id=answer.id,
        question_id=answer.question_id,
        attempt=1,
        source=EvaluationSource.AI_PRIMARY.value,
        status="completed", is_current=True,
        maximum_marks=10.0, awarded_marks=5.0,
        model_id="claude-opus-5-5", prompt_version="eval-v1.0.0",
    )
    db.add(ai)
    db.commit()

    response = client.patch(
        f"/api/v1/evaluations/{ai.id}/marks", headers=headers,
        json={"awarded_marks": 8.0, "comment": "Model under-marked this."},
    )
    assert response.status_code == 200

    report = client.get(
        f"/api/v1/exams/{exam_setup['examination'].id}/report", headers=headers
    ).json()
    assert report["summary"]["ai_override_count"] == 1
