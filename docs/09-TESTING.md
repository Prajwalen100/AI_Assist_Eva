# 09 — Testing report

```
198 passed, 13 skipped in ~65s
```

The 13 skipped are opt-in: 3 live-provider tests, which cost money, and 10
PostgreSQL RLS tests, which need a database server. No test in the default
run contacts a vendor.

```bash
make test                 # the whole suite
make test-live            # the opt-in real-provider tests (COSTS MONEY)
make test-rls RLS_TEST_DATABASE_URL=...   # RLS, against a scratch PostgreSQL
make lint                 # frontend type-check
```

## Coverage by file

| File | Tests | What it holds |
|---|---|---|
| `tests/ai/test_behaviour_matrix.py` | 28 | the Phase 15 answer-shape matrix |
| `tests/ai/test_evaluation_service.py` | 19 | evaluation persistence, QC triggering, usage logging |
| `tests/ai/test_deepseek_client.py` | 18 | the DeepSeek wire contract |
| `tests/api/test_admin_api.py` | 15 | configuration, usage, cost labelling, credential non-leakage |
| `tests/unit/test_review_and_publication.py` | 15 | teacher authority, override history, publication gates |
| `tests/unit/test_configuration.py` | 23 | settings validation, production requirements, CORS |
| `tests/api/test_reports_api.py` | 11 | PDF and Excel generation, no re-evaluation |
| `tests/api/test_upload_api.py` | 11 | file type, size, duplicates, roll-number mapping |
| `tests/api/test_tenant_isolation_api.py` | 10 | cross-college access returns 404 |
| `tests/api/test_auth_api.py` | 9 | login, JWT, permission map |
| `tests/api/test_unconfigured_deployment.py` | 9 | the no-credentials deployment stays honest and usable |
| `tests/unit/test_logging_redaction.py` | 8 | secrets scrubbed, non-string args untouched |
| `tests/integration/test_intake_pipeline.py` | 6 | upload → pages → answers |
| `tests/integration/test_pipeline_tasks.py` | 4 | Celery chain, retries, idempotency |
| `tests/unit/test_schema_invariants.py` | 3 | every model's invariants |
| `tests/integration/test_live_deepseek.py` | 3 | **opt-in**, real API |
| `tests/integration/test_rls_postgres.py` | 10 | **opt-in**, real PostgreSQL: RLS isolation |
| `tests/unit/test_tenancy_session.py` | 9 | the tenant plumbing RLS depends on |

## The AI behaviour matrix (Phase 15)

`tests/ai/test_behaviour_matrix.py` covers the answer shapes a real
examination produces, **across both disciplines in scope**. The model is a
`FakeAIProvider` returning a scripted response for each shape; what is
asserted is the system's behaviour around the model, not the model's opinion.

| Shape | Scripted response | Asserted |
|---|---|---|
| Alternative wording | 9/10, confident | full credit; the discipline reached the prompt |
| Partially correct | 5.5/10 | partial credit; per-criterion marks persisted |
| Factually incorrect | 1.5/10 | low, never negative |
| Irrelevant | 0/10, confident | zero on content — a judgement, not a legibility problem |
| Very short | 2/10, confidence 0.62, review requested | status `NEEDS_MANUAL_REVIEW` |
| OCR-damaged | 4/10, confidence 0.41, review requested | flagged; the mark is not deflated |
| Illegible, no transcription | — | **no request issued**; held for a human; not scored zero |
| Illegible, then transcribed | 7/10 | the transcription reaches the model; marked normally |
| OCR not configured | — | **no request issued**; `503`-equivalent hold with the variable named |
| Genuine non-attempt | 0/10 | a legitimate zero, `COMPLETED` |

Each graded shape runs twice — once against the Sociology paper, once against
a Psychology paper with its own rubric criteria — because a prompt that
silently applied Sociology expectations to a Psychology answer would pass a
single-discipline suite.

Untrustworthy output, four schema-valid responses that contradict the rubric:

| Response | Outcome |
|---|---|
| claims a maximum the question does not have | `REJECTED`, 0 marks, errors recorded |
| re-weights the rubric criteria | `REJECTED` |
| marks against a criterion nobody configured | `REJECTED` |
| returns another question's id | `REJECTED` |

In all four: no `score_components` written, `validation_errors` populated, the
answer routed to a human — and the usage row still written, because the cost
was real.

Provider failures (`EMPTY_RESPONSE`, `MAX_TOKENS_TRUNCATED`, `HTTP_429`,
`SCHEMA_INVALID`) each produce status `FAILED`, zero marks, manual review, and
the error code in the review reasons.

Finally, re-evaluation: attempt 2 supersedes attempt 1, `is_current` flips,
and attempt 1 keeps its original marks. History is not rewritten.

