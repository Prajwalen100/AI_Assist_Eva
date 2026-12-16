"""Anthropic Claude integration - an alternative evaluation provider (Phase 5).

DeepSeek is the platform's default provider; this module is selected with
``AI_PROVIDER=anthropic`` and is also what the ``anthropic_vision`` OCR
provider calls. It is the only module in the codebase that talks to Anthropic.
Nothing above it knows the vendor SDK exists, and no credential ever leaves
this layer.

Design notes
------------
*Retries.* The SDK retries transport failures itself. We set ``max_retries=0``
and own the loop instead, for three reasons the SDK cannot cover: the brief
requires a persisted ``retry_count`` per call, the backoff schedule must be
configurable per deployment, and a response that parses but fails rubric
arithmetic needs a *semantic* retry, which the SDK has no way to detect.

*Request shape.* Current Claude Opus rejects sampling parameters (``temperature``
and friends return 400) and cannot have thinking disabled, so neither is ever
sent; depth is controlled with ``output_config.effort``. Structured output goes
through ``messages.parse`` with a Pydantic model, which validates the response
against the schema before we see it.

*Refusals.* A safety classifier can decline a request (HTTP 200 with
``stop_reason == "refusal"``). Without a fallback the call simply stops, so the
server-side fallback beta is enabled by default and the refusal is surfaced as a
typed error rather than being mistaken for an empty evaluation.
"""
from __future__ import annotations

import base64
import importlib.util
import random
import time
from typing import Any, Dict, List, Optional, Type

from app.core.config import ConfigError, Settings, get_settings
from app.core.logging import get_logger, log_event
from app.services.ai.base import AICallResult, LLMProvider, TResponse
from app.services.ai.model_registry import (
    estimate_cost_usd, get_model_info, verify_configured_model,
)

logger = get_logger(__name__)

#: Errors worth retrying: transient capacity, networking and rate limits.
_RETRYABLE_EXCEPTIONS = (
    "RateLimitError",
    "InternalServerError",
    "OverloadedError",
    "APITimeoutError",
    "APIConnectionError",
    "ServiceUnavailableError",
    "DeadlineExceededError",
)


