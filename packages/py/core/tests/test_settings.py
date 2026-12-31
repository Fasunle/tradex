"""Settings: safe defaults and the live-trading double guard."""

import pytest
from pydantic import ValidationError

from tradex_core.settings import (
    Environment,
    Settings,
    TradingMode,
    get_settings,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "TRADEX_TRADING_MODE",
        "TRADEX_LIVE_TRADING_CONFIRMED",
        "TRADEX_ENVIRONMENT",
        "TRADEX_DATABASE_URL",
        "TRADEX_RISK_ENGINE_LIVE_ENABLED",
    ):
        monkeypatch.delenv(key, raising=False)
    get_settings.cache_clear()


def test_defaults_to_paper_and_dev() -> None:
    s = Settings(_env_file=None)
    assert s.trading_mode is TradingMode.PAPER
    assert s.environment is Environment.DEV
    assert not s.is_live
    assert not s.risk_engine_live_enabled  # money-path flag is off until you switch it on


def test_risk_engine_live_flag_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADEX_RISK_ENGINE_LIVE_ENABLED", "true")
    assert Settings(_env_file=None).risk_engine_live_enabled


def test_live_without_confirmation_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADEX_TRADING_MODE", "live")
    with pytest.raises(ValidationError, match="TRADEX_LIVE_TRADING_CONFIRMED=true"):
        Settings(_env_file=None)


def test_live_with_confirmation_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADEX_TRADING_MODE", "live")
    monkeypatch.setenv("TRADEX_LIVE_TRADING_CONFIRMED", "true")
    s = Settings(_env_file=None)
    assert s.is_live


def test_secrets_are_hidden_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADEX_DATABASE_URL", "postgresql://u:supersecret@db/x")
    s = Settings(_env_file=None)
    assert "supersecret" not in repr(s)
    assert s.database_url.get_secret_value().endswith("@db/x")


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_coin_fees_are_on_in_paper_and_off_in_live_unless_you_say_so() -> None:
    live = {"trading_mode": TradingMode.LIVE, "live_trading_confirmed": True}
    assert Settings().books_coin_fees
    assert not Settings(coin_fees_enabled=False).books_coin_fees
    assert not Settings(**live).books_coin_fees  # type: ignore[arg-type]
    assert Settings(**live, coin_fees_enabled=True).books_coin_fees  # type: ignore[arg-type]
