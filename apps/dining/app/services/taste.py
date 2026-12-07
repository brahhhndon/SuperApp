"""What kind of place a restaurant is, read from what is already recorded.

Two answers, both derived and never stored, so nothing is added to the Notion
database and nothing drifts from it:

  * **Cuisine families.** The Cuisine field is free text and specific on
    purpose ("Emilia-Romagna Pasta", "Live-Fire Italian", "French-Italian"),
    which is right for a card and useless for a filter with 21 values for 24
    places. Each is read into one or more families ("Italian"; "French" and
    "Italian"), by keywords. A cuisine nothing recognizes is "Other" rather
    than dropped, so a filter never hides a place.
  * **Occasion.** Casual, Date night or Special occasion, from price, how hard
    it is to book and Michelin stars. A guess from three fields, and labeled
    as one where it shows.

Families are checked in the order below, and a cuisine can belong to several:
"Italian-American Seafood" is Italian, American and Seafood.
"""

from __future__ import annotations

import re
from typing import List, Optional

# (family, keywords). Keywords are matched as whole words, lowercase.
FAMILIES = (
    ("Italian", ("italian", "pasta", "tuscan", "emilia", "romagna", "roman", "sicilian", "neapolitan",
                 "pizza", "pizzeria", "trattoria", "osteria")),
    ("French", ("french", "bistro", "brasserie", "parisian", "provencal")),
    ("American", ("american", "farm-to-table", "farm", "steakhouse", "steak", "burger", "southern",
                  "barbecue", "bbq", "diner")),
    ("Seafood", ("seafood", "oyster", "oysters", "fish", "raw bar")),
    ("Nordic", ("nordic", "scandinavian", "danish", "swedish", "norwegian")),
    ("Mediterranean", ("mediterranean", "greek", "levantine", "middle eastern", "israeli", "lebanese",
                       "turkish")),
    ("Spanish", ("spanish", "tapas", "basque", "catalan")),
    ("Caribbean", ("caribbean", "jamaican", "trinidadian", "haitian", "puerto rican", "cuban")),
    ("Chinese", ("chinese", "cantonese", "sichuan", "szechuan", "shanghainese", "dim sum", "hunan",
                 "dumpling", "dumplings")),
    ("Japanese", ("japanese", "sushi", "omakase", "izakaya", "ramen", "kaiseki", "yakitori", "udon",
                  "soba")),
    ("Korean", ("korean", "kbbq")),
    ("Thai", ("thai", "isan", "isaan")),
    ("Vietnamese", ("vietnamese", "pho", "banh mi")),
    ("Indian", ("indian", "south indian", "punjabi", "tandoori")),
    ("Mexican", ("mexican", "taqueria", "tacos", "oaxacan")),
    ("Latin American", ("peruvian", "argentinian", "argentine", "colombian", "brazilian", "latin")),
)
OTHER = "Other"

OCCASIONS = ("casual", "date", "special")
OCCASION_NAMES = {"casual": "Casual", "date": "Date night", "special": "Special occasion"}

_STARS = {"*", "**", "***"}


def _has(text: str, keyword: str) -> bool:
    return re.search(r"(?<![a-z]){}(?![a-z])".format(re.escape(keyword)), text) is not None


def families(cuisine: Optional[str]) -> List[str]:
    """The families a cuisine belongs to, in the order of FAMILIES."""
    text = (cuisine or "").strip().lower()
    if not text:
        return []
    found = [name for name, words in FAMILIES if any(_has(text, w) for w in words)]
    return found or [OTHER]


def occasion(price_tier: Optional[str], difficulty: Optional[str], michelin: Optional[str]) -> str:
    """casual, date or special.

    Special: four dollar signs, a Michelin star, or very hard to book.
    Casual: one or two dollar signs and not hard to book.
    Everything else is a date night.
    """
    price = (price_tier or "").count("$")
    difficulty = (difficulty or "").lower()
    if price >= 4 or (michelin or "") in _STARS or difficulty == "very_hard":
        return "special"
    if price and price <= 2 and difficulty not in ("hard", "very_hard"):
        return "casual"
    return "date"
