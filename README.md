# Evalu

AI-assisted evaluation of **handwritten examination answer sheets** — Hindi,
English or both at once.

A teacher uploads a question paper and a student's script, the AI transcribes
and marks each answer against its question, and the teacher checks, changes and
approves every mark before it counts.

> **The AI proposes. The teacher decides.** There is no code path by which a
> model publishes a result.

## Stack

| | |
|---|---|
| Runtime | Node 20+, one process — API and UI on one origin |
| Server | Hono, ~1 100 lines of application code |
| Database | Supabase Postgres — 6 tables, UUID keys, row level security |
| AI | DeepSeek — `deepseek-v4-pro` marks the text, `deepseek-flash` reads the handwriting |
| Files | Supabase Storage (private bucket) |
| UI | Plain ES modules and one stylesheet. **No framework, no bundler, no build step.** |
| Dependencies | 5 in production (`hono`, `@hono/node-server`, `postgres`, `zod`, `mupdf`) |

Idles at about 78 MB of RSS — around 130 MB while it is rasterising pages, and
back down afterwards — and starts in well under a second. That is why the free
512 MB instance in [render.yaml](render.yaml) is enough.

## Run it

```bash
npm install
cp .env.example .env && $EDITOR .env     # DATABASE_URL and SECRET_KEY at minimum
npm run schema                           # create the six tables in Supabase
npm run seed -- "Your College" you@college.edu "a-long-password"
npm start                                # http://localhost:8080
```

`npm run dev` is the same thing with `--watch`.

### It runs with no AI credential

With `DEEPSEEK_API_KEY` unset the application starts, warns in the console and
in the UI, and marks nothing. **No ungraded answer is recorded as a zero.**
Every other screen works. An honest "not configured" beats a fabricated grade.

## Who may sign in

Two ways in: an email and password, or Google. Either can also make the
account — the sign-in card carries a *Create an account* side, and Google
makes one on first arrival — and both land in the same `users` table, so
someone who signs up with a password and later uses Google with the same
address gets the same account, not a second one.

Google goes through Supabase Auth, so the Google client ID and secret live in
the Supabase dashboard and never in this repo; add the site's own URL to
Supabase → Authentication → URL Configuration → Redirect URLs, or the browser
comes back to the wrong place.

`SIGNUP_DOMAIN` decides who gets an account made for them the first time they
arrive:

| value         | who gets in                                           |
| ------------- | ----------------------------------------------------- |
| unset         | nobody new; only addresses already in `users`          |
| `*`           | anyone with an address Google has verified             |
| `example.edu` | only that domain's staff                               |

`SIGNUP_COLLEGE_CODE` decides what they join. Set to a college code, everyone
lands in that one workspace and shares its history. Left empty, each person
gets a workspace of their own — which is what open sign-up needs, because two
strangers should never be able to read each other's students' scripts.

The account is created by `register_user` in [db/signup.sql](db/signup.sql)
rather than by the application: it has to run before any tenant is known, so
there is nothing for the row-level-security policies to compare against yet,
and the workspace and its first user have to appear together or not at all.
`npm run schema` applies it.

Everything a teacher does is saved server-side as it happens — the run, every
question and answer, every mark, every amendment, the approval, and an
`audit_log` row for each — scoped to their workspace. Nothing lives in the
browser but the session token, so signing in anywhere brings the whole
history with it.

Not yet done: **the address on a password sign-up is never verified.** Until
it is, someone can register an address they do not own, and the real owner
arriving later through Google would land in that account. Fine for a trial,
not for a deployment with real students in it.

## Deploy

**Shared hosting (MilesWeb, or any cPanel host with Node):** see
[docs/DEPLOY-MILESWEB.md](docs/DEPLOY-MILESWEB.md). Point *Setup Node.js App*
at `app.js`, add the environment variables in the panel, press Run NPM
Install. Nothing compiles — every dependency is JavaScript or WebAssembly, so
there is no build toolchain to be missing on a host you do not control.

