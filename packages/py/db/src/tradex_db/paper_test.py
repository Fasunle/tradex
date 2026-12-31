"""The test trade's names, shared by the engine (writer) and the API (reader) (spec 016)."""

from typing import Final

# Owns the test trade's orders. Bot names can't contain ":", so it's never one of your bots.
TEST_BOT: Final = "test:trade"
SNAPSHOT_KEY: Final = "paper_test"  # the current or last test trade

__all__ = ["SNAPSHOT_KEY", "TEST_BOT"]
