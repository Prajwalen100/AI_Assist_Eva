# 04 — AI integration

The evaluation provider is **DeepSeek**. Nothing in the evaluation code names
a vendor: everything goes through `LLMProvider`, and `AI_PROVIDER` picks the
implementation.

## The contract

`backend/app/services/ai/base.py`

```python
class LLMProvider(ABC):
    name: str

    @property
    def is_configured(self) -> bool: ...
    @property
    def model(self) -> str: ...
    @property
    def vision_model(self) -> str: ...
    @property
    def supports_vision(self) -> bool: ...
    @property
    def supports_pdf(self) -> bool: ...
    @property
    def required_env(self) -> List[str]: ...

    def call_structured(self, *, system_prompt, user_content, response_model,
                        operation, prompt_version=None, model_override=None,
                        max_tokens=None, cache_system_prompt=True,
                        extra_retry_instruction=None) -> AICallResult: ...
    def health(self) -> Dict[str, Any]: ...
    def verify_model(self) -> Dict[str, Any]: ...
    def require_configured(self, action: str) -> None: ...
```

Message content is built from vendor-neutral helpers — `text_block()`,
`image_block(data, media_type)`, `pdf_block(data)` — and each provider renders
them into its own wire format. Callers never construct a vendor payload.

`call_structured` **always returns**; it does not raise on a provider error.
`AICallResult` carries `success`, `parsed` (the validated Pydantic model),
`error_code`, `error_message`, token counts, `duration_ms`, `retry_count`,
`estimated_cost_usd` and `pricing_basis`. A failure is data, so the caller can
record it and route the answer to a human.

## Registered providers

| `AI_PROVIDER` | Module | Default model | Vision model | Installed by default |
|---|---|---|---|---|
| `deepseek` | `services/ai/deepseek_client.py` | `deepseek-v4-pro` | `deepseek-flash` | yes |
| `anthropic` | `services/ai/anthropic_client.py` | `claude-opus-5-5` | same model | **no** — `pip install anthropic==0.125.0` |

Adding a provider is a new module plus one line in `PROVIDERS`
(`services/ai/provider.py`). An unknown `AI_PROVIDER` raises `ConfigError` at
startup, naming the valid choices.

The Anthropic provider reports itself unconfigured when its optional SDK is
absent, and `required_env` then includes the install command. It does not
crash on the first evaluation.

## DeepSeek specifics

All of this was read from DeepSeek's official documentation on **2026-12-14**,
not from recall. Several widely-known details are out of date: `deepseek-chat`
and `deepseek-reasoner` are not current model ids.

### Transport: httpx, not an SDK

DeepSeek publishes no first-party Python SDK. The documented alternative is
the OpenAI SDK pointed at `https://api.deepseek.com`. Taking that route would
add a large dependency, named for a different vendor, purely to issue one
`POST` — and would put an OpenAI package in a codebase whose requirements
forbid using OpenAI for evaluation. `deepseek_client.py` therefore speaks the
HTTP API directly through `httpx`, which is already a dependency.

### Models

| Model | Context | Max output | Vision | Role |
|---|---|---|---|---|
| `deepseek-v4-pro` (V4-Pro-0813) | 1 048 576 | 393 216 | **no — text only** | evaluation, QC, question extraction |
| `deepseek-flash` (V4.1-Flash-1214) | 1 048 576 | 393 216 | yes | OCR and any request containing an image |

V4-Pro being text-only is the reason for `DEEPSEEK_VISION_MODEL`. The client
**routes by content**: a request containing an image block automatically uses
the vision model. If no vision model is configured, it returns
`VISION_NOT_SUPPORTED` as a pre-flight result **without issuing a request**,
so a misconfiguration costs nothing.

### JSON mode

DeepSeek has no schema-constrained decoding. It has `response_format:
{"type": "json_object"}`, which requires that the word "json" **and an
example** appear in the prompt, and which returns a body of spaces with
`finish_reason: "stop"` when it cannot produce valid JSON.

The client compensates in four layers:

1. `_json_contract()` appends the response model's JSON Schema **and an
   example generated from that schema** to the system prompt. The example is
   derived, not written by hand, so it cannot drift from the model.
2. A blank or whitespace-only body is retried, then reported as
   `EMPTY_RESPONSE`.
3. Output is parsed, markdown fences tolerated, then validated with Pydantic.
4. A validation failure triggers **one semantic retry that quotes the
   validation errors back to the model**. Still invalid → `SCHEMA_INVALID`.

Nothing that fails this chain becomes a mark.

