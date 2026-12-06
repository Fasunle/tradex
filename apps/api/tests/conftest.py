"""Fixtures for the API tests; the rig itself lives in ``tradex_api.testing``."""

from collections.abc import Iterator

import pytest

from tradex_api.testing import Rig, build_rig


@pytest.fixture
def rig() -> Iterator[Rig]:
    r = build_rig()
    with r.client:
        yield r


@pytest.fixture
def signed_in(rig: Rig) -> Rig:
    rig.login()
    return rig
