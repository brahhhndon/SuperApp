"""One spending budget, shared by every feature.

This replaces two limiters that did not know each other existed. dining and
kitchen listed the *same five API keys* in their compose files and each ran its
own in-process fixed window, so both believed they had the whole free tier. The
quotas were being double-spent and neither app could see it happening.

Merging them makes the limit describe reality for the first time. It also
creates a problem that didn't exist while they were separate: dining's nightly
discovery run and kitchen's "Make Something" now draw on one pot, so a runaway
loop in one can starve the other. Hence floors — see below.

What this is not: protection against abuse. It is a household app with one
user. The job is to stop a stuck loop burning a free tier or a real Anthropic
balance, which is why the window is in-process and resets on restart. That is
correct, not a gap: what must survive a restart (which discoveries were
dismissed, when a run last happened) lives in the database.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Dict, List, Mapping, Optional, Tuple

log = logging.getLogger(__name__)

WINDOW_SECONDS = 60 * 60
DEFAULT_LIMIT = 30

# Claude is the one that costs money, so it gets a tighter budget than the free
# four. kitchen already made this distinction; dining's port dropped it and gave
# every provider the same 30.
# "claude-personal" is Haiku carrying personal data (core.llm.call_personal):
# cheap enough that this is a runaway guard rather than a cost control.
# "gemini-embed" is search by meaning's embeddings (core.llm.embed), which
# bypassed this budget until Nov 19: one request per batch of up to 100 texts,
# and server/meaning.py sends about one a minute while it builds the index.
# "claude-news" is Haiku reading news after every free model failed
# (core.llm.call_news_fallback): a runaway guard too, dining's alone.
LIMITS: Dict[str, int] = {"claude": 10, "claude-personal": 60, "claude-news": 40, "gemini-embed": 120}

# Guaranteed share of each key's budget, per feature. The numbers are small on
# purpose: they are a starvation floor, not an allocation. Everything above the
# floors is first-come.
#
# Cheap to add now, tedious to retrofit — a floor has to exist before the first
# feature learns to depend on getting the whole budget.
#
# career arrived after this file and spent months outside the window entirely —
# unmetered, so its calls did not count against the shared pot and no floor
# protected them from a runaway roundup. Exactly the double-spend this module
# was written to end, reintroduced by a fourth feature. The comment above about
# retrofitting was right and about itself.
FLOORS: Dict[str, int] = {"dining": 5, "kitchen": 5, "city": 5, "career": 5}

# Floors for a key that only some features draw on. The four floors above total
# 20, twice the "claude" limit, so they were scaled to 2 each and kitchen, the
# only caller of that key, was held to 4 calls an hour against a stated 10, with
# a warning logged on every call (review Nov 15, core F4). A key listed here
# reserves only for the features named.
KEY_FLOORS: Dict[str, Dict[str, int]] = {"claude": {"kitchen": 3}}


class Budget:
    """A fixed window per key, with a reserved floor per feature.

    Thread-safe: city fans out ~18 threads per search, so `allow` is reachable
    from several at once and a plain read-modify-write on the log would let two
    threads past a limit of one.
    """

    def __init__(
        self,
        limits: Optional[Mapping[str, int]] = None,
        default_limit: int = DEFAULT_LIMIT,
        floors: Optional[Mapping[str, int]] = None,
        window_seconds: int = WINDOW_SECONDS,
        clock: Callable[[], float] = time.time,
        key_floors: Optional[Mapping[str, Mapping[str, int]]] = None,
    ) -> None:
        self.limits = dict(LIMITS if limits is None else limits)
        self.default_limit = default_limit
        self.floors = dict(FLOORS if floors is None else floors)
        # A test that passes its own floors gets no per-key ones unless it says so.
        self.key_floors = {k: dict(v) for k, v in (
            (KEY_FLOORS if floors is None else {}) if key_floors is None else key_floors).items()}
        self._warned: set = set()
        self.window_seconds = window_seconds
        self.clock = clock
        self._log: Dict[str, List[Tuple[float, Optional[str]]]] = {}
        self._lock = threading.Lock()

    # ── Limits ───────────────────────────────────────────────────────────────

    def limit_for(self, key: str, override: Optional[int] = None) -> int:
        if override is not None:
            return override
        return self.limits.get(key, self.default_limit)

    def _effective_floors(self, limit: int, key: Optional[str] = None) -> Dict[str, int]:
        """Floors that fit inside the limit: the key's own (KEY_FLOORS), or the
        shared ones.

        Oversubscribed floors would reserve more than exists and refuse
        everything, including the feature the reservation was meant to protect —
        a limiter that denies every request is worse than no limiter. Scale them
        down instead, and say so, once per key and limit rather than per call.
        """
        floors = self.key_floors.get(key, self.floors) if key is not None else self.floors
        total = sum(floors.values())
        if total <= limit:
            return floors
        if (key, limit) not in self._warned:
            self._warned.add((key, limit))
            log.warning(
                "budget floors total %d but the limit for %s is %d; scaling floors down",
                total,
                key or "this key",
                limit,
            )
        return {name: max(0, (floor * limit) // total) for name, floor in floors.items()}

    # ── The decision ─────────────────────────────────────────────────────────

    def allow(
        self,
        key: str,
        feature: Optional[str] = None,
        limit: Optional[int] = None,
        shared: bool = True,
    ) -> bool:
        """Record and permit one call against `key`, or refuse it.

        `key` is usually a provider name ("groq"), but any string works —
        dining's web search uses "web:brave" so its own hourly cap lives in the
        same place rather than in a second mechanism.

        A request is refused when the window is full, *or* when granting it would
        eat into another feature's unmet floor. Note only *other* features'
        reservations count against the caller, which is what lets a feature
        always reach its own floor.

        `shared=False` says this key belongs to one feature and no other will
        ever draw on it — dining's "web:brave" is dining's alone. Floors are
        skipped for those, because reserving capacity for features that will
        never call it just shrinks the budget of the one that does. Said at the
        call site rather than inferred, so a shared provider cannot quietly lose
        its floors by someone passing an explicit limit.
        """
        with self._lock:
            now = self.clock()
            entries = [
                entry
                for entry in self._log.get(key, [])
                if now - entry[0] < self.window_seconds
            ]
            self._log[key] = entries

            cap = self.limit_for(key, limit)
            used = len(entries)

            reserved_for_others = 0
            if feature is not None and shared:
                floors = self._effective_floors(cap, key)
                by_feature: Dict[str, int] = {}
                for _, owner in entries:
                    if owner is not None:
                        by_feature[owner] = by_feature.get(owner, 0) + 1
                for other, floor in floors.items():
                    if other == feature:
                        continue
                    reserved_for_others += max(0, floor - by_feature.get(other, 0))

            if used + reserved_for_others >= cap:
                return False

            entries.append((now, feature))
            return True

    # ── Introspection ────────────────────────────────────────────────────────

    def usage(self, key: str) -> Dict[str, object]:
        """What's been spent on this key inside the current window.

        Exists so the shared budget is observable. The whole reason for merging
        the two limiters was that neither could see the other's spending; a
        merged one that still can't be inspected would repeat the mistake.
        """
        with self._lock:
            now = self.clock()
            entries = [e for e in self._log.get(key, []) if now - e[0] < self.window_seconds]
            self._log[key] = entries
            by_feature: Dict[str, int] = {}
            for _, owner in entries:
                name = owner or "unattributed"
                by_feature[name] = by_feature.get(name, 0) + 1
            cap = self.limit_for(key)
            return {
                "key": key,
                "used": len(entries),
                "limit": cap,
                "remaining": max(0, cap - len(entries)),
                "by_feature": by_feature,
            }

    def report(self) -> Dict[str, Dict[str, object]]:
        """Usage for every key touched this window."""
        return {key: self.usage(key) for key in sorted(self._log)}

    def reset(self) -> None:
        with self._lock:
            self._log.clear()


# The process-wide budget. One per process is the point — a second instance
# would recreate exactly the blindness this module exists to remove.
_budget = Budget()


def default() -> Budget:
    return _budget


def within_budget(
    key: str,
    feature: Optional[str] = None,
    limit: Optional[int] = None,
    shared: bool = True,
) -> bool:
    return _budget.allow(key, feature=feature, limit=limit, shared=shared)


def reset() -> None:
    _budget.reset()


def report() -> Dict[str, Dict[str, object]]:
    return _budget.report()


# ── The daily dollar ceiling (AI review Nov 19, #4) ─────────────────────────
#
# The windows above count calls, which is a runaway guard, not a cost control.
# This one counts dollars: before every paid Claude request (core.llm's
# call_claude and _claude_request), the day's spend so far, read from ai_log's
# `cost_usd` (core/pricing.py) plus whatever the call in progress has already
# spent, is held to `AI_DAILY_DOLLAR_CAP` (default $3; "off" turns it off). The
# day is the app's day (TZ, America/New York), so it resets at local midnight.
#
# Fails open when the ledger cannot be read: a broken records file should not
# stop every personal feature, and the hourly call caps above still hold.

DEFAULT_DAILY_DOLLARS = 3.0


def daily_dollar_cap(env: Optional[Mapping[str, str]] = None) -> Optional[float]:
    """The ceiling in dollars, or None when it is off."""
    import os

    raw = ((env if env is not None else os.environ).get("AI_DAILY_DOLLAR_CAP") or "").strip().lower()
    if raw in ("off", "none", "no"):
        return None
    try:
        value = float(raw.lstrip("$")) if raw else DEFAULT_DAILY_DOLLARS
    except ValueError:
        log.warning("budget: AI_DAILY_DOLLAR_CAP=%r is not a number; using $%.2f", raw, DEFAULT_DAILY_DOLLARS)
        value = DEFAULT_DAILY_DOLLARS
    return max(0.0, value)


class DollarCapReached(RuntimeError):
    """Today's Claude spending has reached AI_DAILY_DOLLAR_CAP."""


