"""Examination, question and rubric schemas."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ORMModel


class CollegeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=255)
    code: str = Field(min_length=2, max_length=32)
    city: Optional[str] = None
    state: Optional[str] = None
    university_affiliation: Optional[str] = None
    contact_email: Optional[str] = None


class CollegeOut(ORMModel):
    id: uuid.UUID
    name: str
    code: str
    city: Optional[str] = None
    state: Optional[str] = None
    university_affiliation: Optional[str] = None
    is_active: bool
    created_at: datetime


class DepartmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=255)
    name_hindi: Optional[str] = None
    code: str = Field(min_length=1, max_length=32)


class DepartmentOut(ORMModel):
    id: uuid.UUID
    name: str
    name_hindi: Optional[str] = None
    code: str
    is_active: bool


class SubjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    name: str = Field(min_length=2, max_length=255)
    name_hindi: Optional[str] = None
    code: str = Field(min_length=1, max_length=32)
    discipline: str = "sociology"
    semester: int = Field(default=1, ge=1, le=12)

    @field_validator("discipline")
    @classmethod
    def _known_discipline(cls, v: str) -> str:
        allowed = {"sociology", "psychology"}
        if v not in allowed:
            raise ValueError(
                f"discipline must be one of {sorted(allowed)}; the platform's "
                f"evaluation guidance is calibrated for these two subjects"
            )
        return v


class SubjectOut(ORMModel):
    id: uuid.UUID
    department_id: uuid.UUID
    name: str
    name_hindi: Optional[str] = None
    code: str
    discipline: str
    semester: int
    is_active: bool


class StudentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    roll_number: str = Field(min_length=1, max_length=64)
    enrollment_number: Optional[str] = None
    full_name: str = Field(min_length=1, max_length=255)
    full_name_hindi: Optional[str] = None
    semester: int = Field(default=1, ge=1, le=12)
    admission_year: Optional[int] = None


class StudentOut(ORMModel):
    id: uuid.UUID
    department_id: uuid.UUID
    roll_number: str
    enrollment_number: Optional[str] = None
    full_name: str
    full_name_hindi: Optional[str] = None
    semester: int
    is_active: bool


class CriterionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    criterion: str = Field(min_length=1, max_length=255)
    maximum_marks: float = Field(ge=0)
    expected_points: List[str] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    guidance: str = ""


class QuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_number: str = Field(min_length=1, max_length=32)
    question_text: str = Field(min_length=1)
    question_text_hindi: Optional[str] = None
    maximum_marks: float = Field(ge=0)
    question_type: str = "short_answer"
    display_order: Optional[int] = None
    parent_question_number: Optional[str] = None
    is_optional: bool = False
    option_group: Optional[str] = None
    choose_count: Optional[int] = Field(default=None, ge=1)
    expected_word_count: Optional[int] = Field(default=None, ge=0)
    model_answer: Optional[str] = None
    expected_concepts: List[str] = Field(default_factory=list)
    acceptable_alternatives: List[str] = Field(default_factory=list)


class RubricOut(ORMModel):
    id: uuid.UUID
    question_id: uuid.UUID
    version: int
    is_current: bool
    total_marks: float
    criteria: List[Dict[str, Any]]
    evaluation_guidance: Optional[str] = None
    approved_by: Optional[uuid.UUID] = None
    approved_at: Optional[datetime] = None
    content_hash: str


class QuestionOut(ORMModel):
    id: uuid.UUID
    question_number: str
    display_order: int
    question_type: str
    question_text: str
    question_text_hindi: Optional[str] = None
    maximum_marks: float
    is_optional: bool
    option_group: Optional[str] = None
    choose_count: Optional[int] = None
    expected_word_count: Optional[int] = None
    model_answer: Optional[str] = None
    expected_concepts: List[Any] = Field(default_factory=list)
    acceptable_alternatives: List[Any] = Field(default_factory=list)
    is_teacher_verified: bool
    parent_question_id: Optional[uuid.UUID] = None
    current_rubric: Optional[RubricOut] = None


class ExaminationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    subject_id: uuid.UUID
    title: str = Field(min_length=2, max_length=255)
    title_hindi: Optional[str] = None
    description: Optional[str] = None
    semester: int = Field(default=1, ge=1, le=12)
    academic_year: Optional[str] = None
    exam_date: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, ge=1)
    maximum_marks: float = Field(gt=0)
    passing_marks: Optional[float] = Field(default=None, ge=0)
    required_question_count: Optional[int] = Field(default=None, ge=1)


class ExaminationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = None
    title_hindi: Optional[str] = None
    description: Optional[str] = None
    exam_date: Optional[datetime] = None
    duration_minutes: Optional[int] = None
    maximum_marks: Optional[float] = Field(default=None, gt=0)
    passing_marks: Optional[float] = None


class DocumentOut(ORMModel):
    id: uuid.UUID
    kind: str
    version: int
    file_name: str
    content_type: str
    size_bytes: int
    page_count: Optional[int] = None
    checksum_sha256: str
    created_at: datetime
    has_text_layer: bool = False


class ExaminationOut(ORMModel):
    id: uuid.UUID
    college_id: uuid.UUID
    department_id: uuid.UUID
    subject_id: uuid.UUID
    title: str
    title_hindi: Optional[str] = None
    description: Optional[str] = None
    semester: int
    academic_year: Optional[str] = None
    exam_date: Optional[datetime] = None
    duration_minutes: Optional[int] = None
    maximum_marks: float
    passing_marks: Optional[float] = None
    status: str
    approved_at: Optional[datetime] = None
    created_at: datetime


class ExaminationDetail(ExaminationOut):
    subject_name: Optional[str] = None
    subject_discipline: Optional[str] = None
    department_name: Optional[str] = None
    questions: List[QuestionOut] = Field(default_factory=list)
    documents: List[DocumentOut] = Field(default_factory=list)
    readiness: Dict[str, Any] = Field(default_factory=dict)
    answer_sheet_count: int = 0
    results_published: bool = False


class RubricsIn(BaseModel):
    """Bulk rubric configuration for an examination."""

    model_config = ConfigDict(extra="forbid")

    rubrics: List["RubricItemIn"]
    approve: bool = True


class RubricItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: uuid.UUID
    criteria: List[CriterionIn]
    evaluation_guidance: Optional[str] = None
    negative_marking_rules: Dict[str, Any] = Field(default_factory=dict)


class QuestionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: List[QuestionIn]
    #: Set when a teacher has reviewed the list (Phase 3 step 10-11).
    mark_verified: bool = False


RubricsIn.model_rebuild()
