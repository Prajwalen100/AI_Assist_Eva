"""DeepSeek vision OCR provider - the default OCR engine.

DeepSeek's Flash model accepts image input, so a deployment that already holds
a ``DEEPSEEK_API_KEY`` for evaluation can transcribe handwriting with the same
credential and no extra infrastructure. The Pro model is text-only; the vision
model is configured separately for exactly this reason.

Everything about *how* a vision model is used here - the capped self-reported
confidence, the fallback positioning - is in
:mod:`app.services.ocr.providers.vision_base`, and applies to this provider
unchanged.
"""
from __future__ import annotations

from app.core.config import Settings
from app.services.ai.base import LLMProvider
from app.services.ocr.providers.vision_base import VisionOCRProvider


class DeepSeekVisionOCRProvider(VisionOCRProvider):
    name = "deepseek_vision"
    display_name = "DeepSeek vision (V4.1 Flash)"
    required_env = ("DEEPSEEK_API_KEY",)

    def _build_client(self, settings: Settings) -> LLMProvider:
        # Constructed directly rather than through the provider registry: OCR
        # must keep working on a deployment that evaluates with another
        # provider, so this is not "the configured evaluator".
        from app.services.ai.deepseek_client import DeepSeekClient

        return DeepSeekClient(settings)