def check_dollar_cap(in_flight: float = 0.0) -> None:
    """Raise DollarCapReached when today's spend is at or over the ceiling."""
    cap = daily_dollar_cap()
    if cap is None:
        return
    from core import ai_log

    try:
        spent = ai_log.spent_today() + max(0.0, float(in_flight or 0.0))
    except Exception as exc:                          # noqa: BLE001 — fail closed, below
        # Fail closed (decided Nov 20, review L1). This is a ceiling on real
        # dollars, so "could not read the spend" must not mean "no ceiling":
        # a file locked for an afternoon would otherwise let every paid call
        # through. The cost is a refused Claude call while the ledger is
        # unreadable; callers already treat the refusal as "try later" (mail
        # keeps the message unread without counting a try). Free providers
        # are never capped, so the free ladder is unaffected.
        log.warning("budget: could not read today's AI spend (%s: %s); refusing paid calls",
                    type(exc).__name__, exc)
        raise DollarCapReached(
            "today's Claude spending could not be read ({}), so paid calls are held "
            "until it can be (AI_DAILY_DOLLAR_CAP)".format(type(exc).__name__)) from None
    if spent >= cap:
        raise DollarCapReached(
            "today's Claude spending (${:.2f}) has reached the daily cap of ${:.2f} "
            "(AI_DAILY_DOLLAR_CAP); paid calls resume at midnight".format(spent, cap))
