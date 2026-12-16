# Phase 1 — Repository Audit

**Date:** 2026-12-14
**Auditor:** Architecture / implementation pass
**Target:** `/Users/prajwalgulhane/Desktop/Ai Assist Evaluation`

---

## 1. Audit result: the repository was empty

The audit was run before any file was written. The finding is unambiguous and is
recorded here because it determines every later decision.

```
$ ls -la "/Users/prajwalgulhane/Desktop/Ai Assist Evaluation"
total 0
drwxr-xr-x   2 prajwalgulhane  staff   64 Dec 14 14:00 .
drwx------@ 19 prajwalgulhane  staff  608 Dec 14 14:00 ..

$ find . -maxdepth 3 -not -path '*/node_modules*' ...
.
```

| Audit item | Finding |
|---|---|
| Frontend framework | **None present** |
| Backend framework | **None present** |
| Database technology / existing schema | **None present** |
| Authentication / authorization | **None present** |
| Existing API endpoints | **None present** |
| Folder structure | **None present** (empty directory) |
| Reusable components | **None present** |
| Upload / file-storage functionality | **None present** |
| Existing AI integrations | **None present** |
| Incomplete modules / broken functionality / technical debt | **N/A — no code to inherit** |
| Git repository | **Not initialised** (`git init` run as part of this work) |

### Consequences for the brief

The brief instructed: *"Do not unnecessarily rewrite existing working modules"*,
*"Preserve the current technology stack wherever practical"*, and *"If the repository
already uses Supabase, Next.js, FastAPI, or another established technology, integrate
with it instead of creating duplicate infrastructure."*

There is **no existing stack to preserve and no existing data to protect**. Those
constraints are therefore satisfied vacuously. The stack below was chosen to match
the technologies the brief itself names (it specifies
`backend/services/ai/anthropic_client.py`, Pydantic validation, PostgreSQL, Redis +
Celery, and Supabase as the preferred managed provider), so that if the platform is
later pointed at a Supabase project it integrates rather than duplicates.

---

## 2. Host environment audit

The build and verification environment was audited because it bounds what can
actually be *run and tested* here, as opposed to merely written.

| Component | Status | Impact |
|---|---|---|
| Node.js | **v24.18.0** | Frontend can be installed, built and type-checked locally. |
| npm | 11.16.0 | OK |
| Python | **3.9.6 (system)** | Usable. No pyenv/Homebrew, so 3.9 is the floor; backend code is written to run on **3.9 → 3.13**. Docker images pin 3.11. |
| PostgreSQL | **not installed** | No local DB server. Migrations are shipped as SQL and run via Docker/Supabase/`psql`; automated tests run against SQLite with dialect-portable column types. |
| Redis | **not installed** | No local broker. Celery ships with an `EAGER` inline-execution mode so the full pipeline is runnable and testable without Redis. |
| Docker | **not installed** | `docker-compose.yml` is provided and syntax-reviewed but **could not be executed here**. Flagged in Known Limitations. |
| `ANTHROPIC_API_KEY` | **not set** | Live Claude calls cannot be exercised here. Unit/AI tests use a recorded-fixture transport; live tests are opt-in via a marker. |
| OCR provider credentials | **not set** | No OCR vendor can be called here. Providers report `NOT_CONFIGURED` rather than faking success, per Phase 17. |

### Python dependency feasibility check (executed)

Every native dependency was installed and imported before being committed to, to
avoid shipping a `requirements.txt` that cannot resolve:

```
pymupdf 1.26.5      cv2 5.1.0         numpy 2.0.2       pillow 11.3.0
celery 5.6.3        psycopg 3.2.13    reportlab 4.1.0   openpyxl 3.1.5
pyjwt 2.15.1        fastapi 0.128.8   pydantic 2.13.5   sqlalchemy 2.0.59
anthropic 0.125.0   bcrypt 5.1.0      uvicorn 0.39.0    httpx 0.28.1
```

Resolution of the complete file is verified separately, and that check caught
pins this import check could not — see finding 3.

Three findings came out of this check and shaped the dependency set:

1. **`reportlab` latest refuses Python < 3.10** (`ImportError: reportlab requires 3.10+`).
   Pinned to `4.1.0`, which supports 3.9+ and is forward-compatible with 3.11.
