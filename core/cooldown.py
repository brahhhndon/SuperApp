"""A minimum gap between the manual refreshes a pull-to-refresh triggers.

Pulling down on Money, Trip or NYC Today asks the server to read its sources
again: every connected bank, Notion, twenty event sources. For the owner that is
one person's thumb. The partner (2026-11-11) pulls too, and what she triggers
must cost no more than what he does: a pull inside the gap does no new work and
the screen is answered from what is already there, normally, so it never shows
an error.

One gap per kind of refresh, shared by everyone (a pull of hers right after his
finds his, and the other way round); in this process, which is the one server
there is. It is a gap for her pulls: his are never held back, only noted.
"""

from __future__ import annotations

import threading
import time
from typing import Dict, Optional

PULL_GAP_SECONDS = 60.0

_lock = threading.Lock()
_taken: Dict[str, float] = {}


def hold(key: str, seconds: float = PULL_GAP_SECONDS, now: Optional[float] = None) -> bool:
    """True when `key` was taken less than `seconds` ago: do no new work.
    Otherwise take it now and return False: this one goes ahead."""
    at = time.monotonic() if now is None else now
    with _lock:
        last = _taken.get(key)
        if last is not None and 0 <= at - last < seconds:
            return True
        _taken[key] = at
        return False


def note(key: str, now: Optional[float] = None) -> None:
    """Record a refresh that was not held (his), so her pull just after it is."""
    with _lock:
        _taken[key] = time.monotonic() if now is None else now


def reset() -> None:
    with _lock:
        _taken.clear()
