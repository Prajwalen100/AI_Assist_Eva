"""Evaluation, scoring, review and publication.

History rule (Phase 8): evaluations are append-only. A re-evaluation inserts a
new row and marks the previous one ``superseded``; a teacher override inserts a
``teacher_override`` row rather than mutating the AI's figures. The complete
chain for any mark is therefore always reconstructable.
"""
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer,
    String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import EvaluationSource, EvaluationStatus, ReviewDecision
from app.db.types import GUID, JSONB, UTCDateTime


class Evaluation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "evaluations"
    __table_args__ = (
        CheckConstraint("awarded_marks >= 0", name="ck_evaluations_awarded_nonneg"),
        CheckConstraint(
            "awarded_marks <= maximum_marks", name="ck_evaluations_awarded_within_max"
        ),
        CheckConstraint(
            "evaluation_confidence IS NULL OR "
            "(evaluation_confidence >= 0 AND evaluation_confidence <= 1)",
            name="ck_evaluations_confidence_unit",
        ),
        UniqueConstraint(
            "student_answer_id", "attempt", "source", name="uq_evaluations_answer_attempt_source"
        ),
        Index("ix_evaluations_answer_current", "student_answer_id", "is_current"),
        Index("ix_evaluations_college_status", "college_id", "status"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_answer_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("student_answers.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("questions.id", ondelete="RESTRICT"), nullable=False
    )
    # The exact rubric version that produced this mark.
    rubric_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("marking_rubrics.id", ondelete="SET NULL")
    )
    # Set on a teacher_override / re-evaluation row.
    supersedes_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("evaluations.id", ondelete="SET NULL")
    )
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )

    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default=EvaluationSource.AI_PRIMARY.value, index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=EvaluationStatus.PENDING.value, index=True
    )
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    maximum_marks: Mapped[float] = mapped_column(Float, nullable=False)
    awarded_marks: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    strengths: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    missing_concepts: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    incorrect_concepts: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    feedback_hindi: Mapped[Optional[str]] = mapped_column(Text)
    feedback_english: Mapped[Optional[str]] = mapped_column(Text)

    evaluation_confidence: Mapped[Optional[float]] = mapped_column(Float)
    manual_review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    review_reasons: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    # Reproducibility: which model and which prompt produced this.
    model_id: Mapped[Optional[str]] = mapped_column(String(128))
    prompt_version: Mapped[Optional[str]] = mapped_column(String(32), index=True)
    rubric_version: Mapped[Optional[int]] = mapped_column(Integer)
    ocr_confidence_at_evaluation: Mapped[Optional[float]] = mapped_column(Float)
    request_id: Mapped[Optional[str]] = mapped_column(String(128))
    raw_response: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    validation_errors: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    # Level-2 outcome, when one ran.
    qc_performed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    qc_agrees: Mapped[Optional[bool]] = mapped_column(Boolean)
    qc_mark_delta: Mapped[Optional[float]] = mapped_column(Float)
    qc_notes: Mapped[Optional[str]] = mapped_column(Text)

    score_components: Mapped[List["ScoreComponent"]] = relationship(
        back_populates="evaluation", cascade="all, delete-orphan",
        order_by="ScoreComponent.sequence",
    )
    reviews: Mapped[List["EvaluationReview"]] = relationship(back_populates="evaluation")


class ScoreComponent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-criterion breakdown of one evaluation."""

    __tablename__ = "score_components"
    __table_args__ = (
        CheckConstraint("awarded_marks >= 0", name="ck_score_components_awarded_nonneg"),
        CheckConstraint(
            "awarded_marks <= maximum_marks", name="ck_score_components_within_max"
        ),
        Index("ix_score_components_eval", "evaluation_id", "sequence"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evaluation_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("evaluations.id", ondelete="CASCADE"), nullable=False
    )

    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    criterion: Mapped[str] = mapped_column(String(255), nullable=False)
    maximum_marks: Mapped[float] = mapped_column(Float, nullable=False)
    awarded_marks: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    evidence: Mapped[Optional[str]] = mapped_column(Text)
    feedback: Mapped[Optional[str]] = mapped_column(Text)
    # Teacher adjustment, kept beside the AI figure rather than replacing it.
    teacher_awarded_marks: Mapped[Optional[float]] = mapped_column(Float)

    evaluation: Mapped["Evaluation"] = relationship(back_populates="score_components")


class EvaluationReview(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Level-3: the teacher's decision on an evaluation."""

    __tablename__ = "evaluation_reviews"
    __table_args__ = (
        Index("ix_evaluation_reviews_college_decision", "college_id", "decision"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evaluation_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("evaluations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    answer_sheet_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("answer_sheets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    decision: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ReviewDecision.PENDING.value
    )
    original_marks: Mapped[Optional[float]] = mapped_column(Float)
    final_marks: Mapped[Optional[float]] = mapped_column(Float)
    comment: Mapped[Optional[str]] = mapped_column(Text)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)

    evaluation: Mapped["Evaluation"] = relationship(back_populates="reviews")
    actions: Mapped[List["ReviewAction"]] = relationship(back_populates="review")


class ReviewAction(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Immutable log of every action taken during review."""

    __tablename__ = "review_actions"
    __table_args__ = (
        Index("ix_review_actions_review_created", "evaluation_review_id", "created_at"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evaluation_review_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("evaluation_reviews.id", ondelete="CASCADE")
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    action_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    marks_before: Mapped[Optional[float]] = mapped_column(Float)
    marks_after: Mapped[Optional[float]] = mapped_column(Float)
    note: Mapped[Optional[str]] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    review: Mapped[Optional["EvaluationReview"]] = relationship(back_populates="actions")


class ResultPublication(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Gate that makes results visible to students.

    Nothing the model does can create one of these rows: publication requires a
    human ``published_by`` with ``can_publish_results``.
    """

    __tablename__ = "result_publications"
    __table_args__ = (
        UniqueConstraint("examination_id", "version", name="uq_result_pub_exam_version"),
        Index("ix_result_pub_college_active", "college_id", "is_active"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    published_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    published_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    sheets_published: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    # Frozen totals at publication time, so a later rubric change cannot alter
    # a published result retroactively.
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    revoked_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
