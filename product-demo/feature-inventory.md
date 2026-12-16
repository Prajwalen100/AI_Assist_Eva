# Feature inventory & coverage report

Built by reading the source, then confirming each item against the running
application. The column that matters is **Verified**: a feature counts as
real only if it was exercised in the browser against the live backend, not
because the code appears to implement it.

- **Demonstrated** — appears in `final-product-demo.mp4`
- **Verified** — observed working in the running app during capture
- **Code only** — implemented and tested server-side, but with no UI route
  that reaches it

---

## 1. The important finding first

The repository's `README.md` and `docs/screenshots/` describe a much larger
product than the one that currently ships: departments, subjects, students,
rubric authoring, a review queue, batch intake, a cost dashboard, a jobs
view, an audit viewer and published results. **Those screens do not exist in
the current frontend.** `frontend/src/app/` contains four routes in total.

The backend still mounts all of it — 67 endpoints across eight routers — and
`backend/app/main.py` says so explicitly:

> `quick` is simple mode and the only thing the UI uses. The rest stay
> mounted: they are tested, and the simple flow is built on the same
> services. Nothing in the frontend reaches them.

The film therefore demonstrates the product as it actually is: a focused,
four-route "simple mode". The screenshots in `docs/screenshots/` were not
used, because several of them show screens the application no longer serves.

---

## 2. Demonstrated in the film

| # | Feature | Where it lives | In the film |
|---|---|---|---|
| 1 | Marketing homepage — hero, problem, differentiators, how-it-works, closing CTA | `app/(marketing)/page.tsx` | 0:28–0:44 |
| 2 | Scroll-reveal animation (`Reveal.tsx`, IntersectionObserver) | `components/Reveal.tsx` | 0:28–0:44 |
| 3 | Teacher sign-in, email + password, JWT bearer | `app/login/page.tsx`, `POST /auth/login` | 0:46–0:52 |
| 4 | Session restore and `/auth/me` context (user, college, permissions) | `lib/auth.tsx`, `GET /auth/me` | 0:46–0:52 |
| 5 | Signed-in shell — Evaluate / History nav, user name, sign-out | `components/AppShell.tsx` | throughout |
| 6 | **One file** mode — questions and answers in a single document | `evaluate/page.tsx`, `combined=true` | 0:55–0:59 |
| 7 | **Two files** mode — question paper and script uploaded separately | `evaluate/page.tsx` | 0:55–0:59 |
| 8 | File picker + drag-and-drop zone, PDF / JPG / PNG | `FileField` | 0:59–1:03 |
| 9 | Chosen-file state — name, size in MB, Remove | `FileField` | 0:59–1:03 |
| 10 | Optional run title | `evaluate/page.tsx` | 1:02–1:07 |
| 11 | Step-driven run — `start` then repeated `step`, so no request is long | `POST /quick/start`, `/quick/runs/{id}/step` | 1:09–1:19 |
| 12 | Determinate progress bar with the real unit of work ("Opening the document…", "Questions found. Marking…", "Marked question 1") | `Progress` | 1:09–1:19 |
| 13 | Transcription phase (OCR via DeepSeek vision) | `services/ocr/` | 1:09–1:14 |
| 14 | Marking phase, question by question | `services/quick/runner.py` | 1:14–1:19 |
| 15 | Stop / cancel a run in flight | `AbortController`, `cancel()` | visible control, 1:09–1:19 |
| 16 | Result summary — total, maximum, percentage, questions marked | `Results` | 1:21–1:25 |
| 17 | "These marks are not final yet" state | `Alert tone="info"` | 1:21–1:25 |
| 18 | Per-question verdict chips — Correct / Partly correct / Incorrect / No answer found | `VERDICTS` | 1:21–1:32 |
| 19 | "What the student wrote" — the transcription | `Section` | 1:21–1:32 |
| 20 | "Why this mark" — the model's reasoning | `Section` | 1:21–1:32 |
| 21 | "Show the working" — points credited / not credited, with counts | `QuestionCard` | 1:25–1:29 |
| 22 | Verbatim evidence quoted from the student's answer per credited point | `GradedPoint.evidence` | 1:29–1:32 |
| 23 | Bilingual feedback — "Read in the other language" toggle, Hindi ⇄ English | `feedback_hindi` / `feedback_english` | 1:34–1:38 |
| 24 | Hindi question text and Hindi student answers rendered correctly | real data | 1:21–1:38 |
| 25 | Click a mark to change it; inline numeric field with Save | `QuestionCard` | 1:40–1:45 |
| 26 | Teacher override writes a new evaluation row and supersedes the old one | `PATCH /quick/answers/{id}/mark` | 1:40–1:48 |
| 27 | "Your mark" badge on a teacher-amended question | `amended_by_teacher` | 1:44–1:48 |
| 28 | Totals and percentage recalculate live after an override (12.5 → 10.5 / 15) | `_result_payload` | 1:44–1:48 |
| 29 | **Approve** — the gate; nothing is final until a teacher presses it | `POST /quick/runs/{id}/approve` | 1:50–1:55 |
| 30 | Approved state — green confirmation, marks locked against further edits | `SheetStatus.APPROVED` | 1:50–1:55 |
| 31 | History list — every run, newest first, with score and approval state | `history/page.tsx`, `GET /quick/runs` | 1:57–2:01 |
| 32 | "n to check" flag on runs with questions needing teacher review | `needs_review` | 1:57–2:01 |
| 33 | Reopen a past run read-only | `GET /quick/runs/{id}` | 2:00–2:04 |
| 34 | Responsive layout at 390 px — icon-only sign-out, stacked mode switch, 44 px targets | `AppShell`, Tailwind breakpoints | 2:06–2:15 |

