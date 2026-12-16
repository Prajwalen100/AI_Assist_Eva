"""Evaluation service behaviour with mocked Anthropic responses (Phase 15)."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.errors import AINotConfiguredError
from app.db.enums import EvaluationStatus, OCRStatus
from app.db.models import AIUsageLog, Evaluation, ScoreComponent, StudentAnswer
from app.services.ai.evaluator import evaluate_answer, should_run_quality_check
from tests.fixtures.fake_ai import (
    FakeAIProvider, evaluation_payload, quality_check_payload,
)


def _make_answer(db, exam_setup, *, text="समाजीकरण वह प्रक्रिया है...", question_index=0,
                 ocr_status=OCRStatus.COMPLETED, confidence=0.85, corrected=None,
                 illegible=False, attempted=True):
    from app.db.models import AnswerSheet
    from app.db.enums import SheetStatus

    sheet = db.scalars(select(AnswerSheet)).first()
    if sheet is None:
        sheet = AnswerSheet(
            college_id=exam_setup["college"].id,
            examination_id=exam_setup["examination"].id,
            student_id=exam_setup["student"].id,
            uploaded_by=exam_setup["teacher"].id,
            status=SheetStatus.SEGMENTED.value,
            original_file_name="s.pdf", storage_key="k", content_type="application/pdf",
            size_bytes=10, checksum_sha256="0" * 64, page_count=1,
        )
        db.add(sheet)
        db.flush()
    answer = StudentAnswer(
        college_id=exam_setup["college"].id,
        examination_id=exam_setup["examination"].id,
        answer_sheet_id=sheet.id,
        question_id=exam_setup["questions"][question_index].id,
        ocr_text=text,
        ocr_confidence=confidence,
        ocr_status=ocr_status.value,
        corrected_text=corrected,
        is_illegible=illegible,
        is_attempted=attempted,
    )
    db.add(answer)
    db.flush()
    return answer


def test_successful_evaluation_persists_marks_and_usage(db, exam_setup):
    answer = _make_answer(db, exam_setup)
    question = exam_setup["questions"][0]
    client = FakeAIProvider(
        {"evaluation": evaluation_payload(question.id, awarded=8.0)}
    )

    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=exam_setup["teacher"].id,
    )

    assert evaluation.status == EvaluationStatus.COMPLETED.value
    assert evaluation.awarded_marks == 8.0
    assert evaluation.maximum_marks == 10.0
    assert evaluation.is_current is True
    assert evaluation.prompt_version == "eval-v1.0.0"
    assert evaluation.rubric_version == 1
    assert evaluation.feedback_hindi

    components = db.scalars(
        select(ScoreComponent).where(ScoreComponent.evaluation_id == evaluation.id)
    ).all()
    assert len(components) == 2
    assert sum(c.awarded_marks for c in components) == pytest.approx(8.0)

    usage = db.scalars(select(AIUsageLog)).all()
    assert len(usage) == 1
    assert usage[0].operation == "evaluation"
    assert usage[0].input_tokens == 3200
    assert usage[0].estimated_cost_usd > 0
    assert usage[0].pricing_basis["is_estimate"] is True
    assert usage[0].request_id


def test_question_wise_isolation_one_request_per_answer(db, exam_setup):
    """Phase 5: never send all answers in one request."""
    a1 = _make_answer(db, exam_setup, question_index=0)
    a2 = _make_answer(db, exam_setup, question_index=1)
    client = FakeAIProvider(
        {
            "evaluation": lambda call: evaluation_payload(
                uuid.UUID(_question_id_from(call["user_content"]))
            )
        }
    )
    evaluate_answer(db, a1, client=client, run_quality_check=False)
    evaluate_answer(db, a2, client=client, run_quality_check=False)
    assert len(client.calls_for("evaluation")) == 2
    # Each prompt mentions exactly one question id.
    for call in client.calls_for("evaluation"):
        assert call["user_content"].count("Question id:") == 1


def _question_id_from(prompt: str) -> str:
    for line in prompt.splitlines():
        if line.startswith("Question id:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError("prompt did not carry a question id")


def test_rubric_is_cached_in_system_prompt(db, exam_setup):
    """Cost control: the stable prefix must be marked cacheable."""
    answer = _make_answer(db, exam_setup)
    client = FakeAIProvider(
        {"evaluation": evaluation_payload(exam_setup["questions"][0].id)}
    )
    evaluate_answer(db, answer, client=client, run_quality_check=False)
    assert client.calls_for("evaluation")[0]["cache_system_prompt"] is True


def test_invalid_model_response_is_rejected_not_stored_as_marks(db, exam_setup):
    """Phase 7: do not blindly trust model-generated JSON."""
    answer = _make_answer(db, exam_setup)
    question = exam_setup["questions"][0]
    # Criteria the rubric does not contain.
    bad = evaluation_payload(
        question.id,
        awarded=10.0,
        criteria=[
            {
                "criterion": "Invented criterion",
                "maximum_marks": 10.0,
                "awarded_marks": 10.0,
                "evidence": "x",
                "feedback": "y",
            }
        ],
    )
    client = FakeAIProvider({"evaluation": bad})
    evaluation = evaluate_answer(db, answer, client=client, run_quality_check=False)

    assert evaluation.status == EvaluationStatus.REJECTED.value
    assert evaluation.awarded_marks == 0.0
    assert evaluation.manual_review_required is True
    assert any("invented criteria" in e for e in evaluation.validation_errors)
    # The invalid response is kept for inspection.
    assert evaluation.raw_response["awarded_marks"] == 10.0


def test_marks_cannot_exceed_question_maximum(db, exam_setup):
    answer = _make_answer(db, exam_setup)
    question = exam_setup["questions"][0]
    over = evaluation_payload(
        question.id,
        maximum_marks=20.0,   # question is worth 10
        awarded=15.0,
        criteria=[
            {"criterion": "परिभाषा", "maximum_marks": 10.0, "awarded_marks": 10.0,
             "evidence": "a", "feedback": "b"},
            {"criterion": "उदाहरण", "maximum_marks": 10.0, "awarded_marks": 5.0,
             "evidence": "c", "feedback": "d"},
        ],
    )
    client = FakeAIProvider({"evaluation": over})
    evaluation = evaluate_answer(db, answer, client=client, run_quality_check=False)
    assert evaluation.status == EvaluationStatus.REJECTED.value
    assert evaluation.awarded_marks == 0.0
    assert any("maximum_marks mismatch" in e for e in evaluation.validation_errors)


def test_api_failure_flags_for_review_without_awarding_zero(db, exam_setup):
    answer = _make_answer(db, exam_setup)
    client = FakeAIProvider({}, fail_with="RateLimitError")
    evaluation = evaluate_answer(db, answer, client=client, run_quality_check=False)

    assert evaluation.status == EvaluationStatus.FAILED.value
    assert evaluation.manual_review_required is True
    assert "RateLimitError" in evaluation.review_reasons[0]
    # The failed call is still accounted for.
    usage = db.scalars(select(AIUsageLog)).all()
    assert len(usage) == 1 and usage[0].success is False


def test_ocr_not_configured_blocks_evaluation_without_spending_a_request(db, exam_setup):
    """Phase 4: OCR uncertainty must not become a mark of zero."""
    answer = _make_answer(
        db, exam_setup, text=None, ocr_status=OCRStatus.NOT_CONFIGURED, confidence=None
    )
    client = FakeAIProvider({"evaluation": evaluation_payload(uuid.uuid4())})
    evaluation = evaluate_answer(db, answer, client=client)

    assert evaluation.status == EvaluationStatus.NEEDS_MANUAL_REVIEW.value
    assert evaluation.awarded_marks == 0.0
    assert "OCR is not configured" in evaluation.review_reasons[0]
    assert client.calls == [], "no API request should have been spent"


def test_illegible_answer_is_not_graded_zero(db, exam_setup):
    answer = _make_answer(
        db, exam_setup, text="[अस्पष्ट]", ocr_status=OCRStatus.ILLEGIBLE, illegible=True
    )
    client = FakeAIProvider({"evaluation": evaluation_payload(uuid.uuid4())})
    evaluation = evaluate_answer(db, answer, client=client)
    assert evaluation.manual_review_required is True
    assert "illegible" in evaluation.review_reasons[0].lower()
    assert client.calls == []


def test_teacher_correction_is_used_in_place_of_ocr_text(db, exam_setup):
    answer = _make_answer(
        db, exam_setup,
        text="ग़लत ओसीआर पाठ",
        corrected="शिक्षक द्वारा सही किया गया पाठ: समाजीकरण एक प्रक्रिया है।",
    )
    client = FakeAIProvider(
        {"evaluation": evaluation_payload(exam_setup["questions"][0].id)}
    )
    evaluate_answer(db, answer, client=client, run_quality_check=False)
    prompt = client.last_user_content("evaluation")
    assert "शिक्षक द्वारा सही किया गया पाठ" in prompt
    assert "ग़लत ओसीआर पाठ" not in prompt
    assert "teacher_corrected" in prompt


def test_unconfigured_client_raises_rather_than_guessing(db, exam_setup):
    answer = _make_answer(db, exam_setup)
    client = FakeAIProvider({}, configured=False)
    with pytest.raises(AINotConfiguredError):
        evaluate_answer(db, answer, client=client)


def test_reevaluation_supersedes_rather_than_overwrites(db, exam_setup):
    answer = _make_answer(db, exam_setup)
    question = exam_setup["questions"][0]
    client = FakeAIProvider(
        {"evaluation": evaluation_payload(question.id, awarded=6.0)}
    )
    first = evaluate_answer(db, answer, client=client, run_quality_check=False)
    first_id = first.id

    client.responses["evaluation"] = evaluation_payload(question.id, awarded=9.0)
    second = evaluate_answer(db, answer, client=client, run_quality_check=False)

    db.flush()
    rows = db.scalars(
        select(Evaluation).where(Evaluation.student_answer_id == answer.id)
        .order_by(Evaluation.attempt)
    ).all()
    assert len(rows) == 2, "history must be preserved"
    assert rows[0].id == first_id
    assert rows[0].is_current is False
    assert rows[0].status == EvaluationStatus.SUPERSEDED.value
    assert rows[0].awarded_marks == 6.0
    assert rows[1].is_current is True
    assert rows[1].attempt == 2
    assert rows[1].awarded_marks == 9.0


def test_quality_check_disagreement_flags_without_averaging(db, exam_setup):
    """Phase 8: do not automatically average model scores."""
    answer = _make_answer(db, exam_setup)
    question = exam_setup["questions"][0]
    client = FakeAIProvider(
        {
            "evaluation": evaluation_payload(question.id, awarded=8.0),
            "quality_check": quality_check_payload(
                question.id, suggested=4.0, agrees=False,
                overlooked=["सहकर्मी समूह"], reason="Evidence does not support the award",
            ),
        }
    )
    evaluation = evaluate_answer(db, answer, client=client, run_quality_check=True)

    assert evaluation.qc_performed is True
    assert evaluation.qc_agrees is False
    assert evaluation.qc_mark_delta == pytest.approx(-4.0)
    # The primary mark is untouched - not averaged to 6.0.
    assert evaluation.awarded_marks == 8.0
    assert evaluation.status == EvaluationStatus.QC_FLAGGED.value
    assert evaluation.manual_review_required is True
    assert any("disagrees" in r for r in evaluation.review_reasons)


def test_quality_check_agreement_leaves_evaluation_complete(db, exam_setup):
    answer = _make_answer(db, exam_setup)
    question = exam_setup["questions"][0]
    client = FakeAIProvider(
        {
            "evaluation": evaluation_payload(question.id, awarded=7.0),
            "quality_check": quality_check_payload(question.id, suggested=7.0),
        }
    )
    evaluation = evaluate_answer(db, answer, client=client, run_quality_check=True)
    assert evaluation.qc_agrees is True
    assert evaluation.status == EvaluationStatus.COMPLETED.value
    assert evaluation.manual_review_required is False


def test_quality_check_sees_marks_but_not_the_primary_reasoning(db, exam_setup):
    """The second opinion must not be anchored by the first one's rationale."""
    answer = _make_answer(db, exam_setup)
    question = exam_setup["questions"][0]
    client = FakeAIProvider(
        {
            "evaluation": evaluation_payload(question.id, awarded=8.0),
            "quality_check": quality_check_payload(question.id, suggested=8.0),
        }
    )
    evaluate_answer(db, answer, client=client, run_quality_check=True)
    qc_prompt = client.last_user_content("quality_check")
    assert "8.0" in qc_prompt                       # marks are shown
    assert "परिभाषा सही है।" not in qc_prompt        # criterion feedback is not
    assert "उत्तर अच्छा है" not in qc_prompt          # student feedback is not