2. **`pdf2image` was rejected** in favour of **PyMuPDF**. `pdf2image` shells out to
   Poppler, which is not installed and cannot be installed without Homebrew. PyMuPDF
   ships self-contained wheels and rasterises PDFs with no system packages, so PDF
   conversion works out of the box on this host and in a slim container.
3. **Several first-draft pins did not resolve on Python 3.9 and were corrected.**
   A later `pip install --dry-run -r requirements.txt` — the check that matters,
   because it exercises the whole file rather than the packages imported during
   development — failed on `uvicorn==0.41.1` and `pytest==9.0.1`, both of which
   declare `Requires-Python >= 3.10`. `bcrypt`, `opencv-python-headless` and
   `pydantic-settings` were pinned to versions other than the ones actually
   installed and tested, and `pytest-cov` was pinned but never installed. The
   file now records the versions that are installed and under test
   (`uvicorn 0.39.0`, `bcrypt 5.1.0`, `opencv-python-headless 5.1.0.95`,
   `pydantic-settings 2.11.0`), and test-only tooling moved to
   `requirements-dev.txt` so a production image does not ship a test runner.
   Both files are verified with `pip install --dry-run`.

   The lesson generalises: importing a package during development proves the
   *installed* version works, not that the *pinned* version resolves. Only a
   dry-run of the complete file proves that.

---

## 3. Proposed architecture

```
Next.js 15 (App Router, TS, Tailwind)        ← browser, no API keys ever
        │ HTTPS, JWT bearer
        ▼
FastAPI (Python)  ── /api/v1 ──┬── Auth & RBAC (JWT, 5 roles)
        │                      ├── Tenant guard (college_id on every query)
        │                      ├── Exam / rubric / answer-sheet / review routers
        │                      └── Reports (PDF via reportlab, XLSX via openpyxl)
        │
        ├── services/ocr/      provider-independent OCRProvider interface
        │                      (TrOCR-Devanagari | Qwen-VL | Claude-vision | unconfigured)
        ├── services/ai/       anthropic_client.py → Claude Opus, versioned prompts,
        │                      strict Pydantic response schema, 3-level QC
        └── services/storage/  local FS | S3 | Supabase Storage (pluggable)
        │
        ▼
Celery workers ── Redis ──  pdf→image, preprocess, OCR, segment, evaluate,
        │                   quality-check, aggregate, report
        ▼
PostgreSQL 16 (21 tables, UUID PKs, JSONB rubrics, RLS, immutable audit)
```

**Key architectural decisions**

| Decision | Rationale |
|---|---|
| OCR behind an interface, never hardcoded | Phase 4 requirement. Devanagari handwriting accuracy is vendor-dependent and changing; provider is selected by `OCR_PROVIDER` env var. |
| Claude used for **evaluation**, optionally for OCR | Phase 4 explicitly warns not to assume Claude reads every sheet. Claude vision is a *fallback* for difficult regions, not the default OCR path. |
| Question-wise evaluation, never whole-sheet | Cost and accuracy. One answer = one request = one `ai_usage_logs` row. |
| Original scan immutable; OCR corrections versioned | Phase 4: "The original scanned document must never be overwritten." |
| Marks never published by the model | Phase 5: teacher has final authority. `result_publications` requires a human actor. |
| Celery `EAGER` fallback | The pipeline must be demonstrable on a host without Redis (this one). |
| SQLite-portable column types | Lets the test suite run with no DB server while production keeps real `UUID`/`JSONB`. |

---

## 4. Required database migrations

All 21 tables from Phase 9 are new. Shipped as ordered SQL in `migrations/`:

| File | Contents |
|---|---|
| `0001_init_extensions.sql` | `pgcrypto`, `uuid-ossp`, enum types |
| `0002_tenancy_identity.sql` | `colleges`, `users`, `departments`, `subjects`, `students` |
| `0003_examinations.sql` | `examinations`, `examination_documents`, `questions`, `marking_rubrics` |
| `0004_answer_sheets.sql` | `answer_sheets`, `answer_pages`, `student_answers`, `answer_evidence` |
| `0005_evaluation.sql` | `evaluations`, `score_components`, `evaluation_reviews`, `review_actions` |
| `0006_ai_ops_audit.sql` | `ai_jobs`, `ai_usage_logs`, `audit_logs`, `result_publications` |
| `0007_rls_policies.sql` | Row Level Security + per-tenant policies |
| `0008_seed_demo.sql` | Optional demo college/users (explicitly opt-in, never auto-run in prod) |

