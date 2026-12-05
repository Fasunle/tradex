"""Capital book for one venue: trading capital, vault and paid out (doc 09 §2).

Sensitive actions (raising trading capital from the vault) need an ``Approval``; the API on
Day 10 creates one only after you re-authenticate. Lowering the cap or locking more is always
allowed instantly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from tradex_capital.ledger import Account, Ledger, LedgerError, MovementGroup, MovementKind, Posting
from tradex_capital.sweeps import SweepPlan, SweepRules, plan_after_trade
from tradex_core.money import Money


class ApprovalRequiredError(PermissionError):
    """A sensitive action was attempted without a valid approval."""


@dataclass(frozen=True, slots=True)
class Approval:
    approver: str
    reauthenticated: bool

    def check(self) -> str:
        if not self.approver.strip() or not self.reauthenticated:
            raise ApprovalRequiredError("re-authenticated approval required")
        return self.approver.strip()


@dataclass(frozen=True, slots=True)
class Balances:
    trading: Money
    vault: Money
    paid_out: Money


@dataclass(frozen=True, slots=True)
class WithdrawalResult:
    group: MovementGroup
    from_vault: Money
    from_trading: Money

    @property
    def alert(self) -> bool:
        """The withdrawal was bigger than the vault: trading capital was lowered to match."""
        return self.from_trading.is_positive()


@dataclass(frozen=True, slots=True)
class TradeBooking:
    pnl_group: MovementGroup | None
    sweeps: SweepPlan
    sweep_group: MovementGroup | None


def _positive(amount: Decimal, what: str) -> Decimal:
    if not (amount.is_finite() and amount > 0):
        raise LedgerError(f"{what} must be a positive amount")
    return amount


class CapitalBook:
    """All movements for one venue in one currency, plus the sweep state."""

    def __init__(
        self,
        venue: str,
        currency: str,
        rules: SweepRules | None = None,
        ledger: Ledger | None = None,
    ) -> None:
        self.venue = venue
        self.currency = currency.upper()
        self.rules = rules or SweepRules()
        self.ledger = ledger or Ledger()
        self._cumulative = Decimal(0)  # realized P&L so far
        self._realized_peak = Decimal(0)  # high-water mark of cumulative realized P&L
        self._trading_peak = Decimal(0)

    # -- reading -----------------------------------------------------------------------------
    def _bal(self, account: Account) -> Money:
        return self.ledger.balance(self.venue, account, self.currency)

    def balances(self) -> Balances:
        return Balances(
            self._bal(Account.TRADING), self._bal(Account.VAULT), self._bal(Account.PAID_OUT)
        )

    @property
    def trading_capital(self) -> Decimal:
        return self._bal(Account.TRADING).amount

    @property
    def cumulative_realized(self) -> Decimal:
        return self._cumulative

    # -- movements ---------------------------------------------------------------------------
    def _money(self, amount: Decimal) -> Money:
        return Money(amount, self.currency)

    def _move(
        self,
        kind: MovementKind,
        at: datetime,
        legs: list[tuple[Account, Decimal]],
        memo: str = "",
        approved_by: str | None = None,
    ) -> MovementGroup:
        group = self.ledger.post(
            kind,
            self.venue,
            at,
            [Posting(acc, self._money(amt)) for acc, amt in legs],
            memo=memo,
            approved_by=approved_by,
        )
        self._trading_peak = max(self._trading_peak, self.trading_capital)
        return group

    def deposit(self, amount: Decimal, at: datetime, memo: str = "") -> MovementGroup:
        """New money lands in the vault (doc 09 §5): it isn't tradable until you approve it."""
        amt = _positive(amount, "deposit")
        return self._move(
            MovementKind.DEPOSIT, at, [(Account.EXTERNAL, -amt), (Account.VAULT, amt)], memo
        )

    def approve_to_trading(
        self, amount: Decimal, at: datetime, approval: Approval
    ) -> MovementGroup:
        """Vault → trading capital. Sensitive: raises the cap."""
        who = approval.check()
        amt = _positive(amount, "amount")
        return self._move(
            MovementKind.APPROVE_TO_TRADING,
            at,
            [(Account.VAULT, -amt), (Account.TRADING, amt)],
            approved_by=who,
        )

    def lock(self, amount: Decimal, at: datetime, memo: str = "") -> MovementGroup:
        """Trading capital → vault. Always allowed (lowers the cap)."""
        amt = _positive(amount, "amount")
        return self._move(
            MovementKind.LOCK, at, [(Account.TRADING, -amt), (Account.VAULT, amt)], memo
        )

    def withdrawal(self, amount: Decimal, at: datetime, memo: str = "") -> WithdrawalResult:
        """A withdrawal detected at the broker. Taken from the vault first; any excess lowers
        trading capital and raises an alert (the bot never assumes money that isn't there).

        Raises:
            LedgerError: if the withdrawal exceeds vault + trading capital (reconciliation
                problem: the caller halts trading and alerts).
        """
        amt = _positive(amount, "withdrawal")
        vault = self._bal(Account.VAULT).amount
        from_vault = min(vault, amt)
        from_trading = amt - from_vault
        legs = [(Account.PAID_OUT, amt)]
        if from_vault > 0:
            legs.append((Account.VAULT, -from_vault))
        if from_trading > 0:
            legs.append((Account.TRADING, -from_trading))
        group = self._move(MovementKind.WITHDRAWAL, at, legs, memo)
        return WithdrawalResult(group, self._money(from_vault), self._money(from_trading))

    def record_trade(self, pnl: Decimal, at: datetime, memo: str = "") -> TradeBooking:
        """Book one closed trade's realized P&L, then apply the sweep rules."""
        if not pnl.is_finite():
            raise LedgerError("pnl must be finite")
        pnl_group = None
        if pnl != 0:
            pnl_group = self._move(
                MovementKind.REALIZED_PNL,
                at,
                [(Account.MARKET, -pnl), (Account.TRADING, pnl)],
                memo,
            )
        before = self._cumulative
        plan = plan_after_trade(
            self.rules,
            pnl=pnl,
            cumulative_before=before,
            realized_peak=self._realized_peak,
            trading_after_pnl=self.trading_capital,
            trading_peak=self._trading_peak,
        )
        self._cumulative = before + pnl
        self._realized_peak = max(self._realized_peak, self._cumulative)
        sweep_group = None
        if plan.total > 0:
            sweep_group = self._move(
                MovementKind.SWEEP,
                at,
                [(Account.TRADING, -plan.total), (Account.VAULT, plan.total)],
                f"lock {plan.lock}, ceiling {plan.ceiling}, shrink {plan.shrink}",
            )
        return TradeBooking(pnl_group, plan, sweep_group)
