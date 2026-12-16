"""Strict schema for the model's evaluation output (Phase 7).

Two layers of defence, because model-generated JSON is never trusted:

1. **Shape** - Pydantic enforces types, ranges and required fields.
2. **Arithmetic** - :func:`validate_evaluation` re-checks the numbers against
   the rubric the request actually used: criterion names, per-criterion caps,
   the sum, and the declared total. A model that returns well-formed JSON with
   inconsistent marks is rejected here, not stored.

A rejected response never becomes a mark. It is recorded with its validation
errors and the answer is routed to manual review.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Tolerance for floating-point mark comparison (marks are awarded in halves).
MARK_EPSILON = 0.011


class CriterionScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    criterion: str = Field(min_length=1, max_length=255)
    maximum_marks: float = Field(ge=0)
    awarded_marks: float = Field(ge=0)
    evidence: str = Field(
        default="",
        max_length=4000,
        description="Verbatim span from the student's answer supporting the award.",
    )
    feedback: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _within_max(self) -> "CriterionScore":
        if self.awarded_marks > self.maximum_marks + MARK_EPSILON:
            raise ValueError(
                f"criterion {self.criterion!r}: awarded {self.awarded_marks} "
                f"exceeds maximum {self.maximum_marks}"
            )
        return self


class EvaluationResponse(BaseModel):
    """The exact JSON contract the evaluation model is required to return."""

    model_config = ConfigDict(extra="forbid")

    question_id: str
    maximum_marks: float = Field(ge=0)
    awarded_marks: float = Field(ge=0)
    criterion_scores: List[CriterionScore] = Field(min_length=1)
    strengths: List[str] = Field(default_factory=list, max_length=20)
    missing_concepts: List[str] = Field(default_factory=list, max_length=20)
    incorrect_concepts: List[str] = Field(default_factory=list, max_length=20)
    feedback_hindi: str = Field(default="", max_length=4000)
    feedback_english: str = Field(default="", max_length=4000)
    evaluation_confidence: float = Field(ge=0.0, le=1.0)
    manual_review_required: bool = False
    review_reasons: List[str] = Field(default_factory=list, max_length=20)

    @field_validator("question_id")
    @classmethod
    def _uuid_shaped(cls, v: str) -> str:
        try:
            uuid.UUID(v)
        except (ValueError, AttributeError) as exc:
            raise ValueError("question_id must be a UUID") from exc
        return v

    @model_validator(mode="after")
    def _totals_consistent(self) -> "EvaluationResponse":
        if self.awarded_marks > self.maximum_marks + MARK_EPSILON:
            raise ValueError(
                f"awarded_marks {self.awarded_marks} exceeds maximum_marks "
                f"{self.maximum_marks}"
            )
        criterion_sum = sum(c.awarded_marks for c in self.criterion_scores)
        if abs(criterion_sum - self.awarded_marks) > MARK_EPSILON:
            raise ValueError(
                f"criterion marks sum to {criterion_sum} but awarded_marks is "
                f"{self.awarded_marks}"
            )
        return self


class QualityCheckResponse(BaseModel):
    """Level-2 independent check output (Phase 8)."""

    model_config = ConfigDict(extra="forbid")

    question_id: str
    rubric_followed: bool
    marks_supported_by_evidence: bool
    overlooked_valid_concepts: List[str] = Field(default_factory=list, max_length=20)
    scoring_internally_consistent: bool
    #: What this reviewer would award. Deliberately *not* averaged with the
    #: primary score (Phase 8); a material gap flags the answer for a human.
    suggested_marks: float = Field(ge=0)
    disagreement_reason: str = Field(default="", max_length=2000)
    recommend_manual_review: bool = False
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("question_id")
    @classmethod
    def _uuid_shaped(cls, v: str) -> str:
        try:
            uuid.UUID(v)
        except (ValueError, AttributeError) as exc:
            raise ValueError("question_id must be a UUID") from exc
        return v


class ExtractedQuestion(BaseModel):
    """One question pulled from an uploaded question paper, for teacher review."""

    model_config = ConfigDict(extra="forbid")

    question_number: str = Field(min_length=1, max_length=32)
    question_text: str = Field(min_length=1)
    question_text_hindi: str = Field(default="")
    maximum_marks: float = Field(ge=0)
    question_type: str = "short_answer"
    is_optional: bool = False
    option_group: str = ""
    suggested_criteria: List[Dict[str, Any]] = Field(default_factory=list)


class ExtractedQuestionPaper(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: List[ExtractedQuestion] = Field(default_factory=list)
    detected_total_marks: float = 0.0
    extraction_notes: str = ""
    extraction_confidence: float = Field(default=0.5, ge=0.0, le=1.0)


# --------------------------------------------------------------------------
# Arithmetic / rubric-conformance validation
# --------------------------------------------------------------------------

class EvaluationValidationResult(BaseModel):
    is_valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    #: Set when a recoverable inconsistency was corrected (e.g. a total clamped
    #: to the rubric maximum). Recorded so a human can see it happened.
    corrections: List[str] = Field(default_factory=list)


def validate_evaluation(
    response: EvaluationResponse,
    *,
    expected_question_id: uuid.UUID,
    rubric_criteria: List[Dict[str, Any]],
    question_maximum_marks: float,
) -> EvaluationValidationResult:
    """Re-validate a parsed response against the rubric that was sent.

    Pydantic has already guaranteed internal consistency. This function checks
    the response against *external* truth, which Pydantic cannot see.
    """
    errors: List[str] = []
    warnings: List[str] = []
    corrections: List[str] = []

    if response.question_id != str(expected_question_id):
        errors.append(
            f"question_id mismatch: model returned {response.question_id}, "
            f"expected {expected_question_id}"
        )

    if abs(response.maximum_marks - question_maximum_marks) > MARK_EPSILON:
        errors.append(
            f"maximum_marks mismatch: model returned {response.maximum_marks}, "
            f"question is worth {question_maximum_marks}"
        )

    if response.awarded_marks > question_maximum_marks + MARK_EPSILON:
        errors.append(
            f"awarded_marks {response.awarded_marks} exceeds the question "
            f"maximum of {question_maximum_marks}"
        )

    expected = {str(c.get("criterion", "")).strip(): c for c in rubric_criteria}
    returned = {c.criterion.strip(): c for c in response.criterion_scores}

    missing = [name for name in expected if name not in returned]
    if missing:
        errors.append(f"rubric criteria not addressed: {', '.join(sorted(missing))}")

    unknown = [name for name in returned if name not in expected]
    if unknown:
        errors.append(
            f"response invented criteria not in the rubric: {', '.join(sorted(unknown))}"
        )

    for name, crit in expected.items():
        got = returned.get(name)
        if got is None:
            continue
        rubric_max = float(crit.get("maximum_marks", 0))
        if abs(got.maximum_marks - rubric_max) > MARK_EPSILON:
            errors.append(
                f"criterion {name!r}: model used maximum {got.maximum_marks}, "
                f"rubric says {rubric_max}"
            )
        if got.awarded_marks > rubric_max + MARK_EPSILON:
            errors.append(
                f"criterion {name!r}: awarded {got.awarded_marks} exceeds "
                f"rubric maximum {rubric_max}"
            )
        if got.awarded_marks > 0 and not got.evidence.strip():
            warnings.append(
                f"criterion {name!r}: marks awarded with no cited evidence"
            )

    rubric_total = sum(float(c.get("maximum_marks", 0)) for c in rubric_criteria)
    if rubric_criteria and abs(rubric_total - question_maximum_marks) > MARK_EPSILON:
        warnings.append(
            f"rubric criteria total {rubric_total} does not match question "
            f"maximum {question_maximum_marks} (rubric configuration issue)"
        )

    if response.manual_review_required and not response.review_reasons:
        warnings.append("manual_review_required is set but no reason was given")

    return EvaluationValidationResult(
        is_valid=not errors, errors=errors, warnings=warnings, corrections=corrections
    )
