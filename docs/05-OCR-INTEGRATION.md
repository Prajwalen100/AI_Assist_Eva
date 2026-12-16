# 05 — Hindi handwriting OCR

Phase 4 opens with a warning worth repeating: **do not assume any model reads
every handwritten Hindi answer sheet accurately.** The OCR layer is built on
that assumption, not against it. Everything here exists so that an unreadable
answer becomes a question for a teacher, never a low mark for a student.

## The contract

`backend/app/services/ocr/base.py`

```python
class OCRProvider(abc.ABC):
    name: str

    @abc.abstractmethod
    def get_provider_metadata(self) -> ProviderMetadata: ...
    @abc.abstractmethod
    def extract_text(self, image_bytes, *, page_number=1,
                     media_type="image/png", context=None) -> OCRPageResult: ...
    def extract_regions(self, ...) -> List[OCRRegion]: ...
    def get_confidence(self, result) -> Optional[float]: ...
```

**An implementation never raises for an expected failure** — a missing
credential, an unreadable page, a provider outage. It returns an
`OCRPageResult` whose `status` says what happened, because the difference
between "blank page" and "OCR unavailable" is the difference between a zero
and a flag for human transcription.

`OCRPageResult` carries `text`, `status`, `confidence`, `regions` (each with
normalised `bbox`, text and per-region confidence), `provider`, `model_id`,
`duration_ms`, and the transforms applied to the OCR copy.

Statuses: `completed`, `low_confidence`, `partial`, `failed`, `blank`,
`not_configured`.

## Providers

| `OCR_PROVIDER` | Needs | Status |
|---|---|---|
| `deepseek_vision` | `DEEPSEEK_API_KEY` | **default**; DeepSeek V4.1 Flash |
| `anthropic_vision` | `ANTHROPIC_API_KEY` + the optional SDK | implemented |
| `qwen_vl` | `OCR_API_KEY`, `OCR_ENDPOINT` | implemented, untested against a live endpoint |
| `trocr_devanagari` | `transformers`, `torch` (large download) | implemented, untested on this host |
| `unconfigured` | nothing | honest default |

Vision providers share `providers/vision_base.py`; a concrete provider
supplies only its name, display name, required variables and a client factory.

`OCR_FALLBACK_PROVIDER` names a second provider used for regions the primary
returned below `OCR_FALLBACK_CONFIDENCE`.

### The unconfigured provider is a real implementation

It returns `OCRStatus.NOT_CONFIGURED` with a message naming the variables to
set. The UI shows that message on the OCR panel; the API returns `503
NOT_CONFIGURED` with `required_env`. Phase 17 is explicit: *"Do not silently
pretend OCR has succeeded."* This provider is how that is honoured, and
`backend/tests/api/test_unconfigured_deployment.py` holds it to it.

Crucially, an unconfigured deployment is still a working platform: a teacher
transcribes the answer in the OCR review screen and marks it by hand, and
every other feature — rubrics, review, totals, reports, publication — works.

## The pipeline

`backend/app/services/ocr/pipeline.py`

```
original upload (never modified)
   │
   ├─ PyMuPDF renders each page at OCR_RENDER_DPI (default 200) ──┐
   │   or the uploaded image is read directly                     │
   │                                                              ▼
   │                                           derived OCR copy (a new storage key)
   │                                              ├─ deskew (angle recorded)
   │                                              ├─ contrast normalisation
   │                                              └─ orientation correction
   │                                                              │
   │                                                              ▼
   │                                                    OCRProvider.extract_text
   │                                                              │
   │                                    ┌─────────────────────────┤
   │                                    ▼                         ▼
   │                        confidence ≥ OCR_MIN_CONFIDENCE   below it
   │                                    │                         │
   │                                    │                 fallback provider,
   │                                    │                 then flag for review
   │                                    ▼
   └──────────────────────────> answer_pages row + answer_evidence regions
```

**The original is never overwritten.** Preprocessing writes to a new storage
key; `answer_pages` records both keys and the transforms applied. The review
screen serves the original (`GET /answer-sheets/{id}/original`) and states
what was done to the copy — the screenshot in
[11 — Workflow](11-WORKFLOW.md) shows "deskew applied to the OCR copy: 3.0°".

A PDF that already contains a text layer is read directly rather than
rasterised, logged as `provider="pdf_text_layer"`.

## Confidence, and what it is not

Vision models report their own confidence, and a model's self-assessment is
not a measurement. `vision_base.py` therefore caps any self-reported figure:

```python
SELF_REPORTED_CONFIDENCE_CEILING = 0.90
```

A model cannot claim certainty about handwriting it may have misread. The cap
is visible in the UI as a confidence that never reaches 100% from OCR alone.

**Low confidence never reduces a mark.** It does three things, all of them
procedural:

1. flags the answer for manual review;
2. is stored on the evaluation as `ocr_confidence_at_evaluation`;
3. contributes to the quality-check trigger.

The evaluation prompt is told the OCR confidence and told explicitly not to
penalise the student for transcription uncertainty. A garbled answer is a
question for a teacher, not a bad answer.

## The review screen

`GET /api/v1/answers/{id}/ocr-result` returns the transcription, confidence,
status, provider metadata and page regions.

`PATCH /api/v1/answers/{id}/ocr-result` writes `corrected_text`. It does
**not** touch `ocr_text`: what the provider produced and what the teacher
corrected are both kept, so an OCR quality problem stays visible after it has
been worked around.

Evaluation prefers `corrected_text` when present and records which it used
(`text_source`).

## Adding a provider

1. Subclass `OCRProvider` (or `VisionOCRProvider` for a vision model) in
   `backend/app/services/ocr/providers/`.
2. Implement `get_provider_metadata()` and `extract_text()`.
3. Register it in `PROVIDER_CLASSES` in `services/ocr/registry.py`.
4. Document its variables in `.env.example`.

Nothing else changes. An unknown `OCR_PROVIDER` degrades to `unconfigured`
with a logged error rather than killing the worker — a typo in an environment
variable should surface as "OCR not configured" in the UI, not as a dead
service.