class AnthropicClient(LLMProvider):
    """Thin, fully-instrumented wrapper over the official Anthropic SDK."""

    name = "anthropic"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._client = None  # lazily constructed

    # ------------------------------------------------------------- config
    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def sdk_installed(self) -> bool:
        """Whether the optional ``anthropic`` SDK is importable.

        It is not in requirements.txt: the default provider is DeepSeek, and a
        production image should not carry an SDK it never calls. Selecting
        this provider without installing the extra therefore has to report
        itself clearly rather than crash on the first evaluation.
        """
        return importlib.util.find_spec("anthropic") is not None

    @property
    def is_configured(self) -> bool:
        return bool(self._settings.ANTHROPIC_API_KEY) and self.sdk_installed

    @property
    def model(self) -> str:
        return self._settings.ANTHROPIC_MODEL

    @property
    def supports_vision(self) -> bool:
        return True

    @property
    def supports_pdf(self) -> bool:
        """Claude accepts a PDF as a document block, so no rasterising needed."""
        return True

    @property
    def required_env(self) -> List[str]:
        required = ["ANTHROPIC_API_KEY"]
        if not self.sdk_installed:
            required.append("pip install anthropic==0.125.0")
        return required

    def _require_configured(self) -> None:
        self.require_configured()

    def _get_client(self):
        if self._client is None:
            self._require_configured()
            if not self.sdk_installed:
                raise ConfigError(
                    "AI_PROVIDER=anthropic needs the optional `anthropic` SDK. "
                    "Install it with: pip install anthropic==0.125.0 "
                    "(see backend/requirements-optional.txt), or set "
                    "AI_PROVIDER=deepseek."
                )
            import anthropic

            self._client = anthropic.Anthropic(
                api_key=self._settings.ANTHROPIC_API_KEY,
                timeout=self._settings.AI_TIMEOUT,
                # We own the retry loop; see the module docstring.
                max_retries=0,
            )
        return self._client

    # -------------------------------------------------------------- calls
    def call_structured(
        self,
        *,
        system_prompt: str,
        user_content: Any,
        response_model: Type[TResponse],
        operation: str,
        prompt_version: Optional[str] = None,
        model_override: Optional[str] = None,
        max_tokens: Optional[int] = None,
        cache_system_prompt: bool = True,
        extra_retry_instruction: Optional[str] = None,
    ) -> AICallResult:
        """Make one structured-output request and record everything about it.

        ``user_content`` is either a string or a list of content blocks (so the
        same path serves text evaluation and image-based OCR).

        Never raises for an API failure: the failure is returned on the result
        so the caller can persist a usage row and flag the answer for review.
        Raises only :class:`AINotConfiguredError`, which is a deployment fault
        rather than a runtime one.
        """
        self._require_configured()
        settings = self._settings
        model_id = model_override or settings.ANTHROPIC_MODEL

        system_blocks: List[Dict[str, Any]] = [{"type": "text", "text": system_prompt}]
        if cache_system_prompt:
            # The system prompt plus rubric is identical for every student
            # answering a given question, so caching it turns an N-student
            # examination into one full-price prefix and N-1 cache reads.
            system_blocks[0]["cache_control"] = {"type": "ephemeral"}

        content = self._render_content(self.normalise_content(user_content))
        messages: List[Dict[str, Any]] = [{"role": "user", "content": content}]
        if extra_retry_instruction:
            messages.append({"role": "user", "content": extra_retry_instruction})

        started = time.monotonic()
        attempts = 0
        last_error: Optional[BaseException] = None
        result = AICallResult(
            success=False,
            operation=operation,
            model_id=model_id,
            provider=self.name,
            prompt_version=prompt_version,
        )

        while attempts <= settings.AI_RETRY_LIMIT:
            attempts += 1
            try:
                response = self._send(
                    model_id=model_id,
                    system_blocks=system_blocks,
                    messages=messages,
                    response_model=response_model,
                    max_tokens=max_tokens or settings.AI_MAX_TOKENS,
                )
            except Exception as exc:  # noqa: BLE001 - classified immediately below
                last_error = exc
                name = type(exc).__name__
                if name in _RETRYABLE_EXCEPTIONS and attempts <= settings.AI_RETRY_LIMIT:
                    delay = self._backoff_delay(attempts)
                    logger.warning(
                        "anthropic_call_retry operation=%s model=%s attempt=%s "
                        "error=%s sleeping=%.2fs",
                        operation, model_id, attempts, name, delay,
                    )
                    time.sleep(delay)
                    continue
                result.retry_count = attempts - 1
                result.duration_ms = int((time.monotonic() - started) * 1000)
                result.error_code = name
                result.error_message = str(exc)[:1000]
                logger.error(
                    "anthropic_call_failed operation=%s model=%s error=%s",
                    operation, model_id, name,
                )
                return result

            # --- success path -------------------------------------------
            result.retry_count = attempts - 1
            result.duration_ms = int((time.monotonic() - started) * 1000)
            self._absorb_usage(result, response, model_id)

            stop_reason = getattr(response, "stop_reason", None)
            result.stop_reason = stop_reason
            result.request_id = getattr(response, "_request_id", None)

            if stop_reason == "refusal":
                details = getattr(response, "stop_details", None)
                category = getattr(details, "category", None)
                result.error_code = "REFUSAL"
                result.error_message = (
                    f"The model declined to process this request"
                    + (f" (category: {category})" if category else "")
                )
                logger.warning(
                    "anthropic_refusal operation=%s model=%s category=%s",
                    operation, model_id, category,
                )
                return result

            if stop_reason == "max_tokens":
                # Truncated JSON is not a usable evaluation.
                result.error_code = "MAX_TOKENS_TRUNCATED"
                result.error_message = (
                    "Response hit the max_tokens ceiling and was truncated. "
                    "Increase AI_MAX_TOKENS."
                )
                return result

            parsed = getattr(response, "parsed_output", None)
            result.raw_text = self._extract_text(response)

            if parsed is None:
                # The SDK could not coerce the response into the schema.
                if attempts <= settings.AI_RETRY_LIMIT:
                    logger.warning(
                        "anthropic_unparsed_response operation=%s attempt=%s - retrying",
                        operation, attempts,
                    )
                    time.sleep(self._backoff_delay(attempts))
                    continue
                result.error_code = "UNPARSEABLE_RESPONSE"
                result.error_message = "Model response did not match the required schema"
                result.validation_errors = ["response could not be parsed into the schema"]
                return result

            result.parsed = parsed
            result.success = True
            log_event(
                logger,
                "anthropic_call_ok",
                operation=operation,
                model=model_id,
                prompt_version=prompt_version,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cache_read=result.cache_read_tokens,
                duration_ms=result.duration_ms,
                retries=result.retry_count,
                est_cost_usd=f"{result.estimated_cost_usd:.6f}",
                request_id=result.request_id,
            )
            return result

        # Retry budget exhausted on a retryable error.
        result.retry_count = max(attempts - 1, 0)
        result.duration_ms = int((time.monotonic() - started) * 1000)
        result.error_code = type(last_error).__name__ if last_error else "RETRIES_EXHAUSTED"
        result.error_message = str(last_error)[:1000] if last_error else "retry budget exhausted"
        return result

    def _send(
        self,
        *,
        model_id: str,
        system_blocks: List[Dict[str, Any]],
        messages: List[Dict[str, Any]],
        response_model: Type[TResponse],
        max_tokens: int,
    ):
        """Issue the request.

        Deliberately omits ``temperature`` and ``thinking``: current Opus and
        Sonnet reject sampling parameters outright and run adaptive thinking by
        default, so sending either is a 400.
        """
        client = self._get_client()
        settings = self._settings
        kwargs: Dict[str, Any] = {
            "model": model_id,
            "max_tokens": max_tokens,
            "system": system_blocks,
            "messages": messages,
            "output_format": response_model,
            "output_config": {"effort": settings.AI_EFFORT},
        }

        if settings.ANTHROPIC_ENABLE_REFUSAL_FALLBACK:
            # Server-side fallback keeps a classifier decline from silently
            # ending the evaluation; it routes to a comparable model instead.
            return client.beta.messages.parse(
                betas=[settings.ANTHROPIC_FALLBACK_BETA],
                fallbacks="default",
                **kwargs,
            )
        return client.messages.parse(**kwargs)

    def _backoff_delay(self, attempt: int) -> float:
        """Exponential backoff with full jitter."""
        base = self._settings.CELERY_RETRY_BACKOFF_SECONDS / 10.0 or 1.0
        ceiling = min(base * (2 ** (attempt - 1)), 30.0)
        return random.uniform(0, ceiling)  # noqa: S311 - jitter, not cryptography

    def _absorb_usage(self, result: AICallResult, response: Any, model_id: str) -> None:
        usage = getattr(response, "usage", None)
        if usage is not None:
            result.input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
            result.output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
            result.cache_read_tokens = int(
                getattr(usage, "cache_read_input_tokens", 0) or 0
            )
            result.cache_write_tokens = int(
                getattr(usage, "cache_creation_input_tokens", 0) or 0
            )
        # The model actually used may differ from the one requested when a
        # server-side fallback fired; price what ran, not what was asked for.
        served_model = getattr(response, "model", None) or model_id
        result.model_id = served_model
        costing = estimate_cost_usd(
            served_model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cache_read_tokens=result.cache_read_tokens,
            cache_write_tokens=result.cache_write_tokens,
            input_override=self._settings.AI_INPUT_COST_PER_MTOK,
            output_override=self._settings.AI_OUTPUT_COST_PER_MTOK,
        )
        result.estimated_cost_usd = float(costing["estimated_cost_usd"])
        result.pricing_basis = dict(costing["pricing_basis"])

    @staticmethod
    def _extract_text(response: Any) -> str:
        chunks: List[str] = []
        for block in getattr(response, "content", None) or []:
            if getattr(block, "type", None) == "text":
                chunks.append(getattr(block, "text", "") or "")
        return "\n".join(chunks).strip()

    # ------------------------------------------------------------- health
    def health(self) -> Dict[str, Any]:
        """Configuration report for the admin screen. Makes no API call."""
        info = get_model_info(self._settings.ANTHROPIC_MODEL)
        return {
            "provider": self.name,
            "configured": self.is_configured,
            "base_url": "https://api.anthropic.com",
            "model": self._settings.ANTHROPIC_MODEL,
            "model_known": info is not None,
            "model_display_name": info.display_name if info else None,
            "qc_model": self._settings.qc_model,
            "max_tokens": self._settings.AI_MAX_TOKENS,
            "timeout_seconds": self._settings.AI_TIMEOUT,
            "retry_limit": self._settings.AI_RETRY_LIMIT,
            "effort": self._settings.AI_EFFORT,
            "refusal_fallback_enabled": self._settings.ANTHROPIC_ENABLE_REFUSAL_FALLBACK,
            "vision_model": self._settings.ANTHROPIC_MODEL,
            "supports_vision": True,
            "supports_pdf": True,
            "required_env": self.required_env,
            "warnings": verify_configured_model(
                self._settings.ANTHROPIC_MODEL,
                provider=self.name,
                env_var="ANTHROPIC_MODEL",
            ),
        }

    def verify_model(self) -> Dict[str, Any]:
        """Confirm the model exists by asking the Models API."""
        if not self.is_configured:
            return {
                "available": False,
                "provider": self.name,
                "model_id": self.model,
                "error": "NOT_CONFIGURED",
                "message": "ANTHROPIC_API_KEY is not set",
            }
        try:
            model = self._get_client().models.retrieve(self.model)
        except Exception as exc:  # noqa: BLE001 - surfaced to the admin UI as-is
            return {
                "available": False,
                "provider": self.name,
                "model_id": self.model,
                "error": type(exc).__name__,
                "message": str(exc)[:300],
            }
        return {
            "available": True,
            "provider": self.name,
            "model_id": getattr(model, "id", self.model),
            "display_name": getattr(model, "display_name", None),
            "context_window": getattr(model, "max_input_tokens", None),
            "max_output_tokens": getattr(model, "max_tokens", None),
        }

    # ------------------------------------------------------------ content
    def _render_content(self, blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Translate neutral blocks into Anthropic content blocks."""
        rendered: List[Dict[str, Any]] = []
        for block in blocks:
            kind = block.get("type")
            if kind == "text":
                rendered.append({"type": "text", "text": block.get("text", "")})
            elif kind == "image":
                rendered.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": block.get("media_type") or "image/png",
                            "data": base64.standard_b64encode(
                                block["data"]
                            ).decode("ascii"),
                        },
                    }
                )
            elif kind == "pdf":
                rendered.append(
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": base64.standard_b64encode(
                                block["data"]
                            ).decode("ascii"),
                        },
                    }
                )
            else:
                raise ValueError(f"Unsupported content block type: {kind!r}")
        return rendered


def get_anthropic_client() -> AnthropicClient:
    """An Anthropic client regardless of which provider is selected.

    Used by the ``anthropic_vision`` OCR provider, which needs Claude's vision
    even on a deployment that evaluates with DeepSeek. Code that wants "the
    evaluation provider" must call
    :func:`app.services.ai.provider.get_ai_client` instead.
    """
    return AnthropicClient()
