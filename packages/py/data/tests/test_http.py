from decimal import Decimal

import httpx
import pytest

from tradex_data.http import HttpClient
from tradex_data.provider import ProviderError, RateLimitedError


def client(handler: object, retries: int = 2) -> tuple[HttpClient, list[float]]:
    sleeps: list[float] = []
    c = HttpClient(
        "https://api.test",
        headers={"X-Key": "k"},
        max_retries=retries,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
        sleep=sleeps.append,
    )
    return c, sleeps


def test_parses_floats_as_decimal_and_sends_headers() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["X-Key"] == "k"
        assert req.url.params["a"] == "1"
        return httpx.Response(200, text='{"price": 0.1}')

    c, _ = client(handler)
    assert c.get_json("/x", {"a": 1}) == {"price": Decimal("0.1")}
    c.close()


def test_retries_transient_errors_with_backoff() -> None:
    calls = iter([503, 429, 200])

    def handler(req: httpx.Request) -> httpx.Response:
        status = next(calls)
        return httpx.Response(status, text="{}" if status == 200 else "busy")

    c, sleeps = client(handler)
    assert c.get_json("/x") == {}
    assert sleeps == [0.5, 1.0]


def test_gives_up_with_rate_limited_error() -> None:
    c, sleeps = client(lambda req: httpx.Response(429, text="slow down"), retries=1)
    with pytest.raises(RateLimitedError):
        c.get_json("/x")
    assert len(sleeps) == 1


def test_non_retryable_error_raises_immediately() -> None:
    c, sleeps = client(lambda req: httpx.Response(403, text="forbidden"))
    with pytest.raises(ProviderError, match="HTTP 403"):
        c.get_json("/x")
    assert sleeps == []


def test_network_errors_are_retried_then_raised() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("dns failure")

    c, sleeps = client(handler, retries=1)
    with pytest.raises(ProviderError, match="network error"):
        c.get_json("/x")
    assert len(sleeps) == 1


def test_invalid_json() -> None:
    c, _ = client(lambda req: httpx.Response(200, text="<html>"))
    with pytest.raises(ProviderError, match="invalid JSON"):
        c.get_json("/x")
