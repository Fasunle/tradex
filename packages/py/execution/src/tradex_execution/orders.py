"""Building orders from risk decisions: deterministic IDs, price bands, risk-reducing rounding."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from decimal import Decimal

from tradex_core.market import AssetClass, InstrumentRef, InstrumentSpec
from tradex_core.money import (
    PositionSide,
    round_down_to_step,
    round_limit_price,
    round_stop_price,
)
from tradex_execution.model import OrderRequest, OrderRole, OrderType, Side
from tradex_risk.model import Decision

PRICE_BANDS = {AssetClass.EQUITY: Decimal("0.005"), AssetClass.CRYPTO: Decimal("0.01")}
# Alpaca is known to refuse crypto orders under $10, but doesn't document it. So this never stops a
# first try: it only decides what to do once such an order has been refused.
SMALL_ORDER = Decimal(10)
MAX_ID_LEN = 48  # Alpaca allows 128; short IDs keep logs readable
BRACKET_SUFFIX = "-sl"


class OrderBuildError(ValueError):
    """The decision can't become a valid order (not approved, no reservation, below lot, ...)."""


def client_order_id(*parts: str) -> str:
    """Same inputs, same ID, on every retry and every restart: the broker deduplicates on it."""
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return f"tx-{digest[: MAX_ID_LEN - 3]}"


def bracket_leg_id(entry_client_order_id: str) -> str:
    """Client id we ask the venue to give the bracket's stop leg (so its fills map to us)."""
    return entry_client_order_id + BRACKET_SUFFIX


def protective_stop_id(entry_client_order_id: str, filled: Decimal) -> str:
    """Client id of the stop the OMS places for an entry's filled quantity."""
    return client_order_id(entry_client_order_id, "stop", str(filled))


def band(ref: InstrumentRef, override: Decimal | None = None) -> Decimal:
    return override if override is not None else PRICE_BANDS[ref.asset_class]


def tradable(
    quantity: Decimal, ref: InstrumentRef, specs: Mapping[InstrumentRef, InstrumentSpec]
) -> bool:
    """False for nothing, and for a remainder too small for the venue to trade. Without trading
    rules any quantity counts, so it's never forgotten."""
    spec = specs.get(ref)
    return (quantity if spec is None else spec.sellable(quantity)) > 0


def is_small(request: OrderRequest) -> bool:
    """A sell of a coin so small that the venue may refuse it for its size alone."""
    return (
        request.side is Side.SELL
        and request.ref.asset_class is AssetClass.CRYPTO
        and request.quantity * request.limit_price < SMALL_ORDER
    )


def build_entry(
    decision: Decision,
    *,
    bot_id: str,
    spec: InstrumentSpec,
    last_price: Decimal,
    price_band: Decimal | None = None,
) -> OrderRequest:
    """A buy limit at most ``band`` above the last price, with the decision's stop attached."""
    if not decision.approved or decision.reservation_id is None:
        raise OrderBuildError("only approved decisions with a reservation become orders")
    quantity = round_down_to_step(decision.quantity, spec.lot_step)
    if quantity <= 0:
        raise OrderBuildError("quantity rounds to zero")
    limit = round_limit_price(
        last_price * (1 + band(spec.ref, price_band)), spec.tick_size, PositionSide.LONG
    )
    stop = None
    if decision.stop is not None:
        stop = round_stop_price(decision.stop, spec.tick_size, PositionSide.LONG)
        if stop >= limit:
            raise OrderBuildError(f"stop {stop} is not below the limit {limit}")
    return OrderRequest(
        client_order_id=client_order_id(bot_id, str(spec.ref), "entry", decision.reservation_id),
        bot_id=bot_id,
        ref=spec.ref,
        side=Side.BUY,
        role=OrderRole.ENTRY,
        order_type=OrderType.LIMIT,
        quantity=quantity,
        limit_price=limit,
        attach_stop=stop,
        reservation_id=decision.reservation_id,
    )


def build_exit(
    *,
    bot_id: str,
    spec: InstrumentSpec,
    quantity: Decimal,
    held: Decimal,
    last_price: Decimal,
    key: str,
    price_band: Decimal | None = None,
) -> OrderRequest:
    """A sell limit at most ``band`` below the last price. Never more than is held."""
    qty = round_down_to_step(min(quantity, held), spec.lot_step)
    if qty <= 0:
        raise OrderBuildError("nothing to sell")
    # Exits favour getting out: the band caps slippage, rounding never sells for less.
    limit = round_limit_price(
        last_price * (1 - band(spec.ref, price_band)), spec.tick_size, PositionSide.SHORT
    )
    return OrderRequest(
        client_order_id=client_order_id(bot_id, str(spec.ref), "exit", key),
        bot_id=bot_id,
        ref=spec.ref,
        side=Side.SELL,
        role=OrderRole.EXIT,
        order_type=OrderType.LIMIT,
        quantity=qty,
        limit_price=limit,
    )


def build_protective_stop(
    entry: OrderRequest, *, filled: Decimal, spec: InstrumentSpec, price_band: Decimal | None = None
) -> OrderRequest:
    """Stop-limit sell for the filled part of an entry (venues without bracket orders)."""
    if entry.attach_stop is None:
        raise OrderBuildError("entry has no stop")
    cid = protective_stop_id(entry.client_order_id, filled)
    limit = _stop_limit(spec, entry.attach_stop, price_band)
    return _stop_order(cid, entry.bot_id, spec.ref, filled, (entry.attach_stop, limit))


def build_replacement_stop(
    *, bot_id: str, spec: InstrumentSpec, quantity: Decimal, stop: Decimal, key: str
) -> OrderRequest:
    """A new stop-limit sell for a position whose stop lapsed or was cancelled, at the same
    level (rounded up to the tick, never down)."""
    qty = round_down_to_step(quantity, spec.lot_step)
    if qty <= 0:
        raise OrderBuildError("nothing to protect")
    level = round_stop_price(stop, spec.tick_size, PositionSide.LONG)
    cid = client_order_id(bot_id, str(spec.ref), "restop", key)
    return _stop_order(cid, bot_id, spec.ref, qty, (level, _stop_limit(spec, level)))


def _stop_limit(spec: InstrumentSpec, stop: Decimal, price_band: Decimal | None = None) -> Decimal:
    return round_down_to_step(stop * (1 - band(spec.ref, price_band)), spec.tick_size)


def _stop_order(
    cid: str,
    bot_id: str,
    ref: InstrumentRef,
    quantity: Decimal,
    levels: tuple[Decimal, Decimal],  # (trigger, limit)
) -> OrderRequest:
    return OrderRequest(
        client_order_id=cid,
        bot_id=bot_id,
        ref=ref,
        side=Side.SELL,
        role=OrderRole.STOP,
        order_type=OrderType.STOP_LIMIT,
        quantity=quantity,
        limit_price=levels[1],
        stop_price=levels[0],
    )
