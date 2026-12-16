"""DeepSeek integration - the default evaluation provider (Phase 5).

This is the only module that talks to DeepSeek. Nothing above it knows the
wire format, and no credential leaves this layer.

Design notes
------------
*Transport.* DeepSeek publishes no first-party Python SDK; its documented
integration path is "the OpenAI SDK pointed at https://api.deepseek.com". We
call the REST endpoint with ``httpx`` instead of pulling in a second vendor's
SDK that we would then have to configure never to reach that vendor. The
request and response shapes below are the documented OpenAI-compatible ones, so
moving to the SDK later is a change inside this file.

*Structured output.* DeepSeek has JSON mode, not schema-constrained decoding:
the model is told to emit JSON and the API blanks anything unparseable. So the
schema is pushed into the prompt (with an example, as the docs require), the
response is parsed here, and it is validated against the caller's Pydantic
model before any caller sees it. A response that parses but violates the schema
is retried once with the validation errors quoted back, which is a far better
signal than a bare "try again".

*Blank responses.* Documented behaviour: when the output is not recognisable as
JSON the API replaces the content with spaces and still reports
``finish_reason == "stop"``. An all-whitespace body is therefore treated as a
failure and retried, never as an empty evaluation.

*Thinking.* Thinking is on by default and ``temperature`` has no effect while it
is on, so we send neither a temperature nor a top_p; depth is controlled with
``reasoning_effort``. Deployments that need JSON without reasoning can set
``DEEPSEEK_THINKING=disabled``.

*Retries.* We own the retry loop rather than delegating it: the brief requires a
persisted ``retry_count`` per call, a configurable backoff per deployment, and a
*semantic* retry when a response parses but fails rubric arithmetic - none of
which a transport-level retry can see.
"""
from __future__ import annotations

import base64
import json
import random
import time
from typing import Any, Dict, List, Optional, Type

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings
from app.core.logging import get_logger, log_event
from app.services.ai.base import AICallResult, LLMProvider, TResponse
from app.services.ai.model_registry import (
    estimate_cost_usd, get_model_info, verify_configured_model,
    verify_vision_model,
)

logger = get_logger(__name__)

#: HTTP statuses worth retrying: rate limits, capacity and gateway faults.
_RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}

#: finish_reason values that mean "no usable answer", with the code we persist.
_TERMINAL_FINISH_REASONS = {
    "length": (
        "MAX_TOKENS_TRUNCATED",
        "Response hit the max_tokens ceiling and was truncated. "
        "Increase AI_MAX_TOKENS.",
    ),
    "content_filter": (
        "CONTENT_FILTERED",
        "The provider's content filter declined this request.",
    ),
    "insufficient_system_resource": (
        "PROVIDER_CAPACITY",
        "The provider reported insufficient capacity for this request.",
    ),
}


def _json_contract(response_model: Type[BaseModel]) -> str:
    """The schema instruction DeepSeek's JSON mode needs.

    The docs require the word "json" in the prompt *and* an example of the
    wanted shape; a bare schema is not enough. The schema is emitted compactly
    because it is prepended to every evaluation in an examination and the
    system prefix is cache-eligible.
    """
    schema = json.dumps(response_model.model_json_schema(), ensure_ascii=False)
    return (
        "\n\n---\nOUTPUT FORMAT\n"
        "Reply with a single json object and nothing else: no prose before or "
        "after it, no markdown code fences, no comments.\n"
        "The json object must validate against this JSON Schema:\n"
        f"{schema}\n"
        "Every required property must be present. Use null for an unknown "
        "optional value, not an empty string. Numbers must be json numbers, "
        "not strings. Write Hindi text as plain UTF-8, not as escape "
        "sequences.\n"
        "Example of the required shape (values are placeholders, structure is "
        "not):\n"
        f"{_example_for(response_model)}\n"
    )


def _example_for(response_model: Type[BaseModel]) -> str:
    """A minimal instance-shaped example built from the model's own schema.

    Derived from the schema rather than hand-written, so it cannot drift away
    from the model the response is validated against.
    """
    schema = response_model.model_json_schema()
    definitions = schema.get("$defs", {})

    def sample(node: Dict[str, Any], depth: int = 0) -> Any:
        if "$ref" in node and depth < 4:
            ref = node["$ref"].rsplit("/", 1)[-1]
            return sample(definitions.get(ref, {}), depth + 1)
        for key in ("anyOf", "oneOf"):
            if key in node:
                options = [o for o in node[key] if o.get("type") != "null"]
                return sample(options[0], depth + 1) if options else None
        node_type = node.get("type")
        if node_type == "object" or "properties" in node:
            return {
                name: sample(prop, depth + 1)
                for name, prop in (node.get("properties") or {}).items()
            }
        if node_type == "array":
            if depth >= 3:
                return []
            return [sample(node.get("items") or {}, depth + 1)]
        if node_type == "number":
            return 0
        if node_type == "integer":
            return 0
        if node_type == "boolean":
            return False
        if "enum" in node:
            return node["enum"][0]
        return "string"

    return json.dumps(sample(schema), ensure_ascii=False, indent=None)


