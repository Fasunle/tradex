"""Data-layer settings (prefix ``TRADEX_``). Keys are secrets and never logged."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DataSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRADEX_", env_file=".env", extra="ignore")

    alpaca_api_key_id: SecretStr | None = None
    alpaca_api_secret_key: SecretStr | None = None
    alpaca_data_url: str = "https://data.alpaca.markets"
    alpaca_feed: str = "iex"  # free feed; "sip" needs a paid subscription
    # Trading API, used read-only here for instrument rules (GET /v2/assets). Paper by default.
    alpaca_trading_url: str = "https://paper-api.alpaca.markets"

    fred_api_key: SecretStr | None = None

    # SEC requires a descriptive User-Agent with a contact, e.g. "Tradex research you@example.com".
    sec_user_agent: SecretStr | None = None
