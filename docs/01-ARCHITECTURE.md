# 01 — Architecture

## What the system is

A multi-tenant platform on which a college sets up an examination, uploads
scanned Hindi handwritten answer sheets, has them transcribed and marked with
AI assistance, and then has a **teacher review, adjust and approve every mark
before any student sees anything**. Two disciplines are in scope: Sociology
and Psychology.

The single most important architectural property is the last clause. Nothing
in the pipeline publishes a result. The AI produces a *proposal* with evidence;
a human converts it into a mark.

## Shape

```
                    ┌────────────────────────────────────────────┐
  Browser  ────────▶│  Next.js 16 (App Router, React 19)         │
                    │  src/app/(app)/*  — 20 screens              │
                    └───────────────┬────────────────────────────┘
                                    │  JSON over HTTPS, Bearer JWT
                                    ▼
                    ┌────────────────────────────────────────────┐
                    │  FastAPI  /api/v1/*   (65 routes)          │
                    │  ├── api/v1/      routers, auth, RBAC      │
                    │  ├── services/    business logic           │
                    │  ├── schemas/     Pydantic contracts       │
                    │  └── db/          SQLAlchemy models        │
                    └───┬───────────────┬───────────────┬────────┘
                        │               │               │
              enqueue   │          read/write      object store
                        ▼               ▼               ▼
              ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
              │ Redis broker │  │ PostgreSQL   │  │ Storage      │
              └──────┬───────┘  │ 21 tables    │  │ local|s3|    │
                     │          │ RLS policies │  │ supabase     │
                     ▼          └──────────────┘  └──────────────┘
              ┌──────────────────────────────┐
              │ Celery worker                │
              │  convert → OCR → segment →   │
              │  evaluate → QC → aggregate   │
              └───────┬──────────────┬───────┘
                      │              │
                      ▼              ▼
            ┌──────────────┐  ┌──────────────┐
            │ OCRProvider  │  │ LLMProvider  │
            │ (interface)  │  │ (interface)  │
            ├──────────────┤  ├──────────────┤
            │ deepseek_    │  │ deepseek     │  ← default
            │  vision      │  │ anthropic    │  ← optional
            │ anthropic_   │  └──────────────┘
            │  vision      │
            │ qwen_vl      │
            │ trocr_       │
            │  devanagari  │
            │ unconfigured │  ← honest default
            └──────────────┘
```

## Layers, and what may call what

| Layer | Directory | May call | Must not |
|---|---|---|---|
| Routers | `backend/app/api/v1/` | services, schemas | SQLAlchemy queries, provider SDKs |
| Services | `backend/app/services/` | db models, providers, schemas | FastAPI objects (`Request`, `HTTPException`) |
| Providers | `services/ai/`, `services/ocr/`, `services/storage/` | vendor HTTP | business rules |
| Models | `backend/app/db/` | — | everything above |
| Workers | `backend/app/workers/` | services | routers |

The rule that earns its keep is the third one: **no vendor name appears
outside its own provider module.** `grep -rn "deepseek" backend/app
--include=*.py | grep -v services/ai | grep -v core/config` returns nothing of
substance. Swapping providers is a config change, not a code change.

## Request paths

There are two, and the difference matters.

**Synchronous** — everything a person waits for: login, listing, setup,
rubric edits, mark overrides, approval, publication. These complete in one
request.

**Asynchronous** — everything that calls a model: page conversion, OCR,
answer segmentation, evaluation, quality check, aggregation. A request
*enqueues* and returns a job id (`202 Accepted` + `ai_jobs` row); the client
polls `GET /api/v1/answer-sheets/{id}/status`. No HTTP request is ever held
open while an examination is processed (Phase 12).

Celery chain per sheet, in `backend/app/workers/tasks/pipeline.py`:

```
process_answer_sheet_task
  └─ convert_sheet_task      PDF/image → normalised page images  (max_retries=3)
  └─ ocr_page_task           per page, through the OCRProvider   (max_retries=3)
  └─ segment_sheet_task      page text → per-question answers    (max_retries=2)
  └─ evaluate_answer_task    per answer, through the LLMProvider (max_retries=3)
  └─ aggregate_sheet_task    totals, review flags                (max_retries=2)
```

Retries use exponential backoff with jitter. Every task is idempotent on
`(answer_sheet_id, stage)`: re-running a completed stage is a no-op, so a
worker killed mid-chain resumes without double-charging the provider or
double-writing marks.

## Multi-tenancy

