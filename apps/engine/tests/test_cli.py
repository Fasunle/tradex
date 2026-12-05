import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from tradex_core.clock import FixedClock
from tradex_core.market import AssetClass, Bar, InstrumentRef, InstrumentSpec, Timeframe
from tradex_data.adapters.alpaca import AlpacaMarketData
from tradex_data.adapters.ccxt_crypto import CcxtCryptoData
from tradex_data.config import DataSettings
from tradex_data.ingest import IngestReport
from tradex_data.provider import BarProvider, ConfigurationError
from tradex_data.qa import Issue, Severity
from tradex_db.bar_store import SqlBarStore
from tradex_db.base import Base
from tradex_engine.backfill import build_providers, default_provider, format_reports
from tradex_engine.cli import main

T0 = datetime(2026, 1, 1, tzinfo=UTC)
NOW = T0 + timedelta(days=5)
UNIVERSE = """version: 1
groups:
  - {asset_class: equity, venue: alpaca, symbols: [SPY]}
  - {asset_class: crypto, venue: kraken, symbols: [BTC/USD, ETH/USD]}
"""


class FakeCrypto:
    venue = "kraken"

    def fetch_bars(
        self, ref: InstrumentRef, timeframe: Timeframe, start: datetime, end: datetime
    ) -> list[Bar]:
        days = int((end - start) / timedelta(days=1))
        p = Decimal(100)
        return [Bar(start + timedelta(days=d), p, p + 1, p - 1, p, Decimal(1)) for d in range(days)]

    def instrument_spec(self, ref: InstrumentRef) -> InstrumentSpec:
        return InstrumentSpec(ref, "USD", Decimal("0.1"), Decimal("0.0001"), None)


def factory(venue: str, settings: DataSettings) -> BarProvider:
    if venue == "alpaca":
        raise ConfigurationError("Alpaca keys missing")
    return FakeCrypto()


@pytest.fixture
def engine() -> Engine:
    eng = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return eng


@pytest.fixture
def universe(tmp_path: Path) -> Path:
    f = tmp_path / "u.yaml"
    f.write_text(UNIVERSE, encoding="utf-8")
    return f


def run(argv: list[str], engine: Engine) -> tuple[int, str]:
    out = io.StringIO()
    code = main(
        argv,
        engine_factory=lambda: engine,
        provider_factory=factory,
        clock=FixedClock(NOW),
        out=out,
    )
    return code, out.getvalue()


def test_backfill_stores_crypto_and_reports_unconfigured_venue(
    engine: Engine, universe: Path
) -> None:
    code, text = run(["backfill", "--universe", str(universe), "--since", "2026-01-01"], engine)
    assert code == 1  # SPY failed: no Alpaca keys
    assert "warning: skipping venue alpaca" in text
    assert "alpaca:SPY" in text
    assert "FAILED" in text
    assert "3 instruments, 1 failed" in text
    store = SqlBarStore(engine)
    btc = InstrumentRef("BTC/USD", "kraken", AssetClass.CRYPTO)
    store.ensure_instrument(btc, FakeCrypto().instrument_spec(btc))
    assert store.latest_ts(btc, Timeframe.D1) == NOW - timedelta(days=1)


def test_symbols_filter(engine: Engine, universe: Path) -> None:
    code, text = run(["backfill", "--universe", str(universe), "--symbols", "btc/usd"], engine)
    assert code == 0
    assert "1 instruments, 0 failed" in text
    code, text = run(["backfill", "--universe", str(universe), "--symbols", "NOPE"], engine)
    assert code == 2
    assert "no instruments match" in text


def test_bad_arguments_exit_2() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["backfill", "--timeframe", "5m"], out=io.StringIO())
    assert exc.value.code == 2


def test_build_providers_without_output_stream() -> None:
    refs = [InstrumentRef("SPY", "alpaca", AssetClass.EQUITY)]
    assert build_providers(refs, DataSettings(_env_file=None), factory) == {}


def test_default_provider() -> None:
    no_keys = DataSettings(_env_file=None)
    assert not default_provider("alpaca", no_keys).authenticated  # type: ignore[attr-defined]
    keys = DataSettings(
        _env_file=None, alpaca_api_key_id=SecretStr("i"), alpaca_api_secret_key=SecretStr("s")
    )
    assert isinstance(default_provider("alpaca", keys), AlpacaMarketData)
    assert isinstance(default_provider("kraken", no_keys), CcxtCryptoData)


def test_format_reports() -> None:
    ref = InstrumentRef("SPY", "alpaca", AssetClass.EQUITY)
    reports = [
        IngestReport(
            ref,
            Timeframe.D1,
            fetched=3,
            stored=3,
            full_refresh=True,
            refresh_reason="history re-adjusted",
            issues=[Issue("gap", Severity.WARNING, "1 bar(s) missing")],
        ),
        IngestReport(ref, Timeframe.D1, fetched=1, stored=1),
    ]
    text = format_reports(reports)
    assert "full refresh" in text
    assert "2 instruments, 0 failed" in text
    assert text.splitlines()[1].split()[4] == "1"  # one warning


def test_full_flag(engine: Engine, universe: Path) -> None:
    run(["backfill", "--universe", str(universe), "--symbols", "BTC/USD"], engine)
    code, text = run(
        ["backfill", "--universe", str(universe), "--symbols", "BTC/USD", "--full"], engine
    )
    assert code == 0
    assert "full refresh" in text