## The DeepSeek client contract

`tests/ai/test_deepseek_client.py` runs against an httpx `MockTransport`, so
it asserts the exact bytes on the wire without a network:

- no `temperature` or `top_p` in the body; `response_format` is
  `json_object`; `thinking` and `reasoning_effort` present as configured;
- the system prompt contains the word "json", the schema, and an example;
- an image routes to the **vision** model as a data URL;
- an image with no vision model configured returns `VISION_NOT_SUPPORTED`
  **with no HTTP request made**;
- a PDF is rejected (DeepSeek takes images, not PDF blocks);
- a blank body retries, then `EMPTY_RESPONSE`;
- invalid JSON triggers a semantic retry quoting the validation errors;
- markdown fences are tolerated;
- truncation → `MAX_TOKENS_TRUNCATED`; 429 retries honouring `Retry-After`;
- usage maps correctly and **cached tokens are not billed twice**;
- the peak/off-peak band resolves correctly for Monday 02:30 and 07:00 (peak),
  Monday 12:00 and Saturday (off-peak).

## Live provider tests

`tests/integration/test_live_deepseek.py` — skipped unless
`RUN_LIVE_AI_TESTS=1` **and** a credential is present.

```bash
DEEPSEEK_API_KEY=sk-... RUN_LIVE_AI_TESTS=1 \
  pytest backend/tests/integration/test_live_deepseek.py -v -s
```

Three checks: the configured model id is actually served; the real evaluation
prompt round-trips to valid, rubric-consistent JSON with populated usage; and
an image request routes to the vision model.

They deliberately do **not** assert particular marks. The model's judgement is
not a fixed value, and an assertion on it would be a flaky test pretending to
be a benchmark.

## What is not covered, and why

**Agreement with teacher marks.** There is no automated benchmark comparing
AI marks against a teacher's. It needs a corpus of real answer sheets with
known marks, which this build does not have, and it is a human exercise
rather than a CI job. The honest way to run it:

1. Take 50–100 already-marked answers across both disciplines.
2. Evaluate them with the real provider; export `/admin/ai-usage` and the
   marks workbook.
3. Compare per-criterion, not just totals — a right total from wrong
   criteria is a failure.
4. Report mean absolute error, the proportion within ±1 mark, and every case
   where the AI was more generous than the teacher.
5. Only then decide whether to lower the manual-review thresholds.

Until that is done, treat every AI mark as a draft. The system is built to
make that assumption safe.

**PostgreSQL-only behaviour — now partly covered.**
`tests/integration/test_rls_postgres.py` applies the migrations to a real
PostgreSQL instance and proves the tenant policies isolate one college from
another, that an unidentified connection reads nothing, that the sign-in
window is narrow, that `BYPASSRLS` is detected, and that the audit log cannot
be rewritten. It is opt-in, because it needs a server:

```bash
docker run -d --name pgtest -e POSTGRES_PASSWORD=testpw \
    -e POSTGRES_DB=exameval -p 55432:5432 postgres:17-alpine

RLS_TEST_DATABASE_URL=postgresql+psycopg://postgres:testpw@127.0.0.1:55432/exameval \
    pytest backend/tests/integration/test_rls_postgres.py -v
```

The default SQLite run still does not exercise partial unique indexes or the
JSONB operators.

**Docker images.** Not built — Docker is not installed on the build host. See
[10 — Known limitations](10-LIMITATIONS.md).

**Frontend unit tests.** None. The frontend is type-checked
(`npx tsc --noEmit`, exit 0), production-built (`next build`, 18 routes), and
verified end-to-end in a real browser — see below — but there is no Jest or
Playwright suite.

## Browser verification

Every screen was driven in headless Chrome over the DevTools protocol:
signing in through the real form, navigating, and screenshotting. All five
roles were exercised; the screenshots in
[11 — Workflow](11-WORKFLOW.md) come from that run.

Results: all 15 screens rendered with real API data, no console errors, no
unexpected HTTP failures. The admin screens returned `403` for a coordinator
and `200` for a college admin, which is the RBAC behaviour working.

Two real defects were found this way and fixed:

1. **Development CORS allowed only port 3000.** Every browser request from a
   dev server on another port failed with "Failed to fetch" while `curl`
   worked. Fixed with `Settings.cors_origin_regex`, development-only, `None`
   in production.
2. **The client bundle never hydrated.** Next.js 16's `partialPrefetching`
   validation was dropping route segments, so no form or button worked —
   while every route still returned `200`. Fixed by disabling the two
   experimental flags the scaffold shipped with.

Neither would have been caught by the backend suite or by a type-check. Both
are recorded in [10 — Known limitations](10-LIMITATIONS.md).
