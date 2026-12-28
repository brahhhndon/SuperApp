"""The List tab's routes: one shopping list, shared by the two cooks.

    GET    /shopping                  the list, and whether the week changed since it was built
    POST   /shopping/build            build it from the planned meals {start, end}; days
                                      added to it keep the checks; another week than
                                      the list's takes {replace: true}, else 409
    POST   /shopping/items            a line typed in {text}
    PATCH  /shopping/items/{id}       {checked} | {aisle} | {text}, with `was` for a 409
    DELETE /shopping/items/{id}       take one line off
    POST   /shopping/clear-checked    take the checked lines off {ids}
    POST   /shopping/restore          put lines taken off back {ids}: the Undo

Every answer is the whole list, as the pantry's PATCH answers with the whole
pantry, so a phone that writes also catches up with the other one. Item-level
semantics are in kitchen/shopping.py.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from core import attribution
from kitchen import shopping
from kitchen.deps import get_session
from kitchen.routers.planner import _require_date

router = APIRouter(prefix="/shopping", tags=["shopping"])


def _who() -> str:
    return attribution.current_person()


@router.get("")
def read_list(session: Session = Depends(get_session, scope="function")) -> Dict[str, Any]:
    return shopping.view(session)


@router.post("/build")
def build_list(body: Dict[str, Any], session: Session = Depends(get_session, scope="function")) -> Any:
    first = _require_date((body or {}).get("start"), "start")
    last = _require_date((body or {}).get("end"), "end")
    if last < first:
        raise HTTPException(status_code=400, detail={"error": "end is before start"})
    if (last - first).days > 31:
        raise HTTPException(status_code=400, detail={"error": "a list covers a month at most"})
    replace = (body or {}).get("replace", False)
    if not isinstance(replace, bool):
        raise HTTPException(status_code=400, detail={"error": "replace must be true or false"})
    try:
        return shopping.build(session, first.isoformat(), last.isoformat(), _who(), replace=replace)
    except shopping.OtherWeek:
        return JSONResponse(status_code=409, content={
            "error": "The list is for another week. Say to replace it to make it for this one.",
            "list": shopping.view(session)})


@router.post("/items", status_code=201)
def add_item(body: Dict[str, Any], session: Session = Depends(get_session, scope="function")) -> Dict[str, Any]:
    item, created = shopping.add_manual_with_status(session, (body or {}).get("text"), _who())
    if item is None:
        raise HTTPException(status_code=400, detail={"error": "say what to add"})
    return {**shopping.view(session), "item": item, "created": created}


@router.patch("/items/{item_id}")
def change_item(item_id: str, body: Dict[str, Any], session: Session = Depends(get_session, scope="function")) -> Any:
    body = dict(body or {})
    if not any(k in body for k in ("checked", "aisle", "text")):
        raise HTTPException(status_code=400, detail={"error": "nothing to change"})
    try:
        shopping.change_item(session, item_id, body, _who())
    except shopping.NotFound:
        # Gone already: cleared on the other phone. The list as it is says so.
        return JSONResponse(status_code=404, content={
            "error": "That item is not on the list any more.", "list": shopping.view(session)})
    except shopping.Conflict as conflict:
        return JSONResponse(status_code=409, content={
            "error": "Changed on the other phone ({}).".format(", ".join(conflict.fields)),
            "fields": conflict.fields, "item": conflict.item, "list": shopping.view(session)})
    except ValueError as bad:
        raise HTTPException(status_code=400, detail={"error": str(bad)})
    return shopping.view(session)


@router.delete("/items/{item_id}")
def remove_item(item_id: str, session: Session = Depends(get_session, scope="function")) -> Any:
    try:
        shopping.remove_item(session, item_id)
    except shopping.NotFound:
        pass                     # already off the list: the answer is the same either way
    return shopping.view(session)


@router.post("/clear-checked")
def clear_checked(body: Dict[str, Any], session: Session = Depends(get_session, scope="function")) -> Dict[str, Any]:
    ids = (body or {}).get("ids")
    if ids is not None and not isinstance(ids, list):
        raise HTTPException(status_code=400, detail={"error": "ids must be a list"})
    cleared = shopping.clear_checked(session, ids)
    return {**shopping.view(session), "cleared": cleared}


@router.post("/restore")
def restore(body: Dict[str, Any], session: Session = Depends(get_session, scope="function")) -> Dict[str, Any]:
    ids = (body or {}).get("ids")
    if not isinstance(ids, list):
        raise HTTPException(status_code=400, detail={"error": "ids must be a list"})
    restored = shopping.restore(session, ids)
    return {**shopping.view(session), "restored": restored}