**Render:** New → Blueprint → pick this repo. The blueprint declares one web
service and prompts for four secrets: `DATABASE_URL`, `SUPABASE_URL`,
`SUPABASE_SERVICE_ROLE_KEY` and `DEEPSEEK_API_KEY`.

**Anywhere else:** `npm ci --omit=dev && npm start`. There is no build
artefact and no second process to supervise. A `.env` beside `package.json`
is read at boot if the host has no way to set variables, and anything already
in the environment wins over it.

Behind a reverse proxy that terminates TLS — which is every shared host — set
`PUBLIC_URL` to the address browsers use. Without it the Google sign-in
redirect is built from what the socket says, which is `http://` and sometimes
`127.0.0.1`.

**Connect to Postgres as `evalu_app`, not as `postgres`.** The `postgres` role
carries `BYPASSRLS`, and with it every tenancy policy in
[db/schema.sql](db/schema.sql) is inert. The schema creates the restricted role
and grants it exactly what it needs; set its password in the Supabase
dashboard under Database → Roles.

## How it works

```
web/                         the UI, served as written
 ├── index.html              one page
 ├── app.css                 one stylesheet, driven by custom properties
 └── js/
     ├── dom.js              ~40 lines, in place of a framework
     ├── api.js              the only place the browser talks to the API
     ├── app.js              shell, session, hash routing
     └── views/              login · evaluate · results · history

src/
 ├── server.js               static files + API on one port
 ├── routes.js               nine endpoints, the whole product
 ├── runner.js               the run: extract, then grade, one step at a time
 ├── deepseek.js             the only module that sees the credential
 ├── prompts.js              what the model is told, and the prompt versions
 ├── schemas.js              what its reply has to satisfy to become a mark
 ├── calibration.js          learning this examiner's standard from corrections
 ├── results.js              one shape for a result, used by every screen
 ├── pdf.js                  pages to images, in WebAssembly (no native build)
 ├── storage.js              Supabase Storage over REST
 ├── db.js                   the pool, and the tenancy boundary
 ├── auth.js                 scrypt passwords and signed sessions, no deps
 └── config.js               every environment variable, checked at boot
```

### A run is stepped, not streamed

A 58-page booklet is half an hour of model time. As a single request it would
hold a connection open with nothing to show and lose everything to a timeout, so
the work is cut into units — one batch of three pages, or one question — and
the browser asks for the next one. Each call is seconds, the progress bar is
real, and because a run's position lives in the database rather than in a
process, an interrupted run resumes from the page it had reached.

### Nothing is overwritten

A teacher's amendment writes a **new** evaluation row pointing at the one it
supersedes, so "what did the AI say before the teacher changed it?" is always
answerable. A unique index enforces one current mark per question, so the rule
is the database's, not a convention.

### It learns this examiner's standard

Nothing is fine-tuned — no weights change and the provider offers no training
API. What happens is narrower and real: every corrected mark is a labelled
example of how this teacher marks, and the recent ones are summarised into the
grading prompt for the next paper. The screen reports whether agreement has
actually improved, including when it has not: a loop nobody can check is a loop
that can quietly get worse.

### Tenancy is enforced twice

Every row carries `college_id`, every query filters on it, and row level
security compares it against a setting the application applies per
transaction. A query that forgets its `WHERE` clause returns nothing rather
than another college's students. The two mistakes are independent, so both
guards are kept.

## Limitations

- **One script per run.** Batch intake across a cohort is not in this build.
- **No rubric authoring.** The model derives the expected points from the
  question itself. That is weaker than marking against teacher-approved
  criteria, which is why every grade quotes the words that earned it and why
  nothing counts until a human approves it.
- **Up to 60 pages per upload**, refused rather than silently truncated.
- **Transcription quality sets the ceiling.** Poor handwriting lowers the
  model's confidence and flags the answer; it never lowers the mark by itself.
