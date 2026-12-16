# Screen inventory

Every screen the running application serves, and the evidence captured for
each. All stills are 1920×1080 (mobile: 390×844) and were taken by
Playwright against the live stack — API on `127.0.0.1:8000`, web on
`127.0.0.1:3000`, signed in as the seeded teacher `Dr. Sunita Pawar`.

**Total routes in the frontend: 4** (plus two route groups and a root
layout). There are no other reachable screens.

---

## Route map

```
app/
├── layout.tsx                  root — fonts, AuthProvider, metadata
├── (marketing)/page.tsx        /            public homepage
├── login/page.tsx              /login       teacher sign-in
└── (app)/
    ├── layout.tsx              signed-in shell (AppShell + auth guard)
    ├── evaluate/page.tsx       /evaluate    upload → run → result → approve
    └── history/page.tsx        /history     past runs, and one reopened
```

`/evaluate` and `/history` are the only entries in `AppShell`'s `NAV`. There
is no settings page, no profile page, no admin area, and no user management
in this build.

---

## Desktop screens

| # | Screen | Route | State captured | File | In film |
|---|---|---|---|---|---|
| 1 | Homepage — hero | `/` | Headline, subhead, live result card, both CTAs | `01-landing-hero.png` | ✅ |
| 2 | Homepage — why | `/#why` | The three costs: 4–6 hrs, Drifts, Thin | `02-landing-why.png` | ✅ |
| 3 | Homepage — different | `/#different` | Navy band, six differentiators | `03-landing-different.png` | ✅ |
| 4 | Homepage — how | `/#how` | Four steps, no setup | `04-landing-how.png` | ✅ |
| 5 | Homepage — closing | `/` (foot) | Logo, "Mark your next paper tonight.", footer | `05-landing-closing.png` | ✅ |
| 6 | Sign-in | `/login` | Split layout: navy pitch panel + form, demo-account hint | *(in `02-login` footage)* | ✅ |
| 7 | Evaluate — empty | `/evaluate` | One/Two file switch, drop zone, optional title, disabled Evaluate | `06-evaluate-empty.png` | ✅ |
| 8 | Evaluate — two-file mode | `/evaluate` | Separate Question paper and Answer sheet zones | `07-upload-two-files.png` | ✅ |
| 9 | Evaluate — file chosen | `/evaluate` | Green zone, filename, size, Remove | `08-upload-file-chosen.png` | ✅ |
| 10 | Evaluate — ready | `/evaluate` | Title filled, Evaluate enabled | `09-upload-ready.png` | ✅ |
| 11 | Evaluate — transcription | `/evaluate` | "Opening the document…", bar, "0 of 1", Stop | `10-progress-extract.png` | ✅ |
| 12 | Evaluate — marking | `/evaluate` | "Marked question 1", determinate bar | `11-progress-grade.png` | ✅ |
| 13 | Result — summary | `/evaluate` | 11.5 / 15, 76.7 %, "not final yet" | `12-results-top.png` | ✅ |
| 14 | Result — second run | `/evaluate` | 12.5 / 15, 83.3 %, Q1 10/10, Q2 2.5/5 | `13-workflow-results.png` | ✅ |
| 15 | Result — the working | `/evaluate` | 3/3 points credited, each with its quoted span | `14-workflow-evidence.png` | ✅ |
| 16 | Result — other language | `/evaluate` | Same feedback rendered in Hindi | `15-workflow-other-language.png` | ✅ |
| 17 | Result — editing a mark | `/evaluate` | Inline numeric input, "/ 10", Save | `16-workflow-editing-mark.png` | ✅ |
| 18 | Result — amended | `/evaluate` | 8 / 10, "Your mark" badge, total down to 10.5 | `17-workflow-your-mark.png` | ✅ |
| 19 | Result — approved | `/evaluate` | Green "Approved — these marks are final" | `18-workflow-approved.png` | ✅ |
| 20 | History — list | `/history` | Nine real runs, scores, Approved / Not approved, "n to check" | `19-history-list.png` | ✅ |
| 21 | History — scrolled | `/history` | Lower entries, incl. the UPSC booklets | `20-history-scrolled.png` | ✅ |
| 22 | History — past result | `/history` | Read-only reopened run: questions, marks, feedback | `21-history-past-result.png` | ✅ |

## Mobile screens — 390 × 844

| # | Screen | Route | What it shows | File | In film |
|---|---|---|---|---|---|
| 23 | Homepage | `/` | Stacked hero, result card below the fold | `22-mobile-landing.png` | ✅ |
| 24 | Evaluate | `/evaluate` | Logo mark only, two nav pills, icon sign-out, stacked mode switch | `23-mobile-evaluate.png` | ✅ |
| 25 | History | `/history` | Full-width run cards, wrapped metadata | `24-mobile-history.png` | ✅ |

**25 of 25 captured screens appear in the film.**

---

## Screen states observed but not separately filed

| State | Where | Note |
|---|---|---|
| Sound toggle on / off | header, ≥ `sm` | Two-state icon button; off by default |
| Drag-over highlight on a drop zone | `/evaluate` | Brand-blue border and tint while dragging |
| Mark button hover — "click to change" | `/evaluate` result | Appears on hover over an editable mark |
| Verdict chip variants | `/evaluate` result | Correct, Partly correct seen live; Incorrect and "No answer found" appear in the homepage card and in other runs |
| Skeleton rows | `/history` | Sub-second against a local backend |

---

## Screens that do not exist in this build

`docs/screenshots/` contains images named `03-exams`, `04-exam-setup`,
`05-sheets`, `06-results`, `07-review-queue`, `08-review-sidebyside`,
`09-students`, `10-departments`, `11-configuration`, `12-usage`,
`13-jobs`, `14-audit` and `15-my-results`. **None of these routes exist in
`frontend/src/app/`**, and requesting them returns a 404. They are from an
earlier version of the frontend; the backend services behind them are still
mounted and tested but have no UI.

None of those images were used in the film. Every frame of UI in
`final-product-demo.mp4` was captured fresh from the running application
during this session.

---

## Capture environment

| | |
|---|---|
| Date | 16 December 2026 |
| Browser | Chromium 160 (Playwright) |
| Desktop viewport | 1920 × 1080, page zoom 1.45 for legibility at video scale |
| Mobile viewport | 390 × 844, zoom 1.0 |
| Account | `teacher@demo-college.example` — seeded development teacher, local host only |
| Backend | `GET /health` → ok, sqlite, deepseek `deepseek-v4-pro`, OCR `deepseek_vision`, both configured |
| Removed from frame | The Next.js dev-server badge (`nextjs-portal`), which is not part of the product |
