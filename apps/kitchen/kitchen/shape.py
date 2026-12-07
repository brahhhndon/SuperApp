"""Translation between the database's snake_case and the client's camelCase.

A port of `server/routes/recipe-shape.js`. The camelCase shape is not incidental
— it is what the original artifact used, what `lib/validate.js` was ported
verbatim against, and what the React client reads today. The client is not
changing in this phase, so neither is this shape: `cat`, `fav`, `timeSaver`,
`steps: [{t, l, h}]` all stay exactly as they are.

`added` and `auditedAt` are epoch milliseconds because that is what JavaScript's
`Date` takes. SQLite stores `"2026-09-01 17:30:00"` — space-separated, no zone —
and the original reads it as UTC. That interpretation is preserved here; getting
it wrong shifts every recipe's "added" date by up to a day.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, Iterable, Optional

from kitchen import cookday

EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def sqlite_time_to_ms(value: Optional[str]) -> int:
    """SQLite's `datetime('now')` output as epoch milliseconds, UTC.

    Falls back to *now* for a missing value, matching the JavaScript's
    `Date.now()`. A row with no timestamp is a bug elsewhere; sorting it to the
    present is less confusing than sorting it to 1970.
    """
    if not value:
        return int((dt.datetime.now(dt.timezone.utc) - EPOCH).total_seconds() * 1000)
    try:
        # "2026-09-01 17:30:00" -> aware UTC. The original does
        # `new Date(s.replace(' ','T') + 'Z')`, so the stored value is UTC.
        parsed = dt.datetime.fromisoformat(str(value).replace(" ", "T"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return int((parsed - EPOCH).total_seconds() * 1000)
    except (ValueError, TypeError):
        return int((dt.datetime.now(dt.timezone.utc) - EPOCH).total_seconds() * 1000)


def row_to_recipe(
    row,
    equipment: Iterable,
    tools: Iterable,
    steps: Iterable,
    audits: Iterable = (),
) -> Dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "cat": row.category,
        "status": row.status,
        "cuisine": row.cuisine,
        "protein": row.protein,
        "prepTime": row.prep_time,
        "cookTime": row.cook_time,
        "passiveTime": row.passive_time or 0,
        "passiveWhy": row.passive_why or "",
        "servings": row.servings,
        "difficulty": row.difficulty or "",
        "rating": row.rating or 0,
        "fav": bool(row.favorite),
        "url": row.url or "",
        "imageUrl": row.image_url or "",
        "notes": row.notes or "",
        "swaps": row.swaps or "",
        "timeSaver": row.time_saver or "",
        "ingredients": row.ingredients or "",
        "instructions": row.instructions or "",
        "equipment": [e.item for e in equipment],
        "tools": [t.item for t in tools],
        "steps": [{"t": s.t_minus, "l": s.label, "h": s.kind or ""} for s in steps],
        "added": sqlite_time_to_ms(row.created_at),
        # Full per-provider history, most recent first. A log, not a snapshot —
        # the same provider can audit a recipe more than once.
        "audits": [
            {
                "provider": a.provider,
                "auditedAt": sqlite_time_to_ms(a.audited_at),
                "ok": bool(a.ok),
                "note": a.note or "",
            }
            for a in audits
        ],
    }


def recipe_to_row(recipe_id: str, r: Dict[str, Any]) -> Dict[str, Any]:
    """The inverse, for insert and update.

    Note `prepTime`/`cookTime`/`servings` use `??` in the JavaScript — nullish
    coalescing, so a genuine 0 survives — while the rest use `||`, which turns 0
    into the fallback. That asymmetry is intentional there (0 minutes of prep is
    a real answer; rating 0 and "no rating" are the same thing) and is preserved
    here rather than tidied into consistency.
    """
    return {
        "id": recipe_id,
        "title": r.get("title"),
        "category": r.get("cat"),
        "status": r.get("status"),
        "cuisine": r.get("cuisine") or "",
        "protein": r.get("protein") or "n/a",
        "prep_time": _nullish(r.get("prepTime")),
        "cook_time": _nullish(r.get("cookTime")),
        "passive_time": r.get("passiveTime") or 0,
        "passive_why": r.get("passiveWhy") or "",
        "servings": _nullish(r.get("servings")),
        "difficulty": r.get("difficulty") or "",
        "rating": r.get("rating") or 0,
        "favorite": 1 if r.get("fav") else 0,
        "url": r.get("url") or "",
        "image_url": r.get("imageUrl") or "",
        "notes": r.get("notes") or "",
        "swaps": r.get("swaps") or "",
        "time_saver": r.get("timeSaver") or "",
        "ingredients": r.get("ingredients") or "",
        "instructions": r.get("instructions") or "",
    }


# The client's name for each of a recipe's own columns, for a PATCH that sets
# only some of them.
FIELD_COLUMNS = {
    "title": "title", "cat": "category", "status": "status", "cuisine": "cuisine",
    "protein": "protein", "prepTime": "prep_time", "cookTime": "cook_time",
    "passiveTime": "passive_time", "passiveWhy": "passive_why", "servings": "servings",
    "difficulty": "difficulty", "rating": "rating", "fav": "favorite", "url": "url",
    "imageUrl": "image_url", "notes": "notes", "swaps": "swaps", "timeSaver": "time_saver",
    "ingredients": "ingredients", "instructions": "instructions",
}


def _nullish(value):
    """JavaScript's `??`: only null/undefined fall through, so 0 survives."""
    return None if value is None else value


def row_to_planned_meal(row, recipe_title: str = "") -> Dict[str, Any]:
    """`title` falls back to the recipe's own, so a planned row always has
    something to render even when it only carries an id."""
    return {
        "id": row.id,
        "date": row.date,
        "recipeId": row.recipe_id,
        "title": row.title or recipe_title or "",
        "note": row.note or "",
        "servings": row.servings,
    }


def row_to_log_entry(row) -> Dict[str, Any]:
    return {
        "id": row.id,
        "recipeId": row.recipe_id,
        "cookedOn": row.cooked_on,
        # The day it happened where the household is, whatever the stamp's
        # zone: older rows are UTC (kitchen/cookday.py).
        "cookedDay": cookday.day(row.cooked_on),
        "actualPrep": row.actual_prep,
        "actualCook": row.actual_cook,
        "notes": row.notes or "",
        "rating": row.rating or 0,
        # Who cooked it: "me" (the owner) or "partner".
        "cookedBy": getattr(row, "cooked_by", None) or "me",
    }
