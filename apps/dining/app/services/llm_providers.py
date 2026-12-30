"""dining's binding to the shared provider layer.

The implementation used to live here, opening with "Structural port of
meal-prep/server/providers.js". It now lives once, in `core/llm.py`, and this
module is only the wiring: it turns dining's pydantic settings into the
`LLMConfig` that module takes, and attributes dining's spending to the shared
budget.

The names below are the ones `app/services/discoveries.py`,
`scripts/check_llm_keys.py` and `scripts/cleanup_discoveries.py` already import,
kept exactly as they were so nothing outside this file changed.

Configuration is read per call, not cached at import. Settings are monkeypatched
in tests and could be reloaded at runtime; binding once at import would freeze
whatever happened to be set when the module first loaded.
"""

from typing import Callable, Optional, Tuple

import httpx  # noqa: F401  (kept importable: tests patch app.services.llm_providers.httpx)

from core import llm as _llm
from core.llm import (  # noqa: F401  (re-exported for existing callers)
    CEREBRAS_MODEL,
    CLAUDE_MODEL,
    FREE_PROVIDERS,
    GEMINI_MODEL,
    GROQ_MODEL,
    MISTRAL_MODEL,
    MODEL_FAMILY,
    ProviderError,
    is_independent_check,
    next_unused_provider,
    parse_json_array,
    provider_label,
)

from app.config import settings

# Which share of the shared budget dining's calls are charged to. See
# core/budget.py: the floors exist so a runaway discovery run cannot starve
# kitchen's Make Something now that both draw on one pot.
FEATURE = "dining"


def config() -> _llm.LLMConfig:
    """dining's API keys, in the shape core/llm.py expects.

    Read from `settings` rather than the environment directly, matching how
    every other credential in this app (Google's, Cloudflare Access's) is read.
    """
    return _llm.LLMConfig(
        groq_api_key=settings.groq_api_key,
        gemini_api_key=settings.gemini_api_key,
        cerebras_api_key=settings.cerebras_api_key,
        mistral_api_key=settings.mistral_api_key,
        anthropic_api_key=settings.anthropic_api_key,
        # Omitting these is not a smaller config, it is a smaller provider pool.
        # They were left out when Cloudflare and OpenRouter were added to
        # core/llm.py, so scripts/check-llm-keys.sh — which builds its config
        # with LLMConfig.from_env() — reported five providers answering while
        # this function handed Discoveries three. A probe that does not build
        # the same config as the runtime is measuring something else.
        cloudflare_account_id=settings.cloudflare_account_id,
        cloudflare_api_token=settings.cloudflare_ai_api_token,
        openrouter_api_key=settings.openrouter_api_key,
        # And again on Dec 6: NVIDIA, OpenCode and Ollama had been added to
        # core/llm.py and not here, so research ran three rungs short. A test
        # now fails when LLMConfig gains a field this does not set.
        nvidia_api_key=settings.nvidia_api_key,
        opencode_api_key=settings.opencode_zen_api_key,
        ollama_api_key=settings.ollama_api_key,
        local_embed_url=(settings.local_embed_url or "").strip().rstrip("/"),
    )


def call_groq(prompt: str, max_tokens: int) -> list:
    return _llm.call_groq(prompt, max_tokens, config())


def call_gemini(prompt: str, max_tokens: int) -> list:
    return _llm.call_gemini(prompt, max_tokens, config())


def call_cerebras(prompt: str, max_tokens: int) -> list:
    return _llm.call_cerebras(prompt, max_tokens, config())


def call_mistral(prompt: str, max_tokens: int) -> list:
    return _llm.call_mistral(prompt, max_tokens, config())


def call_claude(prompt: str, max_tokens: int) -> list:
    return _llm.call_claude(prompt, max_tokens, config())


def call_model(prompt: str, max_tokens: int, provider: str) -> list:
    # Logged under "dining" unless a caller named something narrower.
    with _llm.logged_as(_llm.current_feature("dining")):
        return _llm.call_model(prompt, max_tokens, provider, config())


def call_free_provider(
    prompt: str,
    max_tokens: int,
    within_rate_limit: Optional[Callable[[str], bool]] = None,
) -> Tuple[str, list]:
    """Try the free providers in a random order, falling back on any failure.

    `within_rate_limit` stays a parameter rather than becoming an import: every
    existing caller passes `app.services.rate_limit.within_rate_limit`, which is
    now itself a binding onto the shared budget.
    """
    with _llm.logged_as(_llm.current_feature("dining")):
        return _llm.call_free_provider(prompt, max_tokens, config(), within_rate_limit)


def call_news_fallback(
    prompt: str,
    max_tokens: int,
    schema: dict,
    within_rate_limit: Optional[Callable[..., bool]] = None,
    thinking: bool = False,
) -> Tuple[str, list]:
    """Claude Haiku, for public news no free provider would read. Paid, so the
    caller tries `call_free_provider` first. `shared=False`: no other feature
    draws on this key, so nothing of it is held back for one."""
    allowed = None
    if within_rate_limit is not None:
        def allowed(key: str) -> bool:
            return within_rate_limit(key, shared=False)

    with _llm.logged_as(_llm.current_feature("dining")):
        return _llm.call_news_fallback(prompt, max_tokens, config(), schema, allowed, thinking)
