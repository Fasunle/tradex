"""Property test (spec 009): random approval-queue histories keep reservations sound.

- a finished proposal never leaves its reservation in the gate;
- no order is ever sent for a proposal that wasn't approved;
- a pending proposal always still holds its reservation.
"""

from datetime import timedelta
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from tradex_orchestrator.approvals import ProposalStatus
from tradex_orchestrator.autonomy import Autonomy
from tradex_orchestrator.testing import COIN, STOCK, PaperWorld, signal

steps = st.lists(
    st.one_of(
        st.tuples(st.just("cycle"), st.sampled_from(["stock", "coin", "both"])),
        st.tuples(st.just("approve"), st.integers(0, 5)),
        st.tuples(st.just("reject"), st.integers(0, 5)),
        st.tuples(st.just("wait"), st.integers(1, 300)),  # minutes
        st.tuples(st.just("move"), st.sampled_from(["99.9", "100", "103"])),
        st.tuples(st.just("expire")),
        st.tuples(st.just("restart")),
    ),
    max_size=25,
)
SIGNALS = {
    "stock": [signal()],
    "coin": [signal(COIN, stop="48000")],
    "both": [signal(), signal(COIN, stop="48000")],
}


def _apply(w: PaperWorld, step: tuple[Any, ...]) -> None:
    kind = step[0]
    ids = [p.id for p in w.approvals.all()]
    if kind == "cycle":
        w.cycle.run(w.bot(Autonomy.L1, *SIGNALS[step[1]]))
    elif kind == "approve" and ids:
        w.queue.approve(ids[step[1] % len(ids)], "me")
    elif kind == "reject" and ids:
        w.queue.reject(ids[step[1] % len(ids)], "me")
    elif kind == "wait":
        w.clock.at += timedelta(minutes=step[1])
    elif kind == "move":
        w.move(STOCK, step[1])
    elif kind == "expire":
        w.queue.expire_due()
    elif kind == "restart":
        w.queue.expire_all("restart")


def _check(w: PaperWorld) -> None:
    held = {r.id for r in w.gate.reservations()}
    sent = {o.request.reservation_id for o in w.store.orders()}
    for p in w.approvals.all():
        if p.status is ProposalStatus.PENDING:
            assert p.id in held
        elif p.status is not ProposalStatus.APPROVED:
            assert p.id not in held, f"{p.status} proposal kept its reservation"
        if p.id in sent:
            assert p.status in {ProposalStatus.APPROVED, ProposalStatus.FAILED}


@settings(max_examples=100, deadline=None)
@given(steps)
def test_random_queue_histories(history: list[tuple[Any, ...]]) -> None:
    w = PaperWorld()
    for step in history:
        _apply(w, step)
        _check(w)
