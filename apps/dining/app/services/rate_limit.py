"""dining's binding to the shared budget.

This file used to hold its own fixed-window limiter, opening with "Structural
port of meal-prep/server/rate-limit.js". That was the problem: dining and
kitchen listed the *same five API keys* and each ran its own window, so both
believed they had the whole free tier and the quotas were quietly
double-spent.

The window now lives once, in `core/budget.py`, and every call dining makes is
attributed to the `dining` share of it. Two things follow that did not before:

  * Claude gets its own tighter limit, because the shared table knows it costs
    money. dining's own port had flattened every provider to the same 30.
  * A runaway discovery run can no longer starve kitchen's Make Something —
    core/budget.py reserves a floor for each feature.
"""

from typing import Optional

from core import budget as _budget

from app.services.llm_providers import FEATURE

# Kept as a name because callers and tests referred to it. The real table lives
# in core/budget.py, which is also where Claude's tighter limit is set.
DEFAULT_LIMIT = _budget.DEFAULT_LIMIT
WINDOW_SECONDS = _budget.WINDOW_SECONDS


def within_rate_limit(
    provider: str, limit: Optional[int] = None, shared: bool = True
) -> bool:
    """Record and permit one call against `provider`, or refuse it.

    `limit` defaults to None rather than to 30 so the shared table applies —
    passing 30 explicitly, as this function used to, would override Claude's
    tighter budget every time. `app/services/web_search.py` still passes its own
    limit for the "web:*" keys, which is what that parameter is for, and passes
    `shared=False` with it: those keys are dining's alone, so reserving part of
    them for kitchen and city would only shrink dining's own budget.
    """
    return _budget.within_budget(provider, feature=FEATURE, limit=limit, shared=shared)


def usage(provider: str) -> dict:
    """What has been spent on this provider, by every feature.

    The reason for merging the two limiters was that neither could see the
    other's spending. This is how you look.
    """
    return _budget.default().usage(provider)


def report() -> dict:
    return _budget.report()


def reset() -> None:
    """Test-only: clear all counters between test cases."""
    _budget.reset()
