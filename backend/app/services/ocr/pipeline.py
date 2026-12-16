"""OCR pipeline orchestration (Phase 4).

Runs the full chain for one page: preprocess, recognise, optionally re-try weak
regions with the fallback provider, attach coordinates, and report confidence.

Two invariants this module exists to protect:

* **The original scan is never overwritten.** Preprocessing writes to a
  separate storage key; ``AnswerPage.storage_key`` keeps pointing at the
  untouched upload so a teacher always reviews against what the student
  actually submitted.
* **Unavailable OCR is never silently a zero.** A NOT_CONFIGURED or failed page
  propagates that status up, so the answer lands in manual transcription rather
  than being graded as blank.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from app.core.config import Settings, get_settings
from app.core.logging import get_logger, log_event
from app.services.ocr.base import (
    BoundingBox, OCRPageResult, OCRProvider, OCRRegion, OCRStatusCode, RegionKind,
)
from app.services.ocr.preprocess import (
    PreprocessResult, decode_image, detect_all_regions, encode_image,
    preprocess_page, to_grayscale,
)
from app.services.ocr.registry import get_fallback_provider, get_provider
from app.services.ocr.segmentation import classify_margin_labels, parse_question_marker
from app.services.storage import StorageProvider, build_key, get_storage

logger = get_logger(__name__)


@dataclass
class PageProcessingResult:
    """Everything one page produced, ready to persist to ``answer_pages``."""

    page_number: int
    ocr_result: OCRPageResult
    preprocessed_key: Optional[str] = None
    rotation_applied: float = 0.0
    preprocessing_metadata: Dict[str, Any] = field(default_factory=dict)
    width: Optional[int] = None
    height: Optional[int] = None
    fallback_used: bool = False
    layout: Dict[str, Any] = field(default_factory=dict)


def preprocess_and_store(
    *,
    image_bytes: bytes,
    college_id: uuid.UUID,
    answer_sheet_id: uuid.UUID,
    page_number: int,
    storage: Optional[StorageProvider] = None,
    settings: Optional[Settings] = None,
) -> tuple:
    """Preprocess one page and store the derivative under a *new* key.

    Returns ``(preprocessed_bytes, storage_key, PreprocessResult)``.
    """
    settings = settings or get_settings()
    storage = storage or get_storage(settings)

    result: PreprocessResult = preprocess_page(image_bytes)
    processed_bytes = encode_image(result.image, ".png")

    key = build_key(
        college_id=college_id,
        category="answer-sheets",
        filename=f"page-{page_number:04d}.png",
        answer_sheet_id=answer_sheet_id,
        page_number=page_number,
        variant="preprocessed",
    )
    storage.put(key, processed_bytes, "image/png")
    return processed_bytes, key, result


def analyse_layout(gray) -> Dict[str, Any]:
    """Text-region geometry for one page (Phase 4, steps 8-9)."""
    detected = detect_all_regions(gray)
    body = detected["body"]
    margin_labels = classify_margin_labels(body, detected["margin"])
    return {
        "body_region_count": len(body),
        "margin_label_count": len(margin_labels),
        "body_regions": body,
        "margin_labels": margin_labels,
    }


def attach_geometry(
    result: OCRPageResult,
    *,
    layout: Dict[str, Any],
    page_width: int,
    page_height: int,
) -> OCRPageResult:
    """Give coordinate-free provider output approximate page coordinates.

    Vision-language providers return text blocks without bounding boxes. The
    review UI needs *somewhere* on the page to scroll to, so detected body
    regions are matched to returned blocks in reading order.

    This is positional, not semantic: the boxes are marked
    ``geometry_inferred`` so the UI can show them as an approximate location
    rather than implying the provider localised the text itself.
    """
    boxes: Sequence[Dict[str, Any]] = layout.get("body_regions") or []
    if not boxes:
        return result

    text_regions = [r for r in result.regions if (r.text or "").strip()]
    if not text_regions:
        return result

    for index, region in enumerate(text_regions):
        if region.bbox is not None:
            continue  # provider gave real coordinates; leave them alone
        if index >= len(boxes):
            break
        box = boxes[index]
        region.bbox = BoundingBox.from_pixels(
            box["x"], box["y"], box["width"], box["height"], page_width, page_height
        )
        region.metadata["geometry_inferred"] = True
    return result


def infer_question_numbers(result: OCRPageResult) -> OCRPageResult:
    """Tag regions whose text opens with a question marker."""
    for region in result.regions:
        if region.detected_question_number:
            continue
        marker = parse_question_marker(region.text or "")
        if marker:
            region.detected_question_number = marker[0]
            if region.kind is RegionKind.ANSWER_TEXT and len((region.text or "").strip()) <= 8:
                region.kind = RegionKind.QUESTION_NUMBER
    return result


def apply_fallback(
    result: OCRPageResult,
    *,
    image_bytes: bytes,
    page_number: int,
    settings: Optional[Settings] = None,
    context: Optional[Dict[str, Any]] = None,
) -> tuple:
    """Re-run a weak page through the configured fallback provider.

    Phase 4 asks for a vision model as an optional fallback "for difficult
    regions". Providers here work page-at-a-time, so the whole page is retried
    when the primary's confidence falls below ``OCR_FALLBACK_CONFIDENCE``.

    The better result wins on confidence; neither is averaged, and the loser is
    kept in metadata so a reviewer can compare the two transcriptions.
    """
    settings = settings or get_settings()
    fallback = get_fallback_provider(settings)
    if fallback is None or not fallback.is_configured:
        return result, False

    primary_confidence = result.confidence if result.confidence is not None else 0.0
    weak = (
        result.status in (OCRStatusCode.PROVIDER_ERROR, OCRStatusCode.ILLEGIBLE,
                          OCRStatusCode.NOT_CONFIGURED)
        or primary_confidence < settings.OCR_FALLBACK_CONFIDENCE
    )
    if not weak:
        return result, False

    log_event(
        logger, "ocr_fallback_triggered",
        page=page_number, primary=result.provider,
        primary_status=result.status.value,
        primary_confidence=primary_confidence,
        fallback=fallback.name,
    )
    alternative = fallback.extract_text(
        image_bytes, page_number=page_number, context=context
    )
    alt_confidence = alternative.confidence if alternative.confidence is not None else 0.0

    if alternative.succeeded and alt_confidence > primary_confidence:
        alternative.metadata = dict(alternative.metadata)
        alternative.metadata["superseded_primary"] = {
            "provider": result.provider,
            "status": result.status.value,
            "confidence": result.confidence,
            "text": result.text[:4000],
        }
        return alternative, True

    result.metadata = dict(result.metadata)
    result.metadata["fallback_attempt"] = {
        "provider": alternative.provider,
        "status": alternative.status.value,
        "confidence": alternative.confidence,
        "text": alternative.text[:4000],
    }
    return result, True


def process_page(
    *,
    image_bytes: bytes,
    college_id: uuid.UUID,
    answer_sheet_id: uuid.UUID,
    page_number: int,
    expected_question_numbers: Optional[Sequence[str]] = None,
    provider: Optional[OCRProvider] = None,
    storage: Optional[StorageProvider] = None,
    settings: Optional[Settings] = None,
    embedded_text: Optional[str] = None,
) -> PageProcessingResult:
    """Run the whole per-page chain.

    ``embedded_text`` short-circuits recognition when the source PDF already
    carried a text layer: a typed document needs no OCR, and calling a provider
    on one wastes money and can only make the text worse.
    """
    settings = settings or get_settings()
    storage = storage or get_storage(settings)
    provider = provider or get_provider(settings=settings)

    processed_bytes, preprocessed_key, pre = preprocess_and_store(
        image_bytes=image_bytes,
        college_id=college_id,
        answer_sheet_id=answer_sheet_id,
        page_number=page_number,
        storage=storage,
        settings=settings,
    )

    gray = to_grayscale(decode_image(processed_bytes))
    height, width = gray.shape[:2]
    layout = analyse_layout(gray)

    context = {
        "expected_question_numbers": (
            ", ".join(expected_question_numbers) if expected_question_numbers else None
        ),
        "margin_label_count": layout["margin_label_count"],
    }

    if embedded_text and embedded_text.strip():
        result = OCRPageResult(
            status=OCRStatusCode.OK,
            text=embedded_text.strip(),
            regions=[
                OCRRegion(
                    region_id=f"p{page_number}-embedded",
                    text=embedded_text.strip(),
                    confidence=1.0,
                    kind=RegionKind.ANSWER_TEXT,
                )
            ],
            confidence=1.0,
            provider="pdf_text_layer",
            model=None,
            metadata={
                "source": "embedded_pdf_text",
                "note": "PDF carried a text layer; OCR was not required.",
            },
        )
        fallback_used = False
    else:
        result = provider.extract_text(
            processed_bytes, page_number=page_number, media_type="image/png",
            context=context,
        )
        result, fallback_used = apply_fallback(
            result,
            image_bytes=processed_bytes,
            page_number=page_number,
            settings=settings,
            context=context,
        )

    result.confidence = provider.get_confidence(result) if result.confidence is None \
        else result.confidence
    result = infer_question_numbers(result)
    result = attach_geometry(result, layout=layout, page_width=width, page_height=height)

    log_event(
        logger, "ocr_page_processed",
        page=page_number, provider=result.provider, status=result.status.value,
        confidence=result.confidence, regions=len(result.regions),
        duration_ms=result.duration_ms, fallback=fallback_used,
    )

    return PageProcessingResult(
        page_number=page_number,
        ocr_result=result,
        preprocessed_key=preprocessed_key,
        rotation_applied=pre.rotation_applied,
        preprocessing_metadata=pre.to_metadata(),
        width=width,
        height=height,
        fallback_used=fallback_used,
        layout={
            "body_region_count": layout["body_region_count"],
            "margin_label_count": layout["margin_label_count"],
        },
    )
