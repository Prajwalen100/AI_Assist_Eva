# 03 — REST API

Base path `/api/v1`. Interactive reference while the API is running:
<http://localhost:8000/docs> (Swagger) and `/redoc`. The OpenAPI document at
`/openapi.json` is generated from the Pydantic schemas, so it cannot drift
from the code.

65 routes. Everything below is versioned under `/api/v1`; `/health`,
`/health/ready` and the docs endpoints are not.

## Conventions

**Auth.** `Authorization: Bearer <jwt>` on everything except `/auth/login`
and the health endpoints. The JWT carries `sub`, `role`, `college_id`, `jti`
and an expiry.

**One role.** Every account is a teacher, and a teacher may call every
endpoint below for their own college. The "Role" columns therefore all read
`teacher`; they are kept so each route still states that it is protected.
The only capability that varies between accounts is publishing, which
follows `can_publish_results`. An account whose stored role is not `teacher`
cannot obtain a token at all.

**Errors.** One shape, always:

```json
{
  "error": "PERMISSION_DENIED",
  "message": "This action requires at least the college_admin role",
  "details": {}
}
```

| Code | HTTP | Meaning |
|---|---|---|
| `VALIDATION_ERROR` | 422 | request body failed its schema |
| `AUTHENTICATION_FAILED` | 401 | bad credentials or expired token |
| `PERMISSION_DENIED` | 403 | authenticated, not allowed |
| `NOT_FOUND` | 404 | absent, **or** belongs to another college |
| `CONFLICT` | 409 | state does not allow this transition |
| `DUPLICATE_SUBMISSION` | 409 | this file already exists for this examination |
| `UPLOAD_REJECTED` | 400 | wrong type, too large, unreadable |
| `NOT_CONFIGURED` | 503 | the feature needs credentials this deployment lacks |
| `AI_NOT_CONFIGURED` | 503 | as above, specifically for evaluation |

`NOT_CONFIGURED` carries the detail an operator needs:

```json
{
  "error": "AI_NOT_CONFIGURED",
  "message": "AI evaluation is not available: provider 'deepseek' has no credential.",
  "details": {
    "provider": "deepseek",
    "required_env": ["DEEPSEEK_API_KEY"],
    "manual_marking_endpoint": "POST /api/v1/answers/{answer_id}/marks"
  }
}
```

It never returns a fabricated success. The `manual_marking_endpoint` is the
point: the platform stays usable without an AI provider.

**Pagination.** `?page=1&page_size=50`, response
`{"items": [...], "total": n, "page": 1, "page_size": 50}`.

**Async.** Processing endpoints return `202` with
`{"job_id": "...", "state": "queued"}`. Poll
`GET /answer-sheets/{id}/status`. Job states: `queued`, `running`,
`succeeded`, `failed`, `cancelled`, `retrying`.

## Endpoints

### Health
| Method | Path | Notes |
|---|---|---|
| GET | `/health` | liveness + AI/OCR configuration summary; no auth |
| GET | `/health/ready` | readiness: database and broker reachable |

### Auth
| Method | Path | Role |
|---|---|---|
| POST | `/api/v1/auth/login` | — |
| GET | `/api/v1/auth/me` | any — returns user, college and the full permission map |

### Colleges, departments, subjects, students
| Method | Path | Role |
|---|---|---|
| GET/POST | `/api/v1/colleges` | teacher — lists only their own |
| GET | `/api/v1/colleges/{college_id}` | teacher — their own only |
| GET/POST | `/api/v1/departments` | teacher |
| GET/POST | `/api/v1/subjects` | teacher |
| GET/POST | `/api/v1/students` | teacher |

### Examination setup (Phase 3A)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET/POST | `/api/v1/exams` | teacher | list / create |
| GET/PATCH | `/api/v1/exams/{id}` | teacher | detail / edit while in setup |
| POST | `/api/v1/exams/{id}/question-paper` | teacher | upload |
| POST | `/api/v1/exams/{id}/answer-key` | teacher | upload |
| POST | `/api/v1/exams/{id}/marking-scheme` | teacher | upload |
| POST | `/api/v1/exams/{id}/extract-questions` | teacher | AI extraction; `503` if unconfigured |
| PUT | `/api/v1/exams/{id}/questions` | teacher | **review and correct** the extracted questions |
| POST | `/api/v1/exams/{id}/rubrics` | teacher | per-question criteria; writes a new rubric version |
| GET | `/api/v1/exams/{id}/readiness` | teacher | what is still missing before approval |
| POST | `/api/v1/exams/{id}/approve` | teacher | locks setup; sheets may now be uploaded |

