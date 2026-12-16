"""Answer segmentation: split a transcript into per-question answers.

This is Phase 4 steps 9 and 12 - identifying question numbers and mapping each
block of writing to the right question. It is the step most likely to go wrong
on a real script (students renumber, skip, write "अथवा", or answer out of
order), so every mapping carries a confidence and anything doubtful is handed
to a human rather than guessed at.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.core.logging import get_logger
from app.services.ocr.base import OCRRegion, RegionKind

logger = get_logger(__name__)

#: Devanagari digits -> ASCII. Students mix both freely.
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

#: Words that introduce a question number in a Hindi answer script.
_QUESTION_WORDS = r"(?:प्रश्न|प्र\.?|उत्तर|उ\.?|Q(?:uestion)?|Ans(?:wer)?)"

#: "1.", "1)", "3(a)", "प्रश्न 2", "उत्तर 5(ii)", "१२."
_QUESTION_PATTERNS = (
    re.compile(
        rf"^\s*{_QUESTION_WORDS}\s*[-:.]?\s*"
        r"(?P<num>\d{1,2})\s*"
        r"(?:\(\s*(?P<sub>[a-zA-Zअ-हivx]{1,3})\s*\))?"
        r"\s*[).:\-]?\s*",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?P<num>\d{1,2})\s*"
        r"(?:\(\s*(?P<sub>[a-zA-Zअ-हivx]{1,3})\s*\))?"
        r"\s*[).:\-]\s+",
    ),
    re.compile(
        r"^\s*(?P<num>\d{1,2})\s*"
        r"\(\s*(?P<sub>[a-zA-Zअ-हivx]{1,3})\s*\)\s*",
    ),
)

#: "अथवा" / "OR" marks an alternative in an optional-question pair.
_ALTERNATIVE_MARKER = re.compile(r"^\s*(?:अथवा|या|OR)\s*$", re.IGNORECASE)


@dataclass
class SegmentedAnswer:
    """One question's worth of writing, with where it came from."""

    question_number: str
    text: str
    confidence: float
    #: Region ids and page numbers backing this answer, for the evidence links.
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    is_illegible: bool = False
    notes: List[str] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return len([w for w in self.text.split() if w.strip()])


@dataclass
class SegmentationResult:
    answers: List[SegmentedAnswer] = field(default_factory=list)
    #: Text that could not be attributed to any question.
    unmapped_text: str = ""
    unmapped_evidence: List[Dict[str, Any]] = field(default_factory=list)
    #: Question numbers the paper expects but no answer was found for.
    missing_question_numbers: List[str] = field(default_factory=list)
    #: Numbers found on the script that are not in the paper.
    unexpected_question_numbers: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def requires_human_mapping(self) -> bool:
        """Whether a teacher must confirm the mapping before evaluation."""
        return bool(
            self.unmapped_text.strip()
            or self.unexpected_question_numbers
            or any(a.confidence < 0.65 for a in self.answers)
        )


def normalize_question_number(raw: str, sub: Optional[str] = None) -> str:
    """Canonical label: ``3`` or ``3(a)``."""
    number = raw.translate(_DEVANAGARI_DIGITS).strip().lstrip("0") or "0"
    if sub:
        sub_norm = sub.translate(_DEVANAGARI_DIGITS).strip().lower()
        return f"{number}({sub_norm})"
    return number


def parse_question_marker(text: str) -> Optional[Tuple[str, int]]:
    """Detect a question marker at the start of a line.

    Returns ``(canonical_number, characters_consumed)``, or ``None``.
    """
    if not text:
        return None
    candidate = unicodedata.normalize("NFC", text.translate(_DEVANAGARI_DIGITS))
    for pattern in _QUESTION_PATTERNS:
        match = pattern.match(candidate)
        if match:
            number = normalize_question_number(match.group("num"), match.groupdict().get("sub"))
            # Guard against a year or a quantity that happens to start a line.
            if int(match.group("num")) > 50:
                continue
            return number, match.end()
    return None


