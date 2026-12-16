"""Examination configuration: examinations, documents, questions, rubrics."""
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer,
    String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import DocumentKind, ExamStatus, QuestionType
from app.db.types import GUID, JSONB, UTCDateTime


class Examination(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "examinations"
    __table_args__ = (
        CheckConstraint("maximum_marks > 0", name="ck_examinations_max_marks_positive"),
        Index("ix_examinations_college_status", "college_id", "status"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    department_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("departments.id", ondelete="RESTRICT"), nullable=False
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    title_hindi: Mapped[Optional[str]] = mapped_column(String(255))
    description: Mapped[Optional[str]] = mapped_column(Text)
    semester: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    academic_year: Mapped[Optional[str]] = mapped_column(String(16))
    exam_date: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    duration_minutes: Mapped[Optional[int]] = mapped_column(Integer)
    maximum_marks: Mapped[float] = mapped_column(Float, nullable=False)
    passing_marks: Mapped[Optional[float]] = mapped_column(Float)
    # How many questions a student must answer when optional questions exist.
    required_question_count: Mapped[Optional[int]] = mapped_column(Integer)

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ExamStatus.DRAFT.value, index=True
    )
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    # Snapshot of the rubric set at approval time, so later rubric edits cannot
    # silently change how already-graded answers were scored.
    approved_config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    questions: Mapped[List["Question"]] = relationship(
        back_populates="examination", order_by="Question.display_order"
    )
    documents: Mapped[List["ExaminationDocument"]] = relationship(back_populates="examination")


class ExaminationDocument(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Question paper / answer key / marking scheme uploads.

    The stored file is immutable; re-uploads create a new row with an
    incremented ``version``.
    """

    __tablename__ = "examination_documents"
    __table_args__ = (
        Index("ix_exam_documents_exam_kind", "examination_id", "kind"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False
    )
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    file_name: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    page_count: Mapped[Optional[int]] = mapped_column(Integer)
    # Text pulled out of the document, used to pre-fill the question list for
    # teacher review. Never used for grading without approval.
    extracted_text: Mapped[Optional[str]] = mapped_column(Text)
    extraction_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    examination: Mapped["Examination"] = relationship(back_populates="documents")


class Question(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "questions"
    __table_args__ = (
        UniqueConstraint("examination_id", "question_number", name="uq_questions_exam_number"),
        CheckConstraint("maximum_marks >= 0", name="ck_questions_max_marks_nonneg"),
        Index("ix_questions_exam_order", "examination_id", "display_order"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False
    )
    parent_question_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("questions.id", ondelete="CASCADE"), index=True
    )

    # Human-facing label, e.g. "3", "3(a)", "5(ii)".
    question_number: Mapped[str] = mapped_column(String(32), nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    question_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=QuestionType.SHORT_ANSWER.value
    )
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    question_text_hindi: Mapped[Optional[str]] = mapped_column(Text)
    maximum_marks: Mapped[float] = mapped_column(Float, nullable=False)

    # Optional-question handling: questions sharing a group are alternatives,
    # and only ``choose_count`` of them count toward the total.
    is_optional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    option_group: Mapped[Optional[str]] = mapped_column(String(32), index=True)
    choose_count: Mapped[Optional[int]] = mapped_column(Integer)

    expected_word_count: Mapped[Optional[int]] = mapped_column(Integer)
    model_answer: Mapped[Optional[str]] = mapped_column(Text)
    expected_concepts: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    acceptable_alternatives: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Set when a teacher has confirmed the auto-extracted question text.
    is_teacher_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    examination: Mapped["Examination"] = relationship(back_populates="questions")
    rubrics: Mapped[List["MarkingRubric"]] = relationship(
        back_populates="question", order_by="MarkingRubric.version"
    )
    subquestions: Mapped[List["Question"]] = relationship(
        "Question", back_populates="parent", cascade="all, delete-orphan"
    )
    parent: Mapped[Optional["Question"]] = relationship(
        "Question", back_populates="subquestions", remote_side="Question.id"
    )


class MarkingRubric(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Versioned, teacher-approved marking rubric for one question.

    Rubrics are append-only: editing an approved rubric creates version n+1 and
    marks the previous row ``is_current = false``. Evaluations store the rubric
    version they used, so a mark can always be traced to the exact rubric text.
    """

    __tablename__ = "marking_rubrics"
    __table_args__ = (
        UniqueConstraint("question_id", "version", name="uq_rubrics_question_version"),
        Index("ix_rubrics_question_current", "question_id", "is_current"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("questions.id", ondelete="CASCADE"), nullable=False
    )

    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    total_marks: Mapped[float] = mapped_column(Float, nullable=False)
    # [{criterion, maximum_marks, expected_points[], keywords[], guidance}]
    criteria: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    negative_marking_rules: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    evaluation_guidance: Mapped[Optional[str]] = mapped_column(Text)

    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    # Content hash of criteria+guidance: the cache key for prompt caching, and
    # the tamper-evidence record for "which rubric graded this answer".
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    question: Mapped["Question"] = relationship(back_populates="rubrics")
