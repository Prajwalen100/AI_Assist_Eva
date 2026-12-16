# 10 — Known limitations

Written so that nobody discovers these in production. Each entry says what is
true, why, and what it would take to close.

## Not verified on real data

**No AI mark has ever been compared against a teacher's mark.** The
evaluation path is exercised end to end with mocked providers, and the live
tests confirm the real API returns valid, rubric-consistent JSON — but
nothing here establishes that the marks are *good*. The benchmark procedure
is written out in [09 — Testing](09-TESTING.md#what-is-not-covered-and-why);
run it before trusting a single published result.

**No real Hindi handwritten answer sheet has been transcribed by a configured
OCR provider.** The pipeline was built and tested with fixtures and with
manual transcription. Devanagari handwriting recognition quality is the
largest unknown in this system.

Until both are done, every AI mark is a draft. The platform is built so that
this is safe — a teacher sees and approves everything — but the assumption
should be stated, not assumed.

## Not executed

**Docker images have never been built.** Docker is not installed on the
machine this was built on. `docker-compose.yml` parses and the Dockerfiles
describe the stack that *was* verified natively (Python 3.9 with these exact
pins; `next build` produces a working standalone bundle), but the first
`make build` may need small fixes. Do it before you need it.

**PostgreSQL-specific behaviour is only partly covered.** The default suite
runs on SQLite through portable column types. RLS policies and the
append-only triggers *are* now covered, by
`tests/integration/test_rls_postgres.py` against a real PostgreSQL 17 — but
those are opt-in, so a plain `make test` still does not exercise them.
Partial unique indexes and the JSONB operators remain uncovered. Closing this
fully means a CI job with a PostgreSQL service container running
`make test-rls`.

**No Supabase project has been used.** The migrations were verified against
PostgreSQL 17 scaffolded with the schemas, roles and storage tables a
Supabase project has — Supabase-*shaped*, not Supabase. Three things to check
on first deploy are listed in
[12 — Supabase](12-SUPABASE.md#what-has-been-verified-and-what-has-not).

## Providers implemented but untested against a live service

| Provider | State |
|---|---|
| `qwen_vl` | implemented against the documented API; never called with a real endpoint and key |
| `trocr_devanagari` | implemented; `transformers` and `torch` were never installed here (large download, GPU recommended) |
| `anthropic` evaluation | implemented and unit-tested with a fake; never called with a real key in this build |
| `s3` storage | implemented; `boto3` not installed, never run against a bucket |
| `supabase` storage | implemented; never run against a project |

Each reports itself unconfigured rather than failing obscurely, so selecting
one is safe to try. But "implemented" here means "written to the documented
API", not "observed working".

## Functional gaps

- **No password reset or email.** Accounts are created by an administrator
  and the password is communicated out of band. There is no SMTP integration
  at all.
- **No rate limiting on the API.** Login is not throttled. Put this behind a
  reverse proxy that does it, or add it before exposing the service.
- **No refresh tokens.** The access token expires and the user logs in again.
- **Optional-question groups are modelled but lightly tested.** `questions`
  carries `option_group` and `choose_count`, and totals respect them, but
  "answer any 3 of 5" has not been exercised on a real paper.
- **Bulk upload is sequential.** A hundred sheets upload one at a time.
  Processing is parallel; the upload itself is not.
- **No partial re-run of a sheet.** Re-processing a sheet re-runs the whole
  chain. Re-evaluating a single answer is supported; re-OCRing a single page
  is not.
- **The frontend has no test suite.** It is type-checked, production-built and
  driven in a real browser, but there is no Jest or Playwright suite to catch
  a regression automatically.

## Correctness notes worth knowing

- **Cost figures are estimates and are labelled as such everywhere.** They are
  computed from configured per-million-token rates and the token counts the
  provider returns. DeepSeek's Chinese-public-holiday off-peak discount is
  **not** modelled, so estimates on those days are an upper bound; a note
  saying so is written into each row's `pricing_basis`.
- **Self-reported OCR confidence is capped at 0.90.** A model's confidence
  about its own reading of handwriting is not a measurement. The cap is
  deliberate; do not raise it without a measured basis.
- **The "original is never overwritten" rule is enforced by convention and a
  test, not by a storage constraint.** A future provider implementation could
  break it. A write-once bucket policy would make it structural.
- **`estimate_cost_usd` prices a call at the band of the moment it is
  recorded**, not the moment the provider billed it. For a call that spans a
  peak/off-peak boundary the band may be the wrong one. The error is bounded
  by a factor of two on a single call and is negligible in aggregate.

## Operational constraints

- **Python 3.9 is a ceiling, not a preference.** `reportlab` is pinned to
  4.1.0 because later releases require 3.10+. Upgrading the interpreter is a
  real project with its own testing, not a Dockerfile edit.
- **Worker concurrency is bounded by the provider's rate limit**, not by CPU.
  Raising `CELERY_CONCURRENCY` past that just produces 429s and retries.
- **The storage volume only grows.** Originals are never deleted or
  overwritten. There is no retention policy; add one deliberately.

## Defects found during this build, and fixed

Recorded because both were invisible to the test suite, and the same class of
problem will recur.

**1. Log redaction crashed on non-string arguments.**
`SecretRedactingFilter` called `str()` on every log argument, so
`logger.warning("... sleeping=%.2fs", ..., 0.0)` raised `TypeError` inside
logging and the line vanished. Found when a 429-retry test went quiet.
Fixed with `_redact_arg()`, which rewrites only `str` and `bytes`; covered by
a regression test. **A logging filter must never change an argument's type.**

**2. Development CORS admitted only port 3000.**
A dev server on any other port got "Failed to fetch" in the browser while
`curl` succeeded — the failure mode that looks like a frontend bug and is a
backend one. Fixed with `Settings.cors_origin_regex`
(`^http://(localhost|127\.0\.0\.1)(:\d+)?$`), development only, `None` in
production. Two tests assert that it rejects `https://evil.example` and
`http://localhost.evil.example:3000`.

**3. Next.js 16 experimental flags prevented hydration entirely.**
The scaffold shipped with `cacheComponents` and `partialPrefetching` enabled.
`partialPrefetching` runs an instant-navigation validation pass that **drops
route segments it cannot validate** — so React never hydrated, no button or
form worked, and every route still returned `200`. Nothing short of clicking
a button in a real browser would have caught it. Both flags are off; the
reason is in `frontend/next.config.ts`.
