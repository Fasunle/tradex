"""Bots: list/detail (read) and create/update/pause/resume/flatten (commands, spec 010).

Raising autonomy, an allocation or a loss limit (or creating a bot with one) needs
re-authentication. The API asks before queuing, comparing with the stored bot (an unknown bot
counts as a raise), so the dashboard can show its code prompt; the engine checks again against its
current values.
Pausing, flattening and deleting never need it: they only reduce risk. Deleting (spec 013)
is refused by the engine unless the bot is stopped and holds nothing.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from tradex_api import queries
from tradex_api.auth.deps import REAUTH_REQUIRED, Ctx, current_session
from tradex_api.commands import Submit, Submitter
from tradex_api.routers.common import ACCEPTED, BOT_ID_PATTERN, BotIdPath
from tradex_api.routers.portfolio import STATE_KEY
from tradex_api.schemas import BotDetailOut, BotOut, CommandOut, MarketCheckOut, TestTradeOut
from tradex_db.commands import Command, CommandKind, CommandStatus
from tradex_db.models import Bot
from tradex_db.paper_test import SNAPSHOT_KEY
from tradex_risk.limits import LOSS_CEILINGS, LossLimits

MAX_PARAMS_JSON = 4_000
DEFAULT_LIMITS = LossLimits()
RECENT = 10
# Fixed paths under /bots/ (API) and /bots/new (dashboard): a bot with one of these names would be
# unreachable there.
RESERVED_NAMES = frozenset({"strategies", "new"})

router = APIRouter(prefix="/bots", tags=["bots"], dependencies=[Depends(current_session)])

Allocation = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


def _bounded_params(params: dict[str, Any] | None) -> None:
    if params is not None and len(json.dumps(params, default=str)) > MAX_PARAMS_JSON:
        raise ValueError(f"params must be at most {MAX_PARAMS_JSON} characters of JSON")


def _limit(name: str) -> Any:
    """A fraction above 0 and at most the hard ceiling."""
    return Field(gt=0, le=LOSS_CEILINGS[name])


class LossLimitsIn(BaseModel):
    """How much the bot may lose, as fractions (0.01 = 1%). Always all four."""

    stop_loss: Decimal = _limit("stop_loss")
    risk_per_trade: Decimal = _limit("risk_per_trade")
    daily_loss: Decimal = _limit("daily_loss")
    max_loss: Decimal = _limit("max_loss")

    def value(self) -> LossLimits:
        return LossLimits(**self.model_dump())


class BotCreateIn(BaseModel):
    name: str = Field(pattern=BOT_ID_PATTERN)
    strategy: str = Field(min_length=1, max_length=64)
    asset_class: Literal["equity", "crypto"]  # FX arrives in week 3
    allocation: Allocation
    max_positions: int = Field(default=5, ge=1, le=25)
    params: dict[str, Any] = Field(default_factory=dict)
    limits: LossLimitsIn = Field(default_factory=lambda: LossLimitsIn(**asdict(DEFAULT_LIMITS)))

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.name.lower() in RESERVED_NAMES:
            raise ValueError(f"{self.name!r} is a reserved name")
        _bounded_params(self.params)
        return self


class BotPatchIn(BaseModel):
    """Exactly one change per request (one command, one idempotency key)."""

    params: dict[str, Any] | None = None
    autonomy: int | None = Field(default=None, ge=0, le=2)
    allocation: Allocation | None = None
    limits: LossLimitsIn | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        changes = (self.params, self.autonomy, self.allocation, self.limits)
        if sum(v is not None for v in changes) != 1:
            raise ValueError("send exactly one of params, autonomy, allocation or limits")
        _bounded_params(self.params)
        return self


class ResumeIn(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


@router.get("", response_model=list[BotOut])
def list_bots(ctx: Ctx) -> list[BotOut]:
    return queries.bots(ctx.db, ctx.snapshots.get(STATE_KEY))


@router.get("/strategies", response_model=list[str])
def list_strategies(ctx: Ctx) -> list[str]:
    """Strategies the engine can run, as it last published them (empty before it starts)."""
    state = ctx.snapshots.get(STATE_KEY)
    return [str(s) for s in (state.payload.get("strategies", []) if state else [])]


@router.get("/{bot_id}", response_model=BotDetailOut)
def get_bot(bot_id: BotIdPath, ctx: Ctx) -> BotDetailOut:
    try:
        base, held = queries.bot(ctx.db, ctx.snapshots.get(STATE_KEY), bot_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown bot") from exc
    now = ctx.clock.now()
    commands = [c for c in ctx.commands.recent(200) if c.payload.get("bot_id") == bot_id]
    test = ctx.snapshots.get(SNAPSHOT_KEY)
    return BotDetailOut(
        **base.model_dump(),
        positions=held,
        recent_orders=queries.orders(ctx.db, bot_id=bot_id, limit=RECENT),
        recent_commands=[queries.command_out(c, now) for c in commands[:RECENT]],
        test_trade=(
            TestTradeOut.model_validate(test.payload)
            if test is not None and test.payload["bot_id"] == bot_id
            else None
        ),
        last_check=_last_check(commands),
    )


def _last_check(newest_first: Sequence[Command]) -> MarketCheckOut | None:
    for c in newest_first:
        done = c.kind is CommandKind.RUN_BOT and c.status is CommandStatus.DONE
        if done and c.result is not None and c.finished_at is not None:
            return MarketCheckOut.model_validate({**c.result, "at": c.finished_at})
    return None


def _reauth_for_raise(submit: Submitter, raises_risk: bool) -> None:
    """Ask for a code *before* queuing a risk raise, so the dashboard can show its prompt (it
    only reacts to this answer). The engine re-checks the same rule against current values."""
    if raises_risk and not submit.reauthenticated:
        raise HTTPException(status.HTTP_403_FORBIDDEN, REAUTH_REQUIRED)


def _stored(submit: Submitter, bot_id: str) -> Bot | None:
    with Session(submit.ctx.db) as session:
        return session.scalars(select(Bot).where(Bot.name == bot_id)).first()


def _limits_of(row: Bot) -> LossLimits:
    return LossLimits(**{name: getattr(row, name) for name in LOSS_CEILINGS})


@router.post("", status_code=ACCEPTED)
def create_bot(body: BotCreateIn, submit: Submit) -> CommandOut:
    """Create a bot: paused, autonomy L1. A non-zero allocation, or a loss limit above
    its default, needs re-authentication."""
    looser = body.limits.value().looser_than(DEFAULT_LIMITS)
    _reauth_for_raise(submit, body.allocation > 0 or looser)
    return submit(CommandKind.CREATE_BOT, body.model_dump(mode="json"))


@router.patch("/{bot_id}", status_code=ACCEPTED)
def update_bot(bot_id: BotIdPath, body: BotPatchIn, submit: Submit) -> CommandOut:
    """Change params, autonomy, allocation or loss limits. Anything that raises risk needs
    re-authentication."""
    payload: dict[str, Any] = {"bot_id": bot_id}
    if body.params is not None:
        payload["params"] = body.params
        return submit(CommandKind.UPDATE_BOT_PARAMS, payload)
    row = _stored(submit, bot_id)  # an unknown bot counts as a raise (fail closed)
    if body.autonomy is not None:
        _reauth_for_raise(submit, row is None or body.autonomy > row.autonomy_level)
        payload["level"] = body.autonomy
        return submit(CommandKind.SET_AUTONOMY, payload)
    if body.limits is not None:
        limits = body.limits.value()
        _reauth_for_raise(submit, row is None or limits.looser_than(_limits_of(row)))
        payload["limits"] = {k: str(v) for k, v in body.limits.model_dump().items()}
        return submit(CommandKind.SET_LOSS_LIMITS, payload)
    _reauth_for_raise(submit, row is None or (body.allocation or 0) > row.allocation)
    payload["allocation"] = str(body.allocation)
    return submit(CommandKind.SET_ALLOCATION, payload)


@router.post("/{bot_id}/pause", status_code=ACCEPTED)
def pause_bot(bot_id: BotIdPath, submit: Submit) -> CommandOut:
    """Pause a bot: no new entries; open positions keep their stops."""
    return submit(CommandKind.PAUSE_BOT, {"bot_id": bot_id})


@router.post("/{bot_id}/run", status_code=ACCEPTED)
def run_bot(bot_id: BotIdPath, submit: Submit) -> CommandOut:
    """Run the bot's normal market check now. The result says why it did or didn't trade."""
    return submit(CommandKind.RUN_BOT, {"bot_id": bot_id})


@router.post("/{bot_id}/test-trade", status_code=ACCEPTED)
def start_test_trade(bot_id: BotIdPath, submit: Submit) -> CommandOut:
    """Start a small test trade (paper money only): it waits for your approval, buys, checks the
    stop loss and sells. Its progress is ``test_trade`` on the bot."""
    return submit(CommandKind.TEST_TRADE, {"bot_id": bot_id})


@router.post("/{bot_id}/flatten", status_code=ACCEPTED)
def flatten_bot(bot_id: BotIdPath, submit: Submit) -> CommandOut:
    """Pause a bot, cancel its working orders and exit its positions."""
    return submit(CommandKind.FLATTEN_BOT, {"bot_id": bot_id})


@router.delete("/{bot_id}", status_code=ACCEPTED)
def delete_bot(bot_id: BotIdPath, submit: Submit) -> CommandOut:
    """Delete a paused or halted bot with no position, working order or pending proposal.
    It's archived (hidden, name kept for its history) or, if it never did anything, removed."""
    return submit(CommandKind.DELETE_BOT, {"bot_id": bot_id})


@router.post("/{bot_id}/resume", status_code=ACCEPTED)
def resume_bot(bot_id: BotIdPath, submit: Submit, body: ResumeIn | None = None) -> CommandOut:
    """Resume a paused or crashed bot. One halted by its maximum loss needs a reason."""
    payload: dict[str, Any] = {"bot_id": bot_id}
    if body is not None and body.reason:
        payload["reason"] = body.reason
    return submit(CommandKind.RESUME_BOT, payload)


__all__ = ["router"]
