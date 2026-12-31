"""Response models (spec 010). Money is ``Decimal`` everywhere and serializes as a string."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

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
    stop_distance: Decimal | None = None  # (last - stop) / last: how far the price can fall
    opened_at: datetime | None = None  # when this holding started (None: before our records)
    report_id: str | None = None  # the latest research report on the symbol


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
    # Paper on the simulated broker: the dashboard may offer simulated deposits/withdrawals.
    # False on Alpaca paper (its cash is Alpaca's), in live mode, or when not published.
    simulated_transfers: bool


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
    fees: Decimal  # in cash
    fee_quantity: Decimal  # taken in the coin (spec 020)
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
    fee: Decimal  # in cash
    fee_quantity: Decimal  # taken in the coin (spec 020)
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


class LossLimitsOut(BaseModel):
    """How much a bot may lose, as fractions (spec 015)."""

    stop_loss: Decimal  # price drop from the entry
    risk_per_trade: Decimal  # of the allocation
    daily_loss: Decimal  # of the allocation
    max_loss: Decimal  # of the allocation, from its highest value


class BotLossesOut(BaseModel):
    """What a bot has lost against its limits, in money, as of the engine's last check."""

    today: Decimal
    today_limit: Decimal
    from_peak: Decimal
    from_peak_limit: Decimal
    halted: bool  # hit its maximum loss; needs a resume with a reason
    blocked: str | None  # why it can't open positions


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
    allocation_used: Decimal  # cost of the bot's open positions
    unrealized_pnl: Decimal | None  # None when it holds nothing (or a price is missing)
    realized_pnl: Decimal  # from its fills, average cost, net of fees
    limits: LossLimitsOut
    losses: BotLossesOut | None  # None until the engine has checked it


class TestTradeStepOut(BaseModel):
    at: datetime
    text: str
    ok: bool


class TestTradeOut(BaseModel):
    """The bot's current or last test trade (spec 016)."""

    symbol: str
    stage: Literal["approval", "buying", "protecting", "selling", "done", "failed", "stuck"]
    proposal_id: str
    started_at: datetime
    steps: list[TestTradeStepOut]


class MarketCheckOut(BaseModel):
    """What the bot's last "Run now" found (spec 016)."""

    at: datetime
    prices_to: datetime | None  # start of the newest daily bar it used
    checked: dict[str, str]  # symbol → what happened, in plain words


class BotDetailOut(BotOut):
    positions: list[PositionOut]
    recent_orders: list[OrderOut]
    recent_commands: list[CommandOut]
    test_trade: TestTradeOut | None
    last_check: MarketCheckOut | None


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
    totals: list[CapitalAccountOut]  # every venue added up, one row per currency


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


class BotHealthOut(BaseModel):
    """Is the bot behaving like its backtest (spec 012 D2)? A suggestion only."""

    bot_id: str
    strategy: str
    asset_class: str
    status: Literal["green", "yellow", "red", "unknown"]
    action: str
    reason: str
    days: int  # daily returns behind the status
    live_return: Decimal | None  # compounded over ``days``
    live_drawdown: Decimal | None
    z: Decimal | None  # standard deviations from the backtest's mean n-day return
    p2_5: Decimal | None
    p10: Decimal | None
    p50: Decimal | None
    p95_max_drawdown: Decimal | None
    backtest_ran_at: datetime | None


class ScoreOut(BaseModel):
    """0-100 (spec 017) and the points behind it."""

    total: int
    risk_return: Decimal  # of 40: profit for the risk taken
    drawdown: Decimal  # of 20: a small largest fall
    trade_quality: Decimal  # of 20: money won per 1 lost
    reliability: Decimal  # of 20: the chance that the profit isn't luck


class BotScoreOut(BaseModel):
    """A bot's score and what to do with its funds. Advice only: nothing applies it."""

    bot_id: str
    strategy: str
    asset_class: str
    score: ScoreOut | None  # None: not enough days or trades yet
    advice: Literal["raise", "keep", "reduce", "close", "too_early"]
    reason: str
    allocation: Decimal
    suggested_allocation: Decimal | None
    days: int
    trades: int
    realized_pnl: Decimal  # after fees
    total_return: Decimal | None  # compounded daily returns, open positions included
    max_drawdown: Decimal | None


class StrategyScoreOut(BaseModel):
    """A strategy rated by the lower of its backtest and live scores."""

    strategy: str
    rating: Literal["good", "fair", "poor", "unrated"]
    score: int | None
    backtest: ScoreOut | None
    backtest_ran_at: datetime | None
    live: ScoreOut | None
    bots: int  # bots that ever used it, deleted ones included
    trades: int
    realized_pnl: Decimal


class ScoresOut(BaseModel):
    bots: list[BotScoreOut]  # best first; without a score last
    strategies: list[StrategyScoreOut]


