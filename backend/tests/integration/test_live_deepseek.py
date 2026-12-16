"""Real DeepSeek API integration tests (Phase 15).

These are the only tests in the suite that spend money. They are skipped
unless ``RUN_LIVE_AI_TESTS=1`` *and* a credential for the configured provider
is present, so a normal ``pytest`` run never calls a vendor - the rest of the
suite uses ``FakeAIProvider``.

Run them deliberately::

    DEEPSEEK_API_KEY=sk-... RUN_LIVE_AI_TESTS=1 \\
        pytest backend/tests/integration/test_live_deepseek.py -v -s

What they check is that the contract this codebase assumes still holds: the
model id resolves, JSON mode returns parseable JSON for the real evaluation
prompt, usage accounting comes back populated, and a vision request routes to
the vision model. They do not assert particular marks - the model's judgement
is not a fixed value, and an assertion on it would be a flaky test pretending
to be a benchmark. Benchmarking against teacher marks is a separate,
human-in-the-loop exercise; see docs/09-TESTING.md.
"""
from __future__ import annotations

import os
import uuid

import pytest

from app.core.config import get_settings
from app.schemas.evaluation import EvaluationResponse, validate_evaluation
from app.services.ai.prompts.evaluation_prompt import (
    EVALUATION_PROMPT_VERSION, EVALUATION_SYSTEM_PROMPT,
    build_evaluation_user_message,
)
from app.services.ai.provider import build_ai_client

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_AI_TESTS") != "1",
    reason="live provider tests are opt-in: set RUN_LIVE_AI_TESTS=1",
)


@pytest.fixture(scope="module")
def live_client():
    settings = get_settings()
    client = build_ai_client(settings)
    if not client.is_configured:
        pytest.skip(
            f"provider {client.name!r} has no credential; "
            f"set {', '.join(client.required_env)}"
        )
    return client


SOCIOLOGY_ANSWER = (
    "समाजीकरण वह सामाजिक प्रक्रिया है जिसके द्वारा व्यक्ति अपने समाज की "
    "संस्कृति, मूल्यों तथा व्यवहार के तरीकों को सीखता है। यह जीवन भर चलने "
    "वाली प्रक्रिया है। उदाहरण - परिवार बालक की प्रथम पाठशाला है।"
)


def test_model_id_is_served_by_the_api(live_client):
    """The configured model id must exist, or every evaluation 404s at runtime."""
    result = live_client.verify_model()
    assert result.get("available") is True, result
    assert result.get("model_id") == live_client.model


def test_evaluation_prompt_returns_valid_structured_output(live_client):
    """JSON mode plus the schema contract must survive a real round trip."""
    question_id = uuid.uuid4()
    rubric_criteria = [
        {"criterion": "परिभाषा", "maximum_marks": 6.0,
         "expected_points": ["सीखने की प्रक्रिया", "जीवनपर्यंत"]},
        {"criterion": "उदाहरण", "maximum_marks": 4.0,
         "expected_points": ["परिवार", "विद्यालय"]},
    ]
    message = build_evaluation_user_message(
        question_id=str(question_id),
        subject_name="Principles of Sociology",
        discipline="sociology",
        examination_title="Mid-Semester Examination",
        semester=3,
        question_number="1",
        question_text="सामाजीकरण की परिभाषा दीजिए तथा एक उदाहरण दीजिए।",
        question_type="short_answer",
        maximum_marks=10.0,
        rubric_criteria=rubric_criteria,
        rubric_guidance="Accept English academic terminology.",
        model_answer=None,
        expected_concepts=["सीखने की प्रक्रिया", "संस्कृति"],
        acceptable_alternatives=["socialisation"],
        student_answer_text=SOCIOLOGY_ANSWER,
        ocr_confidence=0.91,
        ocr_status="completed",
        text_source="ocr",
        page_evidence=[],
        expected_word_count=80,
    )

    call = live_client.call_structured(
        system_prompt=EVALUATION_SYSTEM_PROMPT,
        user_content=message,
        response_model=EvaluationResponse,
        operation="evaluation",
        prompt_version=EVALUATION_PROMPT_VERSION,
    )

    assert call.success, f"{call.error_code}: {call.error_message}"
    response: EvaluationResponse = call.parsed
    assert response is not None

    validation = validate_evaluation(
        response,
        expected_question_id=question_id,
        rubric_criteria=rubric_criteria,
        question_maximum_marks=10.0,
    )
    # The marks themselves are the model's call. What must hold is that the
    # response is usable: it addresses this question, this rubric, and stays
    # inside the mark range.
    assert validation.is_valid, validation.errors
    assert 0.0 <= response.awarded_marks <= 10.0
    assert response.feedback_hindi.strip()

    # Usage accounting feeds the cost dashboard; empty values there would make
    # every cost figure silently wrong.
    assert call.input_tokens > 0 and call.output_tokens > 0
    assert call.estimated_cost_usd is not None
    assert call.pricing_basis.get("pricing_band") in {"peak", "off_peak", "standard"}
    print(
        f"\nmodel={call.model_id} marks={response.awarded_marks}/10 "
        f"confidence={response.evaluation_confidence} "
        f"tokens={call.input_tokens}+{call.output_tokens} "
        f"cost=${call.estimated_cost_usd:.6f} band={call.pricing_basis.get('pricing_band')}"
    )


def test_vision_request_routes_to_the_vision_model(live_client):
    """An image must not be sent to the text-only evaluation model."""
    if not live_client.supports_vision:
        pytest.skip(f"provider {live_client.name!r} reports no vision model")

    import base64

    from pydantic import BaseModel

    from app.services.ai.base import image_block, text_block

    class Reading(BaseModel):
        text: str

    # A 1x1 PNG: enough to prove routing and acceptance without pretending to
    # be an OCR accuracy test.
    pixel = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    call = live_client.call_structured(
        system_prompt="You read images. Reply with json.",
        user_content=[
            text_block('Describe this image. Reply as {"text": "..."}.'),
            image_block(base64.b64encode(pixel).decode(), "image/png"),
        ],
        response_model=Reading,
        operation="ocr",
    )

    assert call.success, f"{call.error_code}: {call.error_message}"
    assert call.model_id == live_client.vision_model
