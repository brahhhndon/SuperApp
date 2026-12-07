"""kitchen's binding to the shared provider layer and budget.

Mirrors `apps/dining/app/services/llm_providers.py`: configuration is read per
call, and every call is charged to the `kitchen` share of the one budget in
`core/budget.py`.

That budget is the reason this file exists at all. Before the merge kitchen and
dining each ran their own limiter over the *same five API keys*, so both
believed they had the whole free tier. Now the window is shared and attributed,
and `FLOORS` reserves a slice for each feature so a runaway discovery run in
dining cannot starve "Make Something" here.
"""

from __future__ import annotations

from typing import Optional

from core import budget as _budget
from core import llm as _llm
from core.llm import (  # noqa: F401  (re-exported for the routers)
    FREE_PROVIDERS,
    ProviderError,
    next_unused_provider,
    provider_label,
)

FEATURE = "kitchen"


def config() -> _llm.LLMConfig:
    """Read per call, not cached at import — the environment is patched in
    tests and could be reloaded at runtime."""
    return _llm.LLMConfig.from_env()


def within_budget(provider: str, limit: Optional[int] = None) -> bool:
    return _budget.within_budget(provider, feature=FEATURE, limit=limit)


def usage(provider: str) -> dict:
    """What has been spent on this provider, by every feature."""
    return _budget.default().usage(provider)
