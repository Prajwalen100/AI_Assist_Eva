"""Answer sheets, pages, segmented answers and page evidence.

Immutability rule (Phase 4): the uploaded scan and the raw OCR output are never
overwritten. Teacher corrections are stored in separate columns alongside the
originals, and ``answer_pages.storage_key`` always points at the untouched
original upload.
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
from app.db.enums import OCRStatus, SheetStatus
from app.db.types import GUID, JSONB, UTCDateTime


class AnswerSheet(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "answer_sheets"
    __table_args__ = (
        # One active submission per student per examination. Duplicate uploads
        # are rejected at the database level, not just in application code.
        UniqueConstraint(
            "examination_id", "student_id", "attempt_number",
            name="uq_answer_sheets_exam_student_attempt",
        ),
        Index("ix_answer_sheets_exam_status", "examination_id", "status"),
        Index("ix_answer_sheets_college_status", "college_id", "status"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("students.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=SheetStatus.UPLOADED.value, index=True
    )
    original_file_name: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # Duplicate detection: identical bytes re-submitted for the same exam are
    # rejected even if the filename differs.
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    batch_id: Mapped[Optional[uuid.UUID]] = mapped_column(GUID(), index=True)
    total_awarded_marks: Mapped[Optional[float]] = mapped_column(Float)
    processing_error: Mapped[Optional[str]] = mapped_column(Text)
    progress: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    teacher_remarks: Mapped[Optional[str]] = mapped_column(Text)

    pages: Mapped[List["AnswerPage"]] = relationship(
        back_populates="answer_sheet", order_by="AnswerPage.page_number",
        cascade="all, delete-orphan",
    )
    answers: Mapped[List["StudentAnswer"]] = relationship(
        back_populates="answer_sheet", cascade="all, delete-orphan"
    )


class AnswerPage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One rasterised page of a submission.

    ``storage_key`` is the original page image and is never rewritten.
    ``preprocessed_storage_key`` holds the deskewed/denoised derivative used for
    OCR, so a teacher always reviews against the untouched scan.
    """

    __tablename__ = "answer_pages"
    __table_args__ = (
        UniqueConstraint("answer_sheet_id", "page_number", name="uq_answer_pages_sheet_page"),
        CheckConstraint("page_number > 0", name="ck_answer_pages_page_positive"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    answer_sheet_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("answer_sheets.id", ondelete="CASCADE"), nullable=False, index=True
    )

    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    preprocessed_storage_key: Mapped[Optional[str]] = mapped_column(String(1024))
    width: Mapped[Optional[int]] = mapped_column(Integer)
    height: Mapped[Optional[int]] = mapped_column(Integer)
    rotation_applied: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    preprocessing_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    ocr_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=OCRStatus.PENDING.value, index=True
    )
    ocr_provider: Mapped[Optional[str]] = mapped_column(String(64))
    ocr_model: Mapped[Optional[str]] = mapped_column(String(128))
    ocr_raw_text: Mapped[Optional[str]] = mapped_column(Text)
    ocr_confidence: Mapped[Optional[float]] = mapped_column(Float)
    # [{id, text, confidence, bbox:{x,y,w,h}, kind}] - region coordinates are
    # preserved so the review UI can scroll the scan to the cited evidence.
    ocr_regions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    ocr_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    ocr_error: Mapped[Optional[str]] = mapped_column(Text)

    answer_sheet: Mapped["AnswerSheet"] = relationship(back_populates="pages")


class StudentAnswer(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One student's answer to one question, assembled from page regions."""

    __tablename__ = "student_answers"
    __table_args__ = (
        UniqueConstraint("answer_sheet_id", "question_id", name="uq_student_answers_sheet_q"),
        Index("ix_student_answers_college_exam", "college_id", "examination_id"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False
    )
    answer_sheet_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("answer_sheets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("questions.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    # Raw machine output - never edited.
    ocr_text: Mapped[Optional[str]] = mapped_column(Text)
    ocr_confidence: Mapped[Optional[float]] = mapped_column(Float)
    ocr_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=OCRStatus.PENDING.value, index=True
    )
    # Teacher-supplied transcription. When present this is what gets evaluated.
    corrected_text: Mapped[Optional[str]] = mapped_column(Text)
    corrected_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    corrected_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    correction_note: Mapped[Optional[str]] = mapped_column(Text)

    is_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_illegible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # True when a human has confirmed the text maps to the right question.
    mapping_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mapping_confidence: Mapped[Optional[float]] = mapped_column(Float)
    word_count: Mapped[Optional[int]] = mapped_column(Integer)
    # Set for optional questions the student chose not to count.
    counts_toward_total: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    answer_sheet: Mapped["AnswerSheet"] = relationship(back_populates="answers")
    evidence: Mapped[List["AnswerEvidence"]] = relationship(
        back_populates="student_answer", cascade="all, delete-orphan"
    )

    @property
    def effective_text(self) -> Optional[str]:
        """The text an evaluation should use: human correction wins."""
        if self.corrected_text is not None and self.corrected_text.strip():
            return self.corrected_text
        return self.ocr_text


class AnswerEvidence(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Link from an answer back to the exact page region it came from.

    This is what makes "click the evidence, jump to the scan" possible.
    """

    __tablename__ = "answer_evidence"
    __table_args__ = (
        Index("ix_answer_evidence_answer", "student_answer_id", "sequence"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_answer_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("student_answers.id", ondelete="CASCADE"), nullable=False
    )
    answer_page_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("answer_pages.id", ondelete="CASCADE"), nullable=False, index=True
    )

    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    region_id: Mapped[Optional[str]] = mapped_column(String(64))
    text_snippet: Mapped[Optional[str]] = mapped_column(Text)
    # Normalised 0-1 coordinates so the frontend is resolution independent.
    bbox_x: Mapped[Optional[float]] = mapped_column(Float)
    bbox_y: Mapped[Optional[float]] = mapped_column(Float)
    bbox_width: Mapped[Optional[float]] = mapped_column(Float)
    bbox_height: Mapped[Optional[float]] = mapped_column(Float)
    confidence: Mapped[Optional[float]] = mapped_column(Float)

    student_answer: Mapped["StudentAnswer"] = relationship(back_populates="evidence")
