"""Claude vision OCR provider.

An alternative to the default DeepSeek vision provider, for deployments that
hold an Anthropic key. Phase 4 names Claude vision an *optional fallback*
rather than the default engine, and the pipeline treats it that way.

Everything about *how* a vision model is used here - the capped self-reported
confidence, the fallback positioning - is in
:mod:`app.services.ocr.providers.vision_base`, and applies to this provider
unchanged.
"""
from __future__ import annotations

from app.core.config import Settings
from app.services.ai.base import LLMProvider
from app.services.ocr.providers.vision_base import VisionOCRProvider


class AnthropicVisionOCRProvider(VisionOCRProvider):
    name = "anthropic_vision"
    display_name = "Claude vision (Anthropic)"
    required_env = ("ANTHROPIC_API_KEY",)

    def _build_client(self, settings: Settings) -> LLMProvider:
        from app.services.ai.anthropic_client import AnthropicClient

        return AnthropicClient(settings)
