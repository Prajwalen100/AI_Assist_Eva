"""Application configuration.

Every tunable is an environment variable. Nothing about the AI model, the OCR
provider, storage, or limits is hardcoded in application logic (Phase 5 / 17).

Required variables are validated at startup by :func:`validate_startup_config`,
which never logs secret values.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import List, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------ app
    APP_ENV: str = "development"
    APP_NAME: str = "Hindi Exam Evaluation Platform"
    APP_VERSION: str = "1.0.0"
    API_V1_PREFIX: str = "/api/v1"
    LOG_LEVEL: str = "INFO"
    FRONTEND_URL: str = "http://localhost:3000"
    BACKEND_URL: str = "http://localhost:8000"
    SECRET_KEY: str = "dev-only-insecure-secret-change-me"
    ACCESS_TOKEN_TTL_MINUTES: int = 12 * 60
    JWT_ALGORITHM: str = "HS256"

    # ------------------------------------------------------------- database
    DATABASE_URL: str = "sqlite+pysqlite:///./local_dev.db"
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_ECHO: bool = False

    # Supabase (optional). When SUPABASE_URL is set the Supabase storage and
    # auth adapters become selectable; the platform never creates a second DB.
    SUPABASE_URL: Optional[str] = None
    SUPABASE_ANON_KEY: Optional[str] = None
    SUPABASE_SERVICE_ROLE_KEY: Optional[str] = None

    # ---------------------------------------------------------------- redis
    REDIS_URL: str = "redis://localhost:6379/0"
    # When true, Celery runs tasks inline in-process. Required on hosts with no
    # Redis so the pipeline stays demonstrable; must be false in production.
    CELERY_TASK_ALWAYS_EAGER: bool = False
    CELERY_WORKER_CONCURRENCY: int = 4
    CELERY_MAX_RETRIES: int = 3
    CELERY_RETRY_BACKOFF_SECONDS: int = 10

    # -------------------------------------------------------------- storage
    STORAGE_PROVIDER: str = "local"          # local | s3 | supabase
    STORAGE_LOCAL_ROOT: str = "../storage"
    STORAGE_BUCKET: str = "answer-sheets"
    STORAGE_ACCESS_KEY: Optional[str] = None
    STORAGE_SECRET_KEY: Optional[str] = None
    STORAGE_REGION: Optional[str] = None
    STORAGE_ENDPOINT_URL: Optional[str] = None
    MAX_UPLOAD_MB: int = 50
    MAX_PAGES_PER_SHEET: int = 60
    ALLOWED_UPLOAD_TYPES: str = "application/pdf,image/jpeg,image/jpg,image/png"

    # --------------------------------------------------------- ai provider
    # Which provider evaluates answers. The evaluation code never imports a
    # vendor module directly; it asks app.services.ai.provider for whatever
    # this names. Registered providers: deepseek | anthropic.
    AI_PROVIDER: str = "deepseek"
    # Shared call knobs, applied whichever provider is selected.
    AI_MAX_TOKENS: int = 16000
    AI_TIMEOUT: float = 180.0
    AI_RETRY_LIMIT: int = 3
    # Reasoning depth / token spend. Grading accuracy is worth more than the
    # token saving, so this is raised above the providers' defaults.
    AI_EFFORT: str = "high"
    # USD per million tokens. Optional override: when left at 0 the figure is
    # taken from the built-in model registry (app/services/ai/model_registry.py).
    # Every resulting figure is labelled "estimated", never a billed amount.
    AI_INPUT_COST_PER_MTOK: float = 0.0
    AI_OUTPUT_COST_PER_MTOK: float = 0.0

    # ------------------------------------------------------------- deepseek
    DEEPSEEK_API_KEY: Optional[str] = None
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    # DeepSeek V4 Pro is the primary evaluator: the strongest model DeepSeek
    # offers, and marking a student's work is not the place to save $3 per
    # million tokens. Never hardcoded in logic - this is the single source of
    # truth and is validated at startup.
    DEEPSEEK_MODEL: str = "deepseek-v4-pro"
    # V4 Pro is text-only. Image work (handwriting OCR, reading a scanned
    # question paper) goes to the Flash model, which accepts images.
    DEEPSEEK_VISION_MODEL: str = "deepseek-flash"
    DEEPSEEK_QC_MODEL: Optional[str] = None    # defaults to DEEPSEEK_MODEL
    # "enabled" | "disabled". Thinking is on by default and improves rubric
    # adherence; a deployment that needs lower latency can turn it off.
    DEEPSEEK_THINKING: str = "enabled"

    # ------------------------------------------------- anthropic (optional)
    # Kept as a selectable provider (AI_PROVIDER=anthropic) and as an OCR
    # vision fallback. Unused when AI_PROVIDER=deepseek.
    ANTHROPIC_API_KEY: Optional[str] = None
    ANTHROPIC_MODEL: str = "claude-opus-5-5"
    ANTHROPIC_QC_MODEL: Optional[str] = None   # defaults to ANTHROPIC_MODEL
    # Server-side refusal fallback (beta). Safety classifiers can decline a
    # request; without a fallback the call simply stops.
    ANTHROPIC_ENABLE_REFUSAL_FALLBACK: bool = True
    ANTHROPIC_FALLBACK_BETA: str = "server-side-fallback-2026-07-01"

    # ---------------------------------------------------------- qc sampling
    # Fraction of evaluations routed through the Level-2 independent check.
    QC_SAMPLE_RATE: float = 0.25
    QC_LOW_CONFIDENCE_THRESHOLD: float = 0.70
    QC_DISAGREEMENT_MARK_THRESHOLD: float = 1.0

    # ------------------------------------------------------------------ ocr
    # deepseek_vision | trocr_devanagari | qwen_vl | anthropic_vision | unconfigured
    # Defaults to the provider that works with the key this deployment already
    # needs for evaluation. With no key it reports NOT_CONFIGURED rather than
    # pretending to have read anything.
    OCR_PROVIDER: str = "deepseek_vision"
    OCR_MODEL: Optional[str] = None
    OCR_API_KEY: Optional[str] = None
    OCR_ENDPOINT: Optional[str] = None
    OCR_TIMEOUT: float = 120.0
    OCR_RETRY_LIMIT: int = 2
    OCR_MIN_CONFIDENCE: float = 0.60
    OCR_FALLBACK_PROVIDER: Optional[str] = None     # e.g. trocr_devanagari
    OCR_FALLBACK_CONFIDENCE: float = 0.45
    OCR_RENDER_DPI: int = 200
    OCR_LANGUAGE: str = "hi"

    # -------------------------------------------------------------- reports
    # Absolute path to a Devanagari TTF. ReportLab's built-in fonts are
    # Latin-only, so without one the marksheet omits Hindi and says so on
    # the page rather than drawing black boxes.
    REPORT_DEVANAGARI_FONT: Optional[str] = None

    # ------------------------------------------------------------ behaviour
    ALLOW_DEMO_SEED: bool = False

    @field_validator("APP_ENV")
    @classmethod
    def _env_known(cls, v: str) -> str:
        allowed = {"development", "test", "staging", "production"}
        if v not in allowed:
            raise ValueError(f"APP_ENV must be one of {sorted(allowed)}, got {v!r}")
        return v

    @field_validator("AI_EFFORT")
    @classmethod
    def _effort_known(cls, v: str) -> str:
        # The intersection of what the supported providers accept: DeepSeek
        # takes low/high/max, Anthropic low/medium/high/xhigh/max. Validating
        # the union here would push a 400 to runtime.
        allowed = {"low", "medium", "high", "xhigh", "max"}
        if v not in allowed:
            raise ValueError(f"AI_EFFORT must be one of {sorted(allowed)}")
        return v

    @field_validator("AI_PROVIDER")
    @classmethod
    def _provider_known(cls, v: str) -> str:
        allowed = {"deepseek", "anthropic"}
        if v not in allowed:
            raise ValueError(f"AI_PROVIDER must be one of {sorted(allowed)}")
        return v

    @field_validator("DEEPSEEK_THINKING")
    @classmethod
    def _thinking_known(cls, v: str) -> str:
        allowed = {"enabled", "disabled"}
        if v not in allowed:
            raise ValueError(f"DEEPSEEK_THINKING must be one of {sorted(allowed)}")
        return v

    @field_validator("QC_SAMPLE_RATE", "OCR_MIN_CONFIDENCE", "OCR_FALLBACK_CONFIDENCE")
    @classmethod
    def _unit_interval(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("value must be between 0 and 1")
        return v

    # ------------------------------------------------------------- derived
    @property
    def allowed_upload_types(self) -> List[str]:
        return [t.strip() for t in self.ALLOWED_UPLOAD_TYPES.split(",") if t.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024

    @property
    def cors_origins(self) -> List[str]:
        origins = {self.FRONTEND_URL.rstrip("/")}
        if self.is_development:
            origins.update({"http://localhost:3000", "http://127.0.0.1:3000"})
        return sorted(origins)

    @property
    def cors_origin_regex(self) -> Optional[str]:
        """Any localhost port, in development only.

        A dev server moved off port 3000 - because 3000 was taken, or because
        two of these run side by side - otherwise fails as "cannot reach the
        API", which reads like a dead backend rather than a blocked origin.
        In production this is None and only FRONTEND_URL is admitted.
        """
        if not self.is_development:
            return None
        return r"^http://(localhost|127\.0\.0\.1)(:\d+)?$"

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def is_development(self) -> bool:
        return self.APP_ENV in ("development", "test")

    @property
    def ai_model(self) -> str:
        """The configured evaluation model, whichever provider is selected."""
        if self.AI_PROVIDER == "anthropic":
            return self.ANTHROPIC_MODEL
        return self.DEEPSEEK_MODEL

    @property
    def qc_model(self) -> str:
        """Model for the Level-2 independent check."""
        if self.AI_PROVIDER == "anthropic":
            return self.ANTHROPIC_QC_MODEL or self.ANTHROPIC_MODEL
        return self.DEEPSEEK_QC_MODEL or self.DEEPSEEK_MODEL

    @property
    def ai_api_key_var(self) -> str:
        """Name of the credential variable for the selected provider."""
        return (
            "ANTHROPIC_API_KEY"
            if self.AI_PROVIDER == "anthropic"
            else "DEEPSEEK_API_KEY"
        )

    @property
    def ai_configured(self) -> bool:
        return bool(getattr(self, self.ai_api_key_var, None))

    @property
    def anthropic_configured(self) -> bool:
        return bool(self.ANTHROPIC_API_KEY)

    @property
    def is_postgres(self) -> bool:
        return self.DATABASE_URL.startswith(("postgres", "postgresql"))


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or unsafe."""