---

## 3. Verified in the app, not given its own screen time

These were exercised during capture and work, but did not earn a dedicated
shot — they are states that need a specific trigger, or they are visible in
passing rather than demonstrated.

| Feature | Where | Note |
|---|---|---|
| Sound toggle (UI audio, off by default, persisted to `localStorage`) | `AppShell.SoundToggle` | Visible in the header in every signed-in shot |
| Calibration note — "Marking to your standard, from *n* corrections" / "Learning your standard" | `LearningNote`, `GET /quick/calibration` | Renders only once corrections exist for the college; the demo college was below the threshold at capture time |
| "Check this one" amber panel with the review reason | `QuestionCard` | Present in the data (`8 to check`, `5 to check` visible in History) but not on the two-question demo sheet |
| Warnings panel on a result | `Alert tone="warning"` | No warnings were raised on the demo run |
| Typed `ApiError` handling with machine-readable codes | `lib/api.ts` | Exercised by design; no error was provoked on camera |
| Skeleton loading state on History | `Skeleton` | Flashes sub-second on a local backend |
| Empty state — "Nothing evaluated yet" | `EmptyState` | The demo college has nine runs, so it cannot appear |
| Mark validation (0 ≤ marks ≤ maximum) | `QuestionCard.save`, server-side too | Not provoked on camera |
| Approved results reject further edits (`WorkflowStateError`) | `quick.py` | Enforced server-side; the locked UI is shown at 1:50–1:55 |

---

## 4. Code only — no UI route reaches these

All implemented, all covered by the test suite, none reachable from the
running frontend. They are listed so the coverage claim is honest, not to
imply the film omitted something it could have shown.

| Area | Endpoints | Status |
|---|---|---|
| Colleges, departments, subjects, students | 9 (`/colleges`, `/departments`, `/subjects`, `/students`) | No UI |
| Examination setup — create, question paper, extract questions, answer key, marking scheme, rubrics, readiness, approve | 12 (`/exams/…`) | No UI |
| Batch answer-sheet intake, page images, OCR result review and correction | 10 (`/answer-sheets/…`, `/answers/…/ocr-result`) | No UI |
| Full evaluation workflow — review queue, side-by-side review, evaluation history, re-evaluate, comment, publish / unpublish results | 13 (`/evaluations/…`, `/exams/…/publish`) | No UI |
| Reports — per-student PDF marksheet, per-exam Excel export, result listings | 5 (`/…/marksheet`, `/exams/…/export`) | No UI |
| Admin — dashboard, AI configuration, model verification, token/cost usage and CSV export, background jobs, audit log | 9 (`/admin/…`) | No UI |

That is **58 of 67 endpoints** with no route in the frontend. The nine the
UI uses are the two `auth` routes and the seven `quick` routes.

---

## 5. Architecture confirmed during analysis

| | |
|---|---|
| Frontend | Next.js 16 App Router, React 19, TypeScript, Tailwind 4 — 4 routes, 2 906 lines |
| Backend | FastAPI, Pydantic v2, SQLAlchemy 2.0 (sync), Celery; 8 routers, 67 endpoints |
| Database | 21 tables; running here on SQLite (`backend/local_dev.db`) rather than PostgreSQL |
| AI | DeepSeek behind an `LLMProvider` interface (`deepseek-v4-pro`); Anthropic selectable |
| OCR | `OCRProvider` interface with five implementations, including an honest `unconfigured`; `deepseek_vision` active |
| Storage | Local filesystem (`STORAGE_PROVIDER=local`); S3 and Supabase implementations present |
| Auth | JWT bearer, single `teacher` role, per-college isolation at the service layer (and PostgreSQL RLS when deployed there) |
| Health | `GET /health` reports environment, database, AI and OCR configuration |

---

## 6. Not demonstrated, and why

| Item | Reason |
|---|---|
| Everything in §4 | No UI route exists. Driving the API directly would mean filming something a customer cannot do. |
| PostgreSQL row-level security | A correctness property of the database, not a screen. It cannot be filmed, and this instance runs on SQLite. |
| The 58-page booklet experience | A real run of that size is roughly half an hour of model time and a correspondingly larger spend. The two-question run shown is the same code path. |
| Calibration / learning note | Requires enough teacher corrections in the college to cross the activation threshold; the demo data was below it. |
| A public website URL in the closing card | The application has no deployed public URL. Rather than invent a domain, the closing card ends on the product promise. Supply a URL and the card can be re-rendered in about two minutes. |
