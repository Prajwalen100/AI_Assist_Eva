# 06 — Prompts

Every prompt lives in `backend/app/services/ai/prompts/`, carries a version
string, and the version is stored on every row the prompt produced. A mark can
always be traced to the exact prompt that produced it.

| File | Version constant | Current |
|---|---|---|
| `evaluation_prompt.py` | `EVALUATION_PROMPT_VERSION` | `eval-v1.0.0` |
| `quality_check_prompt.py` | `QUALITY_CHECK_PROMPT_VERSION` | `qc-v1.0.0` |
| `ocr_prompt.py` | `OCR_PROMPT_VERSION` | `ocr-v1.0.0` |
| `question_extraction_prompt.py` | `QUESTION_EXTRACTION_PROMPT_VERSION` | `qextract-v1.0.0` |

## Versioning rule

**Any change to prompt text is a version bump.** Not a bump: formatting a
f-string, reordering keyword arguments, editing a comment. A bump is
`eval-v1.0.1` for a wording fix, `eval-v1.1.0` for a behavioural change,
`eval-v2.0.0` for a different output contract.

Why it has to be strict: `evaluations.prompt_version` is how a disputed mark
is explained months later. If two different prompts ever shipped under one
version, that record is worthless.

Existing evaluations are **not** re-run when a prompt changes. They keep their
old version and their old marks. Re-evaluation is an explicit teacher action.

## The evaluation system prompt

`EVALUATION_SYSTEM_PROMPT` is the brief's text, kept verbatim in content and
ordering. Only the output-contract paragraph is specific to this platform's
schema. Its structure:

- **Role** — an expert university-level examiner for Hindi-language Sociology
  and Psychology, working from OCR-extracted text and teacher-approved
  rubrics.
- **18 evaluation principles.** The load-bearing ones:
  - *2–4*: understand the meaning; do not require textbook wording; accept
    valid alternative Hindi **and** relevant English academic terminology.
  - *6–8*: evaluate only what is there; never assume the student wrote
    something absent; do not reward padding.
  - *10–12*: apply the exact teacher-approved rubric, never exceed the
    maximum, evaluate each criterion independently.
  - *17–18*: flag ambiguous handwriting and uncertain OCR — and
    **"Never use OCR uncertainty as evidence that an answer is incorrect."**
- **Scoring procedure**, per criterion: read the expected concept → find
  supporting evidence → check correctness → judge completeness → award
  proportionately → explain.
- **Calibrated confidence**, which must account for OCR quality, answer
  clarity and rubric fit — and is explicitly not a measure of how good the
  answer is.
- **Output contract**: the JSON object below, and nothing else.

The user message is assembled by `build_evaluation_user_message()` from the
examination, the subject's discipline, the question, the **rubric criteria as
configured by the teacher**, the model answer and acceptable alternatives, the
student's answer text, the OCR confidence and status, which text was used
(`ocr` or `teacher_corrected`), and the page evidence.

The discipline is passed on every call, so a Psychology answer is never
assessed against Sociology expectations.

## The output contract (Phase 7)

```json
{
  "question_id": "uuid",
  "maximum_marks": 10.0,
  "awarded_marks": 8.5,
  "criterion_scores": [
    {
      "criterion": "परिभाषा",
      "maximum_marks": 6.0,
      "awarded_marks": 5.0,
      "evidence": "verbatim span from the student's answer",
      "feedback": "why this mark"
    }
  ],
  "strengths": ["..."],
  "missing_concepts": ["..."],
  "incorrect_concepts": ["..."],
  "feedback_hindi": "...",
  "feedback_english": "...",
  "evaluation_confidence": 0.86,
  "manual_review_required": false,
  "review_reasons": []
}
```

Enforced by `app/schemas/evaluation.py` in two layers, because model-generated
JSON is never trusted:

**Layer 1 — shape.** Pydantic with `extra="forbid"`: types, ranges,
`question_id` must parse as a UUID, confidence in `[0, 1]`, at least one
criterion, and `awarded_marks ≤ maximum_marks` per criterion and overall. A
model validator requires the criterion marks to **sum to** `awarded_marks`
within `MARK_EPSILON` (0.011 — marks are awarded in halves).

**Layer 2 — arithmetic against external truth.** `validate_evaluation()`
re-checks the response against the rubric that was actually sent:

- `question_id` matches the question asked;
- `maximum_marks` matches the question's maximum;
- every rubric criterion is addressed, and no criterion was invented;
- each criterion's maximum matches the rubric's;
- no criterion exceeds its rubric cap.

Warnings (not rejections): marks awarded with no cited evidence; a rubric
whose criteria do not total the question's maximum; `manual_review_required`
set with no reason given.

**A response that fails layer 2 is `REJECTED`**: status
`REJECTED`, `awarded_marks = 0.0`, `manual_review_required = true`, the errors
stored in `validation_errors`, the raw response kept in `raw_response`, and no
`score_components` written. Zero *recorded* is not zero *awarded* — the row
never reaches a published total in that state.

`backend/tests/ai/test_behaviour_matrix.py` holds all of this to four
schema-valid-but-rubric-wrong responses.

## The quality-check prompt

`qc-v1.0.0` runs on a **different** request and is given the question, the
rubric, the answer, and the first evaluation's marks and reasoning. It is
asked whether the rubric was followed, whether the marks are supported by the
evidence cited, whether any valid concept was overlooked, whether the scoring
is internally consistent, and what it would award.

It returns `suggested_marks`, `disagreement_reason`,
`recommend_manual_review` and its own confidence.

**Its number is never averaged with the first.** A material disagreement
flags the answer for a human and shows both figures with the reason. The
review screen says so in as many words: *"The two are not averaged — you
decide."*

## The OCR prompt

`ocr-v1.0.0` is transcription only — the prompt opens by forbidding
evaluation, correction, summarising, improvement or completion. It requires:

- the student's own spelling and grammatical errors reproduced, not fixed;
- Devanagari kept in Devanagari and the student's English kept in English;
- the answer's structure preserved (question numbers, paragraphs, lists,
  underlined headings), and answer blocks mapped to the question numbers
  written in the margin;
- genuinely illegible spans written as `[अस्पष्ट]` **rather than guessed** —
  *"A gap is useful; a confident fabrication is harmful"*;
- printed page furniture (page numbers, headers, invigilator marks) skipped;
- per-block confidence reported honestly — *"Low confidence on bad
  handwriting is the correct answer, not a failure."*

The teacher has the original on screen beside the text, so a flagged gap costs
them a glance. A fabricated word costs the student marks nobody can trace.

## The question-extraction prompt

`qextract-v1.0.0` reads an uploaded question paper and returns question
numbers, Hindi text, marks, type and any optional-group structure. Its output
is a **draft**. `questions.is_teacher_verified` stays false until a human
confirms it through `PUT /api/v1/exams/{id}/questions`, and an examination
cannot be approved with unverified questions.
