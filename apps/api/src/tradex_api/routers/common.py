"""Shared, bounded input types for the routers (every input is validated, spec 010)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import Path, Query, status
from pydantic import Field

BOT_ID_PATTERN = r"^[A-Za-z0-9_.\-]{1,80}$"
ACCEPTED = status.HTTP_202_ACCEPTED  # commands: queued for the engine

BotIdPath = Annotated[str, Path(pattern=BOT_ID_PATTERN)]
BotIdQuery = Annotated[str | None, Query(pattern=BOT_ID_PATTERN)]
Limit = Annotated[int, Query(ge=1, le=500)]
Before = Annotated[int | None, Query(ge=1)]
Reason = Annotated[str, Field(min_length=10, max_length=200)]
# Money in: positive, at most 2 decimals, bounded size.
Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]

__all__ = [
    "ACCEPTED",
    "BOT_ID_PATTERN",
    "Amount",
    "Before",
    "BotIdPath",
    "BotIdQuery",
    "Limit",
    "Reason",
]
