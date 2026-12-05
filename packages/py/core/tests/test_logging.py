"""Logs never contain secrets (ai-docs/08 §2.1)."""

import json
import logging
import sys

import pytest
from pydantic import SecretStr

from tradex_core.logging import REDACTED, JsonFormatter, configure_logging, redact, redact_text


@pytest.mark.parametrize(
    ("raw", "secret"),
    [
        ("connecting to postgresql://tradex:hunter2@db:5432/x", "hunter2"),
        ("api_key=AKIA123SECRET then more", "AKIA123SECRET"),
        ("password: s3cr3t", "s3cr3t"),
        ("Authorization: Bearer eyJhbGciOi.payload.sig", "eyJhbGciOi"),
        ("token=abc.def", "abc.def"),
    ],
)
def test_redact_text_removes_secrets(raw: str, secret: str) -> None:
    out = redact_text(raw)
    assert secret not in out
    assert REDACTED in out


def test_redact_text_leaves_normal_text() -> None:
    assert redact_text("bought 10 AAPL at 190.5") == "bought 10 AAPL at 190.5"


def test_redact_nested_structures() -> None:
    out = redact(
        {
            "api_key": "k",
            "nested": {"Secret": "s", "symbol": "BTC"},
            "items": ["Bearer zzz", 1],
            "s": SecretStr("x"),
        }
    )
    assert out == {
        "api_key": REDACTED,
        "nested": {"Secret": REDACTED, "symbol": "BTC"},
        "items": ["Bearer ***", 1],
        "s": REDACTED,
    }


def _format(record: logging.LogRecord) -> dict[str, object]:
    return json.loads(JsonFormatter().format(record))  # type: ignore[no-any-return]


def test_formatter_redacts_message_and_extras() -> None:
    rec = logging.LogRecord(
        "t", logging.INFO, __file__, 1, "db=%s", ("postgresql://u:pw@h/d",), None
    )
    rec.api_key = "SHOULD_NOT_APPEAR"
    rec.symbol = "AAPL"
    out = _format(rec)
    assert "pw@" not in str(out["msg"])
    assert out["api_key"] == REDACTED
    assert out["symbol"] == "AAPL"
    assert out["level"] == "INFO"
    assert str(out["ts"]).endswith("+00:00")


def test_formatter_redacts_exceptions() -> None:
    try:
        raise RuntimeError("failed with token=TOPSECRET")
    except RuntimeError:
        rec = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    out = _format(rec)
    assert "TOPSECRET" not in str(out["exc"])


def test_configure_logging_installs_json_handler() -> None:
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    try:
        configure_logging("debug")
        assert root.level == logging.DEBUG
        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JsonFormatter)
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
