"""What actually happened when this was cooked.

A port of `server/routes/cooklog.js`. Each entry says who cooked it (`cookedBy`,
the person who logged it; Nov 14 2026). Every handler checks the recipe exists
first, so an entry id from another recipe's log is a 404 rather than a
cross-recipe edit.
"""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from core import attribution

from kitchen import cookday, repo
from kitchen.db import CookLogEntry
from kitchen.deps import get_session
from kitchen.routers.recipes import _type_error
from kitchen.shape import row_to_log_entry

router = APIRouter(prefix="/recipes/{recipe_id}/cook-log", tags=["cook-log"])


def _require_recipe(session: Session, recipe_id: str) -> None:
    if repo.get_recipe_row(session, recipe_id) is None:
        raise HTTPException(status_code=404, detail={"error": "recipe not found"})


def _require_entry(session: Session, recipe_id: str, log_id: str) -> CookLogEntry:
    entry = repo.get_log_entry(session, recipe_id, log_id)
    if entry is None:
        raise HTTPException(status_code=404, detail={"error": "cook log entry not found"})
    return entry


def _check_types(body: Dict[str, Any]) -> None:
    """The rating and the two timings are numbers or null, the rating 0 to 5, by the same rule as a
    recipe's (recipes._type_error). Before Nov 20 these went in as sent, and SQLite keeps "4" as text in
    an INTEGER column, which every reader that averages or compares them then has to handle."""
    for field, as_ in (("rating", "rating"), ("actualPrep", "prepTime"), ("actualCook", "cookTime")):
        problem = _type_error(as_, body.get(field))
        if problem:
            raise HTTPException(status_code=400, detail={"error": problem.replace(as_, field, 1)})


def _require_hers_if_partner(entry: CookLogEntry) -> None:
    """The partner changes or deletes only the cooks she logged; his notes,
    timings and rating are his (review, Nov 15 2026), as his recipes are."""
    if attribution.current_person() == "partner" and entry.cooked_by != "partner":
        raise HTTPException(status_code=403,
                            detail={"error": "Only the person who cooked it can change or delete this entry"})


@router.get("")
@router.get("/")
def list_entries(
    recipe_id: str, session: Session = Depends(get_session, scope="function")
) -> List[Dict[str, Any]]:
    _require_recipe(session, recipe_id)
    return [row_to_log_entry(row) for row in repo.list_cook_log(session, recipe_id)]


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
def add_entry(
    recipe_id: str, body: Dict[str, Any], session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    _require_recipe(session, recipe_id)
    body = body or {}
    _check_types(body)
    entry = CookLogEntry(
        id=repo.new_id(),
        recipe_id=recipe_id,
        actual_prep=body.get("actualPrep"),
        actual_cook=body.get("actualCook"),
        notes=body.get("notes") or "",
        rating=body.get("rating") or 0,
        # Whoever is logging it cooked it.
        cooked_by=attribution.current_person(),
    )
    # A supplied date wins. Otherwise now, in the app's zone with its offset,
    # not the column's UTC default: a dinner logged at 8:30pm is tonight's,
    # not tomorrow's (#22; kitchen/cookday.py).
    if body.get("cookedOn"):
        try:
            entry.cooked_on = cookday.normalize(body["cookedOn"])
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=400,
                detail={"error": "cookedOn must be a date (YYYY-MM-DD) or a date and time"},
            )
    else:
        entry.cooked_on = cookday.stamp()
    session.add(entry)
    session.flush()
    session.refresh(entry)
    return row_to_log_entry(entry)


@router.put("/{log_id}")
def update_entry(
    recipe_id: str,
    log_id: str,
    body: Dict[str, Any],
    session: Session = Depends(get_session, scope="function"),
) -> Dict[str, Any]:
    _require_recipe(session, recipe_id)
    entry = _require_entry(session, recipe_id, log_id)
    _require_hers_if_partner(entry)
    body = body or {}
    _check_types(body)
    # cooked_on is deliberately not editable: this corrects the details of a
    # past cook, not which day it happened on.
    entry.actual_prep = body.get("actualPrep")
    entry.actual_cook = body.get("actualCook")
    entry.notes = body.get("notes") or ""
    entry.rating = body.get("rating") or 0
    session.flush()
    return row_to_log_entry(entry)


@router.delete("/{log_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    recipe_id: str, log_id: str, session: Session = Depends(get_session, scope="function")
) -> Response:
    _require_recipe(session, recipe_id)
    entry = _require_entry(session, recipe_id, log_id)
    _require_hers_if_partner(entry)
    session.delete(entry)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
