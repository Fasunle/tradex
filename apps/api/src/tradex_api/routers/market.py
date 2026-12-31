"""Public crypto market data for the crypto screen (spec 012 D1). Shown, never traded on.

Symbols travel as ``BTC-USD`` in paths and must be crypto instruments we track (the allow-list).
Intraday candles, the order book and trades come from Alpaca's keyless public API through
:class:`tradex_api.market.PublicCryptoData` (2 s cache, size cap, per-session rate limit); daily
candles come from our own stored bars. Upstream trouble is a 503: "market data unavailable".
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from tradex_api.auth.deps import Ctx, CurrentSession, current_session
from tradex_api.market import CANDLES, MarketDataUnavailableError, PublicCryptoData
from tradex_api.schemas import BookLevelOut, BookOut, CandleOut, TradeTickOut
from tradex_core.market import AssetClass, InstrumentRef, Timeframe
from tradex_db.bar_store import SqlBarStore
from tradex_db.models import Instrument

Pair = Annotated[str, Path(pattern=r"^[A-Z0-9]{1,12}-[A-Z]{2,6}$")]
Tf = Annotated[Literal["15m", "1h", "1d"], Query()]

router = APIRouter(prefix="/market", tags=["market"], dependencies=[Depends(current_session)])


def _crypto(ctx: Ctx) -> dict[str, InstrumentRef]:
    with Session(ctx.db) as session:
        rows = session.scalars(
            select(Instrument).where(Instrument.asset_class == AssetClass.CRYPTO)
        )
        return {r.symbol: InstrumentRef(r.symbol, r.venue, r.asset_class) for r in rows}


def _source(ctx: Ctx, me: CurrentSession, pair: str) -> tuple[PublicCryptoData, InstrumentRef]:
    """The client and instrument for an allowed symbol within this session's polling budget."""
    ref = _crypto(ctx).get(pair.replace("-", "/"))
    if ref is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not a crypto instrument we track")
    if ctx.market is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "market data unavailable")
    if not ctx.market.allow(me.token_hash):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many market data requests")
    return ctx.market, ref


def _unavailable(exc: MarketDataUnavailableError) -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"market data unavailable: {exc}")


@router.get("/crypto", response_model=list[str])
def crypto_symbols(ctx: Ctx) -> list[str]:
    """The crypto instruments the screen can show, as ``BTC/USD``."""
    return sorted(_crypto(ctx))


@router.get("/crypto/{pair}/candles", response_model=list[CandleOut])
def candles(pair: Pair, ctx: Ctx, me: CurrentSession, tf: Tf = "15m") -> list[CandleOut]:
    """Oldest first: up to 300 candles (daily ones from our stored bars)."""
    source, ref = _source(ctx, me, pair)
    if tf == "1d":
        start = datetime(2000, 1, 1, tzinfo=UTC)
        store = SqlBarStore(ctx.db)
        store.list_instruments()  # the store reads by instrument id, which this loads
        bars = store.read_bars(ref, Timeframe.D1, start, ctx.clock.now())[-CANDLES:]
        return [
            CandleOut(at=b.ts, open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume)
            for b in bars
        ]
    try:
        rows = source.candles(ref.symbol, tf)
    except MarketDataUnavailableError as exc:
        raise _unavailable(exc) from exc
    return [
        CandleOut(at=c.at, open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume)
        for c in rows
    ]


@router.get("/crypto/{pair}/book", response_model=BookOut)
def book(pair: Pair, ctx: Ctx, me: CurrentSession) -> BookOut:
    """Top 20 levels each side, best first."""
    source, ref = _source(ctx, me, pair)
    try:
        b = source.book(ref.symbol)
    except MarketDataUnavailableError as exc:
        raise _unavailable(exc) from exc
    return BookOut(
        at=b.at,
        bids=[BookLevelOut(price=x.price, size=x.size) for x in b.bids],
        asks=[BookLevelOut(price=x.price, size=x.size) for x in b.asks],
    )


@router.get("/crypto/{pair}/trades", response_model=list[TradeTickOut])
def trades(pair: Pair, ctx: Ctx, me: CurrentSession) -> list[TradeTickOut]:
    """The latest 50 trades, newest first."""
    source, ref = _source(ctx, me, pair)
    try:
        ticks = source.trades(ref.symbol)
    except MarketDataUnavailableError as exc:
        raise _unavailable(exc) from exc
    return [TradeTickOut(at=t.at, price=t.price, size=t.size, side=t.side) for t in ticks]


__all__ = ["router"]
