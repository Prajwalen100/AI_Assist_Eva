"""Administration, configuration and cost endpoints (Phases 11, 14, 17)."""
from __future__ import annotations

from datetime import datetime, timezone

from app.db.enums import UserRole
from app.db.models import AIUsageLog
from tests.conftest import auth_headers, make_user


def test_ai_configuration_reports_the_unconfigured_state_honestly(
    client, db, exam_setup
):
    """Phase 17: never pretend a missing credential is configured."""
    response = client.get(
        "/api/v1/admin/ai-configuration",
        headers=auth_headers(exam_setup["admin"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ai"]["provider"] == "deepseek"
    assert body["ai"]["configured"] is False
    assert body["ai"]["model"] == "deepseek-v4-pro"
    # V4 Pro is text-only, so image work has to go to a different model.
    assert body["ai"]["vision_model"] == "deepseek-flash"
    assert "DEEPSEEK_API_KEY" in body["ai"]["required_env"]
    assert body["ocr"]["active_provider"] == "unconfigured"
    assert body["ocr"]["is_configured"] is False
    # The admin screen must be able to tell the operator what to set.
    assert body["ocr"]["active_metadata"]["required_env"]
    assert body["prompts"]


def test_ai_configuration_never_returns_a_credential_value(
    client, db, exam_setup, monkeypatch
):
    import json

    from app.core.config import reset_settings_cache
    from app.services.ai.provider import reset_ai_client

    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-deepseek-secret-do-not-leak")
    reset_settings_cache()
    reset_ai_client()
    try:
        response = client.get(
            "/api/v1/admin/ai-configuration",
            headers=auth_headers(exam_setup["admin"]),
        )
        assert response.status_code == 200
        assert "sk-deepseek-secret-do-not-leak" not in json.dumps(response.json())
        assert response.json()["ai"]["configured"] is True
    finally:
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        reset_settings_cache()
        reset_ai_client()


def test_any_teacher_can_read_the_ai_configuration(client, exam_setup):
    """There is no administrator to ask any more.

    On a teaching-staff-only platform the person who notices evaluation is
    unavailable is the person who has to fix it, so the configuration screen
    is open to every account - and it still returns only whether a
    credential is present, never its value.
    """
    response = client.get(
        "/api/v1/admin/ai-configuration",
        headers=auth_headers(exam_setup["teacher"]),
    )
    assert response.status_code == 200
    assert response.json()["ai"]["provider"] == "deepseek"


def test_ai_usage_labels_costs_as_estimates(client, db, exam_setup):
    db.add(
        AIUsageLog(
            college_id=exam_setup["college"].id,
            examination_id=exam_setup["examination"].id,
            operation="evaluation",
            provider="deepseek",
            model_id="deepseek-v4-pro",
            prompt_version="eval-v1.0.0",
            input_tokens=3200,
            output_tokens=850,
            cache_read_tokens=2800,
            duration_ms=4100,
            retry_count=0,
            success=True,
            estimated_cost_usd=0.0298,
            pricing_basis={"is_estimate": True},
        )
    )
    db.commit()

    response = client.get(
        "/api/v1/admin/ai-usage", headers=auth_headers(exam_setup["admin"])
    )
    assert response.status_code == 200
    body = response.json()
    assert body["totals"]["calls"] == 1
    assert body["totals"]["input_tokens"] == 3200
    assert body["totals"]["estimated_cost_usd"] == 0.0298
    assert body["totals"]["cache_hit_ratio"] > 0
    # Phase 14: estimates must never be presented as billing.
    assert "ESTIMATE" in body["disclaimer"].upper()
    assert "not billed" in body["disclaimer"].lower()
    assert body["by_model"]["deepseek-v4-pro"]["calls"] == 1


def test_ai_usage_counts_failed_calls_so_cost_is_not_understated(
    client, db, exam_setup
):
    for success, cost in ((True, 0.02), (False, 0.01)):
        db.add(
            AIUsageLog(
                college_id=exam_setup["college"].id,
                operation="evaluation",
            provider="deepseek",
                model_id="deepseek-v4-pro",
                input_tokens=1000, output_tokens=100,
                duration_ms=900, retry_count=1,
                success=success, estimated_cost_usd=cost,
            )
        )
    db.commit()

    body = client.get(
        "/api/v1/admin/ai-usage", headers=auth_headers(exam_setup["admin"])
    ).json()
    assert body["totals"]["calls"] == 2
    assert body["totals"]["failed_calls"] == 1
    assert body["totals"]["estimated_cost_usd"] == 0.03
    assert body["by_operation"]["evaluation"]["failures"] == 1


def test_ai_usage_is_scoped_to_the_callers_college(client, db, exam_setup):
    from tests.conftest import make_college

    other = make_college(db, name="Other College")
    db.add(
        AIUsageLog(
            college_id=other.id, operation="evaluation", provider="deepseek",
            model_id="deepseek-v4-pro", input_tokens=99999,
            output_tokens=1, duration_ms=1, success=True,
            estimated_cost_usd=9.99,
        )
    )
    db.commit()

    body = client.get(
        "/api/v1/admin/ai-usage", headers=auth_headers(exam_setup["admin"])
    ).json()
    assert body["totals"]["calls"] == 0
    assert body["totals"]["estimated_cost_usd"] == 0.0


def test_ai_usage_export_returns_a_workbook(client, db, exam_setup):
    db.add(
        AIUsageLog(
            college_id=exam_setup["college"].id, operation="evaluation",
            provider="deepseek",
            model_id="deepseek-v4-pro", input_tokens=10, output_tokens=5,
            duration_ms=10, success=True, estimated_cost_usd=0.0001,
        )
    )
    db.commit()
    response = client.get(
        "/api/v1/admin/ai-usage/export", headers=auth_headers(exam_setup["admin"])
    )
    assert response.status_code == 200
    assert response.content[:2] == b"PK"


def test_verify_model_is_open_to_any_teacher(client, exam_setup):
    response = client.post(
        "/api/v1/admin/ai-configuration/verify-model",
        headers=auth_headers(exam_setup["admin"]),
    )
    assert response.status_code == 200


def test_verify_model_reports_not_configured_without_an_api_key(client, db):
    from tests.conftest import make_college

    college = make_college(db)
    teacher = make_user(db, college)
    db.commit()
    response = client.post(
        "/api/v1/admin/ai-configuration/verify-model",
        headers=auth_headers(teacher),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False
    assert body["error"] == "NOT_CONFIGURED"
    assert body["provider"] == "deepseek"


def test_admin_dashboard_counts_are_scoped(client, db, exam_setup):
    response = client.get(
        "/api/v1/admin/dashboard", headers=auth_headers(exam_setup["admin"])
    )
    assert response.status_code == 200
    body = response.json()
    assert body["examinations"] == 1
    assert body["students"] == 1
    assert body["colleges"] == 1


def test_audit_log_records_the_login(client, db, exam_setup):
    client.post(
        "/api/v1/auth/login",
        json={"email": exam_setup["teacher"].email, "password": "Test-Pass-123"},
    )
    response = client.get(
        "/api/v1/admin/audit-log?action=auth.login",
        headers=auth_headers(exam_setup["admin"]),
    )
    assert response.status_code == 200
    entries = response.json()["entries"]
    assert entries
    assert entries[0]["action"] == "auth.login"
    assert entries[0]["actor_email"] == exam_setup["teacher"].email


def test_health_endpoint_needs_no_credentials_and_leaks_none(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["ai"]["configured"] is False
    assert body["ocr"]["provider"] == "unconfigured"
    assert "api_key" not in str(body).lower()


def test_readiness_endpoint_checks_the_database(client):
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["checks"]["database"] == "ok"


def test_unknown_route_returns_the_standard_error_envelope(client, exam_setup):
    response = client.get(
        "/api/v1/does-not-exist", headers=auth_headers(exam_setup["admin"])
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_usage_disclaimer_names_the_providers_that_served_the_calls(
    client, db, exam_setup
):
    """A 30-day window can span a provider switch.

    The invoice to reconcile against comes from the logged rows, not from
    today's AI_PROVIDER - otherwise the figures point the finance team at the
    wrong vendor the day someone changes the setting.
    """
    for provider, model in (("deepseek", "deepseek-v4-pro"), ("anthropic", "claude-opus-5-5")):
        db.add(
            AIUsageLog(
                college_id=exam_setup["college"].id, operation="evaluation",
                provider=provider, model_id=model, input_tokens=10,
                output_tokens=5, duration_ms=10, success=True,
                estimated_cost_usd=0.0001,
            )
        )
    db.commit()

    body = client.get(
        "/api/v1/admin/ai-usage", headers=auth_headers(exam_setup["admin"])
    ).json()

    assert body["providers"] == ["anthropic", "deepseek"]
    assert "anthropic / deepseek" in body["disclaimer"]
    assert "ESTIMATES" in body["disclaimer"]
