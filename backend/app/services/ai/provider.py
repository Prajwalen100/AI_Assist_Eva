"""Provider selection (Phase 5: configuration over hardcoding).

One place decides which LLM provider the deployment evaluates with. Callers ask
for ``get_ai_client()`` and get whatever ``AI_PROVIDER`` names; nothing above
this module imports a vendor module directly.
"""
from __future__ import annotations

from typing import Callable, Dict, Optional

from app.core.config import ConfigError, Settings, get_settings
from app.services.ai.base import LLMProvider


def _deepseek(settings: Settings) -> LLMProvider:
    from app.services.ai.deepseek_client import DeepSeekClient

    return DeepSeekClient(settings)


def _anthropic(settings: Settings) -> LLMProvider:
    from app.services.ai.anthropic_client import AnthropicClient

    return AnthropicClient(settings)


#: Registered providers. Adding one is a new module plus one line here.
PROVIDERS: Dict[str, Callable[[Settings], LLMProvider]] = {
    "deepseek": _deepseek,
    "anthropic": _anthropic,
}

_client_singleton: Optional[LLMProvider] = None


def available_providers() -> list:
    return sorted(PROVIDERS)


def build_ai_client(settings: Optional[Settings] = None) -> LLMProvider:
    settings = settings or get_settings()
    factory = PROVIDERS.get(settings.AI_PROVIDER)
    if factory is None:
        raise ConfigError(
            f"AI_PROVIDER={settings.AI_PROVIDER!r} is not a known provider. "
            f"Choose one of: {', '.join(available_providers())}"
        )
    return factory(settings)


def get_ai_client() -> LLMProvider:
    global _client_singleton
    if _client_singleton is None:
        _client_singleton = build_ai_client()
    return _client_singleton


def reset_ai_client() -> None:
    """Test helper, and the hook used when settings are reloaded."""
    global _client_singleton
    client = _client_singleton
    _client_singleton = None
    close = getattr(client, "close", None)
    if callable(close):
        close()
