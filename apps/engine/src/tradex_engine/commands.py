"""``CommandProcessor``: runs the API's commands inside the engine (spec 010).

The API only inserts rows into ``engine_commands``. This is the one place they become actions,
through the same code paths as everything else: the approval queue, the risk gate, the OMS and
the capital book. Defence in depth: commands that raise risk are refused here too unless the
API marked them re-authenticated, even though the API already checked.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from tradex_capital.book import Approval, ApprovalRequiredError
from tradex_capital.ledger import LedgerError
from tradex_core.market import AssetClass, InstrumentRef
from tradex_db.audit_store import SqlAuditLog
from tradex_db.commands import ALWAYS_SENSITIVE, Command, CommandKind, CommandStatus
from tradex_db.models import Bot as BotRow
from tradex_db.models import BotStatus
from tradex_db.paper_test import TEST_BOT
from tradex_engine.orchestration_store import (
    bot_has_history,
    bot_row,
    insert_bot,
    remove_bot_row,
    update_bot,
)
from tradex_execution.orders import OrderBuildError, build_exit, tradable
from tradex_execution.positions import open_positions
from tradex_execution.simulated import SimulatedBroker
from tradex_orchestrator.snapshot import holdings
from tradex_quant.strategies import REGISTRY
from tradex_risk.bots import Bot, BotConfigError
from tradex_risk.limits import LOSS_CEILINGS, LossLimits

if TYPE_CHECKING:
    from tradex_engine.runtime import Runtime

log = logging.getLogger("tradex.commands")

MAX_AUTONOMY = 2  # L3 is out of scope (spec 009)
_BOT_ASSET_CLASSES = {c.value: c for c in (AssetClass.EQUITY, AssetClass.CRYPTO)}  # v1 venues
DEFAULT_RESUME_REASON = "resumed from the dashboard"


class CommandError(ValueError):
    """The command can't run as asked; the message is shown to you."""


def _decimal(payload: Mapping[str, Any], key: str) -> Decimal:
    try:
        value = Decimal(str(payload[key]))
    except (KeyError, InvalidOperation) as exc:
        raise CommandError(f"{key} must be a decimal amount") from exc
    if not value.is_finite():
        raise CommandError(f"{key} must be finite")
    return value


def _loss_limits(given: Mapping[str, Any], base: LossLimits) -> LossLimits:
    """``base`` with the given limits replaced; the ceilings are checked by ``LossLimits``."""
    unknown = set(given) - set(LOSS_CEILINGS)
    if unknown:
        raise CommandError(f"unknown limits: {', '.join(sorted(unknown))}")
    return replace(base, **{name: _decimal(given, name) for name in given})