class JournalTradeOut(BaseModel):
    """One closed trade (one exit order) and why it was opened and closed (spec 019)."""

    bot_id: str
    strategy: str | None
    symbol: str
    result: Literal["won", "lost", "even"]
    opened_at: datetime | None
    closed_at: datetime
    quantity: Decimal
    average_cost: Decimal
    exit_price: Decimal
    pnl: Decimal  # after fees
    pnl_pct: Decimal | None  # of what the position cost
    r_multiple: Decimal | None  # P&L over the loss planned at the stop: -1 = the full stop
    hold_hours: Decimal | None
    entry_reason: str | None  # None: opened before the journal existed
    exit_reason: str
    params: dict[str, Any]
    regime: str | None
    facts: dict[str, float | None]  # market conditions at the buy decision


class MissedTradeOut(BaseModel):
    """A buy the strategy wanted that never became a position."""

    at: datetime
    bot_id: str
    strategy: str
    symbol: str
    price: Decimal
    reason: str
    outcome: str
    detail: str
    params: dict[str, Any]
    regime: str
    facts: dict[str, float | None]


class FactComparisonOut(BaseModel):
    fact: str
    won: float  # average over winning trades
    lost: float


class JournalOut(BaseModel):
    won: int
    lost: int
    even: int
    pnl: Decimal
    missed_total: int
    trades: list[JournalTradeOut]  # newest first
    missed: list[MissedTradeOut]  # newest first
    comparison: list[FactComparisonOut]  # empty until there are enough wins and losses
    comparison_needs: int  # wins and losses needed, each


class MarketHealthOut(BaseModel):
    asset_class: str
    status: Literal["green", "yellow", "red", "unknown"]  # the worst known status of its bots
    bots: int


class PortfolioHealthOut(BaseModel):
    as_of: datetime | None  # when the engine last published its state
    bots: list[BotHealthOut]
    markets: list[MarketHealthOut]
    current_drawdown: Decimal | None  # fall of equity from its peak, 0..1
    cut_drawdown: Decimal | None  # your limits, from the engine's risk profile
    kill_drawdown: Decimal | None
    daily_pnl: Decimal | None  # equity now minus at the start of the day
    daily_loss_limit: Decimal | None  # in money: daily loss fraction x day-start equity


class BacktestSummaryOut(BaseModel):
    strategy: str
    ran_at: datetime
    risk_level: str | None
    sizing: str
    start: datetime
    end: datetime
    folds: int
    metrics: dict[str, Decimal | None]  # fractions and ratios to 6 places; None if not finite


class EquityPointOut(BaseModel):
    at: datetime
    equity: Decimal


class FoldOut(BaseModel):
    index: int
    train_start: datetime
    train_end: datetime
    test_start: datetime
    test_end: datetime
    params: dict[str, Any]
    train_score: Decimal | None
    test: dict[str, Decimal | None]


class ParamCountOut(BaseModel):
    value: Any
    count: int


class BacktestOut(BacktestSummaryOut):
    objective: str
    in_sample_score: Decimal | None
    out_of_sample_score: Decimal | None
    equity: list[EquityPointOut]
    fold_results: list[FoldOut]
    param_stability: dict[str, list[ParamCountOut]]


class TradeStatsOut(BaseModel):
    trades: int
    wins: int
    losses: int
    win_rate: Decimal | None
    realized_pnl: Decimal
    gross_profit: Decimal
    gross_loss: Decimal
    profit_factor: Decimal | None  # None without a losing trade
    average_win: Decimal | None
    average_loss: Decimal | None
    expectancy: Decimal | None
    average_hold_hours: Decimal | None
    fees: Decimal
    costs_share: Decimal | None  # fees / P&L before fees
    slippage_bps: Decimal | None  # fill vs limit, positive = worse
    slippage_fills: int


class ReturnStatsOut(BaseModel):
    days: int
    total_return: Decimal | None
    volatility: Decimal | None
    sharpe: Decimal | None
    max_drawdown: Decimal | None


class SliceOut(BaseModel):
    key: str
    pnl: Decimal
    trades: int


class ExposureOut(BaseModel):
    market: str
    value: Decimal
    share: Decimal | None


class MonthReturnOut(BaseModel):
    month: str  # YYYY-MM
    ret: Decimal


class DayValueOut(BaseModel):
    day: date
    value: Decimal


class CorrelationOut(BaseModel):
    bots: list[str]
    matrix: list[list[Decimal | None]]


class AnalyticsOut(BaseModel):
    """Performance analytics (spec 012 D4), filtered by bot, market and range."""

    range: str
    bot: str | None
    market: str | None
    trades: TradeStatsOut
    returns: ReturnStatsOut  # from the bots' daily marks
    by_bot: list[SliceOut]
    by_strategy: list[SliceOut]
    by_symbol: list[SliceOut]
    by_market: list[SliceOut]
    monthly: list[MonthReturnOut]
    rolling_sharpe: list[DayValueOut]  # trailing 30 days
    exposure: list[ExposureOut]  # open positions now
    correlation: CorrelationOut | None  # needs two bots with 20 shared days


class CandleOut(BaseModel):
    at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


class BookLevelOut(BaseModel):
    price: Decimal
    size: Decimal


class BookOut(BaseModel):
    at: datetime | None
    bids: list[BookLevelOut]  # best first
    asks: list[BookLevelOut]  # best first


class TradeTickOut(BaseModel):
    at: datetime
    price: Decimal
    size: Decimal
    side: str | None  # taker side
