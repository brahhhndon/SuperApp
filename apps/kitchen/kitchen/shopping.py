"""The shared shopping list: built from the week, added to by hand, checked off
on two phones (the List tab; docs/specs/recipe-box.md, List).

Built from the week means: every planned meal's ingredient lines, each scaled
by the servings planned over the servings the recipe makes, less what the
pantry covers (`matcher.cover_line`, the same test the old list used), parsed
and added up by `grocery.combine`. The result is written as `plan` rows whose
id comes from the item, so building again updates "flour" in place: its check
mark, its aisle and its id survive, and a phone holding the list still points
at the same row.

Writes are item by item, like the pantry's. Two phones each checking a
different item both land. A check is "make it checked", not "toggle it", so
two people checking the same item at once agree rather than undo each other;
that is why a check needs no conflict test. A rename or an aisle move names
what it saw (`was`), and a field someone else changed since is a 409 with the
item as it is now.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kitchen import grocery, repo
from kitchen.db import ShoppingAisle, ShoppingItem, ShoppingState
from kitchen.matcher import ALWAYS, cover_line, ing_tokens, split_parts

AISLE_ORDER = {name: i for i, name in enumerate(grocery.AISLES)}


class Conflict(Exception):
    """A field changed on another phone since this one read it."""

    def __init__(self, fields: List[str], item: Dict[str, Any]):
        super().__init__(", ".join(fields))
        self.fields = fields
        self.item = item


class NotFound(Exception):
    pass


class OtherWeek(Exception):
    """The list is built for a different week, and the build did not say to
    replace it. Opening the List for another week on one phone must never
    rebuild the list the other phone is shopping from."""


def _carries_on(state: ShoppingState, start: str, end: str) -> bool:
    """The same list, or that list with days added at either end. This week starts
    today and moves on a day at a time (Dec 28 2026), so the list a shop was
    done from keeps its checks; days that are over may drop off its front."""
    return start <= state.end_date <= end


def _day(iso: str, days: int) -> str:
    return (date.fromisoformat(iso) + timedelta(days=days)).isoformat()


def _needs_again(session: Session, state: ShoppingState, start: str, end: str) -> Callable[[ShoppingItem], bool]:
    """Whether a line bought or taken off for the list as it was is wanted again
    on the list from `start` to `end`: a day added needs it, or its own days now
    need another amount. Not whether the total moved: an onion bought for a meal
    that is over, and one for a day just added, are both "1"."""
    before = {i["key"]: i["amount"] for i in needed(session, state.start_date, state.end_date)["items"]}
    added = set()
    for first, last in ((start, _day(state.start_date, -1)), (_day(state.end_date, 1), end)):
        if first <= last:
            added |= {i["key"] for i in needed(session, first, last)["items"]}
    return lambda row: row.key in added or row.amount != before.get(row.key)


def nothing_to_buy(line: str) -> bool:
    """Water or ice and nothing else. `cover_line` answers None for these and
    also for a line whose every word it reads as noise ("1 cup half-and-half",
    "1/2 tsp ground cloves"); only the first is safe to leave off a list
    (review, Nov 15 2026)."""
    bares = [" ".join(ing_tokens(part)) for part in split_parts(line)]
    return any(ALWAYS.match(b) for b in bares) and all(ALWAYS.match(b) or not b for b in bares)


def recipe_lines(recipe: Dict[str, Any]) -> List[str]:
    """A recipe's ingredients, one line for each thing to buy, headings left out."""
    return [piece for line in (recipe.get("ingredients") or "").split("\n")
            if line.strip() and not grocery.HEADING.match(line.strip())
            for piece in grocery.split_line(line)]


def plan_id(key: str) -> str:
    return "plan-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def servings_factor(meal_servings: Any, recipe_servings: Any) -> float:
    """Planned servings over the servings the recipe makes; 1 when either is
    missing or not a positive number (a recipe with no yield is cooked as
    written)."""
    try:
        want, makes = float(meal_servings), float(recipe_servings)
    except (TypeError, ValueError):
        return 1.0
    if want <= 0 or makes <= 0:
        return 1.0
    return want / makes


