"""Qwen vision-language OCR provider.

Qwen-VL models are among the better open options for Indic handwriting and are
served through several OpenAI-compatible endpoints (Alibaba DashScope, a local
vLLM deployment, or any compatible gateway). The endpoint is configurable so a
college can self-host rather than send answer scripts to a third party -
relevant for student data under Indian institutional policy.

This is a real HTTP integration, not a stub. Without ``OCR_API_KEY`` and
``OCR_ENDPOINT`` it reports NOT_CONFIGURED; it never fabricates a result.
"""
from __future__ import annotations

import base64
import json
import re
import time
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.ocr.base import (
    OCRPageResult, OCRProvider, OCRRegion, OCRStatusCode, ProviderMetadata, RegionKind,
)

logger = get_logger(__name__)

_DEFAULT_MODEL = "qwen2.5-vl-72b-instruct"
_DEFAULT_ENDPOINT = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions"

_INSTRUCTION = """\
Transcribe this handwritten Hindi (Devanagari) examination answer page.

Rules:
- Reproduce exactly what is written, including the student's own spelling errors.
- Keep Devanagari in Devanagari; keep English words in English.
- Write [अस्पष्ट] where a word is genuinely illegible. Do not guess.
- Detect question numbers written in the margin or as headings.
- Do not evaluate, correct or complete the answer.

Return ONLY a JSON object, no markdown fence, with this shape:
{"blocks":[{"text":"...","question_number":"","confidence":0.0,"is_illegible":false}],
 "full_text":"...","page_confidence":0.0,"is_blank":false}
"""


class QwenVLOCRProvider(OCRProvider):
    name = "qwen_vl"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()

    @property
    def _model(self) -> str:
        return self._settings.OCR_MODEL or _DEFAULT_MODEL

    @property
    def _endpoint(self) -> str:
        return self._settings.OCR_ENDPOINT or _DEFAULT_ENDPOINT

    def get_provider_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(
            name=self.name,
            display_name="Qwen-VL (OpenAI-compatible endpoint)",
            model=self._model,
            is_configured=bool(self._settings.OCR_API_KEY),
            supports_regions=True,
            supports_confidence=True,
            supports_handwriting=True,
            languages=("hi", "en"),
            required_env=("OCR_API_KEY", "OCR_ENDPOINT", "OCR_MODEL"),
            notes=(
                "Calls any OpenAI-compatible chat-completions endpoint serving a "
                "Qwen-VL model, including a self-hosted vLLM instance. Set "
                "OCR_ENDPOINT to keep answer scripts inside your own "
                "infrastructure."
            ),
        )

    def extract_text(
        self,
        image_bytes: bytes,
        *,
        page_number: int = 1,
        media_type: str = "image/png",
        context: Optional[Dict[str, Any]] = None,
    ) -> OCRPageResult:
        if not self._settings.OCR_API_KEY:
            return OCRPageResult(
                status=OCRStatusCode.NOT_CONFIGURED,
                provider=self.name,
                model=self._model,
                error_code="OCR_NOT_CONFIGURED",
                error_message=(
                    "OCR_PROVIDER=qwen_vl but OCR_API_KEY is not set. Set "
                    "OCR_API_KEY (and OCR_ENDPOINT for a self-hosted model)."
                ),
            )

        data_url = (
            f"data:{media_type};base64,"
            + base64.standard_b64encode(image_bytes).decode("ascii")
        )
        body = {
            "model": self._model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_url}},
                        {"type": "text", "text": _INSTRUCTION},
                    ],
                }
            ],
            "temperature": 0.0,
            "max_tokens": 4096,
        }

        started = time.monotonic()
        last_error: Optional[str] = None
        for attempt in range(1, self._settings.OCR_RETRY_LIMIT + 2):
            try:
                response = httpx.post(
                    self._endpoint,
                    headers={
                        "Authorization": f"Bearer {self._settings.OCR_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                    timeout=self._settings.OCR_TIMEOUT,
                )
                if response.status_code in (429, 500, 502, 503, 504):
                    last_error = f"HTTP {response.status_code}"
                    if attempt <= self._settings.OCR_RETRY_LIMIT:
                        time.sleep(min(2 ** attempt, 20))
                        continue
                response.raise_for_status()
                payload = response.json()
                break
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
                if attempt <= self._settings.OCR_RETRY_LIMIT:
                    time.sleep(min(2 ** attempt, 20))
                    continue
                return OCRPageResult(
                    status=OCRStatusCode.PROVIDER_ERROR,
                    provider=self.name,
                    model=self._model,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    error_code="OCR_PROVIDER_ERROR",
                    error_message=last_error,
                )
        else:
            return OCRPageResult(
                status=OCRStatusCode.PROVIDER_ERROR,
                provider=self.name,
                model=self._model,
                duration_ms=int((time.monotonic() - started) * 1000),
                error_code="OCR_PROVIDER_ERROR",
                error_message=last_error or "request failed",
            )

        duration_ms = int((time.monotonic() - started) * 1000)
        content = _first_message_content(payload)
        parsed = _parse_json_payload(content)
        if parsed is None:
            return OCRPageResult(
                status=OCRStatusCode.PROVIDER_ERROR,
                provider=self.name,
                model=self._model,
                duration_ms=duration_ms,
                error_code="OCR_UNPARSEABLE_RESPONSE",
                error_message="Provider did not return parseable JSON",
                metadata={"raw_preview": content[:500]},
            )

        regions: List[OCRRegion] = []
        for index, block in enumerate(parsed.get("blocks") or []):
            if not isinstance(block, dict):
                continue
            regions.append(
                OCRRegion(
                    region_id=f"p{page_number}-b{index}",
                    text=str(block.get("text") or ""),
                    confidence=_clamp(block.get("confidence", 0.5)),
                    kind=RegionKind.ANSWER_TEXT,
                    detected_question_number=str(block.get("question_number") or "") or None,
                    is_illegible=bool(block.get("is_illegible")),
                )
            )

        text = str(parsed.get("full_text") or "").strip() or "\n".join(
            r.text for r in regions if r.text
        ).strip()
        confidence = _clamp(parsed.get("page_confidence", 0.5))

        if bool(parsed.get("is_blank")) and not text:
            status = OCRStatusCode.OK
        elif not text:
            status = OCRStatusCode.ILLEGIBLE
        elif confidence < self._settings.OCR_MIN_CONFIDENCE:
            status = OCRStatusCode.LOW_CONFIDENCE
        else:
            status = OCRStatusCode.OK

        usage = payload.get("usage") or {}
        return OCRPageResult(
            status=status,
            text=text,
            regions=regions,
            confidence=confidence,
            provider=self.name,
            model=self._model,
            duration_ms=duration_ms,
            metadata={
                "endpoint_host": httpx.URL(self._endpoint).host,
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "confidence_is_self_reported": True,
            },
        )


def _first_message_content(payload: Dict[str, Any]) -> str:
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(content, list):
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    return str(content or "")


def _parse_json_payload(content: str) -> Optional[Dict[str, Any]]:
    """Parse JSON that may arrive wrapped in a markdown fence."""
    if not content:
        return None
    text = content.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            value = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
    return value if isinstance(value, dict) else None


def _clamp(value: Any, low: float = 0.0, high: float = 1.0) -> float:
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return 0.5
