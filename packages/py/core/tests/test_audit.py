"""Audit hash chain: any tampering is detected."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradex_core.audit import GENESIS_HASH, build_chain, canonical_json, compute_hash, verify_chain


def test_canonical_json_is_deterministic_and_typed() -> None:
    ts = datetime(2026, 12, 5, tzinfo=UTC)
    a = canonical_json({"b": Decimal("1.10"), "a": ts})
    assert a == canonical_json({"a": ts, "b": Decimal("1.10")})
    assert '"1.10"' in a


def test_canonical_json_rejects_naive_datetime_and_unknown_types() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        canonical_json({"t": datetime(2026, 1, 1)})  # noqa: DTZ001
    with pytest.raises(TypeError):
        canonical_json({"x": object()})


def test_compute_hash_validates_prev() -> None:
    with pytest.raises(ValueError, match="64"):
        compute_hash("abc", {})


def test_intact_chain_verifies() -> None:
    chain = build_chain([{"action": "deposit", "amount": Decimal(100)}, {"action": "cap_raise"}])
    assert chain[0].prev_hash == GENESIS_HASH
    assert chain[1].prev_hash == chain[0].hash
    assert verify_chain(chain) is None


def test_modified_payload_is_detected() -> None:
    chain = build_chain([{"n": 1}, {"n": 2}, {"n": 3}])
    chain[1] = replace(chain[1], payload={"n": 999})
    assert verify_chain(chain) == 1


def test_deleted_entry_is_detected() -> None:
    chain = build_chain([{"n": 1}, {"n": 2}, {"n": 3}])
    del chain[1]
    assert verify_chain(chain) == 1


@given(
    st.lists(
        st.dictionaries(st.text(max_size=5), st.integers(), max_size=3), min_size=1, max_size=8
    ),
    st.data(),
)
def test_property_any_single_change_is_detected(
    payloads: list[dict[str, int]], data: st.DataObject
) -> None:
    chain = build_chain(payloads)
    i = data.draw(st.integers(min_value=0, max_value=len(chain) - 1))
    tampered = dict(chain[i].payload) | {"__tampered__": 1}
    chain[i] = replace(chain[i], payload=tampered)
    assert verify_chain(chain) == i