No destructive migrations exist, because there is no prior schema.

---

## 5. Required dependencies

**Backend** — `fastapi`, `uvicorn[standard]`, `pydantic>=2`, `pydantic-settings`,
`sqlalchemy>=2`, `psycopg[binary]`, `alembic`-free ordered SQL, `anthropic`,
`celery`, `redis`, `pymupdf`, `opencv-python-headless`, `numpy`, `pillow`,
`reportlab==4.1.0`, `openpyxl`, `pyjwt`, `bcrypt`, `python-multipart`, `httpx`,
`pytest`, `pytest-cov`.

**Frontend** — `next@15`, `react@19`, `typescript`, `tailwindcss`, `zod`,
`@tanstack/react-query`, `lucide-react`, `clsx`.

**Optional / credential-gated** — `transformers` + `torch` (local TrOCR Devanagari),
`boto3` (S3 storage), `supabase` (Supabase Storage/Auth).

---

## 6. Integration risks

| # | Risk | Severity | Mitigation |
|---|---|---|---|
| 1 | **Hindi handwriting OCR accuracy is the make-or-break variable.** No OCR engine reads Devanagari handwriting reliably across writers. | **Critical** | Confidence scored per region; low-confidence regions flagged for human correction; mandatory teacher review before publication; OCR uncertainty explicitly barred from reducing marks. |
| 2 | OCR vendor lock-in / vendor disappears | High | `OCRProvider` interface + env-var selection; four providers implemented. |
| 3 | No OCR credentials available in this environment | High | Providers return an explicit `NOT_CONFIGURED` status surfaced in the UI. No fake successes. |
| 4 | Claude cost blowout on bulk exams | High | Question-wise requests, token caps, rubric caching, selective (not blanket) Level-2 QC, per-call cost logging, re-evaluation only on failure. |
| 5 | Model returns malformed or out-of-range JSON | High | Strict Pydantic schema + arithmetic re-validation (criterion sum, ≤ max marks, 0–1 confidence); invalid → flagged for manual review, never silently accepted. |
| 6 | Cross-college data leakage | **Critical** | `college_id` on every tenant table, enforced in the dependency layer *and* by Postgres RLS; isolation covered by automated tests. |
| 7 | Student sees marks pre-publication | High | Result reads gated on `result_publications`; enforced server-side, tested. |
| 8 | Long-running exam processing blocking HTTP | Medium | All heavy work is Celery jobs returning job IDs; API never holds a request open. |
| 9 | Docker/Postgres/Redis unverifiable on this host | Medium | Compose file provided but untested here — recorded in Known Limitations rather than claimed as working. |
| 10 | Python 3.9 floor on build host | Low | Code avoids 3.10+ syntax; CI/Docker use 3.11. |
| 11 | Model identifier drift | Medium | Model never hardcoded; `ANTHROPIC_MODEL` env var, validated at startup against the SDK's model list with a clear log warning on mismatch. |

---

## 7. Scope honesty

Items that are **implemented and locally verified**: backend services, API, schema,
OCR pipeline (preprocessing, segmentation, provider interface), Anthropic client with
retry/cost tracking, response validation, QC levels, Celery tasks with eager fallback,
reports, test suite, frontend screens and build.

Items that **cannot be verified on this host** and are reported as such rather than
claimed complete: live Claude API calls, live third-party OCR calls, Docker Compose
bring-up, Postgres-specific behaviour (RLS, JSONB operators), and real handwriting
accuracy benchmarks. See `docs/10-LIMITATIONS.md`.

---

## 8. Addendum — decisions taken after the audit

The audit above was written before implementation. This section records what
changed, and why, so the two can be read together.

### 8.1 DeepSeek replaced Claude as the evaluation provider

