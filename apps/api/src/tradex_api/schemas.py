"""Response models (spec 010). Money is ``Decimal`` everywhere and serializes as a string."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel


class PositionOut(BaseModel):
    bot_id: str
    symbol: str
    venue: str
    asset_class: str
    quantity: Decimal
    average_price: Decimal
    last_price: Decimal | None
    unrealized_pnl: Decimal | None
    stop: Decimal | None


class BreakersOut(BaseModel):
    killed: bool
    halted: bool
    reconciliation_halted: bool
    entries_enabled: bool


class PortfolioOut(BaseModel):
    mode: str
    as_of: datetime
    stale: bool  # the engine hasn't published for a while: it may be down
    cash: Decimal
    equity: Decimal
    trading_capital: Decimal
    exposure: Decimal
    pnl_today: Decimal
    pnl_total: Decimal  # realized (ledger) + unrealized; deposits excluded
    positions: list[PositionOut]
    breakers: BreakersOut
    pending_approvals: int


class OrderOut(BaseModel):
    client_order_id: str
    bot_id: str
    symbol: str
    venue: str
    asset_class: str
    side: str
    role: str
    order_type: str
    quantity: Decimal
    limit_price: Decimal
    stop_price: Decimal | None
    status: str
    filled_quantity: Decimal
    notional_filled: Decimal
    fees: Decimal
    detail: str
    created_at: datetime
    updated_at: datetime


class FillOut(BaseModel):
    fill_id: str
    client_order_id: str
    bot_id: str
    symbol: str
    side: str
    quantity: Decimal
    price: Decimal
    fee: Decimal
    at: datetime


class CommandOut(BaseModel):
    id: str
    kind: str
    status: str
    actor: str
    reauthenticated: bool
    payload: dict[str, Any]
    result: dict[str, Any] | None
    created_at: datetime
    finished_at: datetime | None
    replayed: bool = False


class BotOut(BaseModel):
    id: str
    strategy: str
    asset_class: str
    allocation: Decimal
    allocation_currency: str
    max_open_positions: int
    autonomy: int
    status: str
    crashed: str | None  # the supervisor's halt reason, if the bot crashed
    params: dict[str, Any]
    open_positions: int


class BotDetailOut(BotOut):
    positions: list[PositionOut]
    recent_orders: list[OrderOut]
    recent_commands: list[CommandOut]


class ResearchSummaryOut(BaseModel):
    report_id: str
    as_of: datetime
    verdict: str
    conviction: int
    thesis: str


class ProposalOut(BaseModel):
    id: str
    bot_id: str
    symbol: str
    venue: str
    asset_class: str
    quantity: Decimal
    entry_price: Decimal
    stop: Decimal | None
    reason: str
    status: str
    decided_by: str | None
    detail: str  # the risk gate's decision / why it finished
    created_at: datetime
    expires_at: datetime
    research: ResearchSummaryOut | None


class ReportOut(BaseModel):
    id: str
    symbol: str
    as_of: datetime
    model: str
    verdict: str
    conviction: int
    horizon_days: int
    entry_price: Decimal | None
    cost_usd: Decimal
    unverified_sources: int


class ReportDetailOut(ReportOut):
    report: dict[str, Any]  # the full validated report, with its sources


class ScorecardOut(BaseModel):
    as_of: datetime | None
    reports: int
    benchmark: str | None
    horizons: list[int]
    rows: list[dict[str, Any]]


class CapitalAccountOut(BaseModel):
    venue: str
    currency: str
    trading_capital: Decimal
    vault: Decimal
    paid_out: Decimal
    net_deposits: Decimal
    realized_pnl: Decimal  # returns excluding deposits


class CapitalOut(BaseModel):
    accounts: list[CapitalAccountOut]


class LedgerEntryOut(BaseModel):
    id: int
    group_id: str
    entry_type: str
    bucket: str
    venue: str
    amount: Decimal
    currency: str
    reference: str | None
    approved_by: str | None
    occurred_at: datetime | None


class TransferOut(BaseModel):
    id: int
    venue: str
    amount: Decimal
    currency: str
    detected_at: datetime
    note: str


class BotAnalyticsOut(BaseModel):
    bot_id: str
    trades: int
    wins: int
    win_rate: Decimal | None
    realized_pnl: Decimal
    fees: Decimal
    gross_profit: Decimal
    gross_loss: Decimal
    profit_factor: Decimal | None
    max_drawdown: Decimal  # peak-to-trough of cumulative realized P&L, in money


class AuditEntryOut(BaseModel):
    id: int
    occurred_at: datetime
    actor: str
    action: str
    payload: dict[str, Any]
    hash: str


class AuditVerifyOut(BaseModel):
    entries: int
    ok: bool
    broken_at: int | None


class HistoryPointOut(BaseModel):
    at: datetime
    equity: Decimal
    growth: Decimal  # first equity grown by the return excluding deposits
    benchmark: Decimal | None  # benchmark rebased to growth where it starts
    drawdown: Decimal  # fall of growth from its peak, 0..1


class HistorySummaryOut(BaseModel):
    start_equity: Decimal | None
    end_equity: Decimal | None
    return_ex_deposits: Decimal
    max_drawdown: Decimal
    current_drawdown: Decimal


class GoalProgressOut(BaseModel):
    elapsed_years: Decimal
    required_return_to_date: Decimal
    actual_return_to_date: Decimal
    on_track: bool
    target_value: Decimal
    equity: Decimal
    current_drawdown: Decimal
    max_drawdown: Decimal


class PortfolioHistoryOut(BaseModel):
    range: str
    benchmark_symbol: str
    points: list[HistoryPointOut]
    summary: HistorySummaryOut
    goal_progress: GoalProgressOut | None