Extraction never approves anything. `PUT /questions` exists because a human
must confirm what was extracted before a single answer is marked against it.

### Answer sheets (Phase 3B)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET/POST | `/api/v1/exams/{id}/answer-sheets` | teacher | list / upload, individual or bulk |
| GET | `/api/v1/answer-sheets/{id}` | teacher | metadata |
| GET | `/api/v1/answer-sheets/{id}/original` | teacher | the untouched upload |
| GET | `/api/v1/answer-sheets/{id}/pages/{n}/image` | teacher | the derived page image |
| POST | `/api/v1/answer-sheets/{id}/process` | teacher | `202` + job id |
| GET | `/api/v1/answer-sheets/{id}/status` | teacher | poll target |
| POST | `/api/v1/exams/{id}/process` | teacher | batch; one child job per sheet |

Upload validates type (`pdf`, `jpg`, `jpeg`, `png`), size, page count and
checksum, and maps the sheet to a roll number. Bulk upload returns
`{"items": [...], "uploaded": n}` with a per-file result, so one bad file does
not fail the batch.

### OCR review (Phase 4)
| Method | Path | Role |
|---|---|---|
| GET | `/api/v1/answers/{id}/ocr-result` | teacher |
| PATCH | `/api/v1/answers/{id}/ocr-result` | teacher — the manual transcription |

`PATCH` writes `corrected_text`. It does not touch `ocr_text`, so what the
provider produced and what the teacher corrected are both retained.

### Evaluation (Phases 7–8)
| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/api/v1/answers/{id}/evaluate` | teacher | `202`; `503` if unconfigured |
| GET | `/api/v1/answers/{id}/evaluation` | teacher | current evaluation |
| POST | `/api/v1/answers/{id}/marks` | teacher | **mark by hand** — always available |
| GET | `/api/v1/evaluations/{id}` | teacher | |
| GET | `/api/v1/evaluations/{id}/history` | teacher | every attempt, oldest first |
| PATCH | `/api/v1/evaluations/{id}/marks` | teacher | override; writes a new row |
| POST | `/api/v1/evaluations/{id}/comment` | teacher | reviewer comment |
| POST | `/api/v1/evaluations/{id}/reevaluate` | teacher | new attempt |

### Review and publication (Phase 11)
| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/api/v1/exams/{id}/review-queue` | teacher | flagged sheets first |
| GET | `/api/v1/answer-sheets/{id}/review` | teacher | everything the side-by-side screen needs in one call |
| POST | `/api/v1/answer-sheets/{id}/approve` | teacher | marks this sheet final |
| GET | `/api/v1/exams/{id}/results` | teacher | |
| POST | `/api/v1/exams/{id}/publish` | teacher with `can_publish_results` | **409 unless every sheet is approved** |
| POST | `/api/v1/exams/{id}/unpublish` | teacher with `can_publish_results` | recorded, not erased |

Students can read results only after publication. The model cannot reach any
of these endpoints; publication is a human action with an audit row.

### Reports (Phase 13)
| Method | Path | Returns |
|---|---|---|
| GET | `/api/v1/answer-sheets/{id}/report` | per-student JSON |
| GET | `/api/v1/answer-sheets/{id}/marksheet` | per-student PDF |
| GET | `/api/v1/exams/{id}/report` | teacher report JSON |
| GET | `/api/v1/exams/{id}/export` | marks workbook (xlsx) |

Reports read stored evaluations. Regenerating one never re-evaluates
(Phase 14).

### Administration (Phase 14)
| Method | Path | Role |
|---|---|---|
| GET | `/api/v1/admin/dashboard` | teacher |
| GET | `/api/v1/admin/ai-configuration` | teacher |
| POST | `/api/v1/admin/ai-configuration/verify-model` | college_admin — one live call to the provider |
| GET | `/api/v1/admin/ai-usage` | teacher |
| GET | `/api/v1/admin/ai-usage/export` | college_admin — xlsx |
| GET | `/api/v1/admin/jobs` | teacher |
| GET | `/api/v1/admin/audit-log` | teacher |

`/admin/ai-configuration` returns **whether** a credential is present, never
its value. The usage endpoints label every figure an estimate and name the
providers the logged calls were actually served by.
