"""Secret redaction in the log stream (Phase 16: do not print secrets in logs)."""
from __future__ import annotations

import logging

import pytest

from app.core.logging import SecretRedactingFilter, redact


@pytest.mark.parametrize(
    "line",
    [
        "using key sk-deepseek-0123456789abcdef0123",
        "anthropic key sk-ant-api03-abcdefghijklmnop",
        "Authorization: Bearer sk-0123456789abcdef0123",
        "api_key=hunter2hunter2",
        "password: correct-horse-battery",
        "service_role = eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payloadpayload.sigsigsig",
    ],
)
def test_credential_shapes_are_scrubbed(line):
    cleaned = redact(line)
    assert "[REDACTED]" in cleaned
    for secret in ("0123456789abcdef", "hunter2", "correct-horse", "abcdefghijklmnop"):
        assert secret not in cleaned


def test_ordinary_text_is_left_alone():
    line = "evaluation ok model=deepseek-v4-pro tokens=1200 cost=0.0042"
    assert redact(line) == line


def test_numeric_arguments_keep_their_type():
    """A filter that stringifies everything breaks `%.2f` and `%d` log lines.

    This is not hypothetical: the retry path logs a sleep interval with `%.2f`,
    and a stringified argument raises TypeError inside logging, which the
    stdlib reports and swallows - losing the line and, with it, the reason a
    call was retried.
    """
    record = logging.LogRecord(
        name="test", level=logging.WARNING, pathname=__file__, lineno=1,
        msg="retry attempt=%d sleeping=%.2fs key=%s",
        args=(2, 0.5, "sk-deepseek-0123456789abcdef"),
        exc_info=None,
    )
    assert SecretRedactingFilter().filter(record) is True
    formatted = record.getMessage()
    assert "retry attempt=2 sleeping=0.50s" in formatted
    assert "0123456789abcdef" not in formatted
    assert "[REDACTED]" in formatted
