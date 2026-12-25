"""Read a menu from a photo: dishes in English beside the original, with prices.

Phase 4.10. On the trip, a menu in another language at a table is the moment this is
for: the dish names translated, each price as printed (the app shows dollars
beside it), and a short flag on anything worth asking the waiter about. The prompt names
the trip's city and its currency (config.py); Mexico City's, in pesos, by default.

What it is careful about:

  * **Nothing is kept.** The photo is read and dropped; only the list goes
    back. A menu is public, which is why free Gemini may read it at all
    (docs/specs/ai.md), and keeping the photo would make it something else.
  * **Prices are what is printed, or nothing.** The model is told to give a
    number only when it can read one and null otherwise, and anything that is
    not a number comes back as null. The card says the reading is the model's
    and to check the menu, because a misread "$180" is the one error that
    costs money.
  * **A list, never prose.** Each row is one dish with fixed fields; anything
    else in the reply is dropped.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from apps.trip import config as trip_config
from core import llm

MAX_BYTES = 8 * 1024 * 1024
MAX_ITEMS = 80
MAX_PRICE = 100_000_000      # a dish is 150,000 in dong and more in rupiah: past this it is not a price
MAX_TOKENS = 12000           # about 80 dishes at 70 tokens each, twice over; the model thinks in the same room
TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}

# {city} and {currency_word} are filled by `prompt()`. Not `str.format`: the JSON in it is full of braces.
PROMPT_TEMPLATE = """This is a photo of a restaurant or bar menu in {city}.

Return ONLY a JSON array, one object per dish or drink, in the order printed:
{"original": the name exactly as printed,
 "english": a short plain English translation of the name (and what it is, if the name alone would not say),
 "price": the price in {currency_word} as a number, or null if none is printed or you cannot read it,
 "section": the menu heading it sits under, or "",
 "ask": a few words only if it is worth asking the waiter about (very spicy, market price, sold by weight, contains pork or seafood that the name hides), else ""}

Never invent a dish or a price. If the photo is not a menu, return []."""


def prompt(cfg: Optional[trip_config.TripConfig] = None) -> str:
    """The menu prompt for a trip (Mexico City's when none): its city and its currency's word."""
    cfg = cfg or trip_config.get()
    return PROMPT_TEMPLATE.replace("{city}", cfg.city).replace("{currency_word}", cfg.currency_word)


# Mexico City's, as it has always read.
PROMPT = PROMPT_TEMPLATE.replace("{city}", trip_config.DEFAULT_CITY).replace(
    "{currency_word}", trip_config.CURRENCIES[trip_config.DEFAULT_CURRENCY][0])


class MenuError(Exception):
    pass


def _price(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if 0 < value < MAX_PRICE else None
    if isinstance(value, str):
        found = re.findall(r"\d+(?:[.,]\d+)*", value)
        # "2 x 180" is not one price, and neither is a range.
        return _price(amount(found[0])) if len(found) == 1 else None
    return None


def amount(written: str) -> Optional[float]:
    """An amount as printed, whichever way its separators go: "5,500", "12,50", "1.200", "1.234,50". The last one is
    a decimal point when one or two digits follow it, a thousands mark when three do; None when it is neither.
    The notes' prices are read the same way (web/src/sections/trip/money.js amountOf)."""
    whole, cents = written, ""
    last = re.fullmatch(r"(.*)([.,])(\d{1,2})", written)
    if last and last.group(2) not in last.group(1):
        whole, cents = last.group(1), last.group(3)
    if not re.fullmatch(r"\d+|\d{1,3}(?:,\d{3})+|\d{1,3}(?:\.\d{3})+", whole):
        return None
    return float(re.sub(r"[.,]", "", whole) + ("." + cents if cents else ""))


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, (str, int, float)) else ""


def tidy(reply: list) -> List[Dict[str, Any]]:
    """The model's rows, each with the four fields and nothing else."""
    out: List[Dict[str, Any]] = []
    for row in reply or []:
        if not isinstance(row, dict):
            continue
        original = _text(row.get("original"), 120)
        if not original:
            continue
        out.append({
            "original": original,
            "english": _text(row.get("english"), 200),
            "price": _price(row.get("price")),
            "section": _text(row.get("section"), 80),
            "ask": _text(row.get("ask"), 120),
        })
    return out


class MenuOverBudget(Exception):
    """The hour's AI budget is spent: a 429, and no photo is sent."""


def read(image: bytes, mime: str, config: Optional[llm.LLMConfig] = None,
         trip_id: Optional[str] = None, within_budget=None) -> Dict[str, Any]:
    if not image:
        raise MenuError("there is no photo")
    if len(image) > MAX_BYTES:
        raise MenuError("that photo is over 8 MB; the app shrinks one before sending it")
    mime = (mime or "").lower()
    if mime not in TYPES:
        raise MenuError("a menu has to be a photo (JPEG, PNG, WebP or HEIC)")
    # The menu reader spends the AI budget like every other model call (core/access.py says so); it is asked
    # first, before the photo goes anywhere (review 2026-11-15).
    if within_budget is not None and not within_budget("gemini"):
        raise MenuOverBudget("the hour's AI budget is spent: try the menu again in a little while")
    try:
        model, reply, cut = llm.call_gemini_vision(prompt(trip_config.get(trip_id)), image, mime, MAX_TOKENS,
                                                   config or llm.LLMConfig.from_env(), feature="menu")
    except llm.ProviderError as exc:
        raise MenuError("the menu could not be read just now: {}".format(exc)) from exc
    items = tidy(reply)
    return {
        "items": items[:MAX_ITEMS],
        # A list that stops partway looks like the whole menu, so the card says when it isn't.
        "partial": cut or len(items) > MAX_ITEMS,
        "model": model,
        "read_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
