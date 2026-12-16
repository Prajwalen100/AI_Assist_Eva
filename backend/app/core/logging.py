"""Structured logging.

Secrets never reach the log stream: :class:`SecretRedactingFilter` scrubs
anything that looks like a credential from every record, including messages
raised by third-party libraries.
"""
from __future__ import annotations

import logging
import re
import sys
from typing import Any, Dict, Optional

_SECRET_PATTERNS = [
    # Any `sk-`-prefixed key: DeepSeek (`sk-<hex>`) and Anthropic
    # (`sk-ant-...`) both use the prefix, as do several other vendors. Matching
    # the prefix rather than one vendor's shape means a provider added later is
    # covered before anyone remembers to update this list.
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"),
    # An HTTP bearer header, whatever the token looks like.
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)\b(api[_-]?key|secret|password|token|service_role)\b\s*[=:]\s*\S+"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
]
_REDACTED = "[REDACTED]"


def redact(text: str) -> str:
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(_REDACTED, text)
    return text


def _redact_arg(value: Any) -> Any:
    """Scrub a log argument, preserving its type.

    Only strings are rewritten. Stringifying everything would break any log
    line using a numeric format spec - `%.2f` against `"0.0"` raises - and a
    number cannot carry a credential anyway.
    """
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, (bytes, bytearray)):
        # Bytes are never formatted numerically, and a key pasted into a
        # payload would otherwise reach the log verbatim.
        return redact(value.decode("utf-8", "replace"))
    return value


class SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: _redact_arg(v) for k, v in record.args.items()}
            else:
                record.args = tuple(_redact_arg(a) for a in record.args)
        return True


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    )
    handler.addFilter(SecretRedactingFilter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    # Third-party noise
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def log_event(logger: logging.Logger, event: str, **fields: Any) -> None:
    """Emit a single key=value structured line."""
    parts = " ".join(f"{k}={v}" for k, v in fields.items() if v is not None)
    logger.info("%s %s", event, redact(parts))
