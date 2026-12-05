"""Structured JSON logging with secret redaction (ai-docs/08 §2.1: keys never in logs)."""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

REDACTED = "***"

# Field names whose values are always redacted.
_SENSITIVE_KEY_RE = re.compile(
    r"(pass(word|phrase)?|secret|token|api[_-]?key|private[_-]?key|authorization|cookie|credential)",
    re.IGNORECASE,
)
# Patterns redacted inside free text.
_TEXT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # credentials in URLs: scheme://user:password@host
    (re.compile(r"(\w+://[^:/\s]+:)[^@\s]+(@)"), rf"\1{REDACTED}\2"),
    # key=value / key: value pairs with sensitive names
    (
        re.compile(
            r"((?:pass(?:word|phrase)?|secret|token|api[_-]?key|authorization)\s*[=:]\s*)(?:Bearer\s+)?[^\s,;&\"']+",
            re.IGNORECASE,
        ),
        rf"\1{REDACTED}",
    ),
    # bare bearer tokens
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE), rf"\1{REDACTED}"),
)

# Attributes every LogRecord has; anything else was passed via ``extra=``.
_STANDARD_ATTRS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message",
    "asctime",
}


def redact_text(text: str) -> str:
    """Remove secrets from a free-text string."""
    for pattern, repl in _TEXT_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def redact(value: Any, key: str | None = None) -> Any:
    """Recursively redact a value. Sensitive keys are masked entirely."""
    if key is not None and _SENSITIVE_KEY_RE.search(key):
        return REDACTED
    if isinstance(value, SecretStr):
        return REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {str(k): redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [redact(v) for v in value]
    return value


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with secrets redacted from the message and all extras."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact_text(record.getMessage()),
        }
        for k, v in vars(record).items():
            if k not in _STANDARD_ATTRS and not k.startswith("_"):
                payload[k] = redact(v, k)
        if record.exc_info:
            payload["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Install the JSON formatter on the root logger (idempotent)."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