def classify_margin_labels(
    body_boxes: Sequence[Dict[str, Any]],
    margin_boxes: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Keep only margin boxes that sit left of the body text column.

    The margin strip is scanned generously so no label is missed, which means
    it also catches the first glyph of each body line. Rather than hardcode a
    pixel cut-off, compare against the body column's own left edge: a question
    number is, by construction, outdented from it.
    """
    if not body_boxes:
        return list(margin_boxes)
    lefts = sorted(b["x"] for b in body_boxes)
    # Median left edge is robust to a stray wide box.
    body_left = lefts[len(lefts) // 2]
    threshold = body_left - max(int(0.25 * body_left), 12)
    return [m for m in margin_boxes if m["x"] <= threshold]


def segment_answers(
    regions: Sequence[OCRRegion],
    *,
    expected_question_numbers: Optional[Sequence[str]] = None,
    page_number: int = 1,
    min_answer_chars: int = 2,
) -> SegmentationResult:
    """Group recognised regions into per-question answers.

    Regions are expected in reading order. Each region that opens with a
    question marker starts a new answer; everything after it accumulates into
    that answer until the next marker.
    """
    result = SegmentationResult()
    expected = [normalize_question_number(q) if q.isdigit() else q
                for q in (expected_question_numbers or [])]

    current_number: Optional[str] = None
    current_parts: List[str] = []
    current_evidence: List[Dict[str, Any]] = []
    current_confidences: List[float] = []
    current_illegible = False
    seen_order: List[str] = []
    pending_alternative = False

    def _flush() -> None:
        nonlocal current_number, current_parts, current_evidence
        nonlocal current_confidences, current_illegible
        if current_number is None:
            return
        text = "\n".join(p for p in current_parts if p.strip()).strip()
        if len(text) < min_answer_chars and not current_illegible:
            result.warnings.append(
                f"question {current_number}: marker found but almost no text followed"
            )
        base = (
            sum(current_confidences) / len(current_confidences)
            if current_confidences else 0.0
        )
        # A number that the paper does not contain is a mapping problem, not a
        # recognition problem - score it down so a human checks it.
        mapping_penalty = 0.0
        notes: List[str] = []
        if expected and current_number not in expected:
            mapping_penalty = 0.35
            notes.append(
                f"question number {current_number} is not in this examination's paper"
            )
        result.answers.append(
            SegmentedAnswer(
                question_number=current_number,
                text=text,
                confidence=max(0.0, round(base - mapping_penalty, 4)),
                evidence=list(current_evidence),
                is_illegible=current_illegible and not text.strip(),
                notes=notes,
            )
        )
        current_number = None
        current_parts = []
        current_evidence = []
        current_confidences = []
        current_illegible = False

    for region in regions:
        text = (region.text or "").strip()
        evidence_entry = {
            "region_id": region.region_id,
            "page_number": page_number,
            "confidence": region.confidence,
            "text_snippet": text[:200],
            "bbox": region.bbox.to_dict() if region.bbox else None,
        }

        if _ALTERNATIVE_MARKER.match(text):
            # "अथवा" separates alternatives; the next marker is a real question.
            pending_alternative = True
            continue

        marker = None
        if region.detected_question_number:
            marker = (normalize_question_number(region.detected_question_number), 0)
        elif region.kind is RegionKind.QUESTION_NUMBER and text:
            parsed = parse_question_marker(text) or (
                normalize_question_number(re.sub(r"\D", "", text) or "0"), len(text)
            )
            marker = parsed
        else:
            marker = parse_question_marker(text)

        if marker is not None and marker[0] != "0":
            number, consumed = marker
            _flush()
            current_number = number
            seen_order.append(number)
            if pending_alternative:
                result.warnings.append(
                    f"question {number} follows an 'अथवा'/OR marker; confirm which "
                    f"alternative should be graded"
                )
                pending_alternative = False
            remainder = text[consumed:].strip() if consumed else text
            if remainder:
                current_parts.append(remainder)
                current_evidence.append(evidence_entry)
                current_confidences.append(region.confidence)
            continue

        if current_number is None:
            if text:
                result.unmapped_text += (("\n" if result.unmapped_text else "") + text)
                result.unmapped_evidence.append(evidence_entry)
            continue

        if region.is_illegible:
            current_illegible = True
        if text:
            current_parts.append(text)
        current_evidence.append(evidence_entry)
        current_confidences.append(region.confidence)

    _flush()

    # Merge answers that the same question number produced more than once -
    # normal when an answer runs across pages or the student returns to it.
    merged: Dict[str, SegmentedAnswer] = {}
    for answer in result.answers:
        existing = merged.get(answer.question_number)
        if existing is None:
            merged[answer.question_number] = answer
            continue
        existing.text = (existing.text + "\n" + answer.text).strip()
        existing.evidence.extend(answer.evidence)
        existing.confidence = round(min(existing.confidence, answer.confidence), 4)
        existing.notes.extend(answer.notes)
        existing.is_illegible = existing.is_illegible and answer.is_illegible
    result.answers = list(merged.values())

    if expected:
        found = {a.question_number for a in result.answers}
        result.missing_question_numbers = [q for q in expected if q not in found]
        result.unexpected_question_numbers = sorted(found - set(expected))

    if result.unmapped_text.strip():
        result.warnings.append(
            "some writing could not be attributed to a question; teacher mapping required"
        )

    return result
