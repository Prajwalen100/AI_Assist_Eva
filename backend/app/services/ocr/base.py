"""Provider-independent OCR interface (Phase 4).

No Devanagari handwriting engine is reliable across writers, and the field
moves quickly, so the platform never depends on one vendor. Every provider
implements this interface and is selected by the ``OCR_PROVIDER`` environment
variable.

The interface is deliberately honest about failure. A provider that has no
credentials returns :attr:`OCRStatusCode.NOT_CONFIGURED`; it does not return an
empty string that would look like a blank answer sheet (Phase 17).
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence


class OCRStatusCode(str, Enum):
    OK = "ok"
    LOW_CONFIDENCE = "low_confidence"
    ILLEGIBLE = "illegible"
    NOT_CONFIGURED = "not_configured"
    PROVIDER_ERROR = "provider_error"
    UNSUPPORTED_INPUT = "unsupported_input"


class RegionKind(str, Enum):
    QUESTION_NUMBER = "question_number"
    ANSWER_TEXT = "answer_text"
    HEADING = "heading"
    DIAGRAM = "diagram"
    MARGIN_NOTE = "margin_note"
    UNKNOWN = "unknown"


@dataclass
class BoundingBox:
    """Normalised 0-1 coordinates, so the frontend is resolution independent."""

    x: float
    y: float
    width: float
    height: float

    def to_dict(self) -> Dict[str, float]:
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height}

    @classmethod
    def from_pixels(
        cls, x: int, y: int, w: int, h: int, page_width: int, page_height: int
    ) -> "BoundingBox":
        pw = max(page_width, 1)
        ph = max(page_height, 1)
        return cls(x / pw, y / ph, w / pw, h / ph)


@dataclass
class OCRRegion:
    """One recognised block of text with its location on the page."""

    region_id: str
    text: str
    confidence: float
    bbox: Optional[BoundingBox] = None
    kind: RegionKind = RegionKind.ANSWER_TEXT
    #: Question label detected for or near this region, e.g. "3" or "3(a)".
    detected_question_number: Optional[str] = None
    #: True when the provider could not read the region and said so.
    is_illegible: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.region_id,
            "text": self.text,
            "confidence": self.confidence,
            "bbox": self.bbox.to_dict() if self.bbox else None,
            "kind": self.kind.value,
            "detected_question_number": self.detected_question_number,
            "is_illegible": self.is_illegible,
            "metadata": self.metadata,
        }


@dataclass
class ProviderMetadata:
    """What a provider is and whether it can actually run."""

    name: str
    display_name: str
    model: Optional[str]
    version: Optional[str] = None
    is_configured: bool = False
    supports_regions: bool = True
    supports_confidence: bool = True
    supports_handwriting: bool = True
    languages: Sequence[str] = ("hi",)
    #: Human-readable list of env vars needed to configure this provider,
    #: surfaced verbatim in the admin UI when it is unconfigured.
    required_env: Sequence[str] = ()
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "model": self.model,
            "version": self.version,
            "is_configured": self.is_configured,
            "supports_regions": self.supports_regions,
            "supports_confidence": self.supports_confidence,
            "supports_handwriting": self.supports_handwriting,
            "languages": list(self.languages),
            "required_env": list(self.required_env),
            "notes": self.notes,
        }


@dataclass
class OCRPageResult:
    """The result of running one provider over one page image."""

    status: OCRStatusCode
    text: str = ""
    regions: List[OCRRegion] = field(default_factory=list)
    confidence: Optional[float] = None
    provider: str = ""
    model: Optional[str] = None
    duration_ms: int = 0
    #: Set when the provider was asked for a page it cannot handle, had no
    #: credentials, or errored. Shown to the user; never silently swallowed.
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def succeeded(self) -> bool:
        return self.status in (OCRStatusCode.OK, OCRStatusCode.LOW_CONFIDENCE)

    @property
    def needs_human_review(self) -> bool:
        return self.status is not OCRStatusCode.OK

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "text": self.text,
            "regions": [r.to_dict() for r in self.regions],
            "confidence": self.confidence,
            "provider": self.provider,
            "model": self.model,
            "duration_ms": self.duration_ms,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "metadata": self.metadata,
        }


class OCRProvider(abc.ABC):
    """The contract every OCR backend implements.

    Implementations must never raise for an expected failure - a missing
    credential, an unreadable page, a provider outage. They return an
    :class:`OCRPageResult` whose status says what happened, because the
    difference between "blank page" and "OCR unavailable" is the difference
    between a zero and a flag for human transcription.
    """

    name: str = "base"

    @abc.abstractmethod
    def get_provider_metadata(self) -> ProviderMetadata:
        """Describe this provider and whether it is configured."""

    @abc.abstractmethod
    def extract_text(
        self,
        image_bytes: bytes,
        *,
        page_number: int = 1,
        media_type: str = "image/png",
        context: Optional[Dict[str, Any]] = None,
    ) -> OCRPageResult:
        """Transcribe a single page image."""

    def extract_regions(
        self,
        image_bytes: bytes,
        *,
        page_number: int = 1,
        media_type: str = "image/png",
        context: Optional[Dict[str, Any]] = None,
    ) -> List[OCRRegion]:
        """Return located text blocks.

        The default implementation delegates to :meth:`extract_text`, which is
        correct for providers that return regions as part of transcription.
        """
        return self.extract_text(
            image_bytes, page_number=page_number, media_type=media_type, context=context
        ).regions

    def get_confidence(self, result: OCRPageResult) -> Optional[float]:
        """Overall recognition confidence for a result.

        Providers that report no confidence of their own get a region-weighted
        estimate here, weighted by text length so a long uncertain paragraph
        outweighs a short confident heading.
        """
        if result.confidence is not None:
            return result.confidence
        scored = [r for r in result.regions if r.confidence is not None]
        if not scored:
            return None
        total_weight = sum(max(len(r.text), 1) for r in scored)
        if total_weight == 0:
            return None
        return sum(r.confidence * max(len(r.text), 1) for r in scored) / total_weight

    @property
    def is_configured(self) -> bool:
        return self.get_provider_metadata().is_configured
