"""FRED macro series (https://fred.stlouisfed.org/docs/api/fred/series_observations.html)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from tradex_data.config import DataSettings
from tradex_data.http import HttpClient
from tradex_data.provider import ConfigurationError, ProviderError

BASE_URL = "https://api.stlouisfed.org"
_MISSING = "."  # FRED's marker for a missing observation


@dataclass(frozen=True, slots=True)
class Observation:
    date: date
    value: Decimal | None  # None = FRED reported no value for that date


class FredClient:
    def __init__(self, http: HttpClient, api_key: str) -> None:
        self._http = http
        self._api_key = api_key

    @classmethod
    def from_settings(cls, settings: DataSettings, **http_kwargs: Any) -> FredClient:
        if settings.fred_api_key is None:
            raise ConfigurationError("FRED key missing: set TRADEX_FRED_API_KEY")
        return cls(HttpClient(BASE_URL, **http_kwargs), settings.fred_api_key.get_secret_value())

    def observations(
        self, series_id: str, start: date, end: date | None = None
    ) -> list[Observation]:
        params: dict[str, Any] = {
            "series_id": series_id,
            "api_key": self._api_key,
            "file_type": "json",
            "observation_start": start.isoformat(),
        }
        if end is not None:
            params["observation_end"] = end.isoformat()
        payload = self._http.get_json("/fred/series/observations", params)
        try:
            return [_observation(raw) for raw in payload["observations"]]
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ProviderError(f"malformed FRED response for {series_id}") from exc


def _observation(raw: dict[str, Any]) -> Observation:
    value = raw["value"]
    return Observation(
        date=date.fromisoformat(raw["date"]),
        value=None if value == _MISSING else Decimal(value),
    )
