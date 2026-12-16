"""TrOCR fine-tuned for Devanagari handwriting (local inference).

TrOCR is an encoder-decoder recogniser designed for handwriting, and
Devanagari-fine-tuned checkpoints exist on the HuggingFace hub. Running it
locally means answer scripts never leave the institution, which matters for
student data.

Two real constraints are handled honestly rather than hidden:

1. ``torch`` and ``transformers`` are heavy and are therefore *optional*
   dependencies. Without them this provider reports NOT_CONFIGURED naming the
   install command, instead of failing at import time and taking the API down.
2. TrOCR is a *line* recogniser, not a page recogniser. Feeding it a whole page
   produces nonsense. This provider therefore segments the page into lines
   first (using the same OpenCV pass the rest of the pipeline uses) and runs
   the model per line, which is how the model is meant to be used.

Confidence comes from the decoder's own sequence scores, so unlike the
vision-language providers it is a genuine model-internal measure.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import numpy as np

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.ocr.base import (
    BoundingBox, OCRPageResult, OCRProvider, OCRRegion, OCRStatusCode,
    ProviderMetadata, RegionKind,
)
from app.services.ocr.preprocess import decode_image, detect_text_regions, to_grayscale

logger = get_logger(__name__)

_DEFAULT_MODEL = "microsoft/trocr-base-handwritten"
_INSTALL_HINT = (
    "pip install -r requirements-optional.txt  # installs torch + transformers"
)


def _torch_available() -> bool:
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except Exception:  # noqa: BLE001 - absence is the expected case
        return False
    return True


class TrOCRDevanagariProvider(OCRProvider):
    name = "trocr_devanagari"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._processor = None
        self._model = None
        self._load_error: Optional[str] = None

    @property
    def _model_id(self) -> str:
        return self._settings.OCR_MODEL or _DEFAULT_MODEL

    def get_provider_metadata(self) -> ProviderMetadata:
        available = _torch_available()
        return ProviderMetadata(
            name=self.name,
            display_name="TrOCR (Devanagari handwriting, local)",
            model=self._model_id,
            is_configured=available,
            supports_regions=True,
            supports_confidence=True,
            supports_handwriting=True,
            languages=("hi",),
            required_env=("OCR_MODEL",),
            notes=(
                "Local inference - no answer script leaves your infrastructure. "
                "Requires the optional torch/transformers extras "
                f"({_INSTALL_HINT}) and a Devanagari-fine-tuned checkpoint; the "
                f"default {_DEFAULT_MODEL!r} is English-handwriting and must be "
                "replaced via OCR_MODEL for production Hindi use. "
                "Line-level recogniser: pages are segmented before inference."
                if not available else
                "Local inference - no answer script leaves your infrastructure. "
                "Line-level recogniser: pages are segmented before inference. "
                f"Set OCR_MODEL to a Devanagari-fine-tuned checkpoint; the "
                f"default {_DEFAULT_MODEL!r} is trained on English handwriting."
            ),
        )

    def _ensure_loaded(self) -> bool:
        if self._model is not None:
            return True
        if self._load_error is not None:
            return False
        try:
            from transformers import TrOCRProcessor, VisionEncoderDecoderModel

            self._processor = TrOCRProcessor.from_pretrained(self._model_id)
            self._model = VisionEncoderDecoderModel.from_pretrained(self._model_id)
            self._model.eval()
            logger.info("trocr_model_loaded model=%s", self._model_id)
            return True
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            self._load_error = f"{type(exc).__name__}: {str(exc)[:300]}"
            logger.error("trocr_model_load_failed model=%s", self._model_id)
            return False

    def extract_text(
        self,
        image_bytes: bytes,
        *,
        page_number: int = 1,
        media_type: str = "image/png",
        context: Optional[Dict[str, Any]] = None,
    ) -> OCRPageResult:
        if not _torch_available():
            return OCRPageResult(
                status=OCRStatusCode.NOT_CONFIGURED,
                provider=self.name,
                model=self._model_id,
                error_code="OCR_NOT_CONFIGURED",
                error_message=(
                    "OCR_PROVIDER=trocr_devanagari but the optional torch/"
                    f"transformers extras are not installed. Run: {_INSTALL_HINT}"
                ),
            )

        started = time.monotonic()
        if not self._ensure_loaded():
            return OCRPageResult(
                status=OCRStatusCode.PROVIDER_ERROR,
                provider=self.name,
                model=self._model_id,
                duration_ms=int((time.monotonic() - started) * 1000),
                error_code="OCR_MODEL_LOAD_FAILED",
                error_message=(
                    f"Could not load {self._model_id!r}: {self._load_error}"
                ),
            )

        import torch
        from PIL import Image

        image = decode_image(image_bytes)
        gray = to_grayscale(image)
        line_boxes = detect_text_regions(gray)
        if not line_boxes:
            return OCRPageResult(
                status=OCRStatusCode.OK,
                text="",
                regions=[],
                confidence=1.0,
                provider=self.name,
                model=self._model_id,
                duration_ms=int((time.monotonic() - started) * 1000),
                metadata={"page_number": page_number, "is_blank": True},
            )

        height, width = gray.shape[:2]
        regions: List[OCRRegion] = []
        for index, box in enumerate(line_boxes):
            crop = image[
                box["y"] : box["y"] + box["height"], box["x"] : box["x"] + box["width"]
            ]
            if crop.size == 0:
                continue
            pil = Image.fromarray(crop[:, :, ::-1] if crop.ndim == 3 else crop).convert("RGB")
            pixel_values = self._processor(images=pil, return_tensors="pt").pixel_values

            with torch.no_grad():
                generated = self._model.generate(
                    pixel_values,
                    max_new_tokens=128,
                    output_scores=True,
                    return_dict_in_generate=True,
                )
            text = self._processor.batch_decode(
                generated.sequences, skip_special_tokens=True
            )[0].strip()
            confidence = _sequence_confidence(generated, torch)

            regions.append(
                OCRRegion(
                    region_id=f"p{page_number}-l{index}",
                    text=text,
                    confidence=confidence,
                    bbox=BoundingBox.from_pixels(
                        box["x"], box["y"], box["width"], box["height"], width, height
                    ),
                    kind=(
                        RegionKind.QUESTION_NUMBER
                        if box.get("is_margin") else RegionKind.ANSWER_TEXT
                    ),
                    is_illegible=not text,
                    metadata={"ink_ratio": box.get("ink_ratio")},
                )
            )

        text = "\n".join(r.text for r in regions if r.text).strip()
        scored = [r.confidence for r in regions if r.text]
        confidence = float(np.mean(scored)) if scored else 0.0

        if not text:
            status = OCRStatusCode.ILLEGIBLE
        elif confidence < self._settings.OCR_MIN_CONFIDENCE:
            status = OCRStatusCode.LOW_CONFIDENCE
        else:
            status = OCRStatusCode.OK

        return OCRPageResult(
            status=status,
            text=text,
            regions=regions,
            confidence=round(confidence, 4),
            provider=self.name,
            model=self._model_id,
            duration_ms=int((time.monotonic() - started) * 1000),
            metadata={
                "page_number": page_number,
                "lines_detected": len(line_boxes),
                "confidence_is_model_internal": True,
            },
        )


def _sequence_confidence(generated: Any, torch: Any) -> float:
    """Mean token probability from the decoder's transition scores."""
    try:
        scores = generated.scores
        if not scores:
            return 0.5
        probs = []
        for step in scores:
            step_probs = torch.softmax(step[0], dim=-1)
            probs.append(float(step_probs.max()))
        return round(float(np.mean(probs)), 4) if probs else 0.5
    except Exception:  # noqa: BLE001
        return 0.5
