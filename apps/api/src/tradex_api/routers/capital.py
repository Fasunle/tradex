"""Capital: balances, ledger, transfers (read) and cap raise / vault unlock / lock / simulated
transfers (commands, spec 010, doc 09).

Raising the cap and unlocking the vault need re-authentication; the engine applies them through
``CapitalBook`` with ``Approval(reauthenticated=True)``. Locking money away never does.
Simulated deposits and withdrawals exist in paper mode only.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from tradex_api import exports, queries
from tradex_api.auth.deps import Ctx, current_session, require_reauth
from tradex_api.commands import Submit
from tradex_api.routers.common import ACCEPTED, Amount, Before, Limit
from tradex_api.schemas import CapitalOut, CommandOut, LedgerEntryOut, TransferOut
from tradex_api.trades import closed_trades
from tradex_db.commands import CommandKind
from tradex_db.models import LedgerBucket, LedgerEntryType

EntryType = Annotated[LedgerEntryType | None, Query()]
Bucket = Annotated[LedgerBucket | None, Query()]

router = APIRouter(prefix="/capital", tags=["capital"], dependencies=[Depends(current_session)])


class AmountIn(BaseModel):
    amount: Amount
    memo: str = Field(default="", max_length=200)


@router.get("", response_model=CapitalOut)
def capital(ctx: Ctx) -> CapitalOut:
    """Trading capital, vault, paid out and returns excluding deposits, per venue and in total."""
    accounts = queries.capital(ctx.db)
    return CapitalOut(accounts=accounts, totals=queries.capital_totals(accounts))


@router.get("/ledger", response_model=list[LedgerEntryOut])
def ledger(
    ctx: Ctx,
    before: Before = None,
    entry_type: EntryType = None,
    bucket: Bucket = None,
    limit: Limit = 100,
) -> list[LedgerEntryOut]:
    """Newest first; filter by kind and bucket (e.g. ``entry_type=sweep&bucket=vault``)."""
    return queries.ledger(
        ctx.db,
        before=before,
        entry_type=entry_type.value if entry_type else None,
        bucket=bucket.value if bucket else None,
        limit=limit,
    )


@router.get("/export.csv", response_class=Response)
def export_csv(ctx: Ctx, kind: Literal["transfers", "ledger", "realized"]) -> Response:
    """Every transfer, ledger entry or closed trade as CSV, for your records (not tax advice)."""
    if kind == "transfers":
        body = exports.transfers_csv(queries.transfers(ctx.db, limit=None))
    elif kind == "ledger":
        body = exports.ledger_csv(queries.ledger(ctx.db, limit=None))
    else:
        trades = closed_trades(queries.all_fills(ctx.db), queries.trading_rules(ctx.db))
        body = exports.realized_csv(trades)
    name = f"tradex-{kind}-{ctx.clock.now().date().isoformat()}.csv"
    return Response(
        body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/transfers", response_model=list[TransferOut])
def transfers(ctx: Ctx, limit: Limit = 100) -> list[TransferOut]:
    return queries.transfers(ctx.db, limit=limit)


def _to_trading(body: AmountIn, submit: Submit, why: str) -> CommandOut:
    payload = {"amount": str(body.amount), "reason": why, "memo": body.memo}
    return submit(CommandKind.MOVE_TO_TRADING, payload)


@router.post("/cap-raise", status_code=ACCEPTED, dependencies=[Depends(require_reauth)])
def cap_raise(body: AmountIn, submit: Submit) -> CommandOut:
    """Raise trading capital from the vault (re-authentication required)."""
    return _to_trading(body, submit, "cap_raise")


@router.post("/vault-unlock", status_code=ACCEPTED, dependencies=[Depends(require_reauth)])
def vault_unlock(body: AmountIn, submit: Submit) -> CommandOut:
    """Unlock vault money (swept profits, approved deposits) into trading capital."""
    return _to_trading(body, submit, "vault_unlock")


@router.post("/lock", status_code=ACCEPTED)
def lock(body: AmountIn, submit: Submit) -> CommandOut:
    """Lower trading capital by moving money to the vault (reduces risk, no re-auth)."""
    return submit(CommandKind.LOCK_TO_VAULT, {"amount": str(body.amount), "memo": body.memo})


def _simulated(ctx: Ctx, submit: Submit, amount: str) -> CommandOut:
    if ctx.settings.is_live:
        raise HTTPException(status.HTTP_409_CONFLICT, "simulated transfers are paper-only")
    return submit(CommandKind.SIMULATED_TRANSFER, {"amount": amount})


@router.post("/simulated-deposit", status_code=ACCEPTED)
def simulated_deposit(body: AmountIn, ctx: Ctx, submit: Submit) -> CommandOut:
    """Paper only: add cash to the simulated broker (booked to the vault, like a real deposit)."""
    return _simulated(ctx, submit, str(body.amount))


@router.post("/simulated-withdrawal", status_code=ACCEPTED)
def simulated_withdrawal(body: AmountIn, ctx: Ctx, submit: Submit) -> CommandOut:
    """Paper only: take cash out of the simulated broker."""
    return _simulated(ctx, submit, str(-body.amount))


__all__ = ["router"]
