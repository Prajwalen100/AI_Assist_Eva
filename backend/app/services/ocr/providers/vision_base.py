"""Shared implementation for vision-language OCR providers (Phase 4).

Transcribing a page with a vision-language model is the same job whichever
vendor serves the model: send the page image with the Devanagari transcription
prompt, validate the structured reply, and map it onto the platform's region
model. Only the provider, the model id and the display text differ, so they are
the only things a subclass supplies.

Phase 4 designates this family a *fallback* for difficult regions rather than
the default engine, and the pipeline treats it that way. The reason is in the
brief itself: do not assume a general model can accurately read every
handwritten Hindi answer sheet. A vision-language model is strong at context
and layout and weak at committing to an exact Devanagari glyph it cannot see,
which makes it a good second opinion and a questionable sole source of truth.

Its confidence is self-reported. That is a real limitation: a model's stated
confidence is a judgement, not a calibrated posterior over character hypotheses
the way a dedicated recogniser's is. The ceiling below therefore caps what any
provider in this family may claim, so a confident-sounding transcription cannot
bypass human review.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.ocr import VisionOCRResponse
from app.services.ai.base import LLMProvider, image_block, text_block
from app.services.ai.prompts import (
    OCR_PROMPT_VERSION, OCR_SYSTEM_PROMPT, build_ocr_user_message,
)
from app.services.ocr.base import (
    OCRPageResult, OCRProvider, OCRRegion, OCRStatusCode, ProviderMetadata, RegionKind,
)

logger = get_logger(__name__)

#: A self-reported confidence is not a calibrated one, so it is capped.
SELF_REPORTED_CONFIDENCE_CEILING = 0.90


def _map_kind(raw: str) -> RegionKind:
    try:
        return RegionKind(raw)
    except ValueError:
        return RegionKind.ANSWER_TEXT


class VisionOCRProvider(OCRProvider):
    """An OCR provider backed by a vision-capable LLM."""

    #: Set by subclasses.
    display_name = "Vision-language OCR"
    required_env: Tuple[str, ...] = ()

    def __init__(
        self,
        settings: Optional[Settings] = None,
        client: Optional[LLMProvider] = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client or self._build_client(self._settings)

    # ----------------------------------------------------- subclass hooks
    def _build_client(self, settings: Settings) -> LLMProvider:
        raise NotImplementedError

    @property
    def _model(self) -> str:
        """The model this provider sends pages to."""
        return self._settings.OCR_MODEL or self._client.vision_model

    # ------------------------------------------------------------ metadata
    def get_provider_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(
            name=self.name,
            display_name=self.display_name,
            model=self._model,
            is_configured=self._client.is_configured and self._client.supports_vision,
            supports_regions=True,
            supports_confidence=True,
            supports_handwriting=True,
            languages=("hi", "en"),
            required_env=self.required_env,
            notes=(
                "Vision-language transcription. Strong on layout and context, "
                "but confidence is self-reported and capped at "
                f"{SELF_REPORTED_CONFIDENCE_CEILING}. Intended as a fallback "
                "for regions a dedicated handwriting recogniser could not read."
            ),
        )

    # ----------------------------------------------------------- extraction
    def extract_text(
        self,
        image_bytes: bytes,
        *,
        page_number: int = 1,
        media_type: str = "image/png",
        context: Optional[Dict[str, Any]] = None,
    ) -> OCRPageResult:
        if not self._client.is_configured:
            env = ", ".join(self.required_env) or "the provider credentials"
            return OCRPageResult(
                status=OCRStatusCode.NOT_CONFIGURED,
                provider=self.name,
                error_code="OCR_NOT_CONFIGURED",
                error_message=(
                    f"OCR_PROVIDER={self.name} but {env} is not set."
                ),
            )
        if not self._client.supports_vision:
            return OCRPageResult(
                status=OCRStatusCode.NOT_CONFIGURED,
                provider=self.name,
                model=self._model,
                error_code="OCR_NOT_CONFIGURED",
                error_message=(
                    f"OCR_PROVIDER={self.name} but model {self._model!r} does "
                    f"not accept image input."
                ),
            )

        context = context or {}
        started = time.monotonic()
        call = self._client.call_structured(
            system_prompt=OCR_SYSTEM_PROMPT,
            user_content=[
                image_block(image_bytes, media_type=media_type),
                text_block(
                    build_ocr_user_message(
                        page_number=page_number,
                        expected_question_numbers=context.get(
                            "expected_question_numbers"
                        ),
                        language_hint=self._settings.OCR_LANGUAGE,
                    )
                ),
            ],
            response_model=VisionOCRResponse,
            operation="ocr_vision",
            prompt_version=OCR_PROMPT_VERSION,
            model_override=self._settings.OCR_MODEL or None,
            # The page image dominates the request, so caching the (short)
            # system prompt would cost more in cache writes than it saves.
            cache_system_prompt=False,
        )
        duration_ms = int((time.monotonic() - started) * 1000)

        if not call.success or call.parsed is None:
            return OCRPageResult(
                status=OCRStatusCode.PROVIDER_ERROR,
                provider=self.name,
                model=call.model_id,
                duration_ms=duration_ms,
                error_code=call.error_code or "OCR_PROVIDER_ERROR",
                error_message=call.error_message or "Vision OCR call failed",
                metadata={"usage": call.usage_log_fields()},
            )

        payload: VisionOCRResponse = call.parsed
        regions: List[OCRRegion] = []
        for index, block in enumerate(payload.blocks):
            regions.append(
                OCRRegion(
                    region_id=f"p{page_number}-b{index}",
                    text=block.text,
                    confidence=min(
                        block.confidence, SELF_REPORTED_CONFIDENCE_CEILING
                    ),
                    bbox=None,  # this family does not return coordinates
                    kind=_map_kind(block.kind),
                    detected_question_number=block.question_number or None,
                    is_illegible=block.is_illegible,
                    metadata={"self_reported_confidence": block.confidence},
                )
            )

        text = payload.full_text.strip() or "\n".join(
            b.text for b in payload.blocks if b.text
        ).strip()
        page_confidence = min(
            payload.page_confidence, SELF_REPORTED_CONFIDENCE_CEILING
        )

        if payload.is_blank and not text:
            status = OCRStatusCode.OK
        elif not text:
            status = OCRStatusCode.ILLEGIBLE
        elif page_confidence < self._settings.OCR_MIN_CONFIDENCE:
            status = OCRStatusCode.LOW_CONFIDENCE
        else:
            status = OCRStatusCode.OK

        return OCRPageResult(
            status=status,
            text=text,
            regions=regions,
            confidence=page_confidence,
            provider=self.name,
            model=call.model_id,
            duration_ms=duration_ms,
            metadata={
                "is_blank": payload.is_blank,
                "transcription_notes": payload.transcription_notes,
                "prompt_version": OCR_PROMPT_VERSION,
                "confidence_is_self_reported": True,
                "usage": call.usage_log_fields(),
            },
        )
