"""Shared OMS fixture: simulated broker, recording gate and events, step clock."""

import pytest

from tradex_execution.testing import Rig, make_rig


@pytest.fixture
def rig() -> Rig:
    return make_rig()
