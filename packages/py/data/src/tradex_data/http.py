"""Shared HTTP helper: timeouts, retry with exponential backoff on 429/5xx, Decimal JSON."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any

import httpx

from tradex_data.provider import ProviderError, RateLimitedError

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class HttpClient:
    """Thin wrapper over ``httpx.Client``. Inject ``transport`` and ``sleep`` in tests."""

    def __init__(
        self,
        base_url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float = 20.0,
        max_retries: int = 4,
        backoff: float = 0.5,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url, headers=dict(headers or {}), timeout=timeout, transport=transport
        )
        self._max_retries = max_retries
        self._backoff = backoff
        self._sleep = sleep

    def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """GET and parse JSON with floats as ``Decimal``. Retries transient failures."""
        attempt = 0
        while True:
            try:
                resp = self._client.get(path, params=params)
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise ProviderError(f"network error calling {path}: {exc}") from exc
            else:
                if resp.status_code < 400:  # noqa: PLR2004
                    return _parse(resp, path)
                if resp.status_code not in RETRY_STATUSES or attempt >= self._max_retries:
                    if resp.status_code == 429:  # noqa: PLR2004
                        raise RateLimitedError(f"rate limited on {path}")
                    raise ProviderError(f"HTTP {resp.status_code} from {path}: {resp.text[:200]}")
            self._sleep(self._backoff * (2**attempt))
            attempt += 1

    def close(self) -> None:
        self._client.close()


def _parse(resp: httpx.Response, path: str) -> Any:
    try:
        return json.loads(resp.text, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise ProviderError(f"invalid JSON from {path}") from exc
