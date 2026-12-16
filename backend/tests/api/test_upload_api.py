"""Answer-sheet upload over HTTP (Phase 3B, Phase 15)."""
from __future__ import annotations

import io

from app.db.enums import ExamStatus, UserRole
from tests.conftest import auth_headers, make_user
from tests.fixtures.sheet_factory import render_answer_page, render_pdf


def test_upload_single_pdf_answer_sheet(client, exam_setup):
    exam = exam_setup["examination"]
    pdf = render_pdf(pages=2)
    response = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("sheet.pdf", io.BytesIO(pdf), "application/pdf"))],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["uploaded"] == 1
    assert body["rejected"] == 0
    item = body["items"][0]
    assert item["status"] == "uploaded"
    assert item["student_roll_number"] == exam_setup["student"].roll_number


def test_upload_rejects_an_unsupported_file_type(client, exam_setup):
    exam = exam_setup["examination"]
    response = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("notes.txt", io.BytesIO(b"not a scan"), "text/plain"))],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    )
    # The batch endpoint reports per-file outcomes rather than failing wholesale.
    assert response.status_code == 201
    body = response.json()
    assert body["uploaded"] == 0 and body["rejected"] == 1
    assert body["items"][0]["status"] == "rejected"
    assert body["items"][0]["error_code"]


def test_upload_rejects_an_unknown_roll_number(client, exam_setup):
    exam = exam_setup["examination"]
    response = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("s.png", io.BytesIO(render_answer_page()), "image/png"))],
        data={"roll_numbers": ["NO-SUCH-ROLL"], "start_processing": "false"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["rejected"] == 1
    assert "NO-SUCH-ROLL" in str(body["items"][0])


def test_one_bad_file_does_not_discard_the_rest_of_the_batch(client, db, exam_setup):
    """A 300-script upload must not be lost because one file is corrupt."""
    from tests.conftest import make_student

    exam = exam_setup["examination"]
    second = make_student(
        db, exam_setup["college"], exam_setup["department"], roll="SOC2026015"
    )
    db.commit()

    response = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[
            ("files", ("good1.png", io.BytesIO(render_answer_page()), "image/png")),
            ("files", ("bad.txt", io.BytesIO(b"junk"), "text/plain")),
            ("files", ("good2.png", io.BytesIO(
                render_answer_page(roll_number="SOC2026015")), "image/png")),
        ],
        data={
            "roll_numbers": [
                exam_setup["student"].roll_number,
                exam_setup["student"].roll_number,
                second.roll_number,
            ],
            "start_processing": "false",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["uploaded"] == 2
    assert body["rejected"] == 1


def test_mismatched_file_and_roll_counts_are_rejected_before_storing(
    client, exam_setup
):
    exam = exam_setup["examination"]
    response = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[
            ("files", ("a.png", io.BytesIO(render_answer_page()), "image/png")),
            ("files", ("b.png", io.BytesIO(render_answer_page()), "image/png")),
        ],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_duplicate_submission_is_rejected(client, exam_setup):
    exam = exam_setup["examination"]
    page = render_answer_page()
    for _ in range(2):
        response = client.post(
            f"/api/v1/exams/{exam.id}/answer-sheets",
            headers=auth_headers(exam_setup["teacher"]),
            files=[("files", ("s.png", io.BytesIO(page), "image/png"))],
            data={"roll_numbers": [exam_setup["student"].roll_number],
                  "start_processing": "false"},
        )
        assert response.status_code == 201
    body = response.json()
    assert body["rejected"] == 1
    assert body["items"][0]["error_code"] == "DUPLICATE_SUBMISSION"


def test_upload_blocked_before_the_examination_is_approved(client, db, exam_setup):
    exam = exam_setup["examination"]
    exam.status = ExamStatus.DRAFT.value
    db.commit()

    response = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("s.png", io.BytesIO(render_answer_page()), "image/png"))],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    )
    assert response.status_code == 201
    assert response.json()["rejected"] == 1


def test_upload_requires_authentication(client, db, exam_setup):
    """Every account is a teacher, so the check that remains is "signed in".

    A legacy student row cannot obtain a token at all - that is asserted in
    test_auth_api.py - so there is no authenticated non-teacher left to
    refuse here.
    """
    response = client.post(
        f"/api/v1/exams/{exam_setup['examination'].id}/answer-sheets",
        files=[("files", ("s.png", io.BytesIO(render_answer_page()), "image/png"))],
        data={"roll_numbers": [exam_setup["student"].roll_number]},
    )
    assert response.status_code == 401


def test_status_endpoint_reports_pages_and_ocr_state(client, exam_setup):
    exam = exam_setup["examination"]
    created = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("s.pdf", io.BytesIO(render_pdf(pages=2)), "application/pdf"))],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    ).json()
    sheet_id = created["items"][0]["answer_sheet_id"]

    response = client.get(
        f"/api/v1/answer-sheets/{sheet_id}/status",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["answer_sheet_id"] == sheet_id
    assert "pages" in body and "jobs" in body


def test_the_uploaded_file_is_served_back_byte_for_byte(client, exam_setup):
    """Phase 4: the original scanned document must never be overwritten."""
    exam = exam_setup["examination"]
    original = render_answer_page()
    created = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("s.png", io.BytesIO(original), "image/png"))],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    ).json()
    sheet_id = created["items"][0]["answer_sheet_id"]
    headers = auth_headers(exam_setup["teacher"])

    # Run the full pipeline, which deskews, denoises and writes derivatives.
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)

    response = client.get(
        f"/api/v1/answer-sheets/{sheet_id}/original", headers=headers
    )
    assert response.status_code == 200
    assert response.content == original, "the uploaded scan was modified"
    assert response.headers["x-content-sha256"]


def test_page_render_is_not_replaced_by_the_preprocessed_derivative(
    client, exam_setup
):
    """Preprocessing must write a new key, never overwrite the page render."""
    exam = exam_setup["examination"]
    created = client.post(
        f"/api/v1/exams/{exam.id}/answer-sheets",
        headers=auth_headers(exam_setup["teacher"]),
        files=[("files", ("s.png", io.BytesIO(
            render_answer_page(skew_degrees=-3.0)), "image/png"))],
        data={"roll_numbers": [exam_setup["student"].roll_number],
              "start_processing": "false"},
    ).json()
    sheet_id = created["items"][0]["answer_sheet_id"]
    headers = auth_headers(exam_setup["teacher"])

    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)
    before = client.get(
        f"/api/v1/answer-sheets/{sheet_id}/pages/1/image", headers=headers
    ).content

    # Re-running preprocessing must not change what the teacher is shown.
    client.post(f"/api/v1/answer-sheets/{sheet_id}/process", headers=headers)
    after = client.get(
        f"/api/v1/answer-sheets/{sheet_id}/pages/1/image", headers=headers
    ).content
    assert before == after

    derivative = client.get(
        f"/api/v1/answer-sheets/{sheet_id}/pages/1/image?original=false",
        headers=headers,
    )
    assert derivative.status_code == 200
    assert derivative.content != before, "no derivative was produced"
