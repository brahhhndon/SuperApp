"""Who added each recipe, planned meal and pantry item, and who last changed it, read only.

The owner's own data (2026-11-11), kept for later and shown nowhere yet: there is no
screen for it. Owner only: a request that is not his is refused here as well as by
the gate, since this is the one place that says who did what. See core/attribution.py.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from core import attribution

from kitchen.deps import get_session as get_db

router = APIRouter(prefix="/added-by", tags=["added-by"])
KINDS = ("recipe", "meal", "pantry")


@router.get("")
def added_by(kind: Optional[str] = Query(default=None, pattern="^(recipe|meal|pantry)$"),
             id: Optional[str] = Query(default=None, max_length=64),
             history: bool = False, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Every recipe (or one `kind`, or one `id`) with who added it,
    who last changed it, and with `history` the short list of changes, newest first."""
    if attribution.current_person() != "me":
        raise HTTPException(status_code=403, detail="This is the owner's.")
    kinds: List[str] = [kind] if kind else list(KINDS)
    conn = db.connection().connection
    attribution.ensure(conn)
    return attribution.report(conn, kinds, id, history)