def _strip_fences(text: str) -> str:
    """Remove a markdown fence the model may have added despite instructions."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    body = stripped.split("\n", 1)[1] if "\n" in stripped else ""
    if body.rstrip().endswith("```"):
        body = body.rstrip()[: -3]
    return body.strip()


class DeepSeekClient(LLMProvider):
    """Thin, fully-instrumented wrapper over the DeepSeek chat-completions API."""

    name = "deepseek"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._http: Optional[httpx.Client] = None

    # ------------------------------------------------------------- config
    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def is_configured(self) -> bool:
        return bool(self._settings.DEEPSEEK_API_KEY)

    @property
    def model(self) -> str:
        return self._settings.DEEPSEEK_MODEL

    @property
    def vision_model(self) -> str:
        return self._settings.DEEPSEEK_VISION_MODEL or self._settings.DEEPSEEK_MODEL

    @property
    def supports_vision(self) -> bool:
        info = get_model_info(self.vision_model)
        # An unknown id is assumed capable: the registry lags new releases, and
        # the provider's own 400 is a better authority than a stale table.
        return info.supports_vision if info else True

    @property
    def supports_pdf(self) -> bool:
        # Chat completions accepts images, not PDFs. Callers holding a PDF
        # rasterise its pages instead.
        return False

    @property
    def required_env(self) -> List[str]:
        return ["DEEPSEEK_API_KEY"]

    def _client(self) -> httpx.Client:
        if self._http is None:
            self.require_configured()
            self._http = httpx.Client(
                base_url=self._settings.DEEPSEEK_BASE_URL.rstrip("/"),
                timeout=httpx.Timeout(self._settings.AI_TIMEOUT),
                headers={
                    "Authorization": f"Bearer {self._settings.DEEPSEEK_API_KEY}",
                    "Content-Type": "application/json",
                },
            )
        return self._http

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None

    # ------------------------------------------------------------ content
    def _render_content(self, blocks: List[Dict[str, Any]]) -> Any:
        """Translate neutral blocks into DeepSeek content parts."""
        parts: List[Dict[str, Any]] = []
        for block in blocks:
            kind = block.get("type")
            if kind == "text":
                parts.append({"type": "text", "text": block.get("text", "")})
            elif kind == "image":
                media_type = block.get("media_type") or "image/png"
                encoded = base64.standard_b64encode(block["data"]).decode("ascii")
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media_type};base64,{encoded}"},
                    }
                )
            elif kind == "pdf":
                raise ValueError(
                    "DeepSeek chat completions does not accept PDF input. "
                    "Render the pages to images before calling."
                )
            else:
                raise ValueError(f"Unsupported content block type: {kind!r}")

        # A text-only message is sent as a plain string: the parts form is only
        # needed for images, and the string form keeps prompt caching simple.
        if len(parts) == 1 and parts[0]["type"] == "text":
            return parts[0]["text"]
        return parts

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
        self.require_configured()
        settings = self._settings
        blocks = self.normalise_content(user_content)
        has_image = any(b.get("type") == "image" for b in blocks)
        model_id = model_override or (self.vision_model if has_image else self.model)

        if has_image and not self.supports_vision:
            return AICallResult(
                success=False, operation=operation, model_id=model_id,
                provider=self.name, prompt_version=prompt_version,
                error_code="VISION_NOT_SUPPORTED",
                error_message=(
                    f"Model {model_id!r} does not accept image input. Set "
                    f"DEEPSEEK_VISION_MODEL to a vision-capable model."
                ),
            )

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_prompt + _json_contract(response_model)},
            {"role": "user", "content": self._render_content(blocks)},
        ]
        if extra_retry_instruction:
            messages.append({"role": "user", "content": extra_retry_instruction})

        started = time.monotonic()
        attempts = 0
        result = AICallResult(
            success=False,
            operation=operation,
            model_id=model_id,
            provider=self.name,
            prompt_version=prompt_version,
        )
        last_error: Optional[str] = None

        while attempts <= settings.AI_RETRY_LIMIT:
            attempts += 1
            result.retry_count = attempts - 1
            try:
                response = self._send(
                    model_id=model_id,
                    messages=messages,
                    max_tokens=max_tokens or settings.AI_MAX_TOKENS,
                )
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                last_error = f"HTTP {status}: {exc.response.text[:300]}"
                if status in _RETRYABLE_STATUS and attempts <= settings.AI_RETRY_LIMIT:
                    delay = self._backoff_delay(attempts, exc.response)
                    logger.warning(
                        "deepseek_call_retry operation=%s model=%s attempt=%s "
                        "status=%s sleeping=%.2fs",
                        operation, model_id, attempts, status, delay,
                    )
                    time.sleep(delay)
                    continue
                result.duration_ms = int((time.monotonic() - started) * 1000)
                result.error_code = f"HTTP_{status}"
                result.error_message = last_error
                logger.error(
                    "deepseek_call_failed operation=%s model=%s status=%s",
                    operation, model_id, status,
                )
                return result
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempts <= settings.AI_RETRY_LIMIT:
                    delay = self._backoff_delay(attempts)
                    logger.warning(
                        "deepseek_call_retry operation=%s attempt=%s error=%s "
                        "sleeping=%.2fs",
                        operation, attempts, type(exc).__name__, delay,
                    )
                    time.sleep(delay)
                    continue
                result.duration_ms = int((time.monotonic() - started) * 1000)
                result.error_code = type(exc).__name__
                result.error_message = last_error[:1000]
                return result

            # --- the request itself succeeded ----------------------------
            result.duration_ms = int((time.monotonic() - started) * 1000)
            self._absorb_usage(result, response, model_id)

            choice = (response.get("choices") or [{}])[0]
            finish_reason = choice.get("finish_reason")
            result.stop_reason = finish_reason
            result.request_id = response.get("id")

            terminal = _TERMINAL_FINISH_REASONS.get(finish_reason or "")
            if terminal is not None:
                result.error_code, result.error_message = terminal
                logger.warning(
                    "deepseek_terminal_finish operation=%s model=%s reason=%s",
                    operation, model_id, finish_reason,
                )
                return result

            content = (choice.get("message") or {}).get("content") or ""
            result.raw_text = content.strip()

            # Documented: unparseable output comes back as spaces.
            if not result.raw_text:
                last_error = (
                    "Provider returned an empty body, which it does when the "
                    "output was not valid JSON."
                )
                if attempts <= settings.AI_RETRY_LIMIT:
                    logger.warning(
                        "deepseek_blank_json operation=%s attempt=%s - retrying",
                        operation, attempts,
                    )
                    time.sleep(self._backoff_delay(attempts))
                    continue
                result.error_code = "EMPTY_RESPONSE"
                result.error_message = last_error
                return result

            parsed, errors = self._parse(result.raw_text, response_model)
            if parsed is None:
                last_error = "; ".join(errors)[:1000]
                if attempts <= settings.AI_RETRY_LIMIT:
                    # Semantic retry: quote the failure back rather than
                    # re-asking blindly.
                    messages = messages[:2] + [
                        {
                            "role": "user",
                            "content": (
                                "Your previous reply could not be used. Fix "
                                "exactly these problems and reply again with "
                                "the complete json object only:\n"
                                + "\n".join(f"- {e}" for e in errors[:10])
                            ),
                        }
                    ]
                    logger.warning(
                        "deepseek_invalid_json operation=%s attempt=%s errors=%s",
                        operation, attempts, len(errors),
                    )
                    time.sleep(self._backoff_delay(attempts))
                    continue
                result.error_code = "UNPARSEABLE_RESPONSE"
                result.error_message = "Model response did not match the required schema"
                result.validation_errors = errors[:20]
                return result

            result.parsed = parsed
            result.success = True
            log_event(
                logger,
                "deepseek_call_ok",
                operation=operation,
                model=model_id,
                prompt_version=prompt_version,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cache_read=result.cache_read_tokens,
                duration_ms=result.duration_ms,
                retries=result.retry_count,
                est_cost_usd=f"{result.estimated_cost_usd:.6f}",
                pricing_band=result.pricing_basis.get("pricing_band"),
                request_id=result.request_id,
            )
            return result

        result.duration_ms = int((time.monotonic() - started) * 1000)
        result.error_code = "RETRIES_EXHAUSTED"
        result.error_message = last_error or "retry budget exhausted"
        return result

    def _send(
        self,
        *,
        model_id: str,
        messages: List[Dict[str, Any]],
        max_tokens: int,
    ) -> Dict[str, Any]:
        """Issue the request.

        Deliberately omits ``temperature`` and ``top_p``: both are ignored in
        thinking mode, and on the Flash model top_p is ignored outright, so
        sending them would imply control the API does not give us.
        """
        settings = self._settings
        payload: Dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": False,
            "response_format": {"type": "json_object"},
            "thinking": {"type": settings.DEEPSEEK_THINKING},
        }
        if settings.DEEPSEEK_THINKING == "enabled":
            payload["reasoning_effort"] = settings.AI_EFFORT

        response = self._client().post("/chat/completions", json=payload)
        response.raise_for_status()
        return response.json()

    @staticmethod
    def _parse(
        text: str, response_model: Type[TResponse]
    ) -> "tuple[Optional[TResponse], List[str]]":
        """Parse and validate, returning the instance or the reasons it failed."""
        try:
            payload = json.loads(_strip_fences(text))
        except json.JSONDecodeError as exc:
            return None, [f"response was not valid JSON ({exc.msg} at line {exc.lineno})"]
        if not isinstance(payload, dict):
            return None, ["response JSON was not an object"]
        try:
            return response_model.model_validate(payload), []
        except ValidationError as exc:
            return None, [
                f"{'.'.join(str(p) for p in error['loc']) or 'root'}: {error['msg']}"
                for error in exc.errors()
            ]

    def _backoff_delay(
        self, attempt: int, response: Optional[httpx.Response] = None
    ) -> float:
        """Exponential backoff with full jitter, honouring Retry-After."""
        if response is not None:
            retry_after = response.headers.get("retry-after")
            if retry_after:
                try:
                    return min(float(retry_after), 60.0)
                except ValueError:
                    pass
        base = self._settings.CELERY_RETRY_BACKOFF_SECONDS / 10.0 or 1.0
        ceiling = min(base * (2 ** (attempt - 1)), 30.0)
        return random.uniform(0, ceiling)  # noqa: S311 - jitter, not cryptography

    def _absorb_usage(
        self, result: AICallResult, response: Dict[str, Any], model_id: str
    ) -> None:
        usage = response.get("usage") or {}
        result.input_tokens = int(usage.get("prompt_tokens") or 0)
        result.output_tokens = int(usage.get("completion_tokens") or 0)
        # DeepSeek reports the cached share of the prompt explicitly.
        result.cache_read_tokens = int(usage.get("prompt_cache_hit_tokens") or 0)
        result.cache_write_tokens = 0

        served_model = response.get("model") or model_id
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

    # ------------------------------------------------------------- health
    def health(self) -> Dict[str, Any]:
        info = get_model_info(self.model)
        warnings = verify_configured_model(
            self.model, provider=self.name, env_var="DEEPSEEK_MODEL"
        )
        warnings += verify_vision_model(self.vision_model, provider=self.name)
        return {
            "provider": self.name,
            "configured": self.is_configured,
            "base_url": self._settings.DEEPSEEK_BASE_URL,
            "model": self.model,
            "model_known": info is not None,
            "model_display_name": info.display_name if info else None,
            "vision_model": self.vision_model,
            "supports_vision": self.supports_vision,
            "supports_pdf": self.supports_pdf,
            "qc_model": self._settings.qc_model,
            "max_tokens": self._settings.AI_MAX_TOKENS,
            "timeout_seconds": self._settings.AI_TIMEOUT,
            "retry_limit": self._settings.AI_RETRY_LIMIT,
            "effort": self._settings.AI_EFFORT,
            "thinking": self._settings.DEEPSEEK_THINKING,
            "required_env": self.required_env,
            "warnings": warnings,
        }

    def verify_model(self) -> Dict[str, Any]:
        """Confirm the configured models exist, by listing them.

        Called from the admin screen rather than at boot, so a network blip
        cannot stop the service from starting.
        """
        if not self.is_configured:
            return {
                "available": False,
                "provider": self.name,
                "model_id": self.model,
                "error": "NOT_CONFIGURED",
                "message": "DEEPSEEK_API_KEY is not set",
            }
        try:
            response = self._client().get("/models")
            response.raise_for_status()
            listed = response.json().get("data") or []
        except Exception as exc:  # noqa: BLE001 - surfaced to the admin UI as-is
            return {
                "available": False,
                "provider": self.name,
                "model_id": self.model,
                "error": type(exc).__name__,
                "message": str(exc)[:300],
            }

        available = {entry.get("id"): entry for entry in listed if entry.get("id")}
        entry = available.get(self.model, {})
        return {
            "available": self.model in available,
            "provider": self.name,
            "model_id": self.model,
            "display_name": entry.get("name"),
            "context_window": entry.get("context_window"),
            "max_output_tokens": entry.get("max_output_tokens"),
            "input_modalities": entry.get("input_modalities"),
            "vision_model": self.vision_model,
            "vision_model_available": self.vision_model in available,
            "models_offered": sorted(available),
        }
