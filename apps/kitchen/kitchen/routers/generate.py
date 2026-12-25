"""Make Something: suggestions, components, and the on-demand cross-check.

A port of `server/routes/generate.js`. The UI only ever offers "Free" or
"Claude" — never a specific free provider by name. "Free" tries all four in a
random order and falls back on any failure; the response reports which one
actually answered, because the client needs that to pick a *different* one when
the cook clicks Validate.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List

from fastapi import APIRouter, HTTPException

from core import llm as _llm

from kitchen import prompts, providers

log = logging.getLogger("kitchen.generate")

router = APIRouter(prefix="/generate", tags=["generate"])

MAX_TOKENS = 2500
# How hard Sonnet thinks on the "Claude" path (output_config.effort). Its
# default is `high`, and that thinking came out of the 2,500 tokens above:
# ideas get `medium`, components (a list from a dish already chosen) `low`.
# core.llm.call_model adds thinking room on top of MAX_TOKENS.
CLAUDE_EFFORT = {"ideas": "medium", "components": "low"}


_WORDS = ("title", "cuisine", "protein", "difficulty", "why", "uses", "keeps", "pairs")
_LISTS = ("equipment", "tools")
_MINUTES = ("prepTime", "cookTime", "passiveTime")


def _number(value: Any, minutes: bool = False) -> int:
    """A count or a time as a number: 30, "30", "30 minutes" and, for a time, "1.5 hours" or "1 hr 20 min"."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return max(0, round(value)) if value == value and abs(value) < 100_000 else 0
    if not isinstance(value, str):
        return 0
    hours = re.search(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b", value, re.I) if minutes else None
    rest = value[hours.end():] if hours else value
    found = re.search(r"\d+(?:\.\d+)?", rest)
    return round((float(hours.group(1)) * 60 if hours else 0) + (float(found.group()) if found else 0))


def usable(items: Any) -> List[Dict[str, Any]]:
    """The model's suggestions in the shape the screen and a saved recipe expect. The free models each bend it their
    own way (a list for "one per line", "30 minutes" for a number, "Oven" for a list), and a list of ingredients
    stopped the whole tab. One without a title, ingredients or steps is dropped."""
    out: List[Dict[str, Any]] = []
    for raw in items if isinstance(items, list) else []:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        for key in _WORDS:
            if key in item:
                value = item[key]
                item[key] = ", ".join(str(v) for v in value) if isinstance(value, list) else \
                    str(value).strip() if isinstance(value, (str, int, float)) else ""
        for key in _LISTS:
            if key in item:
                value = item[key]
                value = value if isinstance(value, list) else re.split(r"\s*,\s*", value) if isinstance(value, str) else []
                item[key] = [v.strip() for v in value if isinstance(v, str) and v.strip()]
        for key in _MINUTES:
            if key in item:
                item[key] = _number(item[key], minutes=True)
        if "servings" in item:
            item["servings"] = _number(item["servings"])
        steps = item.get("instructions")
        item["ingredients"], item["instructions"] = prompts.as_lines(item.get("ingredients")), prompts.as_lines(steps)
        if isinstance(steps, list) and not re.match(r"\d", item["instructions"]):
            item["instructions"] = "\n".join(
                "{}. {}".format(n, line) for n, line in enumerate(item["instructions"].split("\n"), 1))
        if item.get("title") and item["ingredients"] and item["instructions"]:
            out.append(item)
    if not out:
        raise _llm.ProviderError("The answer had no whole recipe in it")
    return out


def _generate(label: str, body: Dict[str, Any], prompt_fn: Callable) -> Dict[str, Any]:
    # Every model call below lands in ai_log as "kitchen-<label>".
    with _llm.logged_as("kitchen-" + label):
        return _generate_logged(label, body, prompt_fn)


def _generate_logged(label: str, body: Dict[str, Any], prompt_fn: Callable) -> Dict[str, Any]:
    body = body or {}
    config = providers.config()
    prompt = prompt_fn(body)

    if body.get("provider") == "claude":
        # The one that costs real money, so it has its own tighter budget in
        # core/budget.py and is never reached by the free fallback.
        if not providers.within_budget("claude"):
            raise HTTPException(
                status_code=429, detail={"error": "Rate limit reached — try again later."}
            )
        try:
            items = _llm.call_model(prompt, MAX_TOKENS, "claude", config,
                                    effort=CLAUDE_EFFORT.get(label, "low"))
            return {"provider": "claude", "items": usable(items)}
        except Exception as exc:
            log.error("POST /api/generate/%s (claude) failed: %s", label, exc)
            raise HTTPException(status_code=502, detail={"error": str(exc)})

    try:
        provider, items = _llm.call_free_provider(
            prompt, MAX_TOKENS, config, providers.within_budget
        )
        return {"provider": provider, "items": usable(items)}
    except Exception as exc:
        log.error("POST /api/generate/%s (free) failed: %s", label, exc)
        raise HTTPException(status_code=502, detail={"error": str(exc)})


@router.get("/providers")
def free_providers() -> Dict[str, Any]:
    """The free rungs, each with the model family it runs now, read from the
    id it is configured with (`core.llm.families`). The "Validate with…"
    preview (web/src/sections/kitchen/providers.js) picks from these instead of
    a table of its own, which had NVIDIA as GLM while it ran Mistral Large 4
    (AI review Nov 19). The server still picks: this only previews."""
    families = _llm.families()
    return {"providers": [{"id": p, "label": _llm.provider_label(p), "family": families[p]}
                          for p in _llm.FREE_PROVIDERS]}


@router.post("/ideas")
def ideas(body: Dict[str, Any]) -> Dict[str, Any]:
    return _generate("ideas", body, prompts.ideas_prompt)


@router.post("/components")
def components(body: Dict[str, Any]) -> Dict[str, Any]:
    return _generate("components", body, prompts.components_prompt)


@router.post("/validate")
def validate(body: Dict[str, Any]) -> Dict[str, Any]:
    """Cross-check one not-yet-saved suggestion, on demand.

    Deliberately not automatic: critiquing every returned suggestion doubled
    token usage on every click regardless of whether anything was ever saved.

    `provider` is whichever one generated the suggestion; `alreadyChecked` is
    every free provider that has reviewed it in a prior click. The checker is
    the next one that has not — preferring a genuinely different model, since
    Groq and Cerebras serve the same one under two names.
    """
    body = body or {}
    recipe = body.get("recipe")
    if not recipe or not recipe.get("title") or not recipe.get("instructions"):
        raise HTTPException(
            status_code=400,
            detail={"error": "A recipe with title and instructions is required."},
        )

    origin = body.get("provider")
    if origin not in providers.FREE_PROVIDERS:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "Validation is only available for suggestions generated by a free provider."
            },
        )

    already = body.get("alreadyChecked")
    tried = [origin] + (already if isinstance(already, list) else [])
    checker = providers.next_unused_provider(tried)
    if not checker:
        raise HTTPException(
            status_code=400,
            detail={"error": "Every free provider has already reviewed this suggestion."},
        )
    if not providers.within_budget(checker):
        raise HTTPException(
            status_code=429, detail={"error": "Rate limit reached — try again later."}
        )

    try:
        validated = prompts.critique_once([recipe], checker, providers.config())
    except Exception as exc:
        log.error("POST /api/generate/validate (%s) failed: %s", checker, exc)
        raise HTTPException(status_code=502, detail={"error": str(exc)})

    return validated[0]["critique"]
