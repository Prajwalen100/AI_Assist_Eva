# 08 — Local development and deployment

## Local development

Prerequisites: Python 3.9, Node 20+, and — for anything beyond the test suite
— PostgreSQL 15+ and Redis 7+.

```bash
git clone <repository>
cd "Ai Assist Evaluation"

make setup          # venv, backend deps, npm install, .env from .env.example
$EDITOR .env        # at minimum DATABASE_URL; DEEPSEEK_API_KEY if you have one

make migrate        # apply migrations/*.sql
make seed-demo      # demo college, users, exam  (development only)
```

Then, in four terminals:

```bash
make api            # http://127.0.0.1:8000   — /docs for Swagger
make worker         # Celery
make frontend       # http://127.0.0.1:3000
redis-server        # if not already running
```

Demo accounts (seeded by `make seed-demo`, password `ChangeMe-Demo-123`):

| Role | Email |
|---|---|
| College admin | `principal@demo-college.example` |
| Coordinator | `coordinator@demo-college.example` |
| Teacher | `sociology.teacher@demo-college.example` |
| Student | `soc2026001@student.demo-college.example` |

The login screen offers these as one-click fills **only when the API base
points at localhost**. `dev_bootstrap.py` refuses to run when
`APP_ENV=production`.

### Running without any credentials

Supported and worth doing once. With no `DEEPSEEK_API_KEY` and
`OCR_PROVIDER=unconfigured`:

- the API starts and logs two warnings;
- evaluation endpoints return `503 AI_NOT_CONFIGURED` naming the variable;
- the OCR panel says OCR is not configured and offers manual transcription;
- a banner across the app says what is unavailable;
- **everything else works**: setup, upload, rubrics, manual marking, review,
  totals, reports, publication.

This is the state the screenshots in [11 — Workflow](11-WORKFLOW.md) were
taken in.

## Docker

```bash
cp .env.example .env
$EDITOR .env          # POSTGRES_PASSWORD and SECRET_KEY are required

make build
make up
make logs
```

| Service | Image | Port |
|---|---|---|
| `postgres` | `postgres:17-alpine` | 127.0.0.1:5432 |
| `redis` | `redis:8-alpine` | internal |
| `migrate` | backend image | runs once, then exits |
| `api` | backend image | 127.0.0.1:8000 |
| `worker` | backend image | internal |
| `frontend` | frontend image | 127.0.0.1:3000 |

Notes on the compose file:

- **`migrate` is a gate.** `api` and `worker` both depend on
  `service_completed_successfully`, so nothing ever runs against a
  half-migrated database. The demo seed is not applied.
- **The API and the worker share one image** and differ only by command, so
  their dependencies and code cannot drift apart.
- **Ports bind to `127.0.0.1`.** Put a TLS-terminating reverse proxy in front
  rather than exposing these directly.
- **`answer-sheets` is a named volume.** Originals are never overwritten, so
  it only grows. Size it and back it up.
- `NEXT_PUBLIC_API_BASE_URL` is a **build** argument: it must be a URL a
  browser can reach, not a compose service name.

> **Not yet executed.** Docker is not installed on the machine where this was
> built, so `docker compose build` and `up` have not been run. The YAML parses
> and the Dockerfiles follow the stack that *was* verified here (the backend
> runs on Python 3.9 with these exact pins; `next build` produces a working
> standalone bundle). Treat the first `make build` as a step that may need
> small fixes, and see [10 — Known limitations](10-LIMITATIONS.md).

## Production deployment checklist

### Before the first deploy

- [ ] `APP_ENV=production`
- [ ] `SECRET_KEY` generated fresh, ≥32 characters, from a secret manager —
      not from a file in the repository
- [ ] `DATABASE_URL` points at PostgreSQL with TLS
- [ ] `FRONTEND_URL` is the real origin (it is the only CORS origin accepted)
- [ ] `STORAGE_PROVIDER` is `s3` or `supabase`, **not** `local`
- [ ] `DEEPSEEK_API_KEY` set, or the deployment knowingly runs
      manual-marking-only
- [ ] `OCR_PROVIDER` set, or likewise
- [ ] `.env` is not in the image and not in version control
- [ ] The application's database role is **not** the superuser, so RLS is
      enforced against it

### Database

- [ ] `python scripts/migrate.py --status` shows every migration applied
- [ ] The demo seed (`0008`) is **not** applied
- [ ] RLS is on: `SELECT relname, relrowsecurity, relforcerowsecurity FROM
      pg_class WHERE relrowsecurity;`
- [ ] Automated backups configured and a restore actually tested
- [ ] Backups cover the storage bucket too — the database alone cannot
      reconstruct an answer sheet

### Runtime

- [ ] TLS terminated in front of both services
- [ ] `/health` and `/health/ready` wired to the orchestrator
- [ ] At least one Celery worker running, with its own monitoring
- [ ] Worker concurrency set against the provider's rate limit, not the CPU
      count
- [ ] Log aggregation in place, and a spot check that no secret appears in it
- [ ] Upload limits (`MAX_UPLOAD_SIZE_MB`, `MAX_PAGES_PER_SHEET`) match the
      reverse proxy's own limits

### Verify after deploying

- [ ] `GET /health` reports the expected provider, model and `configured`
- [ ] `POST /api/v1/admin/ai-configuration/verify-model` returns
      `available: true`
- [ ] Log in as a teacher and confirm they see only their own college
- [ ] Upload one sheet, run it through, confirm the side-by-side screen shows
      the original scan
- [ ] Check `/admin/ai-usage` after the first real evaluations and compare the
      estimate against the provider's own dashboard

### Operational notes

- **Scaling** — the API is stateless; run several. The worker scales
  horizontally too, but the binding limit is the provider's rate limit.
- **Cost** — watch `/admin/ai-usage`. The figures are estimates; reconcile
  monthly against the invoice.
- **Prompt changes** — bump the version
  ([06 — Prompts](06-PROMPTS.md)). Existing evaluations keep their old
  version and are not re-run.
- **Provider switch** — change `AI_PROVIDER`, set that provider's key,
  install its extra if it has one, restart. Historical usage rows keep the
  provider that served them, so cost reports stay correct across the switch.