def needed(session: Session, start: str, end: str) -> Dict[str, Any]:
    """What the meals planned from `start` to `end` need that the pantry does
    not have, added up. Nothing is written."""
    planned = repo.list_planned(session, start, end)
    pantry = repo.read_pantry(session)
    on_hand = list(pantry.get("veg", [])) + list(pantry.get("protein", []))
    staples = list(pantry.get("pantry", []))
    entries: List[Dict[str, Any]] = []
    covered = 0
    no_recipe: List[str] = []
    scaled: List[Dict[str, Any]] = []
    for meal in planned:
        if not meal.get("recipeId"):
            no_recipe.append(meal.get("title") or "Untitled")
            continue
        recipe = repo.load_full(session, meal["recipeId"])
        if not recipe:
            continue
        title = meal.get("title") or recipe.get("title") or ""
        factor = servings_factor(meal.get("servings"), recipe.get("servings"))
        if factor != 1:
            scaled.append({"title": title, "servings": meal.get("servings"), "makes": recipe.get("servings")})
        for line in recipe_lines(recipe):
            match = cover_line(line, on_hand, staples)
            if match is None and nothing_to_buy(line):
                continue                       # water, ice: nothing to buy
            if match is not None and match.get("covered"):
                covered += 1
                continue
            parsed = grocery.parse_line(line)
            if parsed is None:
                continue
            entries.append({**grocery.scale(parsed, factor), "meal": title})
    items = grocery.combine(entries)
    return {"start": start, "end": end, "meals": len(planned), "alreadyHave": covered,
            "withoutRecipe": no_recipe, "scaled": scaled, "items": items}


def fingerprint(items: List[Dict[str, Any]]) -> str:
    shape = sorted((i["key"], i["amount"], i["text"], i["forMeals"]) for i in items)
    return hashlib.sha256(json.dumps(shape).encode("utf-8")).hexdigest()[:16]


def _overrides(session: Session) -> Dict[str, str]:
    return {row.key: row.aisle for row in session.scalars(select(ShoppingAisle))}


def _shape(row: ShoppingItem) -> Dict[str, Any]:
    return {
        "id": row.id, "source": row.source, "name": row.name, "amount": row.amount,
        "text": row.line_text or row.name, "aisle": row.aisle,
        "forMeals": json.loads(row.for_meals or "[]"), "lines": json.loads(row.lines or "[]"),
        "checked": bool(row.checked), "checkedBy": row.checked_by, "addedBy": row.added_by,
        "version": row.version,
    }


def view(session: Session) -> Dict[str, Any]:
    """The list as both phones see it, and whether the week changed since it
    was built (`stale`): a meal planned in Notion, servings changed, the
    pantry restocked."""
    state = session.get(ShoppingState, 1)
    rows = list(session.scalars(select(ShoppingItem).where(ShoppingItem.cleared == 0)))
    rows.sort(key=lambda r: (AISLE_ORDER.get(r.aisle, len(AISLE_ORDER)), bool(r.checked), r.name.lower()))
    out: Dict[str, Any] = {"items": [_shape(r) for r in rows], "aisles": list(grocery.AISLES)}
    if state is None:
        out.update({"window": None, "stale": True, "meals": 0, "alreadyHave": 0,
                    "withoutRecipe": [], "scaled": []})
        return out
    fresh = needed(session, state.start_date, state.end_date)
    out.update({
        "window": {"start": state.start_date, "end": state.end_date}, "builtAt": state.built_at,
        "stale": fingerprint(fresh["items"]) != state.fingerprint,
        "meals": fresh["meals"], "alreadyHave": fresh["alreadyHave"],
        "withoutRecipe": fresh["withoutRecipe"], "scaled": fresh["scaled"],
    })
    return out


