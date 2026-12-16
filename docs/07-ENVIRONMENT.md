# 07 — Environment and configuration

Configuration is read once at startup into a Pydantic `Settings` object
(`backend/app/core/config.py`) and validated there. Nothing reads
`os.environ` directly.

`.env.example` is the authoritative list, with a comment on every variable.
Copy it:

```bash
cp .env.example .env
```

`.env` is gitignored. **No credential has a working default**, deliberately.

## Startup validation

`validate_settings()` runs on application start and does three things:

1. **Errors** — in production, refuse to start. A missing `SECRET_KEY`, a
   `SECRET_KEY` still holding its development default or shorter than 32
   characters, a non-PostgreSQL `DATABASE_URL`, a missing credential for the
   selected AI provider, `STORAGE_PROVIDER=s3` with no keys.
2. **Warnings** — log loudly and continue. No `DEEPSEEK_API_KEY` (evaluation
   returns `AI_NOT_CONFIGURED`), `OCR_PROVIDER=unconfigured`, an unknown
   model id, `STORAGE_PROVIDER=local` in production.
3. **Never print a secret.** Messages name the *variable*, never its value.

A development start with nothing configured looks like this, and is a
supported state:

```
WARNING [app.main] configuration: DEEPSEEK_API_KEY is not set: evaluation
        endpoints will report AI_NOT_CONFIGURED instead of evaluating
WARNING [app.main] configuration: OCR_PROVIDER is not configured: OCR will
        report NOT_CONFIGURED and answers must be transcribed manually
INFO    [app.main] application_ready environment=development
        ai_provider=deepseek model=deepseek-v4-pro ocr_provider=unconfigured
        routes=65
```

## Variables

### Core
| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `development` | `development` \| `test` \| `production` |
| `SECRET_KEY` | dev placeholder | JWT signing. **Required in production**, ≥32 chars |
| `FRONTEND_URL` | `http://localhost:3000` | the only CORS origin in production |
| `DATABASE_URL` | SQLite file | must be PostgreSQL in production |
| `REDIS_URL` | `redis://localhost:6379/0` | Celery broker and result backend |

In development, CORS additionally admits any `localhost`/`127.0.0.1` port via
`cors_origin_regex`. In production that regex is `None` and only
`FRONTEND_URL` is admitted. (This exists because a dev server on a non-3000
port silently failed every browser request; see
[10 — Known limitations](10-LIMITATIONS.md).)

### AI — provider-neutral
| Variable | Default | Notes |
|---|---|---|
| `AI_PROVIDER` | `deepseek` | `deepseek` \| `anthropic` |
| `AI_MAX_TOKENS` | `16000` | per response |
| `AI_TIMEOUT` | `180` | seconds |
| `AI_RETRY_LIMIT` | `3` | attempts per call |
| `AI_EFFORT` | `high` | `none` \| `low` \| `high` \| `max` |
| `AI_INPUT_COST_PER_MTOK` | unset | overrides the pricing table |
| `AI_OUTPUT_COST_PER_MTOK` | unset | overrides the pricing table |

### AI — DeepSeek
| Variable | Default | Notes |
|---|---|---|
| `DEEPSEEK_API_KEY` | unset | **the credential**; without it evaluation reports `AI_NOT_CONFIGURED` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | |
| `DEEPSEEK_MODEL` | `deepseek-v4-pro` | evaluation. **Text only** |
| `DEEPSEEK_VISION_MODEL` | `deepseek-flash` | used automatically for any request containing an image |
| `DEEPSEEK_QC_MODEL` | `deepseek-v4-pro` | level-2 check |
| `DEEPSEEK_THINKING` | `enabled` | `enabled` \| `disabled` |

### AI — Anthropic (optional alternative)
| Variable | Default |
|---|---|
| `ANTHROPIC_API_KEY` | unset |
| `ANTHROPIC_MODEL` | `claude-opus-5-5` |
| `ANTHROPIC_QC_MODEL` | `claude-opus-5-5` |
| `ANTHROPIC_ENABLE_REFUSAL_FALLBACK` | `true` |

