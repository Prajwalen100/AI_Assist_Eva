"""Celery application.

``CELERY_TASK_ALWAYS_EAGER`` runs tasks inline in the calling process. That is
how the pipeline stays demonstrable on a host with no Redis (this build
environment is one), and the production config check refuses to start with it
enabled, because inline execution would hold an HTTP request open for an entire
examination - exactly what Phase 12 forbids.
"""
from __future__ import annotations

from celery import Celery

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger

settings = get_settings()
configure_logging(settings.LOG_LEVEL)
logger = get_logger(__name__)

# Tasks bind to this app explicitly (``@celery_app.task``) rather than via
# ``@shared_task``. ``shared_task`` resolves through Celery's thread-local
# ``current_app``, and FastAPI runs sync endpoints on a threadpool thread where
# that falls back to a default app whose broker is ``amqp://localhost:5672`` -
# so jobs dispatched from a request handler would be published to a broker that
# does not exist instead of to REDIS_URL. ``set_default()`` below is belt and
# braces for any third-party ``shared_task``.
celery_app = Celery(
    "hindi_exam_evaluator",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.workers.tasks.pipeline"],
)

celery_app.conf.update(
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_eager_propagates=settings.CELERY_TASK_ALWAYS_EAGER,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    worker_concurrency=settings.CELERY_WORKER_CONCURRENCY,
    # One task at a time per worker process: every task here is long and
    # IO-bound, so prefetching just delays other work behind a slow page.
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_track_started=True,
    result_expires=60 * 60 * 24 * 7,
    task_default_retry_delay=settings.CELERY_RETRY_BACKOFF_SECONDS,
    task_annotations={
        # Rate limit the evaluation task so a 500-script bulk upload cannot
        # exhaust the AI provider's rate limit in one burst.
        "app.workers.tasks.pipeline.evaluate_answer_task": {"rate_limit": "60/m"},
        "app.workers.tasks.pipeline.ocr_page_task": {"rate_limit": "120/m"},
    },
    task_queues=None,
    broker_connection_retry_on_startup=True,
)


# Make this the default app process-wide, not just for the importing thread,
# so a task reached from a FastAPI threadpool thread still resolves here.
celery_app.set_default()


@celery_app.on_after_configure.connect
def _report_mode(sender, **_kwargs):  # noqa: ANN001
    if settings.CELERY_TASK_ALWAYS_EAGER:
        logger.warning(
            "celery_eager_mode_enabled: tasks run inline in the calling process. "
            "This is for local development only."
        )
