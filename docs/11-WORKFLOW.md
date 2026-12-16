# 11 — The complete workflow

Every screenshot below is of the running application, captured in a real
browser against the live API with seeded demo data. No mockups.

The deployment they were taken from has **no AI credential and no OCR
provider configured**, which is why the honest "not configured" states appear
throughout. That is the point: the platform works without them, and it says
so rather than pretending.

---

## 1. Sign in

![Login](screenshots/01-login.png)

Five roles share one login. The demo-account card appears only when the API
base points at localhost.

The redirect after login depends on the role: students go to `/my-results`,
everyone else to `/dashboard`.

---

## 2. Dashboard

![Dashboard](screenshots/02-dashboard.png)

Counts and the work waiting for this role. The amber banner across the top
names exactly what is unconfigured and links to the configuration screen.

---

## 3. Examinations

![Examinations](screenshots/03-exams.png)

One row per examination with its status: `setup`, `approved`, `processing`,
`review`, `published`.

---

## 4. Examination setup

![Exam setup](screenshots/04-exam-setup.png)

The whole of Phase 3A on one screen:

- **Documents** — question paper, answer key, marking scheme. Each upload
  records a checksum and a page count.
- **Questions** — extracted by AI if configured, entered by hand otherwise.
  Either way they are a **draft** until a human confirms them. An
  examination cannot be approved with unverified questions.
- **Rubrics** — per-question criteria with marks and expected points.
  Editing writes a new rubric *version*; nothing is overwritten.
- **Readiness** — what is still missing, as a checklist. Approval is only
  offered when it passes.

Approving locks setup and opens answer-sheet upload.

---

## 5. Answer sheets

![Sheets](screenshots/05-sheets.png)

Upload individually or in bulk. PDF, JPG, JPEG and PNG; multi-page PDFs keep
their page order. Each file is checked for type, size and page count, mapped
to a roll number, and rejected as a duplicate if its checksum already exists
for this examination.

Per-sheet status moves `uploaded → converting → ocr → segmented → evaluating
→ ready_for_review → approved`. Processing is a background job; the page
polls.

---

## 6. Review queue

![Review queue](screenshots/07-review-queue.png)

Sheets with flagged answers come first. The header says it plainly: **no mark
is final until a teacher approves it.**

---

## 7. Side-by-side review — the core screen

![Side-by-side review](screenshots/08-review-sidebyside.png)

**Left: the original scan.** The untouched upload, not the processed copy.
Page navigation, zoom, and — above it — exactly what was done to the OCR
copy: *"deskew applied to the OCR copy: 3.0°"*. Where OCR is unconfigured,
the red notice names the variables to set and says what to do instead.

**Right: the evaluation.** Per-criterion marks in editable fields, the
model's feedback in Hindi, the question text, and the mark source
(`Teacher · entered by hand` here; an AI evaluation shows its model,
confidence and attempt number).

Clicking a piece of evidence scrolls the left pane to the page and region it
came from, highlighted. The bounding boxes are normalised, so the highlight
is right at any zoom level.

The teacher can change any criterion mark, leave a reviewer comment recorded
against the evaluation, and approve. Where a quality check disagreed with the
first evaluation, both figures are shown with the reason and the line *"The
two are not averaged — you decide."*

---

## 8. Results

![Results](screenshots/06-results.png)

Per-student totals, percentages and pass/fail. Export to Excel, or a PDF
marksheet per student.

**Publication requires every sheet to be approved.** Until then the publish
button is refused with `409`. Publishing is recorded in
`result_publications` with who did it and when; unpublishing is recorded too,
not erased.

---

## 9. Students and departments

![Students](screenshots/09-students.png)

![Departments](screenshots/10-departments.png)

Roll numbers are the key answer sheets are matched against on upload. A
subject belongs to a department and carries its discipline — `sociology` or
`psychology` — which is passed to the model on every evaluation.

---

## 10. AI and OCR configuration

![Configuration](screenshots/11-configuration.png)

The selected provider, its endpoint, the evaluation model, the vision model
and why they differ, the QC model, effort, thinking, token and timeout
limits, and the available providers.

**Credential values are never returned by the API** — only whether one is
present. Here the panel states plainly that no credential is set for
`deepseek`, that evaluation endpoints will return `AI_NOT_CONFIGURED`, that
**no answer is graded and none is treated as a zero**, and that teachers can
still transcribe and mark by hand.

"Verify model against the API" makes one live call to confirm the configured
model id actually exists.

---

## 11. Usage and cost

![Usage](screenshots/12-usage.png)

Tokens and estimated cost by operation, model and day, with the pricing date
and the providers that served the calls. Every figure is labelled an
estimate; the disclaimer names the invoice to reconcile against.
Exportable to Excel.

---

## 12. Jobs and audit

![Jobs](screenshots/13-jobs.png)

![Audit](screenshots/14-audit.png)

Background jobs with state, attempts and errors. The audit log records every
consequential action — approvals, mark overrides, publication — with actor,
timestamp and the before/after values. It is append-only.

---

## The rule the whole workflow exists to enforce

Every path above converges on one gate:

```
AI proposes  →  teacher reviews  →  teacher approves  →  teacher publishes
                                                              │
                                                              ▼
                                                   marks final, exportable
```

The model cannot reach the last two steps. There is no prompt, no task and no
service that can call `POST /exams/{id}/publish`; it requires a teacher's JWT
with `can_publish_results`. An unconfigured AI provider removes the first
step and leaves the rest working.

Publication no longer reveals anything to a student — there are no student
logins. What it still does, and what matters when a mark is questioned months
later, is stamp who finalised the examination and when, and freeze the totals
so a later rubric edit cannot change a result retroactively.