@pytest.mark.parametrize(
    "confidence,manual,awarded,expected",
    [
        (0.95, False, 5.0, False),   # healthy mid-range award -> sampled only
        (0.40, False, 5.0, True),    # low confidence -> always checked
        (0.95, True, 5.0, True),     # model asked for review -> always checked
        (0.95, False, 10.0, True),   # full marks -> always checked
        (0.95, False, 0.0, True),    # zero marks -> always checked
    ],
)
def test_quality_check_selection_policy(db, exam_setup, confidence, manual, awarded, expected):
    from app.core.config import get_settings

    settings = get_settings()
    original = settings.QC_SAMPLE_RATE
    object.__setattr__(settings, "QC_SAMPLE_RATE", 0.0)  # disable random sampling
    try:
        evaluation = Evaluation(
            college_id=exam_setup["college"].id,
            examination_id=exam_setup["examination"].id,
            student_answer_id=uuid.uuid4(),
            question_id=exam_setup["questions"][0].id,
            maximum_marks=10.0,
            awarded_marks=awarded,
            evaluation_confidence=confidence,
            manual_review_required=manual,
        )
        decided, reason = should_run_quality_check(evaluation, settings=settings)
        assert decided is expected, reason
    finally:
        object.__setattr__(settings, "QC_SAMPLE_RATE", original)
