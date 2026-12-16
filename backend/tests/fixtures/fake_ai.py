"""A stand-in for the configured LLM provider, used by the automated tests.

Phase 15 requires mocked model responses in unit tests and real API calls only
in separately-run integration tests. This fake subclasses the real
:class:`LLMProvider` contract - including usage accounting and cost estimation -
so tests exercise the production code path rather than a parallel one, and so a
method added to the contract fails here loudly instead of being silently
unexercised.
"""
from __future__ import annotations

import uuid
from typing import Any, Callable, Dict, List, Optional, Type

from pydantic import BaseModel

from app.core.config import get_settings
from app.services.ai.base import AICallResult, LLMProvider
from app.services.ai.model_registry import estimate_cost_usd


class FakeAIProvider(LLMProvider):
    """Returns scripted responses and records every call made."""

    name = "fake"

    def __init__(
        self,
        responses: Optional[Dict[str, Any]] = None,
        *,
        configured: bool = True,
        fail_with: Optional[str] = None,
        model: str = "deepseek-v4-pro",
        vision_model: str = "deepseek-flash",
    ) -> None:
        #: operation name -> payload dict, a BaseModel, or a callable(kwargs).
        self.responses: Dict[str, Any] = responses or {}
        self._configured = configured
        self.fail_with = fail_with
        self._model = model
        self._vision_model = vision_model
        self.calls: List[Dict[str, Any]] = []

    @property
    def is_configured(self) -> bool:
        return self._configured

    @property
    def model(self) -> str:
        return self._model

    @property
    def vision_model(self) -> str:
        return self._vision_model

    @property
    def supports_vision(self) -> bool:
        return True

    @property
    def required_env(self) -> List[str]:
        return ["DEEPSEEK_API_KEY"]

    def health(self) -> Dict[str, Any]:
        return {
            "provider": self.name,
            "configured": self._configured,
            "model": self._model,
        }

    def verify_model(self) -> Dict[str, Any]:
        return {"available": self._configured, "model_id": self._model}

    def call_structured(
        self,
        *,
        system_prompt: str,
        user_content: Any,
        response_model: Type[BaseModel],
        operation: str,
        prompt_version: Optional[str] = None,
        model_override: Optional[str] = None,
        max_tokens: Optional[int] = None,
        cache_system_prompt: bool = True,
        extra_retry_instruction: Optional[str] = None,
    ) -> AICallResult:
        self.calls.append(
            {
                "operation": operation,
                "system_prompt": system_prompt,
                "user_content": user_content,
                "response_model": response_model.__name__,
                "prompt_version": prompt_version,
                "model_override": model_override,
                # Recorded because it is load-bearing: a transcription call
                # that inherits the per-answer default comes back truncated.
                "max_tokens": max_tokens,
                "cache_system_prompt": cache_system_prompt,
            }
        )
        model_id = model_override or self._model
        settings = get_settings()

        if self.fail_with:
            return AICallResult(
                success=False,
                operation=operation,
                model_id=model_id,
                provider=self.name,
                prompt_version=prompt_version,
                error_code=self.fail_with,
                error_message=f"simulated {self.fail_with}",
                retry_count=settings.AI_RETRY_LIMIT,
                duration_ms=120,
            )

        payload = self.responses.get(operation)
        if payload is None:
            return AICallResult(
                success=False,
                operation=operation,
                model_id=model_id,
                provider=self.name,
                prompt_version=prompt_version,
                error_code="NO_FIXTURE",
                error_message=f"no scripted response for operation {operation!r}",
            )
        if callable(payload):
            payload = payload(self.calls[-1])
        parsed = payload if isinstance(payload, BaseModel) else response_model(**payload)

        input_tokens, output_tokens = 3200, 650
        costing = estimate_cost_usd(
            model_id, input_tokens=input_tokens, output_tokens=output_tokens
        )
        return AICallResult(
            success=True,
            operation=operation,
            model_id=model_id,
            provider=self.name,
            prompt_version=prompt_version,
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=2900 if cache_system_prompt else 0,
            duration_ms=1850,
            stop_reason="stop",
            request_id=f"req_{uuid.uuid4().hex[:16]}",
            estimated_cost_usd=float(costing["estimated_cost_usd"]),
            pricing_basis=dict(costing["pricing_basis"]),
        )

    # ---------------------------------------------------------- assertions
    def calls_for(self, operation: str) -> List[Dict[str, Any]]:
        return [c for c in self.calls if c["operation"] == operation]

    def last_user_content(self, operation: str) -> str:
        calls = self.calls_for(operation)
        if not calls:
            return ""
        content = calls[-1]["user_content"]
        return content if isinstance(content, str) else str(content)


def evaluation_payload(
    question_id: uuid.UUID,
    *,
    maximum_marks: float = 10.0,
    awarded: float = 8.0,
    criteria: Optional[List[Dict[str, Any]]] = None,
    confidence: float = 0.92,
    manual_review: bool = False,
    reasons: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """A well-formed evaluation response matching the default test rubric."""
    if criteria is None:
        half = maximum_marks / 2
        first = min(half, awarded)
        criteria = [
            {
                "criterion": "परिभाषा",
                "maximum_marks": half,
                "awarded_marks": first,
                "evidence": "समाजीकरण वह प्रक्रिया है जिसके द्वारा व्यक्ति सीखता है",
                "feedback": "परिभाषा सही है।",
            },
            {
                "criterion": "उदाहरण",
                "maximum_marks": half,
                "awarded_marks": round(awarded - first, 2),
                "evidence": "परिवार बालक की प्रथम पाठशाला है",
                "feedback": "उदाहरण प्रासंगिक है।",
            },
        ]
    return {
        "question_id": str(question_id),
        "maximum_marks": maximum_marks,
        "awarded_marks": awarded,
        "criterion_scores": criteria,
        "strengths": ["संकल्पनात्मक स्पष्टता"],
        "missing_concepts": ["सहकर्मी समूह की भूमिका"],
        "incorrect_concepts": [],
        "feedback_hindi": "उत्तर अच्छा है। कुछ बिंदुओं का विस्तार आवश्यक है।",
        "feedback_english": "Good answer; some points need expansion.",
        "evaluation_confidence": confidence,
        "manual_review_required": manual_review,
        "review_reasons": reasons or [],
    }


def quality_check_payload(
    question_id: uuid.UUID,
    *,
    suggested: float = 8.0,
    agrees: bool = True,
    overlooked: Optional[List[str]] = None,
    reason: str = "",
) -> Dict[str, Any]:
    return {
        "question_id": str(question_id),
        "rubric_followed": agrees,
        "marks_supported_by_evidence": agrees,
        "overlooked_valid_concepts": overlooked or [],
        "scoring_internally_consistent": agrees,
        "suggested_marks": suggested,
        "disagreement_reason": reason,
        "recommend_manual_review": not agrees,
        "confidence": 0.88,
    }