# Variables that must be present, by environment. Values are never logged.
_REQUIRED_IN_PRODUCTION = (
    "DATABASE_URL",
    "SECRET_KEY",
    "REDIS_URL",
    "FRONTEND_URL",
)


def validate_startup_config(settings: "Settings") -> List[str]:
    """Validate configuration at startup.

    Returns a list of non-fatal warnings. Raises :class:`ConfigError` when the
    process must not start. Only variable *names* appear in messages.
    """
    warnings: List[str] = []
    errors: List[str] = []

    if settings.is_production:
        for name in _REQUIRED_IN_PRODUCTION:
            if not getattr(settings, name, None):
                errors.append(f"{name} is required when APP_ENV=production")
        if settings.SECRET_KEY == "dev-only-insecure-secret-change-me":
            errors.append("SECRET_KEY still holds its development default")
        if len(settings.SECRET_KEY) < 32:
            errors.append("SECRET_KEY must be at least 32 characters in production")
        if settings.CELERY_TASK_ALWAYS_EAGER:
            errors.append(
                "CELERY_TASK_ALWAYS_EAGER must be false in production; "
                "inline execution would block API requests"
            )
        if not settings.is_postgres:
            errors.append("DATABASE_URL must point at PostgreSQL in production")
        if settings.ALLOW_DEMO_SEED:
            errors.append("ALLOW_DEMO_SEED must be false in production")
        # The credential required depends on which provider is selected, so it
        # cannot sit in the static list above.
        if not settings.ai_configured:
            errors.append(
                f"{settings.ai_api_key_var} is required when "
                f"AI_PROVIDER={settings.AI_PROVIDER} and APP_ENV=production"
            )
        # REDIS_URL and FRONTEND_URL ship with working localhost defaults, so a
        # plain "is it set?" check passes even when nobody configured them. In
        # production a localhost value is almost certainly an unconfigured one,
        # and the failures it causes are quiet: the workers find no broker, and
        # CORS admits only a frontend that is not there.
        for name in ("REDIS_URL", "FRONTEND_URL"):
            value = getattr(settings, name, "") or ""
            if "localhost" in value or "127.0.0.1" in value:
                errors.append(
                    f"{name} still points at localhost in production"
                )
        if settings.STORAGE_PROVIDER == "local":
            warnings.append(
                "STORAGE_PROVIDER=local in production: answer sheets will live on "
                "the container filesystem and will not survive a redeploy"
            )
    else:
        if not settings.ai_configured:
            warnings.append(
                f"{settings.ai_api_key_var} is not set: evaluation endpoints "
                f"will report AI_NOT_CONFIGURED instead of evaluating"
            )

    # Model/provider agreement is worth saying at boot rather than on the first
    # student's answer.
    from app.services.ai.model_registry import verify_configured_model

    warnings.extend(
        verify_configured_model(
            settings.ai_model,
            provider=settings.AI_PROVIDER,
            env_var=(
                "ANTHROPIC_MODEL"
                if settings.AI_PROVIDER == "anthropic"
                else "DEEPSEEK_MODEL"
            ),
        )
    )

    if settings.OCR_PROVIDER == "unconfigured":
        warnings.append(
            "OCR_PROVIDER is not configured: OCR will report NOT_CONFIGURED and "
            "answers must be transcribed manually"
        )
    elif settings.OCR_PROVIDER == "deepseek_vision" and not settings.DEEPSEEK_API_KEY:
        warnings.append(
            "OCR_PROVIDER=deepseek_vision but DEEPSEEK_API_KEY is unset: OCR "
            "will report NOT_CONFIGURED"
        )
    elif settings.OCR_PROVIDER == "anthropic_vision" and not settings.ANTHROPIC_API_KEY:
        warnings.append(
            "OCR_PROVIDER=anthropic_vision but ANTHROPIC_API_KEY is unset"
        )
    elif settings.OCR_PROVIDER in ("qwen_vl",) and not settings.OCR_API_KEY:
        warnings.append(f"OCR_PROVIDER={settings.OCR_PROVIDER} but OCR_API_KEY is unset")

    if settings.STORAGE_PROVIDER == "s3" and not (
        settings.STORAGE_ACCESS_KEY and settings.STORAGE_SECRET_KEY
    ):
        errors.append("STORAGE_PROVIDER=s3 requires STORAGE_ACCESS_KEY and STORAGE_SECRET_KEY")
    if settings.STORAGE_PROVIDER == "supabase" and not (
        settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY
    ):
        errors.append(
            "STORAGE_PROVIDER=supabase requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY"
        )

    if errors:
        raise ConfigError(
            "Invalid configuration:\n  - " + "\n  - ".join(errors)
        )
    return warnings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Test helper: drop the memoised settings object."""
    get_settings.cache_clear()


settings = get_settings()
