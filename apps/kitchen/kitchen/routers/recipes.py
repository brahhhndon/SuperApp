"""Recipe CRUD.

A port of `server/routes/recipes.js`, since grown three things (Nov 14 2026):

  * **PATCH** sets only the fields it names. A heart, a star or a status used to
    PUT the whole recipe as the page last loaded it, which put back whatever
    Notion or the other phone had changed since. A PATCH may carry `was`, the
    values those fields had when the screen loaded them; when one no longer
    matches, nothing is written and the answer is 409 with the recipe as it is.
  * **Each person's own rating and favorite.** The owner's are the row's (and
    Notion's); the partner's are hers alone (`recipe_marks`). Every recipe sent
    out is as the person asking sees it (`repo.for_viewer`).
  * **Delete is reversible.** It moves the recipe to the trash for 30 days
    (`repo.trash_recipe`); Undo and Restore are `POST /recipes/trash/{id}/restore`.
    The partner may delete the recipes she added; the owner's go to the trash
    only by him.

The audit and improve routes live in `ai.py`; they share these paths but nothing
else, and keeping the LLM calls out of the CRUD file makes both easier to read.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from core import attribution, two_way
from core.image_url import safe_image_url
from kitchen import notion_sync, repo
from kitchen.db import Recipe
from kitchen.deps import get_session
from kitchen.shape import FIELD_COLUMNS, recipe_to_row

MARKS = ("rating", "fav")
PATCHABLE = set(FIELD_COLUMNS) | set(repo.CHILDREN)

router = APIRouter(prefix="/recipes", tags=["recipes"])


# `category` and `status` are NOT NULL in the schema, and `recipe_to_row` passes
# `cat`/`status` straight through. A body carrying only a title therefore
# reached SQLite and came back as an IntegrityError — an unhandled 500 on a
# reachable endpoint. The client's form always fills both, which is why this
# survived: nothing in normal use ever sends a recipe without them.
_REQUIRED = (("title", "title"), ("cat", "cat"), ("status", "status"))


def _require_fields(body: Dict[str, Any]) -> None:
    if not isinstance(body, dict):
        # Unreachable over HTTP — the route is annotated `Dict[str, Any]`, so
        # FastAPI answers 422 first. Kept for a direct call, where the next line
        # would otherwise raise AttributeError instead of saying what is wrong.
        raise HTTPException(status_code=400, detail={"error": "a recipe must be an object"})
    missing = [name for key, name in _REQUIRED if not str(body.get(key) or "").strip()]
    if missing:
        raise HTTPException(
            status_code=400,
            detail={"error": "{} {} required".format(
                ", ".join(missing), "is" if len(missing) == 1 else "are")},
        )



# What each PATCHable field may hold (review, Nov 15 2026). Without this a
# wrong type was a 500 from deep in the write (steps "x", her rating "five")
# or, worse, stored as sent (servings "abc" in an INTEGER column, and on to
# Notion). The shapes are what the web form sends: text or nothing, a number
# or nothing, a yes/no, lists of text, and timeline steps {t, l, h}.
_TEXT = {"title", "cat", "status", "cuisine", "protein", "passiveWhy", "difficulty", "url",
         "imageUrl", "notes", "swaps", "timeSaver", "ingredients", "instructions"}
_NUMBER = {"prepTime", "cookTime", "passiveTime", "servings", "rating"}
_TEXT_LISTS = {"equipment", "tools"}


def _is_safe_image_url(value: str) -> bool:
    """Require a public `https://` URL via the shared SSRF helper."""
    return bool(safe_image_url(value))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def _type_error(field: str, value: Any) -> Optional[str]:
    """Why `value` cannot go in `field`, or None when it can."""
    if field in _TEXT:
        if value is not None and not isinstance(value, str):
            return "{} must be text".format(field)
        if field == "imageUrl" and value and value.strip() and not _is_safe_image_url(value):
            return "imageUrl must be a public https:// URL"
        return None
    if field in _NUMBER:
        if value is None:
            return None
        if not _is_number(value) or value < 0:
            return "{} must be a number, 0 or more".format(field)
        if field == "rating" and value > 5:
            return "rating must be from 0 to 5"
        return None
    if field == "fav":
        return None if value is None or isinstance(value, bool) else "fav must be true or false"
    if field in _TEXT_LISTS:
        if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
            return "{} must be a list of text".format(field)
        return None
    if field == "steps":
        if not isinstance(value, list) or not all(
                isinstance(s, dict) and _is_number(s.get("t")) and isinstance(s.get("l"), str)
                and (s.get("h") is None or isinstance(s.get("h"), str)) for s in value):
            return "steps must be a list of {t: minutes, l: text, h: kind}"
        return None
    return None


def _check_types(body: Dict[str, Any], whole: bool = False) -> None:
    """`whole`: a POST or PUT, which sends the recipe entire, where a list left
    as null means an empty one (as `repo.write_children` reads it). The same
    shapes otherwise: before Nov 15 those two routes checked none of them."""
    for field in sorted(body):
        if whole and body[field] is None and (field in _TEXT_LISTS or field == "steps"):
            continue
        problem = _type_error(field, body[field])
        if problem:
            raise HTTPException(status_code=400, detail={"error": problem})


def _who() -> str:
    return attribution.current_person()


def _seen(session: Session, recipe_id: str) -> Dict[str, Any]:
    return repo.for_viewer(session, repo.load_full(session, recipe_id), _who())


def _her_marks(session: Session, recipe_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """The partner's rating and favorite go to her own marks, never to the
    row (which is the owner's, and Notion's). Returns the body without them."""
    if _who() != "partner":
        return body
    marks = {k: body[k] for k in MARKS if k in body}
    if marks:
        repo.set_mark(session, recipe_id, "partner", rating=marks.get("rating"),
                      fav=marks["fav"] if "fav" in marks else None)
    return {k: v for k, v in body.items() if k not in MARKS}


@router.get("")
@router.get("/")
def list_recipes(session: Session = Depends(get_session, scope="function")) -> List[Dict[str, Any]]:
    return repo.for_viewer(session, repo.list_recipes(session), _who())


@router.get("/trash")
def list_trash(session: Session = Depends(get_session, scope="function")) -> List[Dict[str, Any]]:
    """What can still be restored: everything for the owner, hers for the partner."""
    return repo.list_trash(session, _who())


@router.get("/{recipe_id}")
def get_recipe(recipe_id: str, session: Session = Depends(get_session, scope="function")) -> Dict[str, Any]:
    loaded = repo.load_full(session, recipe_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail={"error": "not found"})
    return repo.for_viewer(session, loaded, _who())


@router.post("/trash/{recipe_id}/restore")
def restore_recipe(recipe_id: str, session: Session = Depends(get_session, scope="function")) -> Dict[str, Any]:
    entry = repo.trashed_page(session, recipe_id)
    if entry is None or entry.restored_at is not None:
        raise HTTPException(status_code=404, detail={"error": "not in the trash"})
    if _who() == "partner" and entry.added_by != "partner":
        raise HTTPException(status_code=403, detail={"error": "Only the person who added it can restore it"})
    if not repo.restore_recipe(session, recipe_id):
        raise HTTPException(status_code=409, detail={"error": "a recipe with that id is already in the box"})
    notion_sync.after_change("recipes")
    return _seen(session, recipe_id)


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
def create_recipe(
    body: Dict[str, Any], session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    _require_fields(body)
    _check_types(body, whole=True)
    recipe_id = repo.new_id()
    mine = _who() != "partner"
    row = recipe_to_row(recipe_id, body if mine else {**body, "rating": 0, "fav": False})
    session.add(Recipe(**row))
    # Flushed before the children go in. `session.add` only queues, while
    # `write_children` executes Core inserts immediately — and with
    # `PRAGMA foreign_keys = ON` a child row landing before its parent is a
    # FOREIGN KEY violation, not a silent reorder.
    session.flush()
    repo.write_children(session, recipe_id, body)
    session.flush()
    # Who added it (2026-11-11): the person making the request.
    attribution.note(session, attribution.added, "recipe", recipe_id)
    if not mine:
        _her_marks(session, recipe_id, body)
    notion_sync.after_change("recipes")
    return _seen(session, recipe_id)


@router.put("/{recipe_id}")
def update_recipe(
    recipe_id: str, body: Dict[str, Any], session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    existing = repo.get_recipe_row(session, recipe_id)
    if existing is None:
        raise HTTPException(status_code=404, detail={"error": "not found"})
    _require_fields(body)
    _check_types(body, whole=True)
    if _who() == "partner":
        _her_marks(session, recipe_id, body)
        body = {**body, "rating": existing.rating or 0, "fav": bool(existing.favorite)}

    for column, value in recipe_to_row(recipe_id, body).items():
        if column == "id":
            continue
        if column == "image_url" and "imageUrl" not in body:
            continue
        setattr(existing, column, value)
    if "imageUrl" in body:
        existing.photo_removed = 0 if (existing.image_url or "").strip() else 1
    # datetime('now') on the server side, matching the JavaScript's
    # `updated_at=datetime('now')` — not a Python timestamp, which would write a
    # different format into the same column.
    existing.updated_at = _sqlite_now(session)

    repo.write_children(session, recipe_id, body)
    session.flush()
    attribution.note(session, attribution.edited, "recipe", recipe_id)
    notion_sync.after_change("recipes")
    return _seen(session, recipe_id)


@router.patch("/{recipe_id}")
def patch_recipe(
    recipe_id: str, body: Dict[str, Any], session: Session = Depends(get_session, scope="function")
) -> Any:
    """Only the fields named. `was` (optional) is what they were when the
    screen loaded them: a field changed since is a 409 with the fresh recipe,
    and nothing is written."""
    existing = repo.get_recipe_row(session, recipe_id)
    if existing is None:
        raise HTTPException(status_code=404, detail={"error": "not found"})
    body = dict(body or {})
    was = body.pop("was", None)
    unknown = sorted(set(body) - PATCHABLE)
    if unknown:
        raise HTTPException(status_code=400, detail={"error": "cannot set {}".format(", ".join(unknown))})
    if not body:
        raise HTTPException(status_code=400, detail={"error": "nothing to change"})
    _check_types(body)
    for key, name in (("title", "title"), ("cat", "cat"), ("status", "status")):
        if key in body and not str(body.get(key) or "").strip():
            raise HTTPException(status_code=400, detail={"error": "{} is required".format(name)})

    current = repo.for_viewer(session, repo.load_full(session, recipe_id), _who())
    if isinstance(was, dict):
        stale = sorted(f for f in was if f in PATCHABLE and not two_way.same(was[f], current.get(f)))
        if stale:
            return JSONResponse(status_code=409, content={
                "error": "This recipe changed since you opened it ({}).".format(", ".join(stale)),
                "fields": stale, "recipe": current})

    body = _her_marks(session, recipe_id, body)
    if not body:                     # only her own marks: the recipe itself is unchanged
        return _seen(session, recipe_id)

    row = recipe_to_row(recipe_id, {**current, **body,
                                    "rating": existing.rating or 0, "fav": bool(existing.favorite),
                                    **{k: body[k] for k in MARKS if k in body}})
    for field in body:
        column = FIELD_COLUMNS.get(field)
        if column:
            setattr(existing, column, row[column])
    if "imageUrl" in body:
        existing.photo_removed = 0 if (existing.image_url or "").strip() else 1
    children = [f for f in body if f in repo.CHILDREN]
    if children:
        repo.write_children(session, recipe_id, body, only=children)
    existing.updated_at = _sqlite_now(session)
    session.flush()
    attribution.note(session, attribution.edited, "recipe", recipe_id)
    notion_sync.after_change("recipes")
    return _seen(session, recipe_id)


@router.delete("/{recipe_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recipe(recipe_id: str, session: Session = Depends(get_session, scope="function")) -> Response:
    """To the trash, for 30 days, not away. The partner may delete what she
    added; the owner's recipes go to the trash only by him."""
    if repo.get_recipe_row(session, recipe_id) is None:
        raise HTTPException(status_code=404, detail={"error": "not found"})
    who = _who()
    if who == "partner" and repo.added_by(session, recipe_id) != "partner":
        raise HTTPException(status_code=403, detail={"error": "Only the person who added a recipe can delete it"})
    repo.purge_trash(session)
    repo.trash_recipe(session, recipe_id, who)
    notion_sync.after_change("recipes")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _fetch_image_for_url(url: str) -> str:
    """Fetch `url` with SSRF protection and extract its recipe/meta image URL."""
    try:
        from server import capture
    except ImportError as exc:
        raise HTTPException(
            status_code=501,
            detail={"error": "Photo fetching is unavailable in standalone mode"},
        ) from exc
    try:
        return capture.fetch_page_image_url(url)
    except capture.CaptureError as exc:
        raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc


@router.post("/{recipe_id}/fetch-photo")
def fetch_photo(
    recipe_id: str, session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    """Fetch and save a recipe's photo URL from its source page."""
    existing = repo.get_recipe_row(session, recipe_id)
    if existing is None:
        raise HTTPException(status_code=404, detail={"error": "not found"})
    source_url = (existing.url or "").strip()
    if not source_url:
        raise HTTPException(status_code=400, detail={"error": "Recipe has no source URL"})
    found = (_fetch_image_for_url(source_url) or "").strip()
    image_url = found if found and _is_safe_image_url(found) else ""
    if image_url:
        existing.image_url = image_url
        existing.photo_removed = 0
        existing.updated_at = _sqlite_now(session)
        session.flush()
        attribution.note(session, attribution.edited, "recipe", recipe_id)
        session.commit()
        notion_sync.after_change("recipes")
    return {"imageUrl": image_url, "recipe": _seen(session, recipe_id)}


def _sqlite_now(session: Session) -> str:
    from sqlalchemy import text

    return session.execute(text("SELECT datetime('now')")).scalar_one()
