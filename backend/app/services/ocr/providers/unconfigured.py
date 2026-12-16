"""The provider used when no OCR vendor is configured.

Phase 17 is explicit: "If a required third-party OCR provider is unavailable,
implement the provider interface, document the missing credentials, and make
the application clearly report that the feature is not configured. Do not
silently pretend OCR has succeeded."

That is this class's entire job. It returns NOT_CONFIGURED with the exact
environment variables an operator must set. It never returns empty text, which
downstream code would be entitled to read as a blank answer worth zero marks.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.services.ocr.base import (
    OCRPageResult, OCRProvider, OCRStatusCode, ProviderMetadata,
)

_MESSAGE = (
    "OCR is not configured on this deployment. Set OCR_PROVIDER to one of "
    "'trocr_devanagari', 'qwen_vl' or 'anthropic_vision' and supply that "
    "provider's credentials. Until then, answer sheets must be transcribed "
    "manually in the OCR review screen; they are stored and remain fully "
    "reviewable."
)


class UnconfiguredOCRProvider(OCRProvider):
    name = "unconfigured"

    def get_provider_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(
            name=self.name,
            display_name="Not configured",
            model=None,
            is_configured=False,
            supports_regions=False,
            supports_confidence=False,
            required_env=("OCR_PROVIDER", "OCR_API_KEY"),
            notes=_MESSAGE,
        )

    def extract_text(
        self,
        image_bytes: bytes,
        *,
        page_number: int = 1,
        media_type: str = "image/png",
        context: Optional[Dict[str, Any]] = None,
    ) -> OCRPageResult:
        return OCRPageResult(
            status=OCRStatusCode.NOT_CONFIGURED,
            text="",
            regions=[],
            confidence=None,
            provider=self.name,
            model=None,
            error_code="OCR_NOT_CONFIGURED",
            error_message=_MESSAGE,
            metadata={"page_number": page_number, "requires_manual_transcription": True},
        )

    def extract_regions(self, image_bytes: bytes, **kwargs) -> List:
        return []
