"""What is in the kitchen right now.

A port of `server/routes/pantry.js`, made safe for two phones (Nov 14 2026):

  * **PATCH** is the way to change it: `{"add": {kind: [items]}, "remove":
    {kind: [items]}}`, item by item. Two phones each sending what they changed
    both land; nothing is replaced wholesale.
  * **PUT** still replaces the kinds it names, but every answer carries an
    `ETag` (the pantry's fingerprint) and a PUT with `If-Match` that no longer
    matches is refused with 409 and the pantry as it is, so a phone holding an
    old list cannot write it over a newer one.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from kitchen import notion_sync, repo
from kitchen.deps import get_session

router = APIRouter(prefix="/pantry", tags=["pantry"])


def _answer(response: Response, pantry: Dict[str, List[str]]) -> Dict[str, List[str]]:
    response.headers["ETag"] = '"{}"'.format(repo.pantry_version(pantry))
    return pantry


def _kinds(value: Any, name: str) -> Dict[str, List[str]]:
    if value is None:
        return {}
    if not isinstance(value, dict) or any(
            k not in repo.PANTRY_KINDS or not isinstance(v, list) for k, v in value.items()):
        raise HTTPException(status_code=400, detail={
            "error": "{} must map veg, protein or pantry to a list of items".format(name)})
    return {k: [str(i) for i in v if isinstance(i, str)] for k, v in value.items()}


@router.get("")
@router.get("/")
def read_pantry(response: Response, session: Session = Depends(get_session, scope="function")) -> Dict[str, List[str]]:
    return _answer(response, repo.read_pantry(session))


@router.patch("")
@router.patch("/")
def change_pantry(
    body: Dict[str, Any], response: Response, session: Session = Depends(get_session, scope="function")
) -> Dict[str, List[str]]:
    add, remove = _kinds((body or {}).get("add"), "add"), _kinds((body or {}).get("remove"), "remove")
    kinds = sorted(set(add) | set(remove))
    before = notion_sync.pantry_keys(session, kinds)
    pantry = repo.change_pantry(session, add, remove)
    notion_sync.attribute_pantry(session, before, notion_sync.pantry_keys(session, kinds))
    notion_sync.after_change("pantry")
    return _answer(response, pantry)


@router.put("")
@router.put("/")
def replace_pantry(
    body: Dict[str, Any], response: Response, session: Session = Depends(get_session, scope="function"),
    if_match: Optional[str] = Header(default=None),
) -> Any:
    if if_match:
        current = repo.read_pantry(session)
        version = repo.pantry_version(current)
        if if_match.strip().strip('W/').strip('"') != version:
            return JSONResponse(status_code=409, headers={"ETag": '"{}"'.format(version)}, content={
                "error": "The kitchen list changed on another device.", "pantry": current})
    kinds = [k for k in repo.PANTRY_KINDS if isinstance((body or {}).get(k), list)]
    before = notion_sync.pantry_keys(session, kinds)
    pantry = repo.replace_pantry(session, body or {})
    notion_sync.attribute_pantry(session, before, notion_sync.pantry_keys(session, kinds))
    notion_sync.after_change("pantry")
    return _answer(response, pantry)
