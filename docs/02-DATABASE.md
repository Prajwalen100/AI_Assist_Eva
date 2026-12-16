# 02 — Database

PostgreSQL 15+ (compose runs 17). 21 tables, UUID primary keys everywhere,
JSONB for rubrics and model payloads, Row Level Security on every tenant
table.

## Entity relationships

```
 colleges ─┬─< users ──────────< audit_logs (actor)
           ├─< departments ─┬─< subjects
           │                └─< students
           ├─< examinations ─┬─< examination_documents   (question paper, answer key)
           │                 ├─< questions ──< marking_rubrics   (versioned, JSONB)
           │                 ├─< answer_sheets ─┬─< answer_pages ──< answer_evidence
           │                 │                  └─< student_answers ──< evaluations
           │                 ├─< result_publications
           │                 └─< ai_jobs
           └─< ai_usage_logs

 student_answers ──< evaluations ─┬─< score_components      (per-criterion marks)
                                  ├─< evaluation_reviews ──< review_actions
                                  └─< ai_usage_logs
 evaluations ──> evaluations (supersedes_id, self-referential history)
 questions   ──> questions   (parent_question_id, for sub-parts)
 ai_jobs     ──> ai_jobs     (parent_job_id, for the per-sheet chain)
```

Every table above except `audit_logs` and `colleges` carries `college_id`.

## The tables

### Tenancy and identity
| Table | Holds |
|---|---|
| `colleges` | tenant root; code, name, contact, active flag |
| `users` | teacher accounts; `role` (always `teacher`), `can_publish_results`, bcrypt hash |
| `departments` | per college; e.g. Sociology, Psychology |
| `subjects` | per department; `discipline` (`sociology`/`psychology`), semester |
| `students` | roll number (unique per college), name, Hindi name, semester. **A record, not a login** — this is what an answer sheet is matched against |

### Examination setup
| Table | Holds |
|---|---|
| `examinations` | title, semester, academic year, maximum and passing marks, status |
| `examination_documents` | uploaded question paper and answer key: storage key, checksum, page count |
| `questions` | number, display order, type, Hindi text, marks, optionality, expected concepts, `is_teacher_verified` |
| `marking_rubrics` | **versioned** JSONB criteria, guidance, `content_hash`, approver, `is_current` |

A rubric is never edited in place. An edit writes a new row with
`version = previous + 1` and flips `is_current`; `content_hash` makes an
accidental no-op edit visible. Evaluations store the `rubric_version` they
were produced against, so a mark can always be read against the rubric that
produced it.

### Answer sheets
| Table | Holds |
|---|---|
| `answer_sheets` | storage key of the **original**, `checksum_sha256`, page count, status, student link |
| `answer_pages` | one row per page: storage key of the derived OCR copy, OCR text, confidence, provider, applied transforms |
| `student_answers` | one row per (sheet, question): OCR text, `corrected_text`, confidence, `is_illegible`, `is_attempted` |
| `answer_evidence` | (answer, page, normalised bbox) — what the review screen scrolls to |

`checksum_sha256` is the duplicate-detection key: re-uploading the same bytes
for the same examination is rejected with `DUPLICATE_SUBMISSION` rather than
silently creating a second sheet.

The original file's storage key is written once and never updated. The
derived OCR copy is a different key. This is enforced by convention plus a
test, not by a database constraint — noted in
[10 — Known limitations](10-LIMITATIONS.md).

### Evaluation
| Table | Holds |
|---|---|
| `evaluations` | 35 columns: marks, confidence, feedback (Hindi + English), status, source, `attempt`, `is_current`, `supersedes_id`, model id, prompt version, rubric version, `ocr_confidence_at_evaluation`, `validation_errors`, `raw_response` |
| `score_components` | per-criterion marks with the evidence quoted |
| `evaluation_reviews` | a teacher's review of a sheet: decision, comment, timestamps |
| `review_actions` | every individual action inside a review — immutable |
| `result_publications` | who published what, when, and whether it was later unpublished |

