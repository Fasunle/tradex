"""Application settings loaded from environment variables (prefix ``TRADEX_``).

Safety rules (ai-docs/03 §5, ai-docs/08):
- ``trading_mode`` defaults to ``paper``.
- ``live`` refuses to load unless ``TRADEX_LIVE_TRADING_CONFIRMED=true`` is also set.
- Secrets are ``SecretStr`` so they never appear in reprs or logs.
"""

from __future__ import annotations

import enum
from functools import lru_cache
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class TradingMode(enum.StrEnum):
    BACKTEST = "backtest"
    PAPER = "paper"
    LIVE = "live"


class Environment(enum.StrEnum):
    DEV = "dev"
    TEST = "test"
    PROD = "prod"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TRADEX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Environment = Environment.DEV
    trading_mode: TradingMode = TradingMode.PAPER
    live_trading_confirmed: bool = False
    # Money-path feature flag (spec 004): in live mode the risk gate rejects every entry until
    # this is switched on. Paper and backtest always run the risk engine.
    risk_engine_live_enabled: bool = False
    # Money-path feature flag (spec 008): a live broker can only be built when trading_mode is
    # live, live trading is confirmed AND this is on. Paper never needs it.
    execution_live_enabled: bool = False
    # Money-path feature flag (spec 020): book the fees Alpaca takes in the coin. Unset: on in
    # paper, off in live. While off no crypto is bought, because its stop would be refused.
    coin_fees_enabled: bool | None = None

    database_url: SecretStr = Field(
        default=SecretStr("postgresql+psycopg://tradex:tradex@127.0.0.1:5432/tradex"),
        description="SQLAlchemy URL. Contains credentials, so it's a secret.",
    )
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _guard_live_mode(self) -> Self:
        if self.trading_mode is TradingMode.LIVE and not self.live_trading_confirmed:
            # Pydantic wraps this in a ValidationError, so settings fail to load.
            raise ValueError("TRADEX_TRADING_MODE=live requires TRADEX_LIVE_TRADING_CONFIRMED=true")
        return self

    @property
    def books_coin_fees(self) -> bool:
        return not self.is_live if self.coin_fees_enabled is None else self.coin_fees_enabled

    @property
    def is_live(self) -> bool:
        return self.trading_mode is TradingMode.LIVE


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings. Tests should construct ``Settings`` directly instead."""
    return Settings()
