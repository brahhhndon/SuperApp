"""kitchen's prompts, and the critique call that uses them.

These stay here rather than moving to `core/llm.py`. The provider *plumbing* is
shared — request shapes, failover, budget — but what to ask for is the feature's
own business, and a shared module full of one feature's cooking preferences
would be a shared module in name only.

The household preferences below come from CLAUDE.md, not from the client. This
is one box for two people, so cuisine direction, swaps and equipment are
properties of the kitchen rather than per-request customization. `focus` and
`shoppingMode` genuinely are per-request: a hero ingredient to build around, and
whether the cook is willing to shop.

Ported verbatim from `server/routes/generate.js` and `server/providers.js`.
Prompt text is behavior — a reworded instruction is a different model output —
so the strings are reproduced exactly, including the truncation lengths.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

from core import llm as _llm
from core.llm import LLMConfig, ProviderError

EQUIPMENT_LINE = (
    "Equipment: outdoor grill, oven, stovetop, air fryer, sous vide, Instant Pot, "
    "slow cooker, stand mixer, cast iron."
)

STRICT_SHOPPING = (
    "Use ONLY the on-hand ingredients and pantry staples listed above — don't "
    "require buying anything beyond at most one minor item."
)


def _joined(values: Optional[Sequence[str]]) -> str:
    return ", ".join(values or [])


def ideas_prompt(body: Dict[str, Any]) -> str:
    existing = "; ".join(body.get("existingTitles") or [])
    focus = body.get("focus")
    focus_line = "Center these specifically on using: {}.".format(focus) if focus else ""
    shopping_line = (
        STRICT_SHOPPING
        if body.get("shoppingMode") == "strict"
        else "It's fine if a suggestion needs a few additional ingredients from the "
        "store, as long as it makes good use of what's on hand."
    )
    return """I have these ingredients on hand: {on_hand}.
Pantry staples always available: {staples}.
{equipment}
We favor chicken and salmon, bold saucy flavors, Asian and Mexican/Southwestern, and want more Mediterranean and Italian. We swap Greek yogurt for sour cream, use whole wheat pasta, cauliflower rice, and less oil/butter. We rarely steam vegetables — default to roasting, baking, sauteing, grilling, or the air fryer instead. Weeknights allow 30-60 minutes of active cooking.
{focus_line}
{shopping_line}
Do NOT suggest anything close to these recipes we already have: {existing}

Suggest 3 dinners that make real use of the on-hand produce. Respond with ONLY a JSON array, no markdown fences, no preamble. Each object:
{{"title":"","cuisine":"Asian|Mexican / Southwestern|Mediterranean|Italian|Indian|Middle Eastern|American|French|Other","protein":"Chicken|Salmon|Shrimp|Turkey|Beef|Pork|Vegetarian|Tofu|Other seafood|n/a","prepTime":0,"cookTime":0,"passiveTime":0,"servings":4,"difficulty":"Easy|Medium|Hard","equipment":["Oven"],"tools":["every pan, bowl, and appliance the steps use"],"ingredients":"one per line with amounts","instructions":"1. ...\\n2. ...","why":"one sentence on what it uses up"}}
Rules: state 165°F for poultry and 125-130°F for salmon; every listed ingredient must appear in the instructions; name the equipment in the steps; put marinating/rising/chilling in passiveTime, not cookTime. Name the specific vessel for every cooking step (which pan, bowl, sheet, saucepan) and give oven temperatures. Never assume a pre-cooked grain — if the dish uses rice, farro, quinoa, or couscous, list it as a dry measure and include the step that cooks it.""".format(
        on_hand=_joined(body.get("onHand")),
        staples=_joined(body.get("pantryStaples")),
        equipment=EQUIPMENT_LINE,
        focus_line=focus_line,
        shopping_line=shopping_line,
        # 1400 characters, matching the JavaScript. A longer list crowds out the
        # instructions that follow it.
        existing=existing[:1400],
    )


def components_prompt(body: Dict[str, Any]) -> str:
    existing = "; ".join(body.get("existingTitles") or [])
    focus = body.get("focus")
    focus_line = (
        "Center these specifically on using: {}.".format(focus)
        if focus
        else "Prioritize whatever is most perishable or most likely to go to waste."
    )
    shopping_line = STRICT_SHOPPING if body.get("shoppingMode") == "strict" else ""
    return """I have these ingredients on hand: {on_hand}.
Pantry staples always available: {staples}.
{equipment}
We rarely steam vegetables — default to roasting, sauteing, grilling, or the air fryer.

Do NOT suggest full meals. Suggest 4 COMPONENTS — sauces, condiments, pickles, preserves, spreads, or simple preparations that each use just ONE or TWO of the on-hand ingredients and turn them into something that keeps or gets used across other dishes. Think pesto from basil, quick pickles from cucumbers, salsa from tomatoes, compote from fruit.
{focus_line}
{shopping_line}
Avoid duplicating these: {existing}

