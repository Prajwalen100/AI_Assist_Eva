"""Phase 15 AI behaviour matrix.

Phase 15 asks for a matrix covering the answer shapes a real examination
throws at the evaluator - alternative wording, partially correct, irrelevant,
factually incorrect, very short, illegible, and OCR-damaged - across both
disciplines in scope (Sociology and Psychology).

What is asserted here is the *system's* behaviour, not the model's opinion:
the model is a ``FakeAIProvider`` returning a scripted response for each shape,
exactly as Phase 15 requires ("use mocked responses in automated unit tests").
What each case proves is that the pipeline around the model does the right
thing with that shape of response - above all that nothing in this matrix ever
converts "we could not read it" into a zero, and that no shape reaches
``COMPLETED`` without passing rubric validation.

The real-API counterpart (same answer texts, a live key, marks compared
against a teacher's) is deliberately *not* here: it is in
``tests/integration/test_live_deepseek.py``, which is skipped unless
``RUN_LIVE_AI_TESTS=1``.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy import select

from app.db.enums import EvaluationStatus, OCRStatus, QuestionType
from app.db.models import AIUsageLog, AnswerSheet, Evaluation, ScoreComponent, StudentAnswer
from app.db.enums import SheetStatus
from app.schemas.evaluation import EvaluationResponse
from app.services.ai.evaluator import evaluate_answer
from tests.conftest import (
    make_college, make_department, make_examination, make_question,
    make_rubric, make_student, make_subject, make_user,
)
from app.db.enums import UserRole
from tests.fixtures.fake_ai import FakeAIProvider, evaluation_payload


# --------------------------------------------------------------- fixtures

@pytest.fixture()
def psychology_setup(db):
    """A Psychology paper, so the matrix is not a Sociology-only result."""
    college = make_college(db, name="Demo College of Arts", code="DCA")
    teacher = make_user(db, college, role=UserRole.TEACHER, can_publish=True)
    dept = make_department(db, college, name="Psychology", code="PSY")
    subject = make_subject(
        db, college, dept, name="Foundations of Psychology",
        code="PSY301", discipline="psychology",
    )
    student = make_student(db, college, dept, roll="PSY2026007")
    exam = make_examination(db, college, dept, subject, teacher)
    question = make_question(
        db, exam, number="1", marks=10.0,
        text="अभिप्रेरणा की परिभाषा दीजिए और मैस्लो के सिद्धांत का उल्लेख कीजिए।",
        question_type=QuestionType.SHORT_ANSWER,
        concepts=["आंतरिक शक्ति", "आवश्यकता पदानुक्रम"],
    )
    rubric = make_rubric(
        db, question,
        criteria=[
            {"criterion": "परिभाषा", "maximum_marks": 5.0,
             "expected_points": ["आंतरिक शक्ति", "व्यवहार की दिशा"]},
            {"criterion": "सिद्धांत", "maximum_marks": 5.0,
             "expected_points": ["मैस्लो", "आवश्यकता पदानुक्रम"]},
        ],
        approved_by=teacher,
    )
    db.commit()
    return {
        "college": college, "teacher": teacher, "department": dept,
        "subject": subject, "student": student, "examination": exam,
        "questions": [question], "rubrics": [rubric],
    }


def _answer(
    db,
    setup,
    *,
    text: Optional[str] = "समाजीकरण वह प्रक्रिया है जिसके द्वारा व्यक्ति सीखता है।",
    ocr_status: OCRStatus = OCRStatus.COMPLETED,
    confidence: float = 0.88,
    corrected: Optional[str] = None,
    illegible: bool = False,
    attempted: bool = True,
) -> StudentAnswer:
    sheet = AnswerSheet(
        college_id=setup["college"].id,
        examination_id=setup["examination"].id,
        student_id=setup["student"].id,
        uploaded_by=setup["teacher"].id,
        status=SheetStatus.SEGMENTED.value,
        original_file_name="sheet.pdf", storage_key=f"k/{uuid.uuid4()}",
        content_type="application/pdf", size_bytes=2048,
        checksum_sha256=uuid.uuid4().hex * 2, page_count=2,
    )
    db.add(sheet)
    db.flush()
    answer = StudentAnswer(
        college_id=setup["college"].id,
        examination_id=setup["examination"].id,
        answer_sheet_id=sheet.id,
        question_id=setup["questions"][0].id,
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


def _rubric_names(setup) -> List[str]:
    return [str(c["criterion"]) for c in setup["rubrics"][0].criteria]


def _criteria_for(setup, awarded: float, *, feedback: str = "") -> List[Dict[str, Any]]:
    """Criterion marks that address the paper's own rubric, summing to ``awarded``.

    Built from the rubric rather than hard-coded, so the Psychology rows of the
    matrix are marked against Psychology criteria - the mistake this helper
    exists to prevent is also the one the validator catches in production.
    """
    rubric = setup["rubrics"][0].criteria
    remaining = awarded
    criteria: List[Dict[str, Any]] = []
    for entry in rubric:
        ceiling = float(entry["maximum_marks"])
        share = round(min(ceiling, remaining), 2)
        remaining = round(remaining - share, 2)
        criteria.append({
            "criterion": str(entry["criterion"]),
            "maximum_marks": ceiling,
            "awarded_marks": share,
            "evidence": "…" if share else "",
            "feedback": feedback,
        })
    return criteria


def _components(db, evaluation) -> List[ScoreComponent]:
    return list(
        db.scalars(
            select(ScoreComponent)
            .where(ScoreComponent.evaluation_id == evaluation.id)
            .order_by(ScoreComponent.sequence)
        ).all()
    )


# ------------------------------------------------- the matrix: graded shapes
#
# id, awarded, confidence, model-asked-for-review, review reasons
GRADED_SHAPES = [
    pytest.param(
        "alternative_wording", 9.0, 0.91, False, [],
        "Correct content in the student's own words, and in the English "
        "terminology the rubric's guidance permits.",
        id="alternative-wording-scores-full-credit",
    ),
    pytest.param(
        "partially_correct", 5.5, 0.87, False, [],
        "Definition present, the required example missing.",
        id="partial-answer-scores-partial-credit",
    ),
    pytest.param(
        "factually_incorrect", 1.5, 0.90, False, [],
        "A confident but wrong definition still earns the marks its "
        "structure merits and no more.",
        id="incorrect-answer-scores-low-not-negative",
    ),
    pytest.param(
        "irrelevant", 0.0, 0.93, False, [],
        "An answer about a different topic scores zero on the rubric - this "
        "is a judgement about content, not about legibility.",
        id="irrelevant-answer-scores-zero",
    ),
    pytest.param(
        "very_short", 2.0, 0.62, True,
        ["Answer is far shorter than the rubric expects; confirm nothing was missed."],
        "A one-line answer is gradeable but low-confidence, so the model "
        "asks for a human.",
        id="very-short-answer-is-flagged-for-review",
    ),
    pytest.param(
        "ocr_damaged_text", 4.0, 0.41, True,
        ["Transcription quality is low; marks may not reflect what the student wrote."],
        "Garbled OCR must flag, never silently deflate the mark.",
        id="ocr-damaged-answer-is-flagged-for-review",
    ),
]


@pytest.mark.parametrize(
    "shape,awarded,confidence,wants_review,reasons,rationale", GRADED_SHAPES
)
@pytest.mark.parametrize("discipline", ["sociology", "psychology"])
def test_graded_answer_shapes(
    db, exam_setup, psychology_setup, discipline,
    shape, awarded, confidence, wants_review, reasons, rationale,
):
    """Every gradeable shape persists exactly the mark the model justified."""
    setup = exam_setup if discipline == "sociology" else psychology_setup
    question = setup["questions"][0]
    answer = _answer(db, setup, confidence=0.45 if shape == "ocr_damaged_text" else 0.88)

    client = FakeAIProvider({
        "evaluation": evaluation_payload(
            question.id,
            maximum_marks=question.maximum_marks,
            awarded=awarded,
            confidence=confidence,
            manual_review=wants_review,
            reasons=list(reasons),
            criteria=_criteria_for(setup, awarded, feedback=rationale),
        )
    })

    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=setup["teacher"].id,
    )

    assert evaluation.awarded_marks == pytest.approx(awarded), rationale
    assert evaluation.maximum_marks == question.maximum_marks
    assert evaluation.status == (
        EvaluationStatus.NEEDS_MANUAL_REVIEW.value if wants_review
        else EvaluationStatus.COMPLETED.value
    )
    assert evaluation.manual_review_required is wants_review
    # The discipline reaches the model, so a Psychology paper is not marked
    # against Sociology expectations.
    assert setup["subject"].discipline in client.calls[0]["user_content"]
    # Criterion marks are persisted individually; the teacher can change one
    # without re-running anything.
    components = _components(db, evaluation)
    assert [c.criterion for c in components] == _rubric_names(setup)
    assert sum(c.awarded_marks for c in components) == pytest.approx(awarded)
    # Usage is logged whatever the verdict, so cost reporting is complete.
    usage = db.scalars(
        select(AIUsageLog).where(AIUsageLog.evaluation_id == evaluation.id)
    ).all()
    assert len(usage) == 1
    assert usage[0].model_id == client.model


# ------------------------------------------- the matrix: ungradeable shapes

@pytest.mark.parametrize("discipline", ["sociology", "psychology"])
def test_illegible_answer_is_never_scored_zero(
    db, exam_setup, psychology_setup, discipline
):
    """An answer nobody can read is not an answer that was wrong."""
    setup = exam_setup if discipline == "sociology" else psychology_setup
    answer = _answer(
        db, setup, text="", confidence=0.11, illegible=True, corrected=None,
    )
    client = FakeAIProvider({})  # no scripted response: none should be needed

    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=setup["teacher"].id,
    )

    assert client.calls == [], "an unreadable answer must not spend a request"
    assert evaluation.status == EvaluationStatus.NEEDS_MANUAL_REVIEW.value
    assert evaluation.manual_review_required is True
    assert evaluation.awarded_marks == 0.0
    # Zero marks *recorded* is not zero marks *awarded*: the row is held for a
    # human and never reaches a published total in this state.
    assert evaluation.status != EvaluationStatus.COMPLETED.value
    assert "illegible" in " ".join(evaluation.review_reasons).lower()


@pytest.mark.parametrize("discipline", ["sociology", "psychology"])
def test_illegible_answer_is_graded_once_a_teacher_transcribes_it(
    db, exam_setup, psychology_setup, discipline
):
    """The manual transcription is the route back into evaluation."""
    setup = exam_setup if discipline == "sociology" else psychology_setup
    question = setup["questions"][0]
    answer = _answer(
        db, setup, text="", confidence=0.11, illegible=True,
        corrected="अभिप्रेरणा वह आंतरिक शक्ति है जो व्यवहार को दिशा देती है।",
    )
    client = FakeAIProvider({
        "evaluation": evaluation_payload(
            question.id, maximum_marks=question.maximum_marks, awarded=7.0,
            criteria=_criteria_for(setup, 7.0),
        )
    })

    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=setup["teacher"].id,
    )

    assert len(client.calls) == 1
    assert "आंतरिक शक्ति" in client.calls[0]["user_content"]
    assert evaluation.status == EvaluationStatus.COMPLETED.value
    assert evaluation.awarded_marks == 7.0


def test_ocr_not_configured_answer_is_held_not_zeroed(db, exam_setup):
    """A deployment without OCR reports that honestly instead of marking."""
    answer = _answer(
        db, exam_setup, text=None, confidence=None,
        ocr_status=OCRStatus.NOT_CONFIGURED,
    )
    client = FakeAIProvider({})

    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=exam_setup["teacher"].id,
    )

    assert client.calls == []
    assert evaluation.status == EvaluationStatus.NEEDS_MANUAL_REVIEW.value
    assert "OCR is not configured" in " ".join(evaluation.review_reasons)


def test_genuine_non_attempt_is_a_legitimate_zero(db, exam_setup):
    """Not attempting a question is different from not being readable."""
    question = exam_setup["questions"][0]
    answer = _answer(db, exam_setup, text="", confidence=None, attempted=False)
    client = FakeAIProvider({
        "evaluation": evaluation_payload(
            question.id, awarded=0.0,
            criteria=[
                {"criterion": "परिभाषा", "maximum_marks": 5.0, "awarded_marks": 0.0,
                 "evidence": "", "feedback": "प्रश्न का उत्तर नहीं दिया गया।"},
                {"criterion": "उदाहरण", "maximum_marks": 5.0, "awarded_marks": 0.0,
                 "evidence": "", "feedback": "प्रश्न का उत्तर नहीं दिया गया।"},
            ],
        )
    })

    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=exam_setup["teacher"].id,
    )

    assert evaluation.status == EvaluationStatus.COMPLETED.value
    assert evaluation.awarded_marks == 0.0


# ----------------------------------------- the matrix: untrustworthy output

def _valid_payload(question) -> Dict[str, Any]:
    """A response Pydantic accepts, before the rubric check runs."""
    return evaluation_payload(question.id, awarded=8.0)


def _says_a_different_maximum(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload["maximum_marks"] = 20.0
    payload["awarded_marks"] = 15.0
    payload["criterion_scores"] = [
        {"criterion": "परिभाषा", "maximum_marks": 10.0, "awarded_marks": 8.0,
         "evidence": "…", "feedback": "…"},
        {"criterion": "उदाहरण", "maximum_marks": 10.0, "awarded_marks": 7.0,
         "evidence": "…", "feedback": "…"},
    ]
    return payload


def _splits_the_rubric_differently(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload["awarded_marks"] = 7.0
    payload["criterion_scores"] = [
        {"criterion": "परिभाषा", "maximum_marks": 7.0, "awarded_marks": 5.0,
         "evidence": "…", "feedback": "…"},
        {"criterion": "उदाहरण", "maximum_marks": 3.0, "awarded_marks": 2.0,
         "evidence": "…", "feedback": "…"},
    ]
    return payload


def _invents_a_criterion(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload["criterion_scores"][0]["criterion"] = "Handwriting"
    return payload


def _answers_a_different_question(payload: Dict[str, Any]) -> Dict[str, Any]:
    payload["question_id"] = str(uuid.uuid4())
    return payload


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(_says_a_different_maximum,
                     id="claims-a-maximum-the-question-does-not-have"),
        pytest.param(_splits_the_rubric_differently,
                     id="re-weights-the-rubric-criteria"),
        pytest.param(_invents_a_criterion,
                     id="marks-against-a-criterion-nobody-configured"),
        pytest.param(_answers_a_different_question,
                     id="returns-another-questions-id"),
    ],
)
def test_invalid_model_output_is_rejected_not_marked(db, exam_setup, mutate):
    """Model-generated JSON is checked against the rubric before it counts.

    These four responses are all well-formed JSON that Pydantic accepts. They
    are rejected because they disagree with the rubric that was sent - the
    external truth Pydantic cannot see.
    """
    question = exam_setup["questions"][0]
    answer = _answer(db, exam_setup)
    client = FakeAIProvider({"evaluation": mutate(_valid_payload(question))})

    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=exam_setup["teacher"].id,
    )

    assert evaluation.status == EvaluationStatus.REJECTED.value
    assert evaluation.manual_review_required is True
    assert evaluation.awarded_marks == 0.0
    assert evaluation.validation_errors, "the reason must be recorded for inspection"
    assert _components(db, evaluation) == [], (
        "a rejected response must not leave criterion marks behind"
    )
    # The attempt is still billed and logged - the cost was real.
    assert db.scalars(
        select(AIUsageLog).where(AIUsageLog.evaluation_id == evaluation.id)
    ).all()


def test_schema_invalid_output_never_becomes_a_mark(db, exam_setup):
    """Marks that contradict their own criterion breakdown do not parse.

    The provider client retries once with the validation errors quoted back
    and, failing that, reports SCHEMA_INVALID - which lands the answer on a
    teacher's desk rather than producing a number.
    """
    question = exam_setup["questions"][0]
    answer = _answer(db, exam_setup)
    payload = evaluation_payload(question.id, awarded=8.0)
    payload["awarded_marks"] = 10.0  # criterion marks still sum to 8.0

    with pytest.raises(Exception):
        EvaluationResponse(**payload)

    client = FakeAIProvider({}, fail_with="SCHEMA_INVALID")
    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=exam_setup["teacher"].id,
    )
    assert evaluation.status == EvaluationStatus.FAILED.value
    assert evaluation.awarded_marks == 0.0


@pytest.mark.parametrize(
    "error_code",
    ["EMPTY_RESPONSE", "MAX_TOKENS_TRUNCATED", "HTTP_429", "SCHEMA_INVALID"],
)
def test_provider_failure_routes_to_a_human(db, exam_setup, error_code):
    """A provider that fails produces no mark and no silent success."""
    answer = _answer(db, exam_setup)
    client = FakeAIProvider({}, fail_with=error_code)

    evaluation = evaluate_answer(
        db, answer, client=client, run_quality_check=False,
        requested_by=exam_setup["teacher"].id,
    )

    assert evaluation.status == EvaluationStatus.FAILED.value
    assert evaluation.manual_review_required is True
    assert evaluation.awarded_marks == 0.0
    assert error_code in " ".join(evaluation.review_reasons)


def test_re_evaluation_supersedes_but_preserves_the_earlier_attempt(db, exam_setup):
    """Phase 8: the evaluation history is complete and immutable."""
    question = exam_setup["questions"][0]
    answer = _answer(db, exam_setup)
    first = evaluate_answer(
        db, answer,
        client=FakeAIProvider({"evaluation": evaluation_payload(question.id, awarded=6.0)}),
        run_quality_check=False, requested_by=exam_setup["teacher"].id,
    )
    first_id, first_marks = first.id, first.awarded_marks

    second = evaluate_answer(
        db, answer,
        client=FakeAIProvider({"evaluation": evaluation_payload(question.id, awarded=8.0)}),
        run_quality_check=False, requested_by=exam_setup["teacher"].id,
    )

    assert second.attempt == first.attempt + 1
    assert second.is_current is True
    superseded = db.get(Evaluation, first_id)
    assert superseded.is_current is False
    assert superseded.awarded_marks == first_marks, "history must not be rewritten"
    assert len(db.scalars(select(Evaluation)).all()) == 2
