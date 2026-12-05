import json
from datetime import date
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr

from tradex_data.adapters.fred import FredClient, Observation
from tradex_data.config import DataSettings
from tradex_data.http import HttpClient
from tradex_data.provider import ConfigurationError, ProviderError


def client(payload: object, seen: list[httpx.Request]) -> FredClient:
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text=json.dumps(payload))

    return FredClient(HttpClient("https://fred.test", transport=httpx.MockTransport(handler)), "k")


def test_observations_parse_values_and_missing() -> None:
    seen: list[httpx.Request] = []
    payload = {
        "observations": [
            {"date": "2026-01-01", "value": "4.33"},
            {"date": "2026-01-02", "value": "."},
        ]
    }
    obs = client(payload, seen).observations("DGS10", date(2026, 1, 1), date(2026, 1, 31))
    assert obs == [
        Observation(date(2026, 1, 1), Decimal("4.33")),
        Observation(date(2026, 1, 2), None),
    ]
    params = seen[0].url.params
    assert params["series_id"] == "DGS10"
    assert params["api_key"] == "k"
    assert params["observation_end"] == "2026-01-31"


def test_observations_without_end_and_malformed() -> None:
    seen: list[httpx.Request] = []
    client({"observations": []}, seen).observations("CPIAUCSL", date(2026, 1, 1))
    assert "observation_end" not in seen[0].url.params
    with pytest.raises(ProviderError, match="DGS10"):
        client({"observations": [{"date": "x", "value": "1"}]}, []).observations(
            "DGS10", date(2026, 1, 1)
        )
    with pytest.raises(ProviderError):
        client({"nope": []}, []).observations("DGS10", date(2026, 1, 1))


def test_from_settings() -> None:
    with pytest.raises(ConfigurationError, match="FRED"):
        FredClient.from_settings(DataSettings(_env_file=None))
    settings = DataSettings(_env_file=None, fred_api_key=SecretStr("secret"))
    assert isinstance(FredClient.from_settings(settings), FredClient)