The original brief named Anthropic Claude. The instruction to use **DeepSeek**
arrived mid-build. Rather than rewrite the call sites, the vendor-specific
code was pulled behind a `LLMProvider` interface
(`backend/app/services/ai/base.py`) and both providers were registered.
`AI_PROVIDER` selects one; DeepSeek is the default everywhere.

Keeping the Anthropic client was a deliberate call against Phase 1's *"do not
unnecessarily rewrite existing working modules"*: it was written, tested and
working. It is now an alternative rather than the default, and its SDK moved
to `requirements-optional.txt` so a production image does not carry an SDK it
never calls.

The exercise paid for itself immediately — building the second provider is
what proved the interface was real rather than nominal.

### 8.2 DeepSeek's API was read, not recalled

Every detail was taken from the official documentation on **2026-12-14**.
This mattered: the widely-known model ids `deepseek-chat` and
`deepseek-reasoner` are not current, and the pricing in circulation is stale.
What the documentation actually says, and what the client does about it, is in
[04 — AI integration](04-AI-INTEGRATION.md). Four decisions came out of it:

- **httpx, not an SDK.** DeepSeek publishes no first-party Python SDK, and the
  documented alternative is the OpenAI SDK pointed at their endpoint. Adding
  an OpenAI package to a codebase whose requirements forbid using OpenAI for
  evaluation was not a reasonable trade for one `POST`.
- **A separate vision model.** `deepseek-v4-pro` is text-only, so
  `DEEPSEEK_VISION_MODEL` (`deepseek-flash`) is used automatically whenever a
  request contains an image. With no vision model configured, the client
  returns `VISION_NOT_SUPPORTED` as a pre-flight result, spending nothing.
- **JSON mode needs help.** There is no schema-constrained decoding, and an
  unparseable response comes back as spaces with `finish_reason: "stop"`. The
  client pushes the schema *and a schema-derived example* into the prompt,
  validates with Pydantic, and retries once with the validation errors quoted
  back.
- **Peak/off-peak pricing is modelled.** Peak is Mon–Fri 01:00–04:00 and
  06:00–10:00 UTC; off-peak is exactly half. `pricing_band()` resolves the
  band per call. Chinese public holidays are also off-peak and are *not*
  modelled — a note saying so is written into every `pricing_basis`, so the
  estimate is a known upper bound rather than quietly wrong.

Risk #11 in the table above is closed differently than planned: the model id
is validated against the **provider's** `GET /models`, through
`LLMProvider.verify_model()`, not against any one SDK's list.

### 8.3 Two defects found by running the application

Both were invisible to the test suite and to the type-checker.

**Log redaction crashed on non-string arguments.** `SecretRedactingFilter`
stringified every log argument, so `logger.warning("... sleeping=%.2fs", ...,
0.0)` raised `TypeError` inside logging and the line disappeared. Found when a
429-retry test went silent. Fixed with `_redact_arg()`, which rewrites only
`str` and `bytes`; covered by `tests/unit/test_logging_redaction.py`.

**Development CORS admitted only port 3000.** A dev server on any other port
got "Failed to fetch" in the browser while `curl` succeeded. Fixed with
`Settings.cors_origin_regex`, development-only and `None` in production, with
tests asserting it rejects `https://evil.example` and
`http://localhost.evil.example:3000`.

A third, in the frontend: Next.js 16's `partialPrefetching` validation pass
was **dropping route segments**, so the client bundle never hydrated — every
route returned `200` and no button worked. Both experimental flags the
scaffold shipped with are now off.

None of the three would have been caught without launching the application
and clicking in it. Both the browser verification and the rule it illustrates
are recorded in [09 — Testing](09-TESTING.md).

### 8.4 Corrections to the audit's own text

- The frontend is **Next.js 16.5.1**, not 15; React 19.3.1.
- `zod`, `@tanstack/react-query`, `lucide-react` and `clsx` were **not**
  adopted. The frontend has no runtime dependencies beyond Next and React:
  the API contracts are typed in `src/lib/types.ts`, fetching is a small
  `useAsync` hook, and the icons and styling are Tailwind.
- Docker uses **Python 3.9**, not 3.11, matching the pins the dependency set
  was verified against. Risk #10's mitigation is narrower than planned.
