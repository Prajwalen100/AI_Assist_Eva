"""The learning loop.

This is the part most able to go quietly wrong: it changes what the model is
told, on every future paper, based on data nobody looks at directly. So the
tests pin the properties that matter — it stays silent until it has evidence,
it reports the direction of the bias correctly, it quotes real corrections,
and its self-measurement is honest about no improvement.
"""
from __future__ import annotations

import itertools
import uuid

import pytest

from app.db.enums import EvaluationSource, EvaluationStatus
from app.db.models import AnswerSheet, Evaluation, Question, StudentAnswer
from app.db.enums import SheetStatus
from app.services.quick.calibration import (
    MIN_CORRECTIONS, accuracy_trend, build_calibration_note,
    calibration_status, recent_corrections,
)


_counter = itertools.count(100)


def _correction(db, exam_setup, *, ai: float, teacher: float, maximum=10.0,
                answer="समाजीकरण वह प्रक्रिया है", question_text="Define it."):
    """One (AI proposed, teacher corrected) pair, as the app records them.

    Each gets its own question number: the schema requires them unique per
    examination, which is correct - two questions numbered 1 is a paper
    nobody could mark.
    """
    college = exam_setup["college"]
    exam = exam_setup["examination"]
    number = str(next(_counter))

    sheet = AnswerSheet(
        college_id=college.id, examination_id=exam.id,
        student_id=exam_setup["student"].id, uploaded_by=exam_setup["teacher"].id,
        status=SheetStatus.EVALUATED.value, original_file_name="s.png",
        storage_key=f"k/{uuid.uuid4()}", content_type="image/png",
        size_bytes=10, checksum_sha256=uuid.uuid4().hex * 2, page_count=1,
        # One sheet per (examination, student, attempt) - also a correct
        # constraint, so each fixture row is its own attempt.
        attempt_number=int(number),
    )
    question = Question(
        college_id=college.id, examination_id=exam.id,
        question_number=number, display_order=0,
        question_type="short_answer",
        question_text=question_text, maximum_marks=maximum,
        is_teacher_verified=True,
    )
    db.add_all([sheet, question])
    db.flush()

    student_answer = StudentAnswer(
        college_id=college.id, examination_id=exam.id,
        answer_sheet_id=sheet.id, question_id=question.id,
        ocr_text=answer, ocr_status="completed", is_attempted=True,
    )
    db.add(student_answer)
    db.flush()

    proposal = Evaluation(
        college_id=college.id, examination_id=exam.id,
        student_answer_id=student_answer.id, question_id=question.id,
        attempt=1, source=EvaluationSource.AI_PRIMARY.value,
        status=EvaluationStatus.SUPERSEDED.value, is_current=False,
        maximum_marks=maximum, awarded_marks=ai, model_id="deepseek-v4-pro",
    )
    db.add(proposal)
    db.flush()

    override = Evaluation(
        college_id=college.id, examination_id=exam.id,
        student_answer_id=student_answer.id, question_id=question.id,
        attempt=2, source=EvaluationSource.TEACHER_OVERRIDE.value,
        status=EvaluationStatus.COMPLETED.value, is_current=True,
        maximum_marks=maximum, awarded_marks=teacher,
        supersedes_id=proposal.id,
    )
    db.add(override)
    db.flush()
    return override


def test_it_says_nothing_until_it_has_evidence(db, exam_setup):
    """Two corrections are noise. Feeding them back teaches coincidence."""
    _correction(db, exam_setup, ai=8, teacher=5)
    _correction(db, exam_setup, ai=7, teacher=6)

    assert build_calibration_note(db, exam_setup["college"].id) is None

    status = calibration_status(db, exam_setup["college"].id)
    assert status["active"] is False
    assert status["needed"] == MIN_CORRECTIONS - 2


def test_a_generous_ai_is_told_it_is_generous(db, exam_setup):
    for _ in range(MIN_CORRECTIONS):
        _correction(db, exam_setup, ai=9, teacher=6)

    note = build_calibration_note(db, exam_setup["college"].id)

    assert note is not None
    assert "MORE GENEROUS" in note
    assert "3" in note, "the size of the gap must be stated, not just its sign"


