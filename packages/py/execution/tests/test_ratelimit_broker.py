import pytest

from tradex_execution.broker import UnsafeKeyError, check_key_permissions
from tradex_execution.model import KeyPermissions
from tradex_execution.ratelimit import RateLimitedError, TokenBucket


class Time:
    def __init__(self) -> None:
        self.t = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


def test_bucket_bursts_then_waits_then_refuses() -> None:
    tm = Time()
    b = TokenBucket(60, burst=2, clock=tm, sleep=tm.sleep)
    assert b.try_acquire()
    assert b.try_acquire()
    assert not b.try_acquire()
    b.acquire(max_wait=5)
    assert tm.slept == [pytest.approx(1.0)]
    with pytest.raises(RateLimitedError):
        b.acquire(max_wait=0.5)


def test_bucket_defaults_and_validation() -> None:
    tm = Time()
    b = TokenBucket(180, clock=tm, sleep=tm.sleep)  # burst = 30
    assert sum(b.try_acquire() for _ in range(40)) == 30
    with pytest.raises(ValueError, match="rate"):
        TokenBucket(0)


@pytest.mark.parametrize(
    ("perms", "live", "match"),
    [
        (KeyPermissions(True, True, "x"), False, "can withdraw"),
        (KeyPermissions(True, None, "x"), True, "can't confirm"),
        (KeyPermissions(False, False, "x"), False, "can't trade"),
    ],
)
def test_unsafe_keys_are_refused(perms: KeyPermissions, live: bool, match: str) -> None:
    with pytest.raises(UnsafeKeyError, match=match):
        check_key_permissions(perms, live=live)


def test_safe_keys_pass() -> None:
    check_key_permissions(KeyPermissions(True, False, "ok"), live=True)
    check_key_permissions(KeyPermissions(True, None, "unknown, paper"), live=False)
