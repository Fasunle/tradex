"""Command endpoints (spec 010): the API only queues audited, idempotent commands."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import Session

from tradex_api.testing import Rig, build_rig
from tradex_core.market import AssetClass
from tradex_core.settings import TradingMode
from tradex_db.commands import ALWAYS_SENSITIVE, CommandKind, CommandStatus
from tradex_db.models import Bot, BotStatus

BOT = "crypto-mr"
LIMITS = {
    "stop_loss": "0.01",
    "risk_per_trade": "0.005",
    "daily_loss": "0.02",
    "max_loss": "0.10",
}


def post(rig: Rig, path: str, key: str, body: Any = None, **headers: str) -> Any:
    return rig.client.post(path, json=body, headers=rig.command_headers(key, **headers))


@pytest.mark.parametrize(
    ("path", "body", "kind", "payload"),
    [
        ("/proposals/p-1/approve", None, CommandKind.APPROVE_PROPOSAL, {"proposal_id": "p-1"}),
        ("/proposals/p-1/reject", None, CommandKind.REJECT_PROPOSAL, {"proposal_id": "p-1"}),
        (
            "/proposals/p-1/reject",
            {"reason": "too late"},
            CommandKind.REJECT_PROPOSAL,
            {"proposal_id": "p-1", "reason": "too late"},
        ),
        (f"/bots/{BOT}/pause", None, CommandKind.PAUSE_BOT, {"bot_id": BOT}),
        (f"/bots/{BOT}/flatten", None, CommandKind.FLATTEN_BOT, {"bot_id": BOT}),
        (f"/bots/{BOT}/resume", None, CommandKind.RESUME_BOT, {"bot_id": BOT}),
        (
            f"/bots/{BOT}/resume",
            {"reason": "fixed the feed"},
            CommandKind.RESUME_BOT,
            {"bot_id": BOT, "reason": "fixed the feed"},
        ),
        (
            "/controls/halt",
            None,
            CommandKind.HALT,
            {"reason": "kill switch from the dashboard"},
        ),
        ("/controls/halt", {"reason": "panic"}, CommandKind.HALT, {"reason": "panic"}),
        (
            "/capital/lock",
            {"amount": "250.50", "memo": "taking risk off"},
            CommandKind.LOCK_TO_VAULT,
            {"amount": "250.50", "memo": "taking risk off"},
        ),
        (
            "/capital/simulated-deposit",
            {"amount": "1000"},
            CommandKind.SIMULATED_TRANSFER,
            {"amount": "1000"},
        ),
        ("/bots/b1/run", None, CommandKind.RUN_BOT, {"bot_id": "b1"}),
        ("/bots/b1/test-trade", None, CommandKind.TEST_TRADE, {"bot_id": "b1"}),
        (
            "/capital/simulated-withdrawal",
            {"amount": "10.5"},
            CommandKind.SIMULATED_TRANSFER,
            {"amount": "-10.5"},
        ),
    ],
)
def test_risk_reducing_commands_queue_without_reauth(
    signed_in: Rig, path: str, body: Any, kind: CommandKind, payload: dict[str, Any]
) -> None:
    signed_in.stale_reauth()  # these never need a fresh code
    r = post(signed_in, path, "key-00000001", body)
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["kind"] == kind.value
    assert out["status"] == "queued"
    assert out["payload"] == payload
    assert out["reauthenticated"] is False
    assert out["replayed"] is False
    stored = signed_in.ctx.commands.get(out["id"])
    assert stored is not None
    assert stored.actor == "me"
    queued = [e for e in signed_in.ctx.audit.page() if e.action == "command_queued"]
    assert queued[0].payload["command_id"] == out["id"]


def test_a_replayed_key_returns_the_first_command(signed_in: Rig) -> None:
    first = post(signed_in, f"/bots/{BOT}/pause", "same-key-1").json()
    again = post(signed_in, f"/bots/{BOT}/pause", "same-key-1")
    assert again.status_code == 202
    assert again.json()["id"] == first["id"]
    assert again.json()["replayed"] is True
    assert len(signed_in.ctx.commands.recent()) == 1
    queued = [e for e in signed_in.ctx.audit.page() if e.action == "command_queued"]
    assert len(queued) == 1
    other = post(signed_in, f"/bots/{BOT}/flatten", "same-key-1")
    assert other.status_code == 409


def test_commands_need_csrf_session_and_a_valid_key(signed_in: Rig) -> None:
    assert signed_in.client.post(f"/bots/{BOT}/pause", headers=signed_in.csrf()).status_code == 422
    bad = signed_in.client.post(
        f"/bots/{BOT}/pause", headers=signed_in.csrf(**{"Idempotency-Key": "short"})
    )
    assert bad.status_code == 422
    no_csrf = signed_in.client.post(f"/bots/{BOT}/pause", headers={"Idempotency-Key": "k" * 10})
    assert no_csrf.status_code == 403
    assert post(signed_in, "/bots/bad name!/pause", "key-00000002").status_code == 422
    signed_in.client.cookies.clear()
    assert post(signed_in, f"/bots/{BOT}/pause", "key-00000003").status_code == 401


@pytest.mark.parametrize(
    ("path", "body", "kind"),
    [
        ("/controls/rearm", {"reason": "checked every position"}, CommandKind.REARM),
        (
            "/controls/reconciliation/reset",
            {"reason": "checked every position"},
            CommandKind.RESET_RECONCILIATION,
        ),
        ("/capital/cap-raise", {"amount": "500"}, CommandKind.MOVE_TO_TRADING),
        ("/capital/vault-unlock", {"amount": "500"}, CommandKind.MOVE_TO_TRADING),
    ],
)
def test_sensitive_commands_need_a_fresh_totp(
    signed_in: Rig, path: str, body: dict[str, str], kind: CommandKind
) -> None:
    signed_in.stale_reauth()
    assert post(signed_in, path, "key-sens-01", body).status_code == 403
    wrong = post(signed_in, path, "key-sens-02", body, **{"X-Reauth-TOTP": signed_in.wrong_code()})
    assert wrong.status_code == 403
    ok = post(signed_in, path, "key-sens-03", body, **{"X-Reauth-TOTP": signed_in.next_code()})
    assert ok.status_code == 202, ok.text
    assert ok.json()["kind"] == kind.value
    assert ok.json()["reauthenticated"] is True
    # a re-auth lasts 5 minutes for the session
    signed_in.clock.advance(timedelta(minutes=4))
    assert post(signed_in, path, "key-sens-04", body).json()["reauthenticated"] is True


def test_cap_raise_payload_names_the_reason(signed_in: Rig) -> None:
    r = post(signed_in, "/capital/cap-raise", "key-cap-01", {"amount": "500", "memo": "bonus"})
    assert r.json()["payload"] == {"amount": "500", "reason": "cap_raise", "memo": "bonus"}
    r = post(signed_in, "/capital/vault-unlock", "key-cap-02", {"amount": "1"})
    assert r.json()["payload"]["reason"] == "vault_unlock"


def test_rearm_needs_a_written_reason(signed_in: Rig) -> None:
    assert post(signed_in, "/controls/rearm", "key-rearm-1", {"reason": "ok"}).status_code == 422


@pytest.mark.parametrize("amount", ["0", "-5", "1.234", "1e20", "abc"])
def test_amounts_are_bounded(signed_in: Rig, amount: str) -> None:
    r = post(signed_in, "/capital/lock", "key-amt-01", {"amount": amount})
    assert r.status_code == 422


def test_simulated_transfers_are_refused_in_live_mode() -> None:
    rig = build_rig(mode=TradingMode.LIVE)
    with rig.client:
        rig.login()
        r = post(rig, "/capital/simulated-deposit", "key-live-01", {"amount": "10"})
        assert r.status_code == 409
        assert rig.ctx.commands.recent() == []


def test_create_bot_and_patch_map_to_one_command_each(signed_in: Rig) -> None:
    body = {
        "name": "eq-trend",
        "strategy": "pullback_mr",
        "asset_class": "equity",
        "allocation": "0",
    }
    r = post(signed_in, "/bots", "key-bot-001", body)
    assert r.status_code == 202
    assert r.json()["kind"] == "create_bot"
    assert r.json()["payload"] == {
        **body,
        "max_positions": 5,
        "params": {},
        "limits": LIMITS,
    }
    cases: list[tuple[dict[str, Any], str, dict[str, Any]]] = [
        ({"params": {"lookback": 20}}, "update_bot_params", {"params": {"lookback": 20}}),
        ({"autonomy": 2}, "set_autonomy", {"level": 2}),
        ({"allocation": "1500.00"}, "set_allocation", {"allocation": "1500.00"}),
        ({"limits": LIMITS}, "set_loss_limits", {"limits": LIMITS}),
    ]
    for i, (patch, kind, extra) in enumerate(cases):
        r = signed_in.client.patch(
            f"/bots/{BOT}", json=patch, headers=signed_in.command_headers(f"key-patch-{i:03d}")
        )
        assert r.status_code == 202, r.text
        assert r.json()["kind"] == kind
        assert r.json()["payload"] == {"bot_id": BOT, **extra}


@pytest.mark.parametrize(
    "patch",
    [
        {},
        {"limits": LIMITS, "autonomy": 1},
        {"limits": {"stop_loss": "0.01"}},
        {"limits": {**LIMITS, "stop_loss": "0"}},
        {"limits": {**LIMITS, "max_loss": "0.31"}},
        {"autonomy": 1, "allocation": "5"},
        {"autonomy": 3},
        {"params": {"x": "y" * 5000}},
    ],
)
def test_patch_must_change_exactly_one_bounded_thing(signed_in: Rig, patch: dict[str, Any]) -> None:
    r = signed_in.client.patch(
        f"/bots/{BOT}", json=patch, headers=signed_in.command_headers("key-patch-bad")
    )
    assert r.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "strategy": "s", "asset_class": "fx", "allocation": "0"},
        {"name": "bad name", "strategy": "s", "asset_class": "equity", "allocation": "0"},
        {"name": "Strategies", "strategy": "s", "asset_class": "equity", "allocation": "0"},
        {"name": "new", "strategy": "s", "asset_class": "equity", "allocation": "0"},
        {"name": "x", "strategy": "s", "asset_class": "equity", "allocation": "-1"},
        {
            "name": "x",
            "strategy": "s",
            "asset_class": "equity",
            "allocation": "0",
            "max_positions": 99,
        },
    ],
)
def test_create_bot_input_is_validated(signed_in: Rig, body: dict[str, Any]) -> None:
    assert post(signed_in, "/bots", "key-bot-bad", body).status_code == 422


def test_command_status_and_expiry_are_visible(signed_in: Rig) -> None:
    out = post(signed_in, f"/bots/{BOT}/pause", "key-status-1").json()
    got = signed_in.client.get(f"/commands/{out['id']}")
    assert got.status_code == 200
    assert got.json()["status"] == "queued"
    signed_in.ctx.commands.claim(signed_in.clock.now())
    signed_in.ctx.commands.finish(
        out["id"], CommandStatus.DONE, {"bot_id": BOT}, signed_in.clock.now()
    )
    assert signed_in.client.get(f"/commands/{out['id']}").json()["result"] == {"bot_id": BOT}
    signed_in.clock.advance(timedelta(seconds=1))
    late = post(signed_in, f"/bots/{BOT}/pause", "key-status-2").json()
    signed_in.clock.advance(timedelta(minutes=6))
    signed_in.client.get("/auth/me")
    assert signed_in.client.get(f"/commands/{late['id']}").json()["status"] == "expired"
    assert [c["id"] for c in signed_in.client.get("/commands").json()] == [late["id"], out["id"]]
    missing = signed_in.client.get("/commands/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404


# -------------------------------------------------------------- properties

KINDS = st.sampled_from(
    [
        ("/controls/halt", None),
        (f"/bots/{BOT}/pause", None),
        ("/controls/rearm", {"reason": "checked by hand"}),
        ("/capital/cap-raise", {"amount": "5"}),
    ]
)
STEPS = st.lists(
    st.tuples(KINDS, st.integers(0, 4), st.booleans(), st.sampled_from([0, 2, 6])),
    max_size=15,
)


@settings(max_examples=30, deadline=None)
@given(STEPS)
def test_each_key_queues_at_most_once_and_sensitive_kinds_carry_reauth(
    steps: list[tuple[tuple[str, Any], int, bool, int]],
) -> None:
    rig = build_rig()
    with rig.client:
        rig.login()
        for (path, body), key_n, with_code, wait in steps:
            rig.clock.advance(timedelta(minutes=wait))
            if rig.client.get("/auth/me").status_code != 200:
                rig.login()
            extra = {"X-Reauth-TOTP": rig.next_code()} if with_code else {}
            post(rig, path, f"prop-key-{key_n}", body, **extra)
        commands = rig.ctx.commands.recent(500)
        keys = [c.idempotency_key for c in commands]
        assert len(keys) == len(set(keys))
        for c in commands:
            if c.kind in ALWAYS_SENSITIVE:
                assert c.reauthenticated


def _bot_row(rig: Rig, *, allocation: str = "1000", autonomy: int = 1) -> None:
    with Session(rig.db) as s, s.begin():
        s.add(
            Bot(
                name=BOT,
                strategy="trend_rotation",
                asset_class=AssetClass.CRYPTO,
                allocation=Decimal(allocation),
                allocation_currency="USD",
                autonomy_level=autonomy,
                status=BotStatus.PAUSED,
                params={},
            )
        )


def _patch(rig: Rig, key: str, body: dict[str, Any], **headers: str) -> Any:
    return rig.client.patch(f"/bots/{BOT}", json=body, headers=rig.command_headers(key, **headers))


def test_a_new_bot_with_an_allocation_asks_for_a_code_before_queuing(signed_in: Rig) -> None:
    """Regression: the API queued it, the engine refused it, and the dashboard never showed the
    code prompt (it only appears when the API answers 're-authentication required')."""
    signed_in.stale_reauth()
    body = {"name": "eq-2", "strategy": "pullback_mr", "asset_class": "equity", "allocation": "100"}
    r = post(signed_in, "/bots", "key-newbot-1", body)
    assert (r.status_code, r.json()["detail"]) == (403, "re-authentication required")
    assert signed_in.ctx.commands.recent() == []  # nothing queued to fail later
    ok = post(signed_in, "/bots", "key-newbot-2", body, **{"X-Reauth-TOTP": signed_in.next_code()})
    assert ok.status_code == 202
    assert ok.json()["reauthenticated"] is True
    free = post(signed_in, "/bots", "key-newbot-3", {**body, "name": "eq-3", "allocation": "0"})
    assert free.status_code == 202  # no allocation, no risk: no code


@pytest.mark.parametrize(
    ("patch", "needs_code"),
    [
        ({"allocation": "1500"}, True),  # raise
        ({"allocation": "1000"}, False),  # same
        ({"allocation": "500"}, False),  # cut
        ({"autonomy": 2}, True),  # more autonomy
        ({"autonomy": 1}, False),
        ({"autonomy": 0}, False),
        ({"params": {"lookback": 5}}, False),
    ],
)
def test_raising_a_bots_risk_asks_for_a_code_before_queuing(
    signed_in: Rig, patch: dict[str, Any], needs_code: bool
) -> None:
    _bot_row(signed_in)
    signed_in.stale_reauth()
    r = _patch(signed_in, "key-raise-1", patch)
    assert r.status_code == (403 if needs_code else 202), r.text
    if needs_code:
        ok = _patch(signed_in, "key-raise-2", patch, **{"X-Reauth-TOTP": signed_in.next_code()})
        assert ok.status_code == 202


def test_an_unknown_bot_counts_as_a_raise(signed_in: Rig) -> None:
    signed_in.stale_reauth()  # fail closed: no stored values to compare against
    assert _patch(signed_in, "key-unk-1", {"allocation": "1"}).status_code == 403
    assert _patch(signed_in, "key-unk-2", {"autonomy": 1}).status_code == 403


def test_delete_bot_queues_one_command_without_reauth(signed_in: Rig) -> None:
    """Spec 013: deleting only lowers risk; the engine checks the bot holds nothing."""
    signed_in.stale_reauth()
    headers = signed_in.command_headers("delete-key-1")
    r = signed_in.client.delete(f"/bots/{BOT}", headers=headers)
    assert r.status_code == 202, r.text
    out = r.json()
    assert (out["kind"], out["payload"], out["reauthenticated"]) == (
        "delete_bot",
        {"bot_id": BOT},
        False,
    )
    again = signed_in.client.delete(f"/bots/{BOT}", headers=headers)  # a double click
    assert again.json()["replayed"] is True
    assert len(signed_in.ctx.commands.recent()) == 1
    assert signed_in.client.delete("/bots/bad%20name", headers=headers).status_code == 422
    no_csrf = {k: v for k, v in headers.items() if "csrf" not in k.lower()}
    assert signed_in.client.delete(f"/bots/{BOT}", headers=no_csrf).status_code == 403


def test_loosening_a_loss_limit_asks_for_a_code_and_tightening_does_not(signed_in: Rig) -> None:
    with Session(signed_in.db) as s, s.begin():
        s.add(
            Bot(
                name=BOT,
                strategy="pullback_mr",
                asset_class=AssetClass.CRYPTO,
                allocation=Decimal(0),
                allocation_currency="USD",
            )
        )
    signed_in.stale_reauth()

    def patch(limits: dict[str, str], key: str, bot: str = BOT) -> int:
        headers = signed_in.command_headers(key)
        r = signed_in.client.patch(f"/bots/{bot}", json={"limits": limits}, headers=headers)
        return int(r.status_code)

    assert patch({**LIMITS, "stop_loss": "0.005"}, "limits-key-1") == 202
    assert patch({**LIMITS, "daily_loss": "0.021"}, "limits-key-2") == 403
    assert patch(LIMITS, "limits-key-3", bot="unknown") == 403
    body = {"name": "n", "strategy": "s", "asset_class": "equity", "allocation": "0"}
    loose = {**body, "limits": {**LIMITS, "max_loss": "0.2"}}
    assert post(signed_in, "/bots", "limits-key-4", loose).status_code == 403
    assert post(signed_in, "/bots", "limits-key-5", body).status_code == 202
