"""Who else must act when a night is a surprise. Date Night knows nothing of
Money; the merged server registers what hides the charge (server/nights.py)."""

from __future__ import annotations

from typing import Callable, List

# Each is called with (night id, whether Surprise was just switched on) after the night is saved.
CHANGED: List[Callable[[int, bool], None]] = []


def changed(night, was: bool = False) -> None:
    """`night` was planned or edited; `was`: whether it was a surprise before."""
    if night.surprise and night.status != "cancelled":
        for tell in CHANGED:
            tell(night.id, not was)