### Request shape

Sent: `model`, `messages`, `max_tokens`, `stream: false`,
`response_format`, `thinking: {"type": DEEPSEEK_THINKING}`, and
`reasoning_effort` when thinking is enabled.

**Never sent**: `temperature`, `top_p`, `frequency_penalty`,
`presence_penalty`. On these models `temperature` has no effect in thinking
mode, `top_p` is ignored by flash in non-thinking mode, and the two penalties
are deprecated. Sending a parameter that does nothing invites the belief that
it does something.

Forced or named `tool_choice` returns 400 in thinking mode. This codebase uses
no tools, so it does not arise.

### Failure mapping

| Condition | `error_code` | Retried |
|---|---|---|
| blank body | `EMPTY_RESPONSE` | once |
| invalid JSON / schema | `SCHEMA_INVALID` | once, semantically |
| `finish_reason: length` | `MAX_TOKENS_TRUNCATED` | no |
| `finish_reason: content_filter` | `CONTENT_FILTERED` | no |
| `finish_reason: insufficient_system_resource` | `PROVIDER_CAPACITY` | yes |
| HTTP 429 | `HTTP_429` | yes, honouring `Retry-After` |
| HTTP 5xx, timeout, connection error | `HTTP_5xx` / `TIMEOUT` | yes |
| HTTP 401/403 | `HTTP_401` | no |

Retries use exponential backoff with jitter, capped by `AI_RETRY_LIMIT`.

## Cost accounting

Every call writes an `ai_usage_logs` row. Costs are **estimates**, labelled as
such in the API, the dashboard and the Excel export.

DeepSeek prices per 1M tokens (as of **2026-12-14**), peak / off-peak:

| Model | Cache hit | Cache miss | Output |
|---|---|---|---|
| `deepseek-flash` | $0.006 / $0.003 | $0.30 / $0.15 | $1.20 / $0.60 |
| `deepseek-v4-pro` | $0.044 / $0.022 | $1.32 / $0.66 | $3.96 / $1.98 |

Off-peak is exactly half. **Peak is Monday–Friday 01:00–04:00 and 06:00–10:00
UTC**; all other hours and all weekends are off-peak.
`pricing_band(model_id, at)` resolves the band for the call's timestamp and
records it in `pricing_basis`.

Two details that are easy to get wrong and are handled explicitly:

- **Cached tokens are not billed twice.** `estimate_cost_usd` computes
  `uncached_input = max(input_tokens - cache_read_tokens, 0)` and prices the
  cached portion at the cache-hit rate.
- **Chinese public holidays are also off-peak** and are *not* modelled. A
  note saying so is written into `pricing_basis`, so the estimate is known to
  be an upper bound on those days rather than quietly wrong.

`AI_INPUT_COST_PER_MTOK` / `AI_OUTPUT_COST_PER_MTOK` override the table for a
model the registry does not know, so an unknown model id produces a configured
estimate instead of a silent zero.

## Where the model is called

| Operation | Prompt version | Model | Trigger |
|---|---|---|---|
| `question_extraction` | `qextract-v1.0.0` | text (vision if the paper is a scan) | coordinator, during setup |
| `ocr` | `ocr-v1.0.0` | vision | per page, when `OCR_PROVIDER` is a vision provider |
| `evaluation` | `eval-v1.0.0` | text | per answer |
| `quality_check` | `qc-v1.0.0` | `DEEPSEEK_QC_MODEL` | **selectively** — see below |

### The selective quality check

`should_run_quality_check()` runs the level-2 check when any of these hold:

- evaluation confidence is below the configured threshold;
- the mark sits within a configured margin of a grade boundary;
- OCR confidence at evaluation time was low;
- a teacher asked for it.

Running it on every answer would roughly double the bill for little gain.

**The two scores are never averaged.** A material disagreement sets
`manual_review_required` and records both figures with the checker's reason.
Two models splitting the difference is not a better mark; it is a worse one
with the disagreement hidden.

## Hard rules enforced in code

- `require_configured()` is called before every evaluation; the endpoint
  returns `503 AI_NOT_CONFIGURED` with the variable to set.
- No model id is hardcoded. They come from settings, and the registry warns at
  startup about an id it does not know.
- API keys never reach the frontend. `/admin/ai-configuration` returns
  presence booleans.
- Logs are scrubbed by `SecretRedactingFilter` before emission.
- The model cannot publish. No prompt, task or service can reach
  `POST /exams/{id}/publish`; that endpoint requires a teacher JWT with
  `can_publish`.
