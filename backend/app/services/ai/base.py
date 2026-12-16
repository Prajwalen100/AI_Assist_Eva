"""Provider-neutral LLM contract (Phase 5).

Why this layer exists
---------------------
The platform evaluates answers through a configured LLM provider, not through
one vendor's SDK. Everything above this module - the evaluator, the quality
check, question extraction, vision OCR - speaks only to :class:`LLMProvider`
and reads :class:`AICallResult`. Swapping DeepSeek for another provider is a
configuration change plus one new file in this package, never an edit to the
evaluation logic.

Two things are deliberately *not* vendor-shaped:

*Content blocks.* Callers build neutral blocks with :func:`text_block`,
:func:`image_block` and :func:`pdf_block`. Each provider translates them into
its own wire format, and declares through ``supports_vision`` /
``supports_pdf`` what it can actually accept - so a caller holding a PDF can
rasterise it instead of discovering the limitation as a 400 at runtime.

*Structured output.* Callers pass a Pydantic model and get a validated
instance back, or a failure. How the provider gets there - a schema-constrained
decode, a JSON mode, or a re-ask - is the provider's problem. No caller ever
parses model output itself (Phase 7: do not blindly trust model-generated
JSON).
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type, TypeVar

from pydantic import BaseModel

TResponse = TypeVar("TResponse", bound=BaseModel)


# --------------------------------------------------------------- content
def text_block(text: str) -> Dict[str, Any]:
    return {"type": "text", "text": text}


def image_block(data: bytes, media_type: str = "image/png") -> Dict[str, Any]:
    """Raw image bytes. Providers base64-encode as their wire format needs."""
    return {"type": "image", "data": data, "media_type": media_type}


def pdf_block(data: bytes) -> Dict[str, Any]:
    """A whole PDF. Only providers with ``supports_pdf`` accept one."""
    return {"type": "pdf", "data": data, "media_type": "application/pdf"}


# ---------------------------------------------------------------- result
@dataclass
class AICallResult:
    """Everything the platform records about one LLM call (Phase 14)."""

    success: bool
    operation: str
    model_id: str
    provider: str = "unknown"
    prompt_version: Optional[str] = None

    parsed: Optional[BaseModel] = None
    raw_text: str = ""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    duration_ms: int = 0
    retry_count: int = 0
    stop_reason: Optional[str] = None
    request_id: Optional[str] = None

    estimated_cost_usd: float = 0.0
    pricing_basis: Dict[str, Any] = field(default_factory=dict)

    error_code: Optional[str] = None
    error_message: Optional[str] = None
    validation_errors: List[str] = field(default_factory=list)

    def usage_log_fields(self) -> Dict[str, Any]:
        """Shape accepted by :class:`app.db.models.AIUsageLog`."""
        return {
            "operation": self.operation,
            "provider": self.provider,
            "model_id": self.model_id,
            "prompt_version": self.prompt_version,
            "request_id": self.request_id,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "duration_ms": self.duration_ms,
            "retry_count": self.retry_count,
            "stop_reason": self.stop_reason,
            "estimated_cost_usd": self.estimated_cost_usd,
            "pricing_basis": self.pricing_basis,
            "success": self.success,
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


# -------------------------------------------------------------- contract
class LLMProvider(abc.ABC):
    """What the platform needs from any evaluation provider."""

    #: Short stable identifier, persisted on every usage row.
    name: str = "unknown"

    # ------------------------------------------------------------ config
    @property
    @abc.abstractmethod
    def is_configured(self) -> bool:
        """True when this deployment holds the credentials to make a call."""

    @property
    @abc.abstractmethod
    def model(self) -> str:
        """The model used for evaluation."""

    @property
    def vision_model(self) -> str:
        """The model used when the request contains images."""
        return self.model

    @property
    def supports_vision(self) -> bool:
        return False

    @property
    def supports_pdf(self) -> bool:
        return False

    @property
    def required_env(self) -> List[str]:
        """Environment variables a deployment must set to enable this provider."""
        return []

    # ------------------------------------------------------------- calls
    @abc.abstractmethod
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

        Never raises for an API failure: the failure is returned on the result
        so the caller can persist a usage row and flag the answer for review.
        Raises only
        :class:`app.core.errors.AINotConfiguredError`, which is a deployment
        fault rather than a runtime one.
        """

    @abc.abstractmethod
    def health(self) -> Dict[str, Any]:
        """Configuration report for the admin screen. Makes no API call."""

    @abc.abstractmethod
    def verify_model(self) -> Dict[str, Any]:
        """Ask the provider whether the configured model exists. Makes a call."""

    # ------------------------------------------------------------ errors
    def require_configured(self, action: str = "AI evaluation") -> None:
        from app.core.errors import AINotConfiguredError

        if self.is_configured:
            return
        env = ", ".join(self.required_env) or "the provider credentials"
        raise AINotConfiguredError(
            f"{action} is not configured: provider {self.name!r} has no "
            f"credentials. Set {env} to enable it. Answers can still be "
            f"transcribed and marked manually.",
            details={"provider": self.name, "required_env": self.required_env},
        )

    @staticmethod
    def normalise_content(user_content: Any) -> List[Dict[str, Any]]:
        """Accept a bare string or a list of neutral blocks."""
        if isinstance(user_content, list):
            return list(user_content)
        return [text_block(str(user_content))]