def test_a_harsh_ai_is_told_it_is_harsh(db, exam_setup):
    for _ in range(MIN_CORRECTIONS):
        _correction(db, exam_setup, ai=4, teacher=7)

    note = build_calibration_note(db, exam_setup["college"].id)

    assert note is not None and "HARSHER" in note


def test_an_accurate_ai_is_not_pushed_off_course(db, exam_setup):
    """Corrections that cancel out must not become a spurious instruction."""
    for _ in range(MIN_CORRECTIONS // 2 + 1):
        _correction(db, exam_setup, ai=8, teacher=7)
        _correction(db, exam_setup, ai=6, teacher=7)

    note = build_calibration_note(db, exam_setup["college"].id)

    assert note is not None
    assert "matches this examiner closely" in note
    assert "GENEROUS" not in note and "HARSHER" not in note


def test_the_note_quotes_real_corrections(db, exam_setup):
    """A bias number alone cannot convey a standard; examples can."""
    for _ in range(MIN_CORRECTIONS):
        _correction(
            db, exam_setup, ai=9, teacher=4,
            question_text="Explain social stratification.",
            answer="स्तरीकरण समाज का विभाजन है",
        )

    note = build_calibration_note(db, exam_setup["college"].id)

    assert "Explain social stratification." in note
    assert "स्तरीकरण समाज का विभाजन है" in note
    assert "You gave 9; they gave 4." in note


def test_rounding_is_not_a_correction(db, exam_setup):
    """0.25 of a mark is not an examiner disagreeing."""
    for _ in range(MIN_CORRECTIONS + 2):
        _correction(db, exam_setup, ai=7.0, teacher=7.25)

    assert recent_corrections(db, exam_setup["college"].id) == []
    assert build_calibration_note(db, exam_setup["college"].id) is None


def test_corrections_do_not_leak_between_colleges(db, exam_setup):
    """One college's marking standard is not another's."""
    from tests.conftest import make_college

    for _ in range(MIN_CORRECTIONS):
        _correction(db, exam_setup, ai=9, teacher=3)
    other = make_college(db, name="Elsewhere", code="ELSE")
    db.flush()

    assert build_calibration_note(db, other.id) is None


def test_the_trend_admits_when_nothing_improved(db, exam_setup):
    """A loop that only ever reports success is not a measurement."""
    corrections = []
    for _ in range(MIN_CORRECTIONS * 2 + 2):
        _correction(db, exam_setup, ai=9, teacher=4)   # a constant gap
    corrections = recent_corrections(db, exam_setup["college"].id)

    trend = accuracy_trend(corrections)

    assert trend["measurable"] is True
    assert trend["improved"] is False
    assert "No clear change" in trend["note"]


def test_the_trend_reports_a_real_improvement(db, exam_setup):
    """Older corrections large, newer ones small -> the gap is closing."""
    for _ in range(MIN_CORRECTIONS + 1):      # older: way off
        _correction(db, exam_setup, ai=10, teacher=2)
    for _ in range(MIN_CORRECTIONS + 1):      # newer: nearly right
        _correction(db, exam_setup, ai=7, teacher=6.5)

    trend = accuracy_trend(recent_corrections(db, exam_setup["college"].id))

    assert trend["measurable"] is True
    assert trend["improved"] is True
    assert trend["error_now_per_10"] < trend["error_before_per_10"]


def test_marks_out_of_different_totals_are_comparable(db, exam_setup):
    """2 marks lost out of 5 is a bigger error than 2 out of 20."""
    for _ in range(MIN_CORRECTIONS):
        _correction(db, exam_setup, ai=4, teacher=2, maximum=5.0)

    status = calibration_status(db, exam_setup["college"].id)

    # 2/5 generous == 4 marks per 10, not 2.
    assert status["bias_per_10"] == pytest.approx(4.0, abs=0.01)