def _text(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CommandError(f"{key} is required")
    return value.strip()


@dataclass
class CommandProcessor:
    runtime: Runtime
    audit: SqlAuditLog

    def __post_init__(self) -> None:
        self._handlers: dict[CommandKind, Callable[[Command], dict[str, Any]]] = {
            CommandKind.APPROVE_PROPOSAL: self._approve,
            CommandKind.REJECT_PROPOSAL: self._reject,
            CommandKind.CREATE_BOT: self._create_bot,
            CommandKind.UPDATE_BOT_PARAMS: self._update_params,
            CommandKind.SET_AUTONOMY: self._set_autonomy,
            CommandKind.SET_ALLOCATION: self._set_allocation,
            CommandKind.SET_LOSS_LIMITS: self._set_loss_limits,
            CommandKind.PAUSE_BOT: self._pause,
            CommandKind.RESUME_BOT: self._resume,
            CommandKind.FLATTEN_BOT: self._flatten_bot,
            CommandKind.DELETE_BOT: self._delete_bot,
            CommandKind.RUN_BOT: self._run_bot,
            CommandKind.TEST_TRADE: self._test_trade,
            CommandKind.HALT: self._halt,
            CommandKind.REARM: self._rearm,
            CommandKind.RESET_RECONCILIATION: self._reset_reconciliation,
            CommandKind.MOVE_TO_TRADING: self._move_to_trading,
            CommandKind.LOCK_TO_VAULT: self._lock_to_vault,
            CommandKind.SIMULATED_TRANSFER: self._simulated_transfer,
        }

    # ------------------------------------------------------------------ loop

    def run(self) -> list[Command]:
        """Claim and run every queued command, in arrival order."""
        rt = self.runtime
        done = []
        for command in rt.command_store.claim(rt.clock.now()):
            status, result = self._execute(command)
            rt.command_store.finish(command.id, status, result, rt.clock.now())
            payload = {
                "command_id": command.id,
                "kind": command.kind.value,
                "actor": command.actor,
                "request": command.payload,
                "result": result,
            }
            if "bot_id" in command.payload:
                payload["bot_id"] = command.payload["bot_id"]
            self.audit.append("engine", f"command_{status.value}", payload, rt.clock.now())
            rt.events.emit(f"command_{status.value}", payload)
            done.append(command)
        if done:
            rt.publish_state()
        return done

    def _execute(self, command: Command) -> tuple[CommandStatus, dict[str, Any]]:
        try:
            if command.kind in ALWAYS_SENSITIVE:
                self._require_reauth(command)
            return CommandStatus.DONE, self._handlers[command.kind](command)
        except (
            CommandError,
            BotConfigError,
            ApprovalRequiredError,
            LedgerError,
            ValueError,
        ) as exc:
            return CommandStatus.FAILED, {"error": str(exc)}
        # Anything else is a bug; the command fails and the engine keeps running.
        except Exception as exc:
            log.exception("command_crashed", extra={"kind": command.kind.value})
            return CommandStatus.FAILED, {"error": f"internal error: {type(exc).__name__}"}

    @staticmethod
    def _require_reauth(command: Command) -> None:
        if not command.reauthenticated:
            raise CommandError("re-authentication required")

    # ------------------------------------------------------------------ approvals

    def _approve(self, command: Command) -> dict[str, Any]:
        item = self.runtime.queue.approve(_text(command.payload, "proposal_id"), command.actor)
        if item is None:
            raise CommandError("unknown proposal")
        return {"status": item.status.value, "detail": item.detail}

    def _reject(self, command: Command) -> dict[str, Any]:
        reason = str(command.payload.get("reason", ""))[:200]
        item = self.runtime.queue.reject(
            _text(command.payload, "proposal_id"), command.actor, reason
        )
        if item is None:
            raise CommandError("unknown proposal")
        return {"status": item.status.value}

    # ------------------------------------------------------------------ bots

    def _bot(self, command: Command) -> tuple[str, Bot]:
        bot_id = _text(command.payload, "bot_id")
        bot = self.runtime.gate.bot(bot_id)
        if bot is None:
            raise CommandError(f"unknown bot {bot_id!r}")
        return bot_id, bot

    def _reload(self) -> None:
        self.runtime.reload_bots()

    def _create_bot(self, command: Command) -> dict[str, Any]:
        p = command.payload
        name, strategy = _text(p, "name"), _text(p, "strategy")
        if strategy not in REGISTRY:
            raise CommandError(f"unknown strategy {strategy!r}")
        asset_class = _BOT_ASSET_CLASSES.get(_text(p, "asset_class"))
        if asset_class is None:  # FX arrives in week 3; fail closed until then
            raise CommandError("asset_class must be equity or crypto")
        allocation = _decimal(p, "allocation")
        if allocation > 0:  # new allocations raise risk
            self._require_reauth(command)
        existing = bot_row(self.runtime.db, name)
        if existing is not None and existing.status is BotStatus.DELETED:
            # Its orders, P&L and marks carry the name: a new bot would inherit them.
            raise CommandError(f"{name!r} belonged to a deleted bot; choose another name")
        if existing is not None or self.runtime.gate.bot(name):
            raise CommandError(f"a bot named {name!r} already exists")
        max_positions = int(p.get("max_positions", 5))
        limits = _loss_limits(p.get("limits") or {}, LossLimits())
        if limits.looser_than(LossLimits()):
            self._require_reauth(command)
        # The gate checks allocations against trading capital before anything is stored.
        self.runtime.gate.upsert_bot(
            Bot(
                name,
                strategy,
                frozenset({asset_class}),
                allocation,
                max_positions,
                paused=True,
                limits=limits,
            )
        )
        insert_bot(
            self.runtime.db,
            BotRow(
                name=name,
                strategy=strategy,
                asset_class=asset_class,
                allocation=allocation,
                allocation_currency=self.runtime.book.currency,
                max_open_positions=max_positions,
                autonomy_level=1,
                status=BotStatus.PAUSED,
                params=dict(p.get("params") or {}),
                **asdict(limits),
            ),
        )
        self._reload()
        self.runtime.check_losses()
        return {"bot_id": name, "status": "paused", "autonomy": 1}

    def _update_params(self, command: Command) -> dict[str, Any]:
        bot_id, _ = self._bot(command)
        params = command.payload.get("params")
        if not isinstance(params, dict):
            raise CommandError("params must be an object")
        update_bot(self.runtime.db, bot_id, params=params)
        self._reload()
        return {"bot_id": bot_id}

    def _set_autonomy(self, command: Command) -> dict[str, Any]:
        bot_id, _ = self._bot(command)
        level = command.payload.get("level")
        if not isinstance(level, int) or not 0 <= level <= MAX_AUTONOMY:
            raise CommandError("level must be 0, 1 or 2")
        row = bot_row(self.runtime.db, bot_id)
        current = row.autonomy_level if row is not None else 0
        if level > current:  # more autonomy = more risk
            self._require_reauth(command)
        update_bot(self.runtime.db, bot_id, autonomy_level=level)
        self._reload()
        return {"bot_id": bot_id, "level": level, "previous": current}

    def _set_allocation(self, command: Command) -> dict[str, Any]:
        bot_id, bot = self._bot(command)
        allocation = _decimal(command.payload, "allocation")
        if allocation > bot.allocation:
            self._require_reauth(command)
        self.runtime.gate.upsert_bot(replace(bot, allocation=allocation))  # capital check
        update_bot(self.runtime.db, bot_id, allocation=allocation)
        self._reload()
        self.runtime.check_losses()  # the limits are shares of the allocation
        return {"bot_id": bot_id, "allocation": str(allocation), "previous": str(bot.allocation)}

    def _set_loss_limits(self, command: Command) -> dict[str, Any]:
        """Tightening is instant and enforced at once; loosening any limit needs a code."""
        bot_id, bot = self._bot(command)
        current = bot.limits or LossLimits()
        limits = _loss_limits(command.payload.get("limits") or {}, current)
        if limits.looser_than(current):
            self._require_reauth(command)
        self.runtime.gate.upsert_bot(replace(bot, limits=limits))
        update_bot(self.runtime.db, bot_id, **asdict(limits))
        self._reload()
        self.runtime.check_losses()
        return {"bot_id": bot_id, "limits": {k: str(v) for k, v in asdict(limits).items()}}

    def _pause(self, command: Command) -> dict[str, Any]:
        bot_id, _ = self._bot(command)
        self._set_paused(bot_id, paused=True)
        return {"bot_id": bot_id, "status": "paused"}

    def _set_paused(self, bot_id: str, *, paused: bool) -> None:
        self.runtime.gate.set_bot_paused(bot_id, paused)
        status = BotStatus.PAUSED if paused else BotStatus.RUNNING
        update_bot(self.runtime.db, bot_id, status=status)
        self._reload()

    def _resume(self, command: Command) -> dict[str, Any]:
        bot_id, _ = self._bot(command)
        losses = self.runtime.losses
        state = losses.state(bot_id)
        if state is not None and state.halted:
            _text(command.payload, "reason")  # a written reason, not the default
            losses.resume(bot_id)
        reason = str(command.payload.get("reason") or DEFAULT_RESUME_REASON)
        self.runtime.supervisor.resume(bot_id, reason)  # clears a crash halt, if any
        self._set_paused(bot_id, paused=False)
        self.runtime.check_losses()
        return {"bot_id": bot_id, "status": "running"}

    def _flatten_bot(self, command: Command) -> dict[str, Any]:
        bot_id, _ = self._bot(command)
        self._set_paused(bot_id, paused=True)
        return {"bot_id": bot_id, **self._flatten({bot_id}, key=command.id)}

    def _run_bot(self, command: Command) -> dict[str, Any]:
        """The bot's normal market check, now, with a reason per instrument (spec 016)."""
        bot_id, _ = self._bot(command)
        result = self.runtime.run_bot(bot_id)
        return {
            "bot_id": bot_id,
            "checked": result.checked,
            "prices_to": None if result.prices_to is None else result.prices_to.isoformat(),
        }

    def _test_trade(self, command: Command) -> dict[str, Any]:
        """Start a small paper trade that checks the whole order path (spec 016)."""
        bot_id, bot = self._bot(command)
        if AssetClass.CRYPTO not in bot.asset_classes:
            raise CommandError("test trades only work for crypto bots")
        return {"bot_id": bot_id, **self.runtime.tests.start(bot_id)}

    def _delete_bot(self, command: Command) -> dict[str, Any]:
        """Delete a bot that holds nothing (spec 013): off the gate (its allocation stops
        counting) and the scheduler; archived if anything refers to it, else removed."""
        rt = self.runtime
        bot_id = _text(command.payload, "bot_id")
        row = bot_row(rt.db, bot_id)
        if row is None or row.status is BotStatus.DELETED:
            raise CommandError(f"unknown bot {bot_id!r}")
        self._check_deletable(bot_id, row)
        if rt.gate.bot(bot_id) is not None:  # a bot halted in the DB was never loaded
            rt.gate.remove_bot(bot_id)
        archived = bot_has_history(rt.db, row)
        if archived:
            update_bot(rt.db, bot_id, status=BotStatus.DELETED)
        else:
            remove_bot_row(rt.db, bot_id)
        rt.supervisor.forget(bot_id)
        rt.losses.forget(bot_id)
        self._reload()
        result = {"bot_id": bot_id, "archived": archived, "released": str(row.allocation)}
        self.audit.append(command.actor, "bot_deleted", result, rt.clock.now())
        rt.events.emit("bot_deleted", result)
        return result

    def _check_deletable(self, bot_id: str, row: BotRow) -> None:
        """Fail closed: nothing may be left that a supervisor would have to look after."""
        rt = self.runtime
        gate_bot = rt.gate.bot(bot_id)
        stopped = gate_bot is None or gate_bot.paused or bot_id in rt.supervisor.halted
        if row.status is BotStatus.RUNNING and not stopped:
            raise CommandError("the bot is running: pause it first")
        if any(o.is_open and o.request.bot_id == bot_id for o in rt.oms.orders()):
            raise CommandError("the bot has a working order: flatten it first, or wait for it")
        if any(p.bot_id == bot_id for p in open_positions(rt.oms.orders(), specs=rt.specs)):
            raise CommandError("the bot holds a position: flatten it first")
        if any(p.bot_id == bot_id for p in rt.queue.pending()):
            raise CommandError("the bot has a pending proposal: approve or reject it first")

    def _flatten(self, bot_ids: set[str], *, key: str) -> dict[str, Any]:
        """Reject the bots' waiting proposals, cancel their working orders (entries and
        protective stops: a resting stop holds the shares, so the broker would refuse the exit),
        then sell every holding at a banded limit. Exits that can't be built are reported, not
        hidden."""
        rt = self.runtime
        for bot_id in bot_ids:  # an approval after this must not buy again
            rt.queue.reject_for_bot(bot_id, "the bot was flattened")
        orders = rt.oms.orders()
        cancelled: list[str] = []
        failed_cancels: list[str] = []
        for order in orders:
            if order.is_open and order.request.bot_id in bot_ids:
                ok = rt.oms.cancel(order.client_order_id)
                (cancelled if ok else failed_cancels).append(order.client_order_id)
        exits: list[str] = []
        problems: list[str] = []
        for (bot_id, ref), qty in holdings(rt.oms.orders()).items():
            if bot_id not in bot_ids or not tradable(qty, ref, rt.specs):
                continue
            try:
                exits.append(self._exit(bot_id, ref, qty, key))
            except (OrderBuildError, LookupError) as exc:
                problems.append(f"{bot_id} {ref.symbol}: {exc}")
        if problems or failed_cancels:
            rt.events.emit(
                "flatten_incomplete",
                {"bots": sorted(bot_ids), "problems": problems, "failed_cancels": failed_cancels},
            )
        return {
            "cancelled": cancelled,
            "exits": exits,
            "problems": problems,
            "failed_cancels": failed_cancels,
        }

    def _exit(self, bot_id: str, ref: InstrumentRef, qty: Decimal, key: str) -> str:
        rt = self.runtime
        spec = rt.specs.get(ref)
        if spec is None:
            raise OrderBuildError("no trading rules")
        quote = rt.view.price(ref)
        if quote is None:
            raise LookupError("no price")
        request = build_exit(
            bot_id=bot_id,
            spec=spec,
            quantity=qty,
            held=qty,
            last_price=quote[0],
            key=f"flatten-{key}",
        )
        return rt.oms.submit(request).client_order_id

    # ------------------------------------------------------------------ controls

    def _halt(self, command: Command) -> dict[str, Any]:
        reason = _text(command.payload, "reason")
        self.runtime.gate.kill(f"manual: {reason}")
        bots = {b.bot.id for b in self.runtime.bots} | {TEST_BOT}
        return {"halted": True, **self._flatten(bots, key=command.id)}

    def _rearm(self, command: Command) -> dict[str, Any]:
        reset = self.runtime.gate.restart(_text(command.payload, "reason"))
        return {"reset": reset.kind.value, "reason": reset.reason}

    def _reset_reconciliation(self, command: Command) -> dict[str, Any]:
        reset = self.runtime.gate.reset_reconciliation(_text(command.payload, "reason"))
        return {"reset": reset.kind.value, "reason": reset.reason}

    # ------------------------------------------------------------------ capital

    def _save_capital(self) -> dict[str, Any]:
        rt = self.runtime
        rt.ledger.save_new(rt.book.ledger, rt.book.venue)
        rt.gate.set_trading_capital(rt.book.trading_capital)
        return {"trading_capital": str(rt.book.trading_capital)}

    def _move_to_trading(self, command: Command) -> dict[str, Any]:
        """Vault → trading capital: a cap raise, a vault unlock or an approved deposit."""
        rt = self.runtime
        approval = Approval(command.actor, command.reauthenticated)
        rt.book.approve_to_trading(_decimal(command.payload, "amount"), rt.clock.now(), approval)
        return self._save_capital()

    def _lock_to_vault(self, command: Command) -> dict[str, Any]:
        rt = self.runtime
        memo = str(command.payload.get("memo", ""))[:200]
        rt.book.lock(_decimal(command.payload, "amount"), rt.clock.now(), memo)
        return self._save_capital()

    def _simulated_transfer(self, command: Command) -> dict[str, Any]:
        """Paper only: change the simulated broker's cash; reconciliation then books it as a
        deposit (to the vault) or a withdrawal, exactly like a real transfer would be."""
        rt = self.runtime
        # simulates_transfers is the rule; the isinstance only narrows the type for mypy.
        if not rt.simulates_transfers or not isinstance(rt.broker, SimulatedBroker):
            raise CommandError("simulated transfers need paper mode with the simulated broker")
        amount = _decimal(command.payload, "amount")
        if amount == 0:
            raise CommandError("amount must not be zero")
        rt.broker.deposit(amount)
        rt.reconcile()
        return {"amount": str(amount), **self._save_capital()}


__all__ = ["CommandError", "CommandProcessor"]
