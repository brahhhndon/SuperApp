"""What is being cooked, and when — plus the shopping list that follows from it.

The cook log has always been retrospective: it records a meal after it happened.
There was nothing for "Tuesday is the braise", so dining could plan a night out
and kitchen could only remember a night in.

The shopping list is the reason the plan is worth keeping. The pantry already
knows what is on hand and `matcher.py` already decides whether an ingredient
line is covered by it — that machinery existed and was only ever used to
decorate a suggestion. Pointed at a week of planned meals it answers the
question the app is actually for: what do I need to buy.
"""

from __future__ import annotations

import re
from datetime import date as date_type
from datetime import timedelta
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from core import attribution
from kitchen import notion_sync, repo
from kitchen.deps import get_session
from kitchen.matcher import cover_line
from kitchen.shopping import nothing_to_buy
from kitchen.shape import row_to_planned_meal

router = APIRouter(tags=["planner"])

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Section headers inside an ingredient list ("Dough:", "For rolling:") are
# structure, not things to buy. Same list the coverage bar already skips.
_HEADING = re.compile(
    r"^(dough|filling|syrup|sauce|frosting|for rolling|glaze|topping|marinade)\s*:",
    re.IGNORECASE,
)


def _valid_date(value: str):
    """A real calendar date, or None. Shape *and* range — a regex alone accepts
    2026-13-45, which then either raises somewhere else or is stored as a day
    that does not exist."""
    text = str(value or "").strip()
    if not _ISO.match(text):
        return None
    try:
        return date_type.fromisoformat(text)
    except ValueError:
        return None


def _require_date(value: str, field: str) -> date_type:
    parsed = _valid_date(value)
    if parsed is None:
        raise HTTPException(
            status_code=400,
            detail={"error": "{} must be a real date, as YYYY-MM-DD".format(field)},
        )
    return parsed


@router.get("/planned")
def list_planned(
    start: str = "", end: str = "", session: Session = Depends(get_session, scope="function")
) -> List[Dict[str, Any]]:
    """Planned meals in a window. Defaults to the coming week."""
    if not start:
        first = date_type.today()
    else:
        first = _require_date(start, "start")
    last = _require_date(end, "end") if end else first + timedelta(days=6)
    if last < first:
        raise HTTPException(status_code=400, detail={"error": "end is before start"})
    # A window nobody asked for should not be able to read the whole table.
    if (last - first).days > 120:
        last = first + timedelta(days=120)
    return repo.list_planned(session, first.isoformat(), last.isoformat())


def _servings(value: Any) -> Any:
    """Servings for a planned meal: a whole number from 1 to 50, or None for
    "as the recipe makes". Notion's This Week has the same Servings column."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise HTTPException(status_code=400, detail={"error": "servings must be a number from 1 to 50"})
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail={"error": "servings must be a number from 1 to 50"})
    if number != int(number) or not 1 <= number <= 50:
        raise HTTPException(status_code=400, detail={"error": "servings must be a number from 1 to 50"})
    return int(number)


@router.post("/planned", status_code=status.HTTP_201_CREATED)
def add_planned(
    body: Dict[str, Any], session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    _require_date(body.get("date"), "date")
    if not (body.get("recipeId") or str(body.get("title") or "").strip()):
        # The free-text half is not a fallback: half of planning a week is
        # "something with the chicken" before a recipe has been picked, and
        # demanding an id at that moment is what makes a planner go unused.
        raise HTTPException(
            status_code=400,
            detail={"error": "a planned meal needs a recipe or a title"},
        )
    if body.get("recipeId") and repo.get_recipe_row(session, body["recipeId"]) is None:
        raise HTTPException(status_code=404, detail={"error": "recipe not found"})
    body = {**body, "servings": _servings(body.get("servings"))}
    meal = repo.add_planned(session, body)
    attribution.note(session, attribution.added, "meal", meal["id"])
    notion_sync.after_change("week")
    return meal


@router.patch("/planned/{planned_id}")
def change_planned(
    planned_id: str, body: Dict[str, Any], session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    """How many it is for: `{"servings": 4}`, or null for as the recipe
    makes. The List scales the meal's ingredients by it."""
    row = repo.get_planned(session, planned_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"error": "not found"})
    if "servings" not in (body or {}):
        raise HTTPException(status_code=400, detail={"error": "nothing to change"})
    row.servings = _servings(body.get("servings"))
    session.flush()
    attribution.note(session, attribution.edited, "meal", row.id)
    notion_sync.after_change("week")
    title = ""
    if row.recipe_id:
        found = repo.get_recipe_row(session, row.recipe_id)
        title = found.title if found else ""
    return row_to_planned_meal(row, title)


@router.delete("/planned/{planned_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_planned(planned_id: str, session: Session = Depends(get_session, scope="function")) -> Response:
    row = repo.get_planned(session, planned_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"error": "not found"})
    notion_sync.meal_deleted(planned_id)
    session.delete(row)
    notion_sync.after_change("week")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/shopping-list")
def shopping_list(
    start: str = "", end: str = "", session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    """What the planned meals need that the pantry does not already have.

    Grouped by ingredient line rather than parsed into quantities. Parsing "2
    cups flour, plus more for dusting" into an amount is a different and much
    harder problem, and getting it subtly wrong in a shopping list is worse than
    not attempting it — you would trust the number. Each line says which meals
    wanted it instead, which is what you actually need standing in the shop.
    """
    first = _require_date(start, "start") if start else date_type.today()
    last = _require_date(end, "end") if end else first + timedelta(days=6)
    if last < first:
        raise HTTPException(status_code=400, detail={"error": "end is before start"})

    planned = repo.list_planned(session, first.isoformat(), last.isoformat())
    pantry = repo.read_pantry(session)
    on_hand = list(pantry.get("veg", [])) + list(pantry.get("protein", []))
    staples = list(pantry.get("pantry", []))

    needed: Dict[str, Dict[str, Any]] = {}
    covered = 0
    no_recipe: List[str] = []

    for meal in planned:
        recipe_id = meal.get("recipeId")
        if not recipe_id:
            # An idea rather than a recipe. It has no ingredients to read, and
            # saying so is better than leaving it silently out of the list.
            no_recipe.append(meal.get("title") or "Untitled")
            continue
        recipe = repo.load_full(session, recipe_id)
        if not recipe:
            continue
        for line in (recipe.get("ingredients") or "").split("\n"):
            line = line.strip()
            if not line or _HEADING.match(line):
                continue
            match = cover_line(line, on_hand, staples)
            if match is None and nothing_to_buy(line):
                continue                       # water, ice: nothing to buy
            if match is not None and match.get("covered"):
                covered += 1
                continue
            entry = needed.setdefault(line.lower(), {"item": line, "forMeals": []})
            title = meal.get("title") or recipe.get("title") or ""
            if title and title not in entry["forMeals"]:
                entry["forMeals"].append(title)

    return {
        "start": first.isoformat(),
        "end": last.isoformat(),
        "meals": len(planned),
        "alreadyHave": covered,
        "withoutRecipe": no_recipe,
        "items": sorted(needed.values(), key=lambda i: i["item"].lower()),
    }
