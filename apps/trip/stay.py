"""Where we're staying: the address the phone should never have to hunt for.

The owner, on the trip (2026-10-25): the stay's address was nowhere in the app.
It lives in Notion, in the 🏠 callout at the top of the trip's own page —
"Staying at <street and number>, <neighborhood>, <postcode> CDMX · <how it
was booked>" — which the sync never read: it reads the
databases under the page, not the page.

The sync reads that callout now (one more request) and keeps what it says. A
callout that is missing or reworded costs the Home card, never the sync. The
pin is the trip's `home` (config.py), the pair the weather and the map's Home marker use.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

HOME_ICONS = ("🏠", "🏡")
_STAYING = re.compile(r"staying at\s+(.+)", re.I | re.S)


def _text(parts: Optional[List[Dict[str, Any]]]) -> str:
    return "".join(p.get("plain_text") or "" for p in parts or [])


def from_blocks(blocks: List[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """{address, note} from the page's home callout, or None."""
    for block in blocks or []:
        if block.get("type") != "callout":
            continue
        callout = block.get("callout") or {}
        text = _text(callout.get("rich_text"))
        icon = (callout.get("icon") or {}).get("emoji")
        found = _STAYING.search(text)
        if not found or (icon not in HOME_ICONS and "staying at" not in text.lower()):
            continue
        line = found.group(1).strip().split("\n")[0]
        address, _, note = line.partition(" · ")
        address = address.strip().rstrip(".")
        if address:
            return {"address": address, "note": note.strip()}
    return None


def with_pin(stay: Optional[Dict[str, str]], trip_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The stay with the trip's home pin (config.py), for directions and an Uber."""
    if not stay:
        return None
    from apps.trip import config

    lat, lon = config.get(trip_id).home
    return {**stay, "lat": lat, "lon": lon}
