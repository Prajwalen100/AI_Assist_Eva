"""OCR provider selection.

The provider is chosen by ``OCR_PROVIDER`` at runtime. Nothing elsewhere in the
codebase names a provider (Phase 4: "Do not hardcode a specific OCR provider").
"""
from __future__ import annotations

from typing import Dict, List, Optional, Type

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.ocr.base import OCRProvider, ProviderMetadata
from app.services.ocr.providers.anthropic_vision import AnthropicVisionOCRProvider
from app.services.ocr.providers.deepseek_vision import DeepSeekVisionOCRProvider
from app.services.ocr.providers.qwen_vl import QwenVLOCRProvider
from app.services.ocr.providers.trocr_devanagari import TrOCRDevanagariProvider
from app.services.ocr.providers.unconfigured import UnconfiguredOCRProvider

logger = get_logger(__name__)

PROVIDER_CLASSES: Dict[str, Type[OCRProvider]] = {
    "unconfigured": UnconfiguredOCRProvider,
    "deepseek_vision": DeepSeekVisionOCRProvider,
    "anthropic_vision": AnthropicVisionOCRProvider,
    "qwen_vl": QwenVLOCRProvider,
    "trocr_devanagari": TrOCRDevanagariProvider,
}

_cache: Dict[str, OCRProvider] = {}


def get_provider(name: Optional[str] = None, settings: Optional[Settings] = None) -> OCRProvider:
    """Instantiate (and memoise) a provider by name.

    An unknown name degrades to the unconfigured provider with a loud warning
    rather than crashing the worker - a typo in an env var should surface as
    "OCR not configured" in the UI, not as a dead service.
    """
    settings = settings or get_settings()
    key = name or settings.OCR_PROVIDER
    if key in _cache:
        return _cache[key]

    provider_cls = PROVIDER_CLASSES.get(key)
    if provider_cls is None:
        logger.error(
            "unknown_ocr_provider name=%s known=%s - falling back to unconfigured",
            key, sorted(PROVIDER_CLASSES),
        )
        provider_cls = UnconfiguredOCRProvider

    provider = provider_cls(settings) if provider_cls is not UnconfiguredOCRProvider \
        else provider_cls()
    _cache[key] = provider
    return provider


def get_fallback_provider(settings: Optional[Settings] = None) -> Optional[OCRProvider]:
    """The provider used for regions the primary could not read."""
    settings = settings or get_settings()
    if not settings.OCR_FALLBACK_PROVIDER:
        return None
    if settings.OCR_FALLBACK_PROVIDER == settings.OCR_PROVIDER:
        return None
    return get_provider(settings.OCR_FALLBACK_PROVIDER, settings)


def list_providers(settings: Optional[Settings] = None) -> List[ProviderMetadata]:
    """All providers and their configuration state, for the admin screen."""
    settings = settings or get_settings()
    out: List[ProviderMetadata] = []
    for name in PROVIDER_CLASSES:
        if name == "unconfigured":
            continue
        try:
            out.append(get_provider(name, settings).get_provider_metadata())
        except Exception as exc:  # noqa: BLE001 - never break the admin page
            logger.warning("provider_metadata_failed name=%s error=%s", name, exc)
    return out


def reset_cache() -> None:
    _cache.clear()