`college_id` is on **every** business table — including leaf tables like
`score_components`, where it is redundant for joins but not for Row Level
Security. Three enforcement layers, deliberately overlapping:

1. **Request scope.** The JWT carries `college_id`; `get_current_user`
   resolves it, and the service layer filters on it. **No account crosses
   colleges** - `tenant_college_id()` always returns the caller's own, so no
   request can widen its own scope.
2. **Query scope.** Services take the caller's college from the session, never
   from a request body or path parameter. A path id that belongs to another
   college returns `404`, not `403` — existence is itself information.
3. **PostgreSQL RLS.** `migrations/0007_rls_policies.sql` adds
   `FORCE ROW LEVEL SECURITY` and per-table policies keyed on
   `current_setting('app.current_college_id')`. This is the layer that holds
   if the application layer is ever wrong.

`backend/tests/api/test_tenant_isolation_api.py` asserts the first two against
a second college's data.

## Roles

| Role | Scope | Can publish results |
|---|---|---|
| `teacher` | one college | **yes**, if `can_publish_results` |

That is the whole table. This platform is for teaching staff: there is one
kind of account, and it can do everything the workflow needs - set up papers,
upload and process answer sheets, review and override marks, finalise
results, manage students and departments, and configure the providers.

There is deliberately no privilege ladder. A ladder with one rung invites the
assumption that the other rungs still mean something.

`can_publish_results` is the single capability a college can withhold from an
individual account, because "who signs off the cohort" is a real distinction
that does not need a second role to express.

Accounts predating this change (`super_admin`, `college_admin`,
`exam_coordinator`, `student`) are migrated by `0009`: staff become teachers,
student logins are deactivated, and nothing is deleted. A stored role that is
not `teacher` is refused at sign-in.

Permissions are computed centrally (`app/core/permissions.py`), returned by
`GET /auth/me`, and used by the frontend only to *hide* controls. Every
permission is re-checked server-side; the UI is not a security boundary.

## The side-by-side review screen

This is the application's reason to exist, so it shapes the data model rather
than the other way round.

`answer_evidence` links a `student_answer` to an `answer_page` plus a
normalised bounding box (`0..1` on both axes, so it survives any rendering
scale). `score_components.evidence` quotes the text the model relied on. The
review screen (`frontend/src/app/(app)/review/[sheetId]/`) puts the original
scan on the left and the transcription, criterion marks and feedback on the
right; clicking a piece of evidence scrolls the scan to the page and region it
came from.

The original scan is served by `GET /answer-sheets/{id}/original` and is
**never** modified. Deskewing, contrast normalisation and rotation are applied
to a derived copy used for OCR; `answer_pages` records what was done to the
copy (`deskew applied to the OCR copy: 3.0°`) so the difference is visible in
the UI.

## Where the money is spent, and how that is bounded

Every provider call writes an `ai_usage_logs` row: model id, operation,
prompt version, request id, input/output/cached tokens, duration, retry count,
estimated cost and the pricing basis used. Three deliberate limits:

- The level-2 quality check is **selective**, not universal
  (`should_run_quality_check`): low confidence, a mark near a grade boundary,
  or an explicit request. Running it on everything would roughly double cost
  for little gain.
- Report regeneration reads stored evaluations. It never re-evaluates.
- Unevaluable answers (no OCR, illegible with no transcription) are detected
  *before* a request is spent.

Costs are labelled **estimated** everywhere they appear, with the pricing date
and band attached. See [14 — Cost accounting](04-AI-INTEGRATION.md#cost-accounting).

## Technology, and why

| Choice | Reason |
|---|---|
| Python 3.9 | the interpreter present on the target host; two runtime pins are the last releases supporting it |
| FastAPI + Pydantic v2 | typed request/response contracts, and the same validators guard model output |
| SQLAlchemy 2.0 **sync** | Celery tasks and request handlers share one session style; async bought nothing here |
| psycopg 3 | current driver, binary wheels on 3.9 |
| Celery + Redis | required by Phase 12; mature retry/backoff semantics |
| PyMuPDF | self-contained wheels, no system Poppler needed |
| Next.js 16 App Router | the scaffold in the repository; kept per Phase 1 |
| httpx for DeepSeek | DeepSeek ships no first-party Python SDK; see [04](04-AI-INTEGRATION.md) |

Two Next.js experimental flags that shipped enabled in the scaffold
(`cacheComponents`, `partialPrefetching`) were **turned off**: the
instant-navigation validation pass dropped route segments and prevented the
client bundle from hydrating at all. That is recorded in
[10 — Known limitations](10-LIMITATIONS.md).
