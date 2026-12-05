"""Autonomy levels (doc 01 §3, spec 009). L3 (allocation changes) is out of scope for v1."""

from __future__ import annotations

import enum


class Autonomy(enum.StrEnum):
    L0 = "L0"  # research only: evaluate and log, never reserve or send
    L1 = "L1"  # propose & approve: entries wait for you (reservation held), exits go straight out
    L2 = "L2"  # auto within limits: entries go straight to the OMS

    @property
    def reserves(self) -> bool:
        return self is not Autonomy.L0

    @property
    def sends_exits(self) -> bool:
        return self is not Autonomy.L0

    @property
    def needs_approval(self) -> bool:
        return self is Autonomy.L1


DEFAULT_AUTONOMY = Autonomy.L1
