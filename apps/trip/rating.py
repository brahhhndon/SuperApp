"""How strongly a place is recommended, as every screen ranks it.

One module so the plan, near-me, the map and the explorer cannot disagree
about which place comes first. Two signals, kept apart because they answer
different questions:

  * **who** recommended it — how many of the three friends' lists it is on,
    with the first friend in `TRIP_FRIENDS` (the lead) breaking ties;
  * **how highly** the research rates it — the Priority tier and the Score
    behind it, which combine the friends' signals with Michelin, 50 Best and
    the guides.
"""

from __future__ import annotations

import os

from typing import Any, Dict, Optional, Tuple

# The friends whose lists and notes the trip's places carry, as Notion's column
# names: `TRIP_FRIENDS` in .env, comma-separated. The first one is the lead,
# whose list breaks ties. Placeholders until an install names its own.
DEFAULT_FRIENDS = ("Avery", "Blake", "Casey")


def friends() -> Tuple[str, ...]:
    """The trip's friends, the lead first."""
    named = tuple(n.strip() for n in (os.environ.get("TRIP_FRIENDS") or "").split(",") if n.strip())
    return named or DEFAULT_FRIENDS


# Who recommended a place, as the order to show it in. **How many of the
# friends' lists a place is on comes first, and the lead breaks ties.** Research
# picks, with no friend behind them, last. The ids are fixed; the labels name
# the lead (endorsements()).
GROUPS = ("all3", "two_lead", "two", "lead", "one", "research")


def endorsements() -> Tuple[Tuple[str, str], ...]:
    """Each group with its label, strongest first."""
    lead = friends()[0]
    return (
        ("all3", "All three"),
        ("two_lead", "{} + 1".format(lead)),
        ("two", "Two friends"),
        ("lead", lead),
        ("one", "One friend"),
        ("research", "Research"),
    )


# Walking minutes each is worth when ranking what is near: a place all three
# named is worth a few minutes' more walk than one nobody did.
ENDORSEMENT_CREDIT = {"all3": 6, "two_lead": 5, "two": 4, "lead": 4, "one": 2, "research": 0}

# The trip's Type column, grouped the way a person standing somewhere asks.
KINDS = {
    "eat": {"Tacos & street food", "Restaurants", "Mercados", "Panaderías & sweets"},
    "coffee": {"Cafés", "Panaderías & sweets"},
    "drink": {"Bars & cantinas", "Music & dancing"},
    "see": {"Sights & museums", "Parks & plazas", "Shops", "Mercados"},
}

# What a tier is worth when a place has no Score of its own: the floor of each
# band, as the research drew them (≥7 Must, ≥4.5 Worth it, ≥2.5 If nearby).
TIER_FLOOR = {"must": 7.0, "worth": 4.5, "nearby": 2.5, "none": 0.0}


def endorsement(place: Dict[str, Any]) -> Dict[str, Any]:
    """Which of the three friends recommended a place, and what that makes it.

    From the `From` column; a friend's own note on the place counts too, since
    727 places carry one and a note is a recommendation in their words.
    """
    named = set(place.get("from") or [])
    named |= {f["who"] for f in place.get("friends") or []}
    everyone = friends()
    lists = [f for f in everyone if f in named]
    lead = everyone[0] in lists
    if len(lists) == 3:
        group = "all3"
    elif len(lists) == 2:
        group = "two_lead" if lead else "two"
    elif len(lists) == 1:
        group = "lead" if lead else "one"
    else:
        group = "research"
    return {"lists": lists, "lead": lead, "group": group,
            "label": dict(endorsements())[group] if group not in ("one",) else lists[0]}


def tier(place: Dict[str, Any]) -> str:
    """The research's rating as one word: must, worth, nearby, or none."""
    priority = (place.get("priority") or "").lower()
    if "must" in priority:
        return "must"
    if "worth" in priority:
        return "worth"
    if "nearby" in priority:
        return "nearby"
    return "none"


def standout(place: Dict[str, Any]) -> bool:
    return (place.get("pick") or "").lower().endswith("standout")


def kind_of(place_type: Optional[str]) -> str:
    for kind, types in KINDS.items():
        if place_type in types:
            return kind
    return "other"


def rank(place: Dict[str, Any]) -> int:
    """How strongly the trip's own research rates a place. Lower is stronger."""
    t = tier(place)
    if t == "must":
        return 0
    if standout(place) or t == "worth":
        return 1
    return 2


def credit(place: Dict[str, Any]) -> int:
    """Walking minutes a place is worth: its friends, then its rating."""
    friends = ENDORSEMENT_CREDIT[endorsement(place)["group"]]
    return friends + {0: 3, 1: 1, 2: 0}[rank(place)]


def score(place: Dict[str, Any]) -> float:
    """The research's Score, or its tier's floor where the row has none."""
    value = place.get("score")
    if isinstance(value, (int, float)):
        return float(value)
    return TIER_FLOOR[tier(place)]
