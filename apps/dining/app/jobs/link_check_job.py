"""Nightly check that the booking links still answer.

Runs at 02:40, before the backup at 03:15 and well clear of any drop hour.
It asks restaurants' own sites only: a link on a booking platform is left to
Check now, a press (the owner's rule: nothing scheduled asks a platform).
"""

import logging

from app.database import SessionLocal
from app.services import link_check

log = logging.getLogger(__name__)


def run_link_check() -> str:
    """Job body. Lets exceptions reach the scheduler's wrapper, which records
    them and — now — says so out loud; swallowing them here would put the
    failure back in a log nobody reads."""
    db = SessionLocal()
    try:
        return link_check.run_link_check(db)
    finally:
        db.close()
