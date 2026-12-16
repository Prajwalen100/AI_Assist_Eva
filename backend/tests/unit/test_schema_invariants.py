"""The invariants migration 0007 declares in the database.

These run against SQLite with the production partial unique indexes applied, so
a code path that would violate them on PostgreSQL fails here instead of in a
college's deployment. SQLite supports partial indexes, which makes this
checkable without a PostgreSQL server (see docs/00-AUDIT.md).
"""
from __future__ import annotations

import pytest
from sqlalchemy import select, text

from app.db.enums import EvaluationSource, EvaluationStatus
from app.db.models import AnswerSheet, Evaluation, StudentAnswer
from app.db.session import get_engine

#: Mirrors migrations/0007_rls_policies.sql.
PARTIAL_INDEXES = (
    "CREATE UNIQUE INDEX uq_result_publications_active "
    "ON result_publications (examination_id) WHERE is_active",
    "CREATE UNIQUE INDEX uq_evaluations_current_per_answer "
    "ON evaluations (student_answer_id) WHERE is_current",
)


@pytest.fixture()
def production_indexes(db):
    with get_engine().begin() as conn:
        for statement in PARTIAL_INDEXES:
            conn.execute(text(statement))
    return db


def _answer(db, exam_setup, question):
    sheet = AnswerSheet(
        college_id=exam_setup["college"].id,
        examination_id=exam_setup["examination"].id,
        student_id=exam_setup["student"].id,
        storage_key="k", original_file_name="s.png",
        content_type="image/png", size_bytes=10,
        checksum_sha256="a" * 64, uploaded_by=exam_setup["teacher"].id,
    )
    db.add(sheet)
    db.flush()
    answer = StudentAnswer(
        college_id=sheet.college_id,
        examination_id=exam_setup["examination"].id,
        answer_sheet_id=sheet.id,
        question_id=question.id,
        ocr_text="उत्तर", ocr_status="completed", ocr_confidence=0.9,
    )
    db.add(answer)
    db.flush()
    return sheet, answer


def test_re_evaluation_keeps_exactly_one_current_evaluation(
    production_indexes, db, exam_setup
):
    """Supersede-then-insert must not transiently create two current rows."""
    from app.services.ai.evaluator import _mark_previous_superseded

    question = exam_setup["questions"][0]
    _, answer = _answer(db, exam_setup, question)

    for attempt in (1, 2, 3):
        _mark_previous_superseded(db, answer.id)
        db.add(
            Evaluation(
                college_id=answer.college_id,
                examination_id=answer.examination_id,
                student_answer_id=answer.id,
                question_id=question.id,
                attempt=attempt,
                source=EvaluationSource.AI_PRIMARY.value,
                status=EvaluationStatus.COMPLETED.value,
                is_current=True,
                maximum_marks=question.maximum_marks,
                awarded_marks=float(attempt),
            )
        )
        db.commit()

    rows = db.scalars(
        select(Evaluation).where(Evaluation.student_answer_id == answer.id)
    ).all()
    assert len(rows) == 3, "history was overwritten instead of appended"
    current = [r for r in rows if r.is_current]
    assert len(current) == 1
    assert current[0].attempt == 3
    assert {r.status for r in rows if not r.is_current} == {
        EvaluationStatus.SUPERSEDED.value
    }


def test_two_current_evaluations_are_rejected_by_the_database(
    production_indexes, db, exam_setup
):
    """Proves the index is actually enforcing, not vacuously satisfied."""
    import sqlalchemy.exc

    question = exam_setup["questions"][0]
    _, answer = _answer(db, exam_setup, question)

    for attempt in (1, 2):
        db.add(
            Evaluation(
                college_id=answer.college_id,
                examination_id=answer.examination_id,
                student_answer_id=answer.id,
                question_id=question.id,
                attempt=attempt,
                source=EvaluationSource.AI_PRIMARY.value,
                status=EvaluationStatus.COMPLETED.value,
                is_current=True,
                maximum_marks=question.maximum_marks,
                awarded_marks=5.0,
            )
        )
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        db.commit()
    db.rollback()


def test_only_one_publication_can_be_active_per_examination(
    production_indexes, db, exam_setup
):
    from app.services.exam.review_service import (
        approve_answer_sheet, publish_results, revoke_publication,
    )

    question = exam_setup["questions"][0]
    sheet, answer = _answer(db, exam_setup, question)
    for q in exam_setup["questions"]:
        if q.id == question.id:
            target = answer
        else:
            target = StudentAnswer(
                college_id=sheet.college_id,
                examination_id=sheet.examination_id,
                answer_sheet_id=sheet.id, question_id=q.id,
                ocr_text="उत्तर", ocr_status="completed", ocr_confidence=0.9,
            )
            db.add(target)
            db.flush()
        db.add(
            Evaluation(
                college_id=sheet.college_id,
                examination_id=sheet.examination_id,
                student_answer_id=target.id,
                question_id=q.id, attempt=1,
                source=EvaluationSource.AI_PRIMARY.value,
                status=EvaluationStatus.COMPLETED.value,
                is_current=True,
                maximum_marks=q.maximum_marks, awarded_marks=6.0,
            )
        )
    db.commit()

    approve_answer_sheet(db, answer_sheet=sheet, reviewer=exam_setup["teacher"])
    db.commit()
    first = publish_results(
        db, examination=exam_setup["examination"],
        publisher=exam_setup["teacher"],
    )
    db.commit()
    assert first.is_active is True

    # Revoking and re-publishing must leave exactly one active row.
    revoke_publication(
        db, publication=first, actor=exam_setup["teacher"],
        reason="Correction required",
    )
    db.commit()
    second = publish_results(
        db, examination=exam_setup["examination"],
        publisher=exam_setup["teacher"],
    )
    db.commit()

    from app.db.models import ResultPublication

    rows = db.scalars(
        select(ResultPublication).where(
            ResultPublication.examination_id == exam_setup["examination"].id
        )
    ).all()
    assert len(rows) == 2, "the revoked publication was deleted, not retained"
    assert [r.id for r in rows if r.is_active] == [second.id]