def build(session: Session, start: str, end: str, person: str, replace: bool = False) -> Dict[str, Any]:
    """Write the week's needs as `plan` rows; hand-added rows are untouched.

    A line still needed keeps its id, check and aisle. One whose meals changed
    is updated and keeps its check; one whose days need another amount is
    unchecked if it was checked (you bought two lemons; now they need three). A
    cleared line stays cleared unless its amount changed. A line the week no
    longer needs goes. Another week's build unchecks and uncovers every line.

    Days added to the list's own carry it on (`_carries_on`): no `replace` is
    needed, and a check stays unless an added day needs the thing too. Building a different week than the
    one the list holds replaces it, so it takes `replace` (the person said so);
    without it, `OtherWeek`.
    """
    state = session.get(ShoppingState, 1)
    new_week = state is None or not _carries_on(state, start, end)
    if state is not None and new_week and not replace:
        raise OtherWeek()
    # Another week's list starts clean: what was bought or cleared last week
    # says nothing about next week, even for the same amount of the same thing.
    fresh = needed(session, start, end)
    wanted = (lambda row: True) if new_week else _needs_again(session, state, start, end)
    overrides = _overrides(session)
    existing = {r.id: r for r in session.scalars(select(ShoppingItem).where(ShoppingItem.source == "plan"))}
    for item in fresh["items"]:
        rid = plan_id(item["key"])
        aisle = overrides.get(item["key"]) or grocery.aisle_for(item["key"])
        meals = json.dumps(item["forMeals"])
        lines = json.dumps(item["lines"])
        row = existing.pop(rid, None)
        if row is None:
            session.add(ShoppingItem(id=rid, source="plan", key=item["key"], name=item["name"],
                                     amount=item["amount"], line_text=item["text"], aisle=aisle,
                                     for_meals=meals, lines=lines, added_by=person))
            continue
        again = wanted(row)                       # before the row takes the new amount
        changed = row.amount != item["amount"] or row.for_meals != meals or row.line_text != item["text"] or row.lines != lines
        if changed:
            row.amount, row.line_text, row.for_meals, row.lines = item["amount"], item["text"], meals, lines
            row.name = item["name"]
        if again:
            # On the same days only a different amount undoes a check or a
            # "have it": the same amount for another meal is still bought.
            if row.checked or row.cleared:
                changed = True
            row.checked, row.checked_by, row.cleared = 0, None, 0
        if row.aisle != aisle:
            row.aisle = aisle
            changed = True
        if changed:
            row.version += 1
            row.updated_at = _now(session)
    for gone in existing.values():
        session.delete(gone)
    # Typed lines cleared before this build are past their Undo.
    for old in session.scalars(select(ShoppingItem).where(
            ShoppingItem.source == "manual", ShoppingItem.cleared == 1)):
        session.delete(old)
    if state is None:
        state = ShoppingState(id=1, start_date=start, end_date=end)
        session.add(state)
    state.start_date, state.end_date = start, end
    state.fingerprint = fingerprint(fresh["items"])
    state.built_at = _now(session)
    session.flush()
    return view(session)


def _now(session: Session) -> str:
    """SQLite's own clock, in its own format, so the columns sort together."""
    return session.execute(select(func.datetime("now"))).scalar_one()


def _read_typed(typed: str) -> tuple[Optional[Dict[str, Any]], str]:
    """A typed line parsed, and its key. "milk, eggs, bread" is one line with
    several things in it, so it is never taken for milk alone."""
    parsed = grocery.parse_line(typed) if len(grocery.split_line(typed)) == 1 else None
    return parsed, parsed["key"] if parsed else typed.lower()


def _add_amount(row: ShoppingItem, typed: str, parsed: Optional[Dict[str, Any]]) -> Optional[bool]:
    """Put a second amount on a line already there: "1 lemon", then "4 lemons",
    is 5 lemons. True when the line changed, False when it already says it,
    None when the two cannot be added (a cup and a gram)."""
    if parsed is None or parsed["qty"] is None or typed.lower() == row.line_text.lower():
        return False
    there = grocery.parse_line(row.line_text)
    if there is None or there["qty"] is None:
        row.line_text = typed
        row.amount = grocery.amount_text(parsed["qty"], parsed["unit"])
        return True
    if there["family"] != parsed["family"] or (there["family"] is None and there["unit"] != parsed["unit"]):
        return None
    both = grocery.combine([{**there, "meal": ""}, {**parsed, "meal": ""}])[0]
    row.line_text, row.amount = both["text"], both["amount"]
    return True


def add_manual_with_status(session: Session, words: str, person: str) -> tuple[Optional[Dict[str, Any]], bool]:
    """A line typed in: "paper towels", "2 lb chicken thighs". Returns `(item, created)`.
    Something already on the list and not checked returns `(existing, False)`, with
    this amount added to it."""
    typed = " ".join(str(words or "").split())[:200]
    if not typed:
        return None, False
    parsed, key = _read_typed(typed)
    for row in session.scalars(select(ShoppingItem).where(
            ShoppingItem.source == "manual", ShoppingItem.key == key, ShoppingItem.checked == 0,
            ShoppingItem.cleared == 0)):
        changed = _add_amount(row, typed, parsed)
        if changed is None:
            continue
        if changed:
            row.version += 1
            row.updated_at = _now(session)
            session.flush()
        return _shape(row), False
    aisle = _overrides(session).get(key) or grocery.aisle_for(key)
    amount = ""
    if parsed and parsed.get("qty") is not None:
        amount = grocery.amount_text(parsed["qty"], parsed.get("unit"))
    row = ShoppingItem(id=repo.new_id(), source="manual", key=key, name=parsed["name"] if parsed else typed,
                       amount=amount, line_text=typed, aisle=aisle, added_by=person)
    session.add(row)
    session.flush()
    return _shape(row), True