**History is append-only.** Re-evaluating does not update a row: it inserts a
new `evaluations` row with `attempt + 1`, sets `supersedes_id` to the previous
one, and flips `is_current`. The earlier row keeps its marks forever. A
teacher's override is also a new row (`source = 'teacher_override'`), so the
model's proposal and the teacher's decision both survive.

### Operations
| Table | Holds |
|---|---|
| `ai_jobs` | 29 columns: job type, state, progress, attempt, backoff, error, parent job, timings |
| `ai_usage_logs` | 24 columns: provider, model id, operation, prompt version, request id, input/output/cached tokens, duration, retries, success, `estimated_cost_usd`, `pricing_basis` JSONB |
| `audit_logs` | actor, action, entity type and id, before/after JSONB, IP, user agent |

`ai_usage_logs.provider` has **no column default**. Every writer states which
vendor served the call; a default would silently attribute spend to the wrong
one the day a writer forgets.

## Row Level Security

`migrations/0007_rls_policies.sql` enables `ROW LEVEL SECURITY` and
`FORCE ROW LEVEL SECURITY` on every tenant table and adds a policy of the form

```sql
CREATE POLICY tenant_isolation ON <table>
  USING (app_is_super_admin() OR college_id = app_current_college_id());
```

Two `STABLE` helper functions back it. `app_current_college_id()` reads the
`app.current_college_id` GUC and returns `NULL` when it is unset — and because
`NULL = anything` is not true, **an unidentified session reads nothing**
rather than everything. `app_is_super_admin()` reads `app.current_role_name`.

`FORCE` matters: without it the table owner bypasses its own policies, and the
table owner is exactly the role the application connects as.

RLS is a **second** line of defence. The service layer already filters by
college; see [01 — Architecture](01-ARCHITECTURE.md#multi-tenancy).

## Migrations

Plain SQL, applied in filename order by `backend/scripts/migrate.py`:

| File | Adds |
|---|---|
| `0001_init_extensions.sql` | `pgcrypto`, `pg_trgm`, the `schema_migrations` ledger |
| `0002_tenancy_identity.sql` | colleges, users, departments, subjects, students |
| `0003_examinations.sql` | examinations, documents, questions, rubrics |
| `0004_answer_sheets.sql` | sheets, pages, student answers, evidence |
| `0005_evaluation.sql` | evaluations, score components, reviews, actions, publications |
| `0006_ai_ops_audit.sql` | ai_jobs, ai_usage_logs, audit_logs |
| `0007_rls_policies.sql` | RLS enablement and policies |
| `0008_seed_demo.sql` | demo college, users, exam — **development only** |
| `0009_teaching_staff_only.sql` | one role; staff become teachers, student logins deactivated |

```bash
python scripts/migrate.py --status        # what is applied
python scripts/migrate.py --dry-run       # what would run
python scripts/migrate.py                 # apply (excludes the demo seed)
python scripts/migrate.py --with-demo-seed
```

Each file runs in its own transaction and is recorded in `schema_migrations`.
The runner never drops or alters existing data. Changing the schema means
adding `0009_*.sql`, never editing an applied file — an edited file is
skipped, because its version is already recorded.

## Why the tests run on SQLite

The suite uses SQLite through portable column types (`GUID`, a JSONB shim).
This is a deliberate trade: the tests are fast and need no service, at the
cost of not exercising RLS, partial unique indexes or triggers. Those are
PostgreSQL-only and are verified by running the migrations against a real
PostgreSQL instance — `make up` does this on every start. The limitation is
listed in [10 — Known limitations](10-LIMITATIONS.md).

## No PostgreSQL ENUM types

Every status column is `VARCHAR` with the allowed values enforced in
`app/db/enums.py`. Adding a value to a PostgreSQL enum needs `ALTER TYPE`,
which cannot run inside a transaction block alongside other DDL — so a new
OCR status or job state would become a migration with downtime. These values
change often enough that `VARCHAR` plus application-level validation is the
safer trade. Role names, which genuinely are fixed, do get a `CHECK`
constraint (`0007`, narrowed by `0009`).
