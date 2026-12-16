# Hindi Examination Evaluation Platform

AI-assisted evaluation of **Hindi handwritten examination answer sheets** for
colleges and universities, covering **Sociology and Psychology**.

A college sets up an examination, uploads scanned answer sheets, has them
transcribed and marked with AI assistance, and then has a teacher review,
adjust and approve every mark before any student sees anything.

> **The AI proposes. The teacher decides. Nothing reaches a student without a
> human approving it.** There is no code path by which a model publishes a
> result.

![Side-by-side review](docs/screenshots/08-review-sidebyside.png)

---

## What it does

| Phase | Capability |
|---|---|
| Setup | college → department → subject → examination → question paper → answer key → question-wise rubrics → teacher review → approval |
| Intake | individual and bulk upload (PDF/JPG/JPEG/PNG), page ordering, size and type validation, duplicate detection by checksum, roll-number mapping |
| OCR | pluggable Hindi handwriting recognition; original scan never modified; manual transcription always available |
| Evaluation | per-question, criterion-by-criterion, against the teacher-approved rubric, with cited evidence |
| Quality control | three levels — AI evaluation, a **selective** independent AI check, and teacher approval |
| Review | side-by-side original scan and transcription, editable criterion marks, evidence that scrolls the scan to the right region |
| Results | per-student PDF marksheets, per-examination Excel export, publication gated on full approval |
| Operations | token and estimated-cost accounting, background jobs, immutable audit log |

**For teaching staff only.** One kind of account - a teacher (professor) -
which can do everything the workflow needs. There are no student, coordinator
or administrator logins. Data is isolated per college at the service layer and
again by PostgreSQL Row Level Security, and no account can cross colleges.

## Stack

| | |
|---|---|
| Backend | Python 3.9, FastAPI, Pydantic v2, SQLAlchemy 2.0 (sync), Celery |
| Database | PostgreSQL 15+ — 21 tables, UUID keys, JSONB rubrics, RLS |
| Queue | Redis |
| AI | **DeepSeek** (`deepseek-v4-pro` text, `deepseek-flash` vision) behind a provider interface; Anthropic selectable |
| OCR | provider interface with five implementations, including an honest `unconfigured` |
| Frontend | Next.js 16 App Router, React 19, TypeScript, Tailwind 4 |
| Storage | local filesystem, S3-compatible, or Supabase |

## Quick start

```bash
make setup          # venv, dependencies, npm install, .env from .env.example
$EDITOR .env        # DATABASE_URL at minimum
make migrate
make seed-demo      # demo college, users and examination — development only
```

Then, in separate terminals:

```bash
make api            # http://127.0.0.1:8000  — /docs for Swagger
make worker
make frontend       # http://127.0.0.1:3000
```

Or with Docker:

```bash
cp .env.example .env && $EDITOR .env   # POSTGRES_PASSWORD, SECRET_KEY
make build && make up
```

On Supabase: `supabase db push` applies the ten migrations in
[supabase/migrations/](supabase/migrations/), then connect as the restricted
role the migrations create — **not** as `postgres`, which bypasses RLS. See
[12 — Supabase](docs/12-SUPABASE.md).

Demo logins (password `ChangeMe-Demo-123`), all teachers:
`sociology.teacher@`, `psychology.teacher@`, `hod.sociology@` and
`new.lecturer@` (the last has no publishing rights, to show the one
capability that still varies) — all `@demo-college.example`.

### It runs with no AI credentials

With no `DEEPSEEK_API_KEY` and `OCR_PROVIDER=unconfigured`, the application
starts, warns clearly, and tells you so in the UI and in every API error. No
answer is graded, and **no ungraded answer is treated as a zero**. Teachers
transcribe and mark by hand; every other feature works. That is the state the
screenshots were taken in.

## Documentation

| | |
|---|---|
| [00 — Repository audit](docs/00-AUDIT.md) | what was found, and the decisions taken |
| [01 — Architecture](docs/01-ARCHITECTURE.md) | layers, request paths, multi-tenancy, roles |
| [02 — Database](docs/02-DATABASE.md) | ER diagram, the 21 tables, RLS, migrations |
| [03 — API](docs/03-API.md) | all 65 endpoints, error codes, conventions |
| [04 — AI integration](docs/04-AI-INTEGRATION.md) | the provider contract, DeepSeek specifics, cost accounting |
| [05 — OCR integration](docs/05-OCR-INTEGRATION.md) | the provider contract, the pipeline, confidence |
| [06 — Prompts](docs/06-PROMPTS.md) | system prompts, versioning, the output contract |
| [07 — Environment](docs/07-ENVIRONMENT.md) | every variable, startup validation, secret handling |
| [08 — Deployment](docs/08-DEPLOYMENT.md) | local, Docker, production checklist |
| [09 — Testing](docs/09-TESTING.md) | the report, the AI behaviour matrix, what is not covered |
| [10 — Known limitations](docs/10-LIMITATIONS.md) | **read this before production** |
| [11 — Workflow](docs/11-WORKFLOW.md) | the complete flow, with screenshots of every screen |
| [12 — Supabase](docs/12-SUPABASE.md) | **deploying on Supabase**, and the one mistake that disables RLS |
| [12 — E2E test plan](docs/12-E2E-TEST-PLAN.md) | how to test a running stack end to end, and what counts as a pass |

## Testing

```bash
make test        # 198 passed, 13 skipped — mocked providers, spends nothing
make test-live   # the 3 opt-in real-provider tests — COSTS MONEY
make test-rls    # 10 RLS tests, against a scratch PostgreSQL
make lint        # frontend type-check
```

The suite never contacts a vendor. The live tests are skipped unless
`RUN_LIVE_AI_TESTS=1` and a credential is present; the RLS tests unless
`RLS_TEST_DATABASE_URL` points at a PostgreSQL database.

## Design decisions worth knowing

**No vendor name appears outside its provider module.** Evaluation goes
through `LLMProvider`, OCR through `OCRProvider`. Switching providers is an
environment variable.

**Model output is never trusted.** Pydantic checks the shape; a second pass
re-checks the arithmetic against the rubric that was actually sent. A
response that disagrees with the rubric is rejected, recorded with its errors,
and handed to a teacher — it does not become a mark.

**The two QC scores are never averaged.** A disagreement is shown to the
teacher with both figures and the reason. Splitting the difference hides the
disagreement instead of resolving it.

**OCR uncertainty never costs a student marks.** It flags the answer and is
recorded on the evaluation. The evaluation prompt is told the confidence and
told not to penalise for it.

**History is append-only.** Re-evaluating or overriding writes a new row and
supersedes the old one. Nothing is overwritten — not evaluations, not rubrics,
not the original scan.

**Costs are estimates and say so**, with the pricing date, the peak/off-peak
band, and the provider whose invoice to reconcile against.

## Before you trust a mark

No AI mark produced by this system has been compared against a teacher's, and
no real Hindi handwritten sheet has been transcribed by a configured OCR
provider. Both are unverified. [10 — Known limitations](docs/10-LIMITATIONS.md)
lists this and everything else of the kind, and
[09 — Testing](docs/09-TESTING.md) sets out how to run the benchmark.

## Licence

Not yet specified.
