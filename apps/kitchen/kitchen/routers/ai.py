"""Audit and improve, for recipes already in the box.

A port of the two AI routes in `server/routes/recipes.js`. They share the CRUD
paths but nothing else, so they live apart from `routers/recipes.py`.

**Neither ever writes a fix.** An audit's proposed correction and an
improvement's rewrite both ride back as `pendingFix`, are shown for review, and
only reach the database if the cook clicks Apply — which goes through the
ordinary `PATCH /api/recipes/{id}`, the same path as any manual edit. A fix is a
one-shot proposal; `recipe_audits` is history, and the two do not mix.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from core import attribution
from core import llm as _llm

from kitchen import prompts, providers, repo
from kitchen.deps import get_session

log = logging.getLogger("kitchen.ai")

router = APIRouter(prefix="/recipes", tags=["ai"])

IMPROVE_MAX_TOKENS = 2500
# Sonnet's effort on the "Claude" path: a fix the cook described is a small,
# directed rewrite (generate.py has the reasoning).
IMPROVE_EFFORT = "low"


def _require_writable_recipe(session: Session, recipe_id: str, verb: str):
    row = repo.get_recipe_row(session, recipe_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"error": "not found"})
    if not (row.ingredients or "").strip() or not (row.instructions or "").strip():
        raise HTTPException(
            status_code=400,
            detail={"error": "Add ingredients and instructions before {}.".format(verb)},
        )
    return row


@router.post("/{recipe_id}/audit")
def audit(
    recipe_id: str, body: Optional[Dict[str, Any]] = None, session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    """Check one saved recipe with exactly ONE provider, and append to history.

    By default whichever free provider has not audited this recipe yet, so
    repeated clicks build a multi-provider picture one check at a time rather
    than re-running all four every time. Pass `provider` to force a re-check.
    """
    row = _require_writable_recipe(session, recipe_id, "auditing")
    body = body or {}

    requested = body.get("provider")
    if requested in providers.FREE_PROVIDERS:
        provider = requested
    else:
        already = [a.provider for a in repo.audits(session, recipe_id)]
        provider = providers.next_unused_provider(already)
        if not provider:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "Every free provider has already audited this recipe. "
                    "Pass a specific provider to re-check one."
                },
            )

    if not providers.within_budget(provider):
        raise HTTPException(
            status_code=429, detail={"error": "Rate limit reached — try again later."}
        )

    payload = {
        "title": row.title,
        "ingredients": row.ingredients,
        "instructions": row.instructions,
    }
    try:
        result = prompts.critique_once([payload], provider, providers.config())[0]
    except Exception as exc:
        log.error("POST /api/recipes/%s/audit (%s) failed: %s", recipe_id, provider, exc)
        raise HTTPException(status_code=502, detail={"error": str(exc)})

    verdict = result["critique"]
    repo.record_audit(
        session, recipe_id, verdict["provider"], verdict["ok"], verdict.get("note") or ""
    )
    session.flush()

    fix = verdict.get("fix")
    response = repo.for_viewer(session, repo.load_full(session, recipe_id), attribution.current_person())
    response["pendingFix"] = fix
    response["pendingFixNote"] = (
        "Audit flagged: {}".format(verdict.get("note") or "") if fix else None
    )
    return response


@router.post("/{recipe_id}/improve")
def improve(
    recipe_id: str, body: Optional[Dict[str, Any]] = None, session: Session = Depends(get_session, scope="function")
) -> Dict[str, Any]:
    """A change the cook asked for, not a problem the model found."""
    row = _require_writable_recipe(session, recipe_id, "requesting an improvement")
    body = body or {}
    request = (body.get("request") or "").strip()
    if not request:
        raise HTTPException(
            status_code=400, detail={"error": "Describe the improvement you want."}
        )

    use_claude = body.get("provider") == "claude"
    prompt = prompts.improvement_prompt(
        {
            "title": row.title,
            "servings": row.servings,
            "ingredients": row.ingredients,
            "instructions": row.instructions,
        },
        request,
    )
    config = providers.config()

    try:
        if use_claude:
            if not providers.within_budget("claude"):
                raise HTTPException(
                    status_code=429,
                    detail={"error": "Rate limit reached — try again later."},
                )
            with _llm.logged_as("kitchen-improve"):
                items = _llm.call_model(prompt, IMPROVE_MAX_TOKENS, "claude", config,
                                        effort=IMPROVE_EFFORT)
        else:
            with _llm.logged_as("kitchen-improve"):
                _, items = _llm.call_free_provider(
                    prompt, IMPROVE_MAX_TOKENS, config, providers.within_budget
                )
    except HTTPException:
        raise
    except Exception as exc:
        log.error(
            "POST /api/recipes/%s/improve (%s) failed: %s",
            recipe_id,
            "claude" if use_claude else "free",
            exc,
        )
        raise HTTPException(status_code=502, detail={"error": str(exc)})

    fix = items[0] if items and isinstance(items[0], dict) else {}
    fix = {"ingredients": prompts.as_lines(fix.get("ingredients")),
           "instructions": prompts.as_lines(fix.get("instructions"))}
    if not fix["ingredients"] or not fix["instructions"]:
        raise HTTPException(
            status_code=502, detail={"error": "Improvement response shape mismatch"}
        )

    response = repo.for_viewer(session, repo.load_full(session, recipe_id), attribution.current_person())
    response["pendingFix"] = {
        "ingredients": fix["ingredients"],
        "instructions": fix["instructions"],
    }
    response["pendingFixNote"] = 'Incorporating your request: "{}"'.format(request)
    # The raw request, so the client can write an accurate swaps note when the
    # cook applies it — "why did this go from 4/5 to 5/5" gets an answer later.
    response["pendingFixRequest"] = request
    return response
