"""Known models, their pricing, and configuration verification.

Why a registry: Phase 5 forbids hardcoding a model identifier *in logic*, and
Phase 14 requires per-call cost tracking. Those pull in opposite directions -
cost needs a price for whatever model is configured. The registry is the single
place prices live, it is overridable by environment variable, and an unknown
model is reported rather than silently priced at zero.

Prices are USD per million tokens and change at the vendor's discretion. Every
figure derived from them is labelled "estimated" and is never presented as a
billed amount (Phase 14).

DeepSeek bills on a clock
-------------------------
DeepSeek charges half price outside peak hours, so the same call costs
different amounts depending on when it ran. The registry stores peak rates and
applies the discount from the call's own timestamp, recording which band was
used in ``pricing_basis`` so the dashboard can explain a number. One case it
cannot model: DeepSeek treats Chinese public holidays as off-peak in full, and
the service has no holiday calendar, so an estimate for a holiday may be up to
2x too high. That is recorded in the basis rather than hidden.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from app.core.logging import get_logger

logger = get_logger(__name__)

#: Date the Anthropic figures below were verified.
PRICING_AS_OF = "2026-11-03"
#: Date the DeepSeek figures below were read from api-docs.deepseek.com.
DEEPSEEK_PRICING_AS_OF = "2026-12-14"

#: DeepSeek peak windows, in UTC hours [start, end), Monday-Friday only.
#: Source: api-docs.deepseek.com/quick_start/pricing.
DEEPSEEK_PEAK_WINDOWS_UTC: Tuple[Tuple[int, int], ...] = ((1, 4), (6, 10))
#: Off-peak rates are half the peak rates.
DEEPSEEK_OFFPEAK_MULTIPLIER = 0.5


@dataclass(frozen=True)
class ModelInfo:
    model_id: str
    display_name: str
    provider: str
    #: Peak rates. Off-peak is derived, for providers that have an off-peak.
    input_cost_per_mtok: float
    output_cost_per_mtok: float
    cache_read_cost_per_mtok: float
    context_window: int
    max_output_tokens: int = 0
    supports_vision: bool = True
    #: Whether the provider halves prices outside peak hours.
    has_offpeak_pricing: bool = False
    #: Anthropic's current Opus/Sonnet reject sampling parameters and cannot
    #: disable thinking. DeepSeek accepts `temperature` but ignores it in
    #: thinking mode - a different rule, hence a per-model flag.
    rejects_sampling_params: bool = False


_MODELS: Dict[str, ModelInfo] = {
    m.model_id: m
    for m in [
        # ----------------------------------------------------- DeepSeek
        # Source: api-docs.deepseek.com/quick_start/pricing and /api/list-models,
        # read 2026-12-14. Prices are the PEAK column; off-peak is half.
        ModelInfo(
            "deepseek-v4-pro", "DeepSeek V4 Pro", "deepseek",
            input_cost_per_mtok=1.32, output_cost_per_mtok=3.96,
            cache_read_cost_per_mtok=0.044,
            context_window=1_048_576, max_output_tokens=393_216,
            supports_vision=False, has_offpeak_pricing=True,
        ),
        ModelInfo(
            "deepseek-flash", "DeepSeek V4.1 Flash", "deepseek",
            input_cost_per_mtok=0.30, output_cost_per_mtok=1.20,
            cache_read_cost_per_mtok=0.006,
            context_window=1_048_576, max_output_tokens=393_216,
            supports_vision=True, has_offpeak_pricing=True,
        ),
        # ---------------------------------------------------- Anthropic
        ModelInfo("claude-opus-5-5", "Claude Opus 5.5", "anthropic",
                  4.00, 20.00, 0.20, 1_000_000, 128_000,
                  rejects_sampling_params=True),
        ModelInfo("claude-opus-5", "Claude Opus 5", "anthropic",
                  5.00, 25.00, 0.50, 1_000_000, 128_000,
                  rejects_sampling_params=True),
        ModelInfo("claude-sonnet-5-5", "Claude Sonnet 5.5", "anthropic",
                  2.00, 10.00, 0.10, 1_000_000, 128_000,
                  rejects_sampling_params=True),
        ModelInfo("claude-haiku-5-5", "Claude Haiku 5.5", "anthropic",
                  0.10, 0.50, 0.01, 1_000_000, 128_000,
                  rejects_sampling_params=True),
    ]
}

#: Models considered appropriate as the primary evaluator, per provider.
#: A deployment that deliberately trades accuracy for cost is warned, not
#: blocked - which model marks a student's work is the college's decision.
RECOMMENDED_EVALUATION_MODELS: Dict[str, Tuple[str, ...]] = {
    "deepseek": ("deepseek-v4-pro",),
    "anthropic": ("claude-opus-5-5", "claude-opus-5"),
}

#: Models that can read images, per provider, for the vision paths
#: (handwriting OCR and question-paper extraction).
RECOMMENDED_VISION_MODELS: Dict[str, Tuple[str, ...]] = {
    "deepseek": ("deepseek-flash",),
    "anthropic": ("claude-opus-5-5", "claude-sonnet-5-5"),
}


def get_model_info(model_id: str) -> Optional[ModelInfo]:
    return _MODELS.get(model_id)


def known_model_ids(provider: Optional[str] = None) -> List[str]:
    return sorted(
        model_id
        for model_id, info in _MODELS.items()
        if provider is None or info.provider == provider
    )


def pricing_band(
    model_id: str, at: Optional[datetime] = None
) -> Tuple[str, float]:
    """Which price band a call falls in, and the multiplier to apply.

    Returns ``("standard", 1.0)`` for providers with flat pricing.
    """
    info = get_model_info(model_id)
    if info is None or not info.has_offpeak_pricing:
        return "standard", 1.0

    moment = (at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if moment.weekday() >= 5:  # Saturday, Sunday: off-peak all day.
        return "off_peak", DEEPSEEK_OFFPEAK_MULTIPLIER
    hour = moment.hour
    for start, end in DEEPSEEK_PEAK_WINDOWS_UTC:
        if start <= hour < end:
            return "peak", 1.0
    return "off_peak", DEEPSEEK_OFFPEAK_MULTIPLIER


def estimate_cost_usd(
    model_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    input_override: float = 0.0,
    output_override: float = 0.0,
    at: Optional[datetime] = None,
) -> Dict[str, object]:
    """Estimate the cost of one call.

    Returns the figure plus the basis it was computed from, so the AI-cost
    dashboard can show *why* a number is what it is and flag when a model's
    price was unknown.

    ``input_tokens`` is the full prompt count; ``cache_read_tokens`` is the part
    of it that was served from cache and is billed at the cheaper rate, so the
    cached portion is subtracted rather than charged twice.
    """
    info = get_model_info(model_id)
    band, multiplier = pricing_band(model_id, at)

    in_rate = input_override or (info.input_cost_per_mtok if info else 0.0)
    out_rate = output_override or (info.output_cost_per_mtok if info else 0.0)
    cache_rate = info.cache_read_cost_per_mtok if info else 0.0
    if not (input_override or output_override):
        in_rate *= multiplier
        out_rate *= multiplier
    cache_rate *= multiplier

    uncached_input = max(input_tokens - cache_read_tokens, 0)
    # Cache writes bill at roughly 1.25x the input rate on Anthropic; DeepSeek
    # does not bill for cache writes separately and reports none, so the term
    # contributes nothing there.
    cost = (
        uncached_input * in_rate
        + output_tokens * out_rate
        + cache_read_tokens * cache_rate
        + cache_write_tokens * in_rate * 1.25
    ) / 1_000_000.0

    basis: Dict[str, object] = {
        "model_id": model_id,
        "provider": info.provider if info else "unknown",
        "model_known": info is not None,
        "input_per_mtok": round(in_rate, 6),
        "output_per_mtok": round(out_rate, 6),
        "cache_read_per_mtok": round(cache_rate, 6),
        "pricing_band": band,
        "source": "env_override" if (input_override or output_override) else "registry",
        "pricing_as_of": (
            DEEPSEEK_PRICING_AS_OF
            if info and info.provider == "deepseek"
            else PRICING_AS_OF
        ),
        "is_estimate": True,
    }
    if info is not None and info.has_offpeak_pricing:
        basis["note"] = (
            "Off-peak discount applied by UTC clock. Chinese public holidays "
            "are off-peak in full and are not modelled, so a holiday estimate "
            "may be up to 2x too high."
        )

    return {"estimated_cost_usd": round(cost, 8), "pricing_basis": basis}


def verify_configured_model(
    model_id: str,
    *,
    provider: str = "deepseek",
    env_var: str = "DEEPSEEK_MODEL",
    cost_env_vars: Tuple[str, str] = (
        "AI_INPUT_COST_PER_MTOK",
        "AI_OUTPUT_COST_PER_MTOK",
    ),
) -> List[str]:
    """Check the configured model at startup. Returns warnings, never raises.

    A model released after this registry was written is legitimate, so an
    unrecognised id is a warning (with cost tracking degraded), not a failure.
    """
    warnings: List[str] = []
    info = get_model_info(model_id)
    if info is None:
        warnings.append(
            f"{env_var}={model_id!r} is not in the local model registry. "
            f"The call will still be attempted, but cost estimates will read "
            f"0.00 until a price is set via {cost_env_vars[0]} / "
            f"{cost_env_vars[1]}. Known ids for provider {provider!r}: "
            f"{', '.join(known_model_ids(provider)) or 'none'}"
        )
        return warnings

    if info.provider != provider:
        warnings.append(
            f"{env_var}={model_id!r} is a {info.provider} model but "
            f"AI_PROVIDER={provider!r}. The request will be sent to "
            f"{provider} and will almost certainly be rejected."
        )
        return warnings

    recommended = RECOMMENDED_EVALUATION_MODELS.get(provider, ())
    if recommended and model_id not in recommended:
        warnings.append(
            f"{env_var}={model_id!r} ({info.display_name}) is not one of the "
            f"models this platform is calibrated against "
            f"({', '.join(recommended)}). Evaluation will run; expect more "
            f"answers to be flagged for manual review."
        )
    return warnings


def verify_vision_model(model_id: str, *, provider: str = "deepseek") -> List[str]:
    """Warn when the model chosen for image work cannot read images."""
    warnings: List[str] = []
    info = get_model_info(model_id)
    if info is None:
        warnings.append(
            f"Vision model {model_id!r} is not in the local registry; whether "
            f"it accepts images is unknown."
        )
    elif not info.supports_vision:
        warnings.append(
            f"Vision model {model_id!r} ({info.display_name}) does not accept "
            f"image input. Handwriting OCR and question-paper extraction will "
            f"fail until a vision-capable model is configured "
            f"({', '.join(RECOMMENDED_VISION_MODELS.get(provider, ())) or 'none known'})."
        )
    return warnings
