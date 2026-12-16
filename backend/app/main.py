"""FastAPI application factory.

Everything the API exposes is assembled here: configuration validation at
startup, structured logging, CORS for the Next.js frontend, the versioned
routers, and a single exception handler that turns the typed errors in
``app.core.errors`` into the stable ``{"error": {"code", "message", "details"}}``
envelope the frontend branches on.

Startup deliberately *validates* configuration rather than assuming it. In
development a missing provider key or OCR provider is a warning, and the
affected features report NOT_CONFIGURED; in production the same gaps are a
hard failure, because a deployment that silently cannot evaluate answers is
worse than one that refuses to boot.
"""
from __future__ import annotations

import time
import uuid
from typing import Any, Dict

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1 import (  # noqa: F401
    quick,
    admin, answer_sheets, auth, colleges, evaluations, examinations, reports,
)
from app.core.config import ConfigError, get_settings, validate_startup_config
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger, log_event

logger = get_logger(__name__)

#: Read from configuration rather than duplicated here, so the mounted
#: prefix and settings.API_V1_PREFIX cannot disagree.
API_PREFIX = get_settings().API_V1_PREFIX

DESCRIPTION = """
AI-assisted evaluation of Hindi handwritten examination answer sheets for
Sociology and Psychology.

The platform extracts Hindi text from scanned answer sheets, evaluates each
answer question-wise against a teacher-approved rubric using DeepSeek, and
presents the result to a teacher for review. **No mark is final and no result
is visible to a student until a human teacher approves and publishes it.**
""".strip()

TAGS_METADATA = [
    {"name": "auth", "description": "Authentication and the current user's permissions."},
    {"name": "colleges", "description": "Colleges, departments, subjects and students."},
    {"name": "examinations", "description": "Exam creation, question papers, answer keys and rubrics."},
    {"name": "answer-sheets", "description": "Answer sheet upload, OCR processing and OCR correction."},
    {"name": "evaluations", "description": "AI evaluation, teacher review, approval and publication."},
    {"name": "reports", "description": "Results, marksheets and exports."},
    {"name": "admin", "description": "AI configuration, usage and cost, jobs and audit log."},
]


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)

    # Validate before anything binds a port. In production this raises.
    try:
        warnings = validate_startup_config(settings)
    except ConfigError as exc:
        logger.critical("startup configuration rejected: %s", exc)
        raise

    for warning in warnings:
        logger.warning("configuration: %s", warning)

    app = FastAPI(
        title="Hindi Examination Evaluation Platform",
        description=DESCRIPTION,
        version=settings.APP_VERSION,
        openapi_tags=TAGS_METADATA,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        openapi_url="/openapi.json" if not settings.is_production else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=settings.cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        """Attach a request id and log completion.

        The id goes back on the response so a user reporting "evaluation
        failed" can be traced to the exact server-side log line.
        """
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "unhandled error on %s %s (request_id=%s)",
                request.method, request.url.path, request_id,
            )
            raise
        duration_ms = int((time.monotonic() - started) * 1000)
        response.headers["X-Request-ID"] = request_id
        if duration_ms > 2000 or response.status_code >= 500:
            log_event(
                logger, "slow_or_failed_request",
                method=request.method, path=request.url.path,
                status=response.status_code, duration_ms=duration_ms,
                request_id=request_id,
            )
        return response

    # ------------------------------------------------------------- errors
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        if exc.status_code >= 500:
            logger.error("%s: %s", exc.code, exc.message, exc_info=exc)
        else:
            logger.info("%s: %s (%s %s)", exc.code, exc.message,
                        request.method, request.url.path)
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Same envelope as AppError so the frontend has one error shape."""
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Request validation failed.",
                    "details": {"fields": _serialise_validation_errors(exc)},
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        codes = {401: "AUTHENTICATION_ERROR", 403: "PERMISSION_DENIED",
                 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED",
                 413: "UPLOAD_REJECTED", 429: "RATE_LIMITED"}
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": codes.get(exc.status_code, "HTTP_ERROR"),
                    "message": str(exc.detail),
                    "details": {},
                }
            },
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        """Never leak a stack trace or a connection string to the client."""
        request_id = getattr(request.state, "request_id", None)
        logger.exception("unhandled exception (request_id=%s)", request_id)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "An unexpected error occurred. "
                               "Quote the request id when reporting this.",
                    "details": {"request_id": request_id},
                }
            },
        )

    # ------------------------------------------------------------ routers
    # `quick` is simple mode and the only thing the UI uses. The rest
    # stay mounted: they are tested, and the simple flow is built on the
    # same services. Nothing in the frontend reaches them.
    for module in (auth, quick, colleges, examinations, answer_sheets,
                   evaluations, reports, admin):
        app.include_router(module.router, prefix=API_PREFIX)

    # ------------------------------------------------------------- health
    @app.get("/health", tags=["admin"], include_in_schema=True)
    def health() -> Dict[str, Any]:
        """Liveness plus a configuration summary.

        Deliberately dependency-free: it must answer while the database is
        down so an orchestrator can tell "process alive" from "database
        unreachable". It reports *whether* credentials are present, never
        their values.
        """
        from app.services.ai.provider import get_ai_client
        from app.services.ocr.registry import get_provider

        ocr = get_provider()
        ai = get_ai_client()
        return {
            "status": "ok",
            "version": settings.APP_VERSION,
            "environment": settings.APP_ENV,
            "database": "postgresql" if settings.is_postgres else "sqlite",
            "ai": {
                "provider": ai.name,
                "configured": ai.is_configured,
                "model": ai.model,
            },
            "ocr": {"provider": ocr.name, "configured": ocr.is_configured},
            "workers": {"eager": settings.CELERY_TASK_ALWAYS_EAGER},
        }

    @app.get("/health/ready", tags=["admin"])
    def readiness() -> Dict[str, Any]:
        """Readiness: can we actually reach the database?"""
        from sqlalchemy import text
        from app.db.session import get_engine

        checks: Dict[str, Any] = {}
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:  # pragma: no cover - needs a broken DB
            logger.error("readiness: database unreachable: %s", type(exc).__name__)
            checks["database"] = "unreachable"

        ready = all(v == "ok" for v in checks.values())
        return {"status": "ready" if ready else "degraded", "checks": checks}

    @app.get("/", include_in_schema=False)
    def root() -> Dict[str, Any]:
        return {
            "name": app.title,
            "version": settings.APP_VERSION,
            "api": API_PREFIX,
            "docs": "/docs" if not settings.is_production else None,
        }

    log_event(
        logger, "application_ready",
        environment=settings.APP_ENV,
        ai_provider=settings.AI_PROVIDER,
        model=settings.ai_model,
        ocr_provider=settings.OCR_PROVIDER,
        routes=len(app.routes),
    )
    return app


def _serialise_validation_errors(exc: RequestValidationError) -> list:
    """Make Pydantic errors JSON-safe.

    ``ctx`` can hold exception objects that json.dumps refuses; dropping it
    keeps the handler from turning a 422 into a 500.
    """
    out = []
    for error in exc.errors():
        out.append(
            {
                "location": [str(p) for p in error.get("loc", [])],
                "message": error.get("msg", ""),
                "type": error.get("type", ""),
            }
        )
    return out


app = create_app()
