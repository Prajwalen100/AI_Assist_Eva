"""DeepSeek provider behaviour, exercised against a mock transport.

Phase 15: automated tests mock the provider; real API calls live behind the
`live_api` marker. Every request here is served by httpx.MockTransport, so the
production request-building, parsing, retry and costing code runs without a
credential or a network.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
import pytest
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.services.ai.base import image_block, text_block
from app.services.ai.deepseek_client import DeepSeekClient
from app.services.ai.model_registry import estimate_cost_usd, pricing_band


class Reply(BaseModel):
    """A small response schema, standing in for the evaluation contract."""

    answer: str
    score: float
    tags: List[str] = Field(default_factory=list)


def _completion(
    content: str,
    *,
    finish_reason: str = "stop",
    model: str = "deepseek-v4-pro",
    usage: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    return {
        "id": "chatcmpl-test-1",
        "model": model,
        "choices": [
            {"index": 0, "finish_reason": finish_reason,
             "message": {"role": "assistant", "content": content}}
        ],
        "usage": usage
        or {
            "prompt_tokens": 1200,
            "completion_tokens": 300,
            "prompt_cache_hit_tokens": 1000,
            "prompt_cache_miss_tokens": 200,
        },
    }


def _client(handler, **overrides) -> DeepSeekClient:
    """A DeepSeekClient whose transport is the given handler."""
    settings = Settings(
        DEEPSEEK_API_KEY="sk-deepseek-test-key",
        AI_RETRY_LIMIT=overrides.pop("AI_RETRY_LIMIT", 1),
        # The smallest backoff the setting allows, so retry tests stay quick.
        CELERY_RETRY_BACKOFF_SECONDS=overrides.pop(
            "CELERY_RETRY_BACKOFF_SECONDS", 1
        ),
        **overrides,
    )
    client = DeepSeekClient(settings)
    client._http = httpx.Client(
        base_url=settings.DEEPSEEK_BASE_URL,
        transport=httpx.MockTransport(handler),
    )
    return client


def test_request_shape_matches_the_documented_api():
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=_completion('{"answer":"ok","score":7}'))

    result = _client(handler).call_structured(
        system_prompt="You are a marker.",
        user_content="Mark this answer.",
        response_model=Reply,
        operation="evaluation",
        prompt_version="eval-v1.0.0",
    )

    assert result.success is True
    assert captured["url"].endswith("/chat/completions")
    body = captured["body"]
    assert body["model"] == "deepseek-v4-pro"
    assert body["response_format"] == {"type": "json_object"}
    assert body["thinking"] == {"type": "enabled"}
    assert body["reasoning_effort"] == "high"
    assert body["stream"] is False
    # Sampling parameters are never sent: they are ignored in thinking mode, so
    # sending them would imply control the API does not give us.
    assert "temperature" not in body
    assert "top_p" not in body
    # A text-only turn goes as a plain string, not a one-element parts array.
    assert body["messages"][1]["content"] == "Mark this answer."


def test_system_prompt_carries_the_json_contract():
    """JSON mode needs the word "json", the schema, and an example."""
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=_completion('{"answer":"ok","score":1}'))

    _client(handler).call_structured(
        system_prompt="SYSTEM-PROMPT-MARKER",
        user_content="go",
        response_model=Reply,
        operation="evaluation",
    )
    system = captured["body"]["messages"][0]["content"]
    assert system.startswith("SYSTEM-PROMPT-MARKER")
    assert "json" in system
    assert '"score"' in system          # the schema
    assert '{"answer":' in system.replace(" ", "")  # the example instance


def test_images_route_to_the_vision_model_as_data_urls():
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json=_completion('{"answer":"ok","score":2}', model="deepseek-flash"),
        )

    client = _client(handler)
    result = client.call_structured(
        system_prompt="read it",
        user_content=[image_block(b"\x89PNG-bytes", "image/png"), text_block("page 1")],
        response_model=Reply,
        operation="ocr_vision",
    )

    body = captured["body"]
    # The evaluation model is text-only, so an image request must not go there.
    assert body["model"] == "deepseek-flash"
    parts = body["messages"][1]["content"]
    assert parts[0]["type"] == "image_url"
    assert parts[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert parts[1] == {"type": "text", "text": "page 1"}
    assert result.success is True


def test_text_only_vision_model_is_refused_before_the_request():
    """A misconfiguration must not be discovered as a provider 400."""
    calls: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json=_completion("{}"))

    client = _client(handler, DEEPSEEK_VISION_MODEL="deepseek-v4-pro")
    result = client.call_structured(
        system_prompt="read it",
        user_content=[image_block(b"png", "image/png")],
        response_model=Reply,
        operation="ocr_vision",
    )
    assert result.success is False
    assert result.error_code == "VISION_NOT_SUPPORTED"
    assert "DEEPSEEK_VISION_MODEL" in (result.error_message or "")
    assert calls == []


def test_pdf_content_is_rejected_rather_than_silently_dropped():
    from app.services.ai.base import pdf_block

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request should be made")

    client = _client(handler)
    assert client.supports_pdf is False
    with pytest.raises(ValueError, match="PDF"):
        client.call_structured(
            system_prompt="read it",
            user_content=[pdf_block(b"%PDF-1.7")],
            response_model=Reply,
            operation="question_extraction",
        )


def test_blank_body_is_a_failure_not_an_empty_evaluation():
    """Documented behaviour: unparseable output comes back as spaces."""
    attempts: List[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(200, json=_completion("   "))

    result = _client(handler).call_structured(
        system_prompt="s", user_content="u", response_model=Reply,
        operation="evaluation",
    )
    assert result.success is False
    assert result.error_code == "EMPTY_RESPONSE"
    # Retried once (AI_RETRY_LIMIT=1) before giving up.
    assert len(attempts) == 2
    assert result.retry_count == 1


def test_invalid_json_is_retried_with_the_errors_quoted_back():
    bodies: List[Dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            # Valid JSON, wrong shape: score is required and must be a number.
            return httpx.Response(200, json=_completion('{"answer":"ok"}'))
        return httpx.Response(200, json=_completion('{"answer":"ok","score":5}'))

    result = _client(handler).call_structured(
        system_prompt="s", user_content="u", response_model=Reply,
        operation="evaluation",
    )
    assert result.success is True
    assert result.retry_count == 1
    retry_turn = bodies[1]["messages"][-1]["content"]
    assert "score" in retry_turn  # the specific failure, not a bare "try again"


def test_markdown_fences_are_tolerated():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_completion('```json\n{"answer":"ok","score":3}\n```'),
        )

    result = _client(handler).call_structured(
        system_prompt="s", user_content="u", response_model=Reply,
        operation="evaluation",
    )
    assert result.success is True
    assert result.parsed.score == 3


def test_truncation_is_reported_rather_than_parsed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_completion('{"answer":"ok","sco', finish_reason="length"),
        )

    result = _client(handler).call_structured(
        system_prompt="s", user_content="u", response_model=Reply,
        operation="evaluation",
    )
    assert result.success is False
    assert result.error_code == "MAX_TOKENS_TRUNCATED"
    assert "AI_MAX_TOKENS" in (result.error_message or "")


def test_rate_limit_is_retried_then_surfaced():
    statuses: List[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        statuses.append(429)
        return httpx.Response(429, json={"error": "slow down"},
                              headers={"retry-after": "0"})

    result = _client(handler).call_structured(
        system_prompt="s", user_content="u", response_model=Reply,
        operation="evaluation",
    )
    assert result.success is False
    assert result.error_code == "HTTP_429"
    assert len(statuses) == 2
    assert result.retry_count == 1


def test_usage_and_cost_come_from_the_response_not_a_guess():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_completion(
                '{"answer":"ok","score":9}',
                usage={
                    "prompt_tokens": 10_000,
                    "completion_tokens": 2_000,
                    "prompt_cache_hit_tokens": 8_000,
                    "prompt_cache_miss_tokens": 2_000,
                },
            ),
        )

    result = _client(handler).call_structured(
        system_prompt="s", user_content="u", response_model=Reply,
        operation="evaluation", prompt_version="eval-v1.0.0",
    )
    assert result.input_tokens == 10_000
    assert result.output_tokens == 2_000
    assert result.cache_read_tokens == 8_000
    assert result.estimated_cost_usd > 0
    assert result.pricing_basis["is_estimate"] is True
    assert result.pricing_basis["provider"] == "deepseek"

    fields = result.usage_log_fields()
    assert fields["provider"] == "deepseek"
    assert fields["model_id"] == "deepseek-v4-pro"
    assert fields["request_id"] == "chatcmpl-test-1"


def test_cached_prompt_tokens_are_not_billed_twice():
    """`prompt_tokens` includes the cached share, so it must be subtracted."""
    all_fresh = estimate_cost_usd(
        "deepseek-v4-pro", input_tokens=10_000, output_tokens=0,
        at=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),
    )
    mostly_cached = estimate_cost_usd(
        "deepseek-v4-pro", input_tokens=10_000, output_tokens=0,
        cache_read_tokens=9_000,
        at=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc),
    )
    assert mostly_cached["estimated_cost_usd"] < all_fresh["estimated_cost_usd"] / 5


@pytest.mark.parametrize(
    "moment, expected",
    [
        # Monday 02:00 UTC and 07:00 UTC are inside the documented peak windows.
        (datetime(2026, 12, 14, 2, 30, tzinfo=timezone.utc), "peak"),
        (datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc), "peak"),
        # Monday 12:00 is between them; Saturday is off-peak all day.
        (datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc), "off_peak"),
        (datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc), "off_peak"),
    ],
)
def test_pricing_band_follows_the_published_utc_windows(moment, expected):
    band, multiplier = pricing_band("deepseek-v4-pro", moment)
    assert band == expected
    assert multiplier == (1.0 if expected == "peak" else 0.5)


def test_flat_priced_models_report_a_standard_band():
    band, multiplier = pricing_band("claude-opus-5-5")
    assert (band, multiplier) == ("standard", 1.0)


def test_unconfigured_client_raises_before_building_a_request():
    from app.core.errors import AINotConfiguredError

    client = DeepSeekClient(Settings(DEEPSEEK_API_KEY=None))
    assert client.is_configured is False
    with pytest.raises(AINotConfiguredError) as exc:
        client.call_structured(
            system_prompt="s", user_content="u", response_model=Reply,
            operation="evaluation",
        )
    assert "DEEPSEEK_API_KEY" in str(exc.value.details["required_env"])
