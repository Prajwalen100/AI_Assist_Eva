"""Startup configuration and the environment template (Phase 16).

Phase 16 requires that required variables are validated at startup, that
secrets never reach logs, and that .env.example documents the real variable
set. The template drifting away from the Settings model is the failure mode
that wastes the most operator time, so it is checked here.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.core.config import ConfigError, Settings, validate_startup_config

ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"


def _declared_variables() -> set:
    text = ENV_EXAMPLE.read_text()
    assigned = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", text, re.M))
    documented = set(re.findall(r"^#\s*([A-Z][A-Z0-9_]*)=", text, re.M))
    return assigned | documented


def isolated(**overrides) -> Settings:
    """Settings built from the arguments alone.

    `_env_file=None` keeps the developer's own .env out of the test. Without
    it these assertions pass or fail depending on whether whoever runs them
    happens to have a provider key configured locally - which is exactly the
    kind of test that goes green on a laptop and red in CI, or worse, the
    other way round.
    """
    return Settings(_env_file=None, **overrides)



def test_env_example_exists_and_is_committed():
    assert ENV_EXAMPLE.exists(), ".env.example must be committed"


def test_env_example_documents_every_setting():
    missing = sorted(set(Settings.model_fields) - _declared_variables())
    assert not missing, f"undocumented settings in .env.example: {missing}"


def test_env_example_has_no_variables_the_app_ignores():
    """A variable nobody reads is worse than none: operators set it and wait."""
    extra = sorted(_declared_variables() - set(Settings.model_fields))
    # NEXT_PUBLIC_* belong to the frontend and are documented in the trailer.
    extra = [v for v in extra if not v.startswith("NEXT_PUBLIC_")]
    assert not extra, f".env.example declares unknown variables: {extra}"


def test_env_example_contains_no_real_credentials():
    """Phase 16: never commit actual credentials."""
    text = ENV_EXAMPLE.read_text()
    assert "sk-ant-" not in text
    # Every secret-bearing variable must ship empty.
    for name in (
        "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "OCR_API_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_ANON_KEY", "STORAGE_SECRET_KEY", "STORAGE_ACCESS_KEY",
    ):
        match = re.search(rf"^{name}=(.*)$", text, re.M)
        assert match, f"{name} is not documented"
        value = match.group(1).split("#")[0].strip()
        assert value == "", f"{name} ships with a value"


def test_development_warns_but_starts_without_credentials():
    settings = isolated(APP_ENV="development", OCR_PROVIDER="unconfigured")
    warnings = validate_startup_config(settings)
    joined = " ".join(warnings)
    # The warning must name the credential of the *selected* provider, not a
    # fixed vendor: a DeepSeek deployment told to set ANTHROPIC_API_KEY would
    # send an operator chasing the wrong key.
    assert "DEEPSEEK_API_KEY" in joined
    assert "OCR_PROVIDER" in joined


def test_development_warning_follows_the_selected_provider():
    settings = isolated(APP_ENV="development", AI_PROVIDER="anthropic")
    joined = " ".join(validate_startup_config(settings))
    assert "ANTHROPIC_API_KEY" in joined
    assert "DEEPSEEK_API_KEY" not in joined


def test_warnings_name_variables_but_never_values():
    settings = isolated(
        APP_ENV="development",
        DEEPSEEK_API_KEY="sk-deepseek-super-secret-value",
        ANTHROPIC_API_KEY="sk-ant-super-secret-value",
    )
    joined = " ".join(validate_startup_config(settings))
    assert "sk-ant-super-secret-value" not in joined
    assert "sk-deepseek-super-secret-value" not in joined


#: A configuration that passes production validation. Each case below removes
#: exactly one requirement from it, so the assertion is about that one gap.
COMPLETE_PRODUCTION = {
    "APP_ENV": "production",
    "SECRET_KEY": "a-properly-random-production-secret-value-here",
    "DATABASE_URL": "postgresql+psycopg://u:p@db:5432/exam",
    "DEEPSEEK_API_KEY": "sk-deepseek-x",
    "REDIS_URL": "redis://cache:6379/0",
    "FRONTEND_URL": "https://exams.college.edu",
    "CELERY_TASK_ALWAYS_EAGER": False,
    "STORAGE_PROVIDER": "s3",
    "STORAGE_ACCESS_KEY": "AKIAEXAMPLE",
    "STORAGE_SECRET_KEY": "secret",
    "OCR_PROVIDER": "qwen_vl",
    "OCR_API_KEY": "k",
    "ALLOW_DEMO_SEED": False,
}


@pytest.mark.parametrize(
    "removed, expected_fragment",
    [
        ("SECRET_KEY", "SECRET_KEY"),
        ("DATABASE_URL", "DATABASE_URL"),
        ("DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY"),
        ("REDIS_URL", "REDIS_URL"),
        ("FRONTEND_URL", "FRONTEND_URL"),
    ],
)
def test_production_refuses_to_start_with_gaps(removed, expected_fragment):
    """A deployment that cannot evaluate must not boot and look healthy."""
    config = dict(COMPLETE_PRODUCTION)
    # Restore the insecure/absent/localhost default for the field under test.
    config[removed] = Settings.model_fields[removed].default
    with pytest.raises(ConfigError) as exc:
        validate_startup_config(isolated(**config))
    assert expected_fragment in str(exc.value)


def test_production_rejects_the_development_secret_key():
    config = dict(COMPLETE_PRODUCTION,
                  SECRET_KEY="dev-only-insecure-secret-change-me")
    with pytest.raises(ConfigError) as exc:
        validate_startup_config(isolated(**config))
    assert "SECRET_KEY" in str(exc.value)


def test_production_rejects_sqlite():
    config = dict(COMPLETE_PRODUCTION,
                  DATABASE_URL="sqlite+pysqlite:///./prod.db")
    with pytest.raises(ConfigError) as exc:
        validate_startup_config(isolated(**config))
    assert "PostgreSQL" in str(exc.value)


def test_production_rejects_inline_task_execution():
    """Eager mode would hold an HTTP request open for a whole examination."""
    config = dict(COMPLETE_PRODUCTION, CELERY_TASK_ALWAYS_EAGER=True)
    with pytest.raises(ConfigError) as exc:
        validate_startup_config(isolated(**config))
    assert "CELERY_TASK_ALWAYS_EAGER" in str(exc.value)


def test_production_rejects_the_demo_seed():
    config = dict(COMPLETE_PRODUCTION, ALLOW_DEMO_SEED=True)
    with pytest.raises(ConfigError) as exc:
        validate_startup_config(isolated(**config))
    assert "ALLOW_DEMO_SEED" in str(exc.value)


def test_a_complete_production_configuration_is_accepted():
    """The validator must not be so strict that nothing can deploy."""
    warnings = validate_startup_config(isolated(**COMPLETE_PRODUCTION))
    assert isinstance(warnings, list)


def test_invalid_effort_is_rejected():
    with pytest.raises(Exception):
        isolated(AI_EFFORT="turbo")


def test_invalid_provider_is_rejected():
    with pytest.raises(Exception):
        isolated(AI_PROVIDER="gpt")


def test_production_requires_the_key_of_the_selected_provider():
    """Switching provider must switch which credential is mandatory."""
    config = dict(COMPLETE_PRODUCTION, AI_PROVIDER="anthropic")
    config.pop("DEEPSEEK_API_KEY")
    with pytest.raises(ConfigError) as exc:
        validate_startup_config(isolated(**config))
    assert "ANTHROPIC_API_KEY" in str(exc.value)

    accepted = dict(config, ANTHROPIC_API_KEY="sk-ant-x")
    assert isinstance(validate_startup_config(isolated(**accepted)), list)


def test_invalid_environment_is_rejected():
    with pytest.raises(Exception):
        isolated(APP_ENV="prod")


def test_development_cors_accepts_any_localhost_port():
    """A dev server on a non-default port must not look like a dead backend."""
    import re

    pattern = isolated(APP_ENV="development").cors_origin_regex
    assert pattern
    matcher = re.compile(pattern)
    assert matcher.match("http://localhost:3000")
    assert matcher.match("http://127.0.0.1:3077")
    # It must not become a general wildcard.
    assert not matcher.match("https://evil.example")
    assert not matcher.match("http://localhost.evil.example:3000")


def test_production_cors_admits_only_the_configured_frontend():
    settings = isolated(**COMPLETE_PRODUCTION)
    assert settings.cors_origin_regex is None
    assert settings.cors_origins == ["https://exams.college.edu"]
