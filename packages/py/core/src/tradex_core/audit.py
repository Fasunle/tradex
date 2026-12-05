"""Tamper-evident audit log hashing (ai-docs/08 §2.9).

Each entry stores ``prev_hash`` and ``hash = sha256(prev_hash + canonical_json(entry))``.
Changing or deleting any past entry breaks every hash after it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

GENESIS_HASH = "0" * 64


def _default(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("audit timestamps must be timezone-aware")
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"not serializable for audit hashing: {type(value).__name__}")


def canonical_json(payload: Mapping[str, Any]) -> str:
    """Deterministic JSON: sorted keys, no whitespace, Decimals and datetimes as strings."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=_default, ensure_ascii=False
    )


def compute_hash(prev_hash: str, payload: Mapping[str, Any]) -> str:
    if len(prev_hash) != 64:  # noqa: PLR2004  (sha256 hex length)
        raise ValueError("prev_hash must be a 64-char sha256 hex digest")
    return hashlib.sha256((prev_hash + canonical_json(payload)).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ChainedEntry:
    payload: Mapping[str, Any]
    prev_hash: str
    hash: str


def build_chain(
    payloads: Iterable[Mapping[str, Any]], start: str = GENESIS_HASH
) -> list[ChainedEntry]:
    entries: list[ChainedEntry] = []
    prev = start
    for p in payloads:
        h = compute_hash(prev, p)
        entries.append(ChainedEntry(payload=p, prev_hash=prev, hash=h))
        prev = h
    return entries


def verify_chain(entries: Iterable[ChainedEntry], start: str = GENESIS_HASH) -> int | None:
    """Return the index of the first broken entry, or ``None`` if the chain is intact."""
    prev = start
    for i, e in enumerate(entries):
        if e.prev_hash != prev or compute_hash(prev, e.payload) != e.hash:
            return i
        prev = e.hash
    return None