def add_manual(session: Session, words: str, person: str) -> Optional[Dict[str, Any]]:
    """A line typed in: "paper towels", "2 lb chicken thighs". Kept as typed;
    parsed only for its aisle and for spotting the same thing twice. Adding
    something already on the list and not checked adds its amount, not a line."""
    item, _created = add_manual_with_status(session, words, person)
    return item


def change_item(session: Session, item_id: str, body: Dict[str, Any], person: str) -> Dict[str, Any]:
    """`checked`, `aisle` and (a typed-in line only) `text`. `was` is what
    `aisle`/`text` were when the screen read them."""
    row = session.get(ShoppingItem, item_id)
    if row is None or row.cleared:
        raise NotFound(item_id)
    was = body.get("was") if isinstance(body.get("was"), dict) else {}
    current = _shape(row)
    stale = sorted(f for f in ("aisle", "text") if f in was and f in body and was[f] != current[f])
    if stale:
        raise Conflict(stale, current)

    if "checked" in body and not isinstance(body["checked"], bool):
        raise ValueError("checked must be true or false")
    if "text" in body and not isinstance(body["text"], str):
        raise ValueError("text must be text")
    if "checked" in body:
        want = 1 if body["checked"] else 0
        if row.checked != want:
            row.checked = want
            row.checked_by = person if want else None
    if "aisle" in body and body["aisle"] != row.aisle:
        aisle = str(body["aisle"])
        if aisle not in AISLE_ORDER:
            raise ValueError("aisle must be one of: {}".format(", ".join(grocery.AISLES)))
        # Remembered for the item, and applied to every line of it now.
        found = session.get(ShoppingAisle, row.key)
        if found is None:
            session.add(ShoppingAisle(key=row.key, aisle=aisle))
        else:
            found.aisle = aisle
        for same in session.scalars(select(ShoppingItem).where(ShoppingItem.key == row.key)):
            if same.aisle != aisle:
                same.aisle = aisle
                if same is not row:
                    same.version += 1
    if "text" in body:
        if row.source != "manual":
            raise ValueError("only a line you typed can be renamed")
        typed = " ".join(str(body["text"] or "").split())[:200]
        if not typed:
            raise ValueError("a line needs words")
        parsed, row.key = _read_typed(typed)
        row.line_text = typed
        row.name = parsed["name"] if parsed else typed
        row.amount = grocery.amount_text(parsed["qty"], parsed.get("unit")) if parsed and parsed.get("qty") is not None else ""
    row.version += 1
    row.updated_at = _now(session)
    session.flush()
    return _shape(row)


def _drop(row: ShoppingItem) -> None:
    """Off the list, but kept, so Undo can put it back as it was (`restore`)
    and building again does not put a planned line straight back. A typed
    line cleared is gone for good at the next build."""
    row.cleared = 1
    row.version += 1


def remove_item(session: Session, item_id: str) -> None:
    row = session.get(ShoppingItem, item_id)
    if row is None or row.cleared:
        raise NotFound(item_id)
    _drop(row)
    session.flush()


def restore(session: Session, ids: List[str]) -> int:
    """Undo for Clear checked, Have it and Remove: the lines come back as they were."""
    rows = list(session.scalars(select(ShoppingItem).where(
        ShoppingItem.id.in_([str(i) for i in ids]), ShoppingItem.cleared == 1)))
    for row in rows:
        row.cleared = 0
        row.version += 1
    session.flush()
    return len(rows)


def clear_checked(session: Session, ids: Optional[List[str]] = None) -> int:
    """Everything checked, or only `ids` of it: the ones this screen showed as
    checked. One the other phone unchecked since stays."""
    query = select(ShoppingItem).where(ShoppingItem.checked == 1, ShoppingItem.cleared == 0)
    if ids is not None:
        query = query.where(ShoppingItem.id.in_([str(i) for i in ids]))
    rows = list(session.scalars(query))
    for row in rows:
        _drop(row)
    session.flush()
    return len(rows)


__all__ = ["build", "view", "add_manual", "change_item", "remove_item", "clear_checked", "restore",
           "needed", "servings_factor", "plan_id", "Conflict", "NotFound", "OtherWeek"]
