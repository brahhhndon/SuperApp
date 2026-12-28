"""When a figure is older than it looks.

Money's header says when it last heard from any bank, and one bank waiting for a
new sign-in keeps its last balance in every total (review, Dec 27 2026: "with a
bank disconnected, the totals still look fresh"). `since` is the one rule for
when a balance, or a bank, is old enough to say so.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from core import access

# A bank that is fine is read several times a day. A day missed is an outage that
# mends itself; from the second one on, the age is worth saying.
MISSED_DAYS = 2


def since(status: str, read_at: Optional[str], today: date) -> Optional[str]:
    """The timestamp to show beside a figure read then, or None while it is current. A connection that
    failed is old from the day after its last reading; one that says it is fine, after MISSED_DAYS."""
    if not read_at:
        return None
    try:
        read = datetime.fromisoformat(read_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    # Timestamps are UTC and days are his: 8pm in New York is already tomorrow there.
    age = (today - (read.astimezone() if read.tzinfo else read).date()).days
    return read_at if age >= (1 if status in ("reconnect", "error") else MISSED_DAYS) else None


def account_since(status: str, owner: Optional[str], read_at: Optional[str], today: date) -> Optional[str]:
    """`since` for an account's balance. `owner` is whose sign-in it came from: how his banks are doing
    is his, so his partner is told only about hers."""
    if access.is_partner() and (owner or "me") != "partner":
        return None
    return since(status, read_at, today)