Respond with ONLY a JSON array, no markdown fences, no preamble. Each object:
{{"title":"","cuisine":"Italian|Mexican / Southwestern|Mediterranean|Middle Eastern|Asian|American|French|Other","protein":"n/a","prepTime":0,"cookTime":0,"passiveTime":0,"servings":8,"difficulty":"Easy|Medium|Hard","equipment":[],"tools":["every pan, bowl, and appliance the steps use"],"ingredients":"one per line with amounts","instructions":"1. ...\\n2. ...","uses":"which on-hand items it clears","keeps":"how long it stores and how","pairs":"2-3 specific ways to use it, referencing my saved recipes where they fit"}}
Rules: every listed ingredient must appear in the instructions; name any equipment in the steps; put chilling/resting in passiveTime, not cookTime; servings means rough yield in portions.""".format(
        on_hand=_joined(body.get("onHand")),
        staples=_joined(body.get("pantryStaples")),
        equipment=EQUIPMENT_LINE,
        focus_line=focus_line,
        shopping_line=shopping_line,
        existing=existing[:900],
    )


def critique_prompt(items: Sequence[Dict[str, Any]]) -> str:
    """A second opinion on these specific recipes, not a request for new ideas."""
    compact = [
        {
            "i": i,
            "title": it.get("title"),
            "ingredients": it.get("ingredients"),
            "instructions": it.get("instructions"),
        }
        for i, it in enumerate(items)
    ]
    return """Review these {count} recipes for correctness. For each, check: poultry states a 165°F doneness check, salmon states 125-130°F (unless sous vide), every listed ingredient appears in the instructions, any named equipment is actually used in the steps, and there's no glaring technique or food-safety problem.

Recipes (JSON):
{payload}

Respond with ONLY a JSON array, the same length and order as the input, no markdown fences, no preamble. Each object: {{"ok": true|false, "note": "one short sentence describing the problem, or empty string if none", "fix": {{"ingredients": "the FULL corrected ingredients list, one per line, same format as the input", "instructions": "the FULL corrected numbered instructions, same format as the input"}}}}. Omit "fix" (or set it to null) when ok is true. When ok is false, "fix" must be the complete corrected ingredients and instructions with the flagged problem actually resolved — not a description of the change — leaving everything else about the recipe the same.""".format(
        count=len(items),
        # separators match JSON.stringify's compact output; Python's default
        # adds a space after ':' and ',' and would send a different payload.
        payload=json.dumps(compact, separators=(",", ":"), ensure_ascii=False),
    )


def improvement_prompt(recipe: Dict[str, Any], request: str) -> str:
    """A change the cook asked for, not a problem the model found.

    The array-of-one-object response shape is a convention, so this can reuse
    the same provider plumbing as everything else rather than teaching it a
    second shape.
    """
    return """Here is a recipe:

Title: {title}
Ingredients:
{ingredients}

Instructions:
{instructions}

The cook wants this change: "{request}"

Rewrite the ingredients and instructions to incorporate that change, keeping everything else about the recipe the same — same dish, same general structure and equipment — and only changing what's needed to make the requested improvement.

Respond with ONLY a JSON array containing exactly one object, no markdown fences, no preamble: [{{"ingredients": "the FULL updated ingredients list, one per line, same format as the input", "instructions": "the FULL updated numbered instructions, same format as the input"}}].""".format(
        title=recipe.get("title"),
        ingredients=recipe.get("ingredients"),
        instructions=recipe.get("instructions"),
        request=request,
    )


def critique_once(
    items: Sequence[Dict[str, Any]], provider: str, config: LLMConfig
) -> List[Dict[str, Any]]:
    """Send the batch, parse the verdicts, merge them onto the items.

    Raises on any failure — a live request wants to fail soft and return the
    suggestions uncritiqued, a batch audit wants to know. That decision belongs
    to the caller, not here.

    `max_tokens` scales with batch size: a flagged item's `fix` is a full
    rewrite, and one truncated fix breaks JSON parsing for the whole batch.
    """
    max_tokens = 500 + len(items) * 1500
    # Through the module, not a bound name: `from core.llm import call_model`
    # would copy the function into this namespace, and a test patching
    # core.llm.call_model would silently miss it — which is exactly how these
    # tests once made a real API call.
    with _llm.logged_as(_llm.current_feature("kitchen-critique")):
        verdicts = _llm.call_model(critique_prompt(items), max_tokens, provider, config)
    if not isinstance(verdicts, list) or len(verdicts) != len(items):
        raise ProviderError(
            "Critique response shape mismatch (expected {} verdicts, got {})".format(
                len(items),
                len(verdicts) if isinstance(verdicts, list) else type(verdicts).__name__,
            )
        )

    out = []
    for item, verdict in zip(items, verdicts):
        if not isinstance(verdict, dict) or not isinstance(verdict.get("ok"), bool):
            out.append(dict(item))
            continue
        fix = verdict.get("fix")
        usable_fix = (
            not verdict["ok"]
            and isinstance(fix, dict)
            and isinstance(fix.get("ingredients"), str)
            and isinstance(fix.get("instructions"), str)
        )
        merged = dict(item)
        merged["critique"] = {
            "provider": provider,
            "ok": verdict["ok"],
            "note": verdict.get("note") or "",
            "fix": (
                {"ingredients": fix["ingredients"], "instructions": fix["instructions"]}
                if usable_fix
                else None
            ),
        }
        out.append(merged)
    return out
