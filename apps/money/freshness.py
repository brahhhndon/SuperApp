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
# Plaid reads a brokerage on market days only (plaid.com/docs/investments/), so Friday's reading is
# still the newest on Monday, and on Tuesday after a holiday.
MARKET_MISSED_DAYS = 4


def since(status: str, read_at: Optional[str], today: date, market: bool = False) -> Optional[str]:
    """The timestamp to show beside a figure read then, or None while it is current. A connection that
    failed is old from the day after its last reading; one that says it is fine, after MISSED_DAYS, or
    MARKET_MISSED_DAYS for investments (`market`). `read_at` is when the bank was read, not when Money
    asked Plaid: a bank Plaid can't reach still answers Money, with what it had."""
    if not read_at:
        return None
    try:
        read = datetime.fromisoformat(read_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    # Timestamps are UTC and days are his: 8pm in New York is already tomorrow there.
    age = (today - (read.astimezone() if read.tzinfo else read).date()).days
    allowed = 1 if status in ("reconnect", "error") else MARKET_MISSED_DAYS if market else MISSED_DAYS
    return read_at if age >= allowed else None


def dated(owner: Optional[str]) -> bool:
    """Whether the asker is told when an account was read. `owner` is whose sign-in it came from, not
    whose account it is: how his banks are doing is his, so his partner is told only about hers."""
    return not access.is_partner() or owner == "partner"


def account_since(status: str, owner: Optional[str], read_at: Optional[str], today: date,
                  market: bool = False) -> Optional[str]:
    """`since` for an account's balance, for whoever is told (`dated`)."""
    return since(status, read_at, today, market) if dated(owner) else None
