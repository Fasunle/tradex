from decimal import Decimal
from types import SimpleNamespace

import pytest

from tradex_research.pricing import (
    PRICES,
    TokenUsage,
    UnknownModelError,
    price_for,
    worst_case_cost,
)
from tradex_research.testing import message, usage

OPUS = PRICES["claude-opus-5-5"]


def test_cost_of_each_token_kind() -> None:
    u = TokenUsage(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_read_tokens=1_000_000,
        cache_write_5m_tokens=1_000_000,
        cache_write_1h_tokens=1_000_000,
        web_searches=1000,
    )
    assert u.cost(OPUS) == Decimal("4") + 20 + Decimal("0.20") + 5 + 8 + 10


def test_cost_rounds_up_to_the_micro_dollar() -> None:
    assert TokenUsage(input_tokens=1).cost(OPUS) == Decimal("0.000004")
    assert TokenUsage(cache_read_tokens=1).cost(OPUS) == Decimal("0.000001")  # 0.0000002 -> up


def test_from_api_splits_cache_writes_and_counts_searches() -> None:
    msg = message([], usage_=usage(10, 5, cache_read=3, cache_write=7, web_searches=2))
    u = TokenUsage.from_api(msg.usage)
    assert (u.input_tokens, u.output_tokens, u.cache_read_tokens) == (10, 5, 3)
    assert (u.cache_write_5m_tokens, u.cache_write_1h_tokens, u.web_searches) == (7, 0, 2)
    assert u.total_input_tokens == 20
    split = SimpleNamespace(
        input_tokens=None,
        output_tokens=1,
        cache_read_input_tokens=None,
        cache_creation_input_tokens=10,
        cache_creation=SimpleNamespace(ephemeral_1h_input_tokens=4),
        server_tool_use=None,
    )
    u2 = TokenUsage.from_api(split)
    assert (u2.input_tokens, u2.cache_write_5m_tokens, u2.cache_write_1h_tokens) == (0, 6, 4)
    assert (u + u2).output_tokens == 6


def test_unknown_model_is_refused_not_free() -> None:
    with pytest.raises(UnknownModelError):
        price_for("claude-free-1")
    assert price_for("x", {"x": OPUS}) is OPUS


def test_worst_case_assumes_no_cache_and_full_output() -> None:
    assert worst_case_cost(OPUS, input_tokens=1000, max_output_tokens=1000, web_searches=1) == (
        Decimal("0.004") + Decimal("0.02") + Decimal("0.01")
    )
