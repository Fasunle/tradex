"""Trading universe from a versioned YAML file (spec 002). Static list for v1."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from tradex_core.market import AssetClass, InstrumentRef

SUPPORTED_VERSION = 1


class UniverseError(ValueError):
    """The universe file is invalid."""


def load_universe(path: Path | None = None) -> list[InstrumentRef]:
    """Load a universe file; without ``path`` the packaged default is used."""
    text = (
        path.read_text(encoding="utf-8")
        if path is not None
        else resources.files("tradex_data").joinpath("universe.yaml").read_text(encoding="utf-8")
    )
    return parse_universe(yaml.safe_load(text))


def parse_universe(doc: Any) -> list[InstrumentRef]:
    if not isinstance(doc, dict) or doc.get("version") != SUPPORTED_VERSION:
        raise UniverseError(f"universe must be a mapping with version: {SUPPORTED_VERSION}")
    groups = doc.get("groups")
    if not isinstance(groups, list) or not groups:
        raise UniverseError("universe needs a non-empty 'groups' list")
    refs: list[InstrumentRef] = []
    for group in groups:
        try:
            asset_class = AssetClass(group["asset_class"])
            venue = str(group["venue"])
            symbols = group["symbols"]
        except (KeyError, TypeError, ValueError) as exc:
            raise UniverseError(f"invalid group: {group!r}") from exc
        if not isinstance(symbols, list) or not symbols:
            raise UniverseError(f"group {venue}/{asset_class} has no symbols")
        refs.extend(InstrumentRef(str(s), venue, asset_class) for s in symbols)
    if len(set(refs)) != len(refs):
        raise UniverseError("universe contains duplicate instruments")
    return refs
