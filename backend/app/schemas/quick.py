"""Schemas for simple mode.

Model output is validated here before it becomes a mark, for the same reason
it is in the full workflow: a well-formed number is not a correct one. The
checks are tighter here, because simple mode has no teacher-authored rubric
to re-validate against - these schemas and the clamps in the service are the
whole of the arithmetic defence.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Marks are awarded in halves; tolerate float noise, nothing more.
MARK_EPSILON = 0.011


# ----------------------------------------------------------------- extraction

#: Prefixes a model may put in front of a question number. The UI already
#: renders "Q", so "Q1" coming back produces "QQ1" on screen.
_NUMBER_PREFIXES = ("question", "प्रश्न", "प्र.", "ques", "q.", "q")


def _bare_number(value: str) -> str:
    """"Q1", "Question 1.", "प्रश्न 1" -> "1". "1(a)" keeps its part."""
    cleaned = value.strip()
    lowered = cleaned.lower()
    for prefix in _NUMBER_PREFIXES:
        if lowered.startswith(prefix):
            cleaned = cleaned[len(prefix):].lstrip(" .:-)")
            break
    cleaned = cleaned.rstrip(" .:")
    # Never return nothing: a numberless question cannot be paired with its
    # answer, so the original is better than an empty string.
    return cleaned or value.strip()


class ExtractedQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: str = Field(min_length=1, max_length=16)
    text: str = Field(min_length=1, max_length=4000)
    #: None when the paper shows no allocation. The service fills a default
    #: rather than letting the model invent one.
    maximum_marks: Optional[float] = Field(default=None, ge=0, le=200)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _strip_prefix(self) -> "ExtractedQuestion":
        self.number = _bare_number(self.number)
        return self


#: What the writer used. "mixed" is normal, not a problem: a Hindi answer
#: carrying English technical terms is correct subject vocabulary.
LANGUAGES = {"hindi", "english", "mixed", "unknown"}


class ExtractedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: None when the script shows no recoverable number. Such answers are
    #: surfaced to the teacher unpaired rather than guessed into a slot.
    question_number: Optional[str] = Field(default=None, max_length=16)
    text: str = Field(default="", max_length=20000)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    is_illegible: bool = False
    language: str = Field(default="unknown")

    @model_validator(mode="after")
    def _normalise(self) -> "ExtractedAnswer":
        # Must match the question's normalisation exactly: "Q1" against "1"
        # would leave the answer unpaired and the question unmarked.
        if self.question_number:
            self.question_number = _bare_number(self.question_number)
        return self

    @model_validator(mode="after")
    def _known_language(self) -> "ExtractedAnswer":
        if self.language not in LANGUAGES:
            # An unrecognised label is not worth failing a transcription
            # over; the feedback simply shows both languages.
            self.language = "unknown"
        return self


class ExtractionResponse(BaseModel):
    """What the model returns after reading an uploaded document."""

    model_config = ConfigDict(extra="forbid")

    questions: List[ExtractedQuestion] = Field(default_factory=list, max_length=100)
    answers: List[ExtractedAnswer] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=2000)


# -------------------------------------------------------------------- grading

class GradedPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    point: str = Field(min_length=1, max_length=500)
    credited: bool
    #: Verbatim span from the answer. Required when credited - a point marked
    #: correct with nothing to show for it is the failure mode this exists to
    #: catch.
    evidence: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _credited_points_cite_evidence(self) -> "GradedPoint":
        if self.credited and not self.evidence.strip():
            raise ValueError(
                f"point {self.point!r} was credited with no evidence quoted"
            )
        return self


class GradeResponse(BaseModel):
    """The exact JSON contract for marking one answer without a rubric."""

    model_config = ConfigDict(extra="forbid")

    question_number: str = Field(min_length=1, max_length=16)
    verdict: str
    awarded_marks: float = Field(ge=0)
    maximum_marks: float = Field(ge=0)
    points: List[GradedPoint] = Field(default_factory=list, max_length=20)
    missing: List[str] = Field(default_factory=list, max_length=20)
    feedback_hindi: str = Field(default="", max_length=3000)
    feedback_english: str = Field(default="", max_length=3000)
    confidence: float = Field(ge=0.0, le=1.0)
    needs_teacher_review: bool = False
    review_reason: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _coherent(self) -> "GradeResponse":
        if self.verdict not in {"correct", "partial", "incorrect", "unanswered"}:
            raise ValueError(
                f"verdict must be correct/partial/incorrect/unanswered, "
                f"got {self.verdict!r}"
            )
        if self.awarded_marks > self.maximum_marks + MARK_EPSILON:
            raise ValueError(
                f"awarded {self.awarded_marks} exceeds maximum "
                f"{self.maximum_marks}"
            )
        if self.verdict == "unanswered" and self.awarded_marks > MARK_EPSILON:
            raise ValueError("an unanswered question cannot score marks")
        if self.verdict == "correct" and self.awarded_marks <= 0:
            raise ValueError("a correct answer cannot score zero")
        if self.needs_teacher_review and not self.review_reason.strip():
            raise ValueError("needs_teacher_review is set but no reason given")
        return self