Also needs `pip install anthropic==0.125.0`
(`backend/requirements-optional.txt`). Without it the provider reports itself
unconfigured.

### OCR
| Variable | Default | Notes |
|---|---|---|
| `OCR_PROVIDER` | `deepseek_vision` | `unconfigured` \| `deepseek_vision` \| `anthropic_vision` \| `qwen_vl` \| `trocr_devanagari` |
| `OCR_MODEL` | provider default | |
| `OCR_API_KEY` | unset | for `qwen_vl` |
| `OCR_ENDPOINT` | unset | for `qwen_vl` |
| `OCR_TIMEOUT` | `120` | seconds |
| `OCR_RETRY_LIMIT` | `2` | |
| `OCR_MIN_CONFIDENCE` | `0.60` | below this, flag for review |
| `OCR_FALLBACK_PROVIDER` | unset | second provider for low-confidence regions |
| `OCR_FALLBACK_CONFIDENCE` | `0.45` | threshold for the fallback |
| `OCR_RENDER_DPI` | `200` | PDF → image |
| `OCR_LANGUAGE` | `hi` | |

Self-reported confidence is capped at **0.90** regardless of provider.

### Quality check and review
| Variable | Default | Notes |
|---|---|---|
| `QC_SAMPLE_RATE` | see `.env.example` | fraction of confident evaluations also checked |
| `QC_CONFIDENCE_THRESHOLD` | | below this, always check |
| `QC_GRADE_BOUNDARY_MARGIN` | | marks this close to a boundary are always checked |

### Storage
| Variable | Default | Notes |
|---|---|---|
| `STORAGE_PROVIDER` | `local` | `local` \| `s3` \| `supabase` |
| `STORAGE_LOCAL_ROOT` | `../storage` | |
| `STORAGE_BUCKET` | `answer-sheets` | |
| `STORAGE_ACCESS_KEY` / `STORAGE_SECRET_KEY` | unset | required for `s3` |
| `STORAGE_REGION` / `STORAGE_ENDPOINT_URL` | unset | |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | unset | required for `supabase` |

If Supabase is already configured for the deployment, use its PostgreSQL,
Auth and Storage. Do not create a second database.

### Uploads and jobs
| Variable | Default |
|---|---|
| `MAX_UPLOAD_SIZE_MB` | `50` |
| `MAX_PAGES_PER_SHEET` | `40` |
| `ALLOWED_UPLOAD_TYPES` | `application/pdf,image/jpeg,image/png` |
| `CELERY_TASK_TIME_LIMIT` | seconds |
| `CELERY_RETRY_BACKOFF_SECONDS` | seconds |

### Frontend

`frontend/.env.local`:

```
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000/api/v1
```

This is the **only** frontend variable, and it is the only one there may be.
`NEXT_PUBLIC_*` values are compiled into the browser bundle: anything secret
placed there is published. The frontend holds no credential of any kind — it
calls the API, and the API holds the keys.

Because the value is inlined at **build** time, pointing a built frontend at a
different API means rebuilding it. `docker-compose.yml` passes it as a build
argument for exactly this reason.

## Secret handling

- `.env`, `.env.local` and `*.key`/`*.pem` are gitignored. `.env.example`
  contains no real value.
- `SecretRedactingFilter` (`app/core/logging.py`) scrubs every log record:
  any `sk-`-prefixed token of 12+ characters, `Bearer <token>`,
  `password=`, `api_key=`, `token=` and similar. It rewrites only `str` and
  `bytes` arguments, leaving numeric ones alone — covered by
  `tests/unit/test_logging_redaction.py`.
- `/admin/ai-configuration` returns presence booleans, never values.
- Error responses name the variable to set, never its content.
