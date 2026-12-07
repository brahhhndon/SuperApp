"""Small things the owner set up once and wants on every device: saved searches
and arrangements sent from one device to the others.

They share the table core/accents.py made (prefs.db, one row per person and
key), each under its own key. Every read and write is for one person, the one the
gate resolved for the request (`me` or `partner`): what she saves is her profile
and never touches his, and she can never read his (a test in
server/tests/test_partner_access.py asks both ways). Everything is checked on the way in, so a page cannot store
something another page would trip over, and dropped rather than refused where
an older page could reasonably send it.

Like the section colors, losing this costs a re-save, so it is not in the
backups.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core import accents

# The sections with a search worth saving; their own code decides what a
# search holds (web/src/shared/savedSearches.js).
SEARCH_SECTIONS = ("dining", "kitchen", "city", "money")
MAX_SEARCHES = 12
MAX_NAME = 40
# A saved search is a handful of filters; anything bigger is not one.
MAX_VALUE_BYTES = 2048

# Arrangements a device may send: Home's tiles and each screen arrange.js
# knows. A scope is short and plain so it can never name a path or a key.
SCOPE = re.compile(r"^[a-z][a-z0-9:-]{0,39}$")
MAX_IDS = 40

# Reentrant: a read-modify-write holds it around _write, which takes it too.
_lock = threading.RLock()


def _read(key: str, person: str) -> Any:
    person = accents.person_of(person)
    if not os.path.isfile(accents.path()):
        return None
    conn = accents._connect()
    try:
        row = conn.execute("SELECT value FROM prefs WHERE person = ? AND key = ?", (person, key)).fetchone()
    finally:
        conn.close()
    try:
        return json.loads(row[0]) if row else None
    except ValueError:
        return None


def _write(key: str, value: Any, person: str) -> None:
    person = accents.person_of(person)
    with _lock:
        conn = accents._connect()
        try:
            conn.execute("INSERT INTO prefs (person, key, value) VALUES (?, ?, ?) "
                         "ON CONFLICT(person, key) DO UPDATE SET value = excluded.value",
                         (person, key, json.dumps(value)))
            conn.commit()
        finally:
            conn.close()


def device_name(user_agent: Optional[str]) -> str:
    """What to call the device a request came from: Face ID's device list and
    "Sent from your iPhone" both read it."""
    ua = user_agent or ""
    for needle, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Macintosh", "Mac"), ("Android", "Android phone"),
                         ("Windows", "Windows computer")):
        if needle in ua:
            return name
    return "A device"


# ── Saved searches ───────────────────────────────────────────────────────────

def _clean_search(item: object) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    sid = str(item.get("id") or "").strip()[:40]
    name = " ".join(str(item.get("name") or "").split())[:MAX_NAME]
    value = item.get("value")
    if not sid or not name or not isinstance(value, dict):
        return None
    if len(json.dumps(value)) > MAX_VALUE_BYTES:
        return None
    return {"id": sid, "name": name, "value": value}


def clean_searches(items: object) -> List[Dict[str, Any]]:
    """Well-formed searches only, one per id and per name, at most twelve."""
    if not isinstance(items, list):
        return []
    out: List[Dict[str, Any]] = []
    ids, names = set(), set()
    for raw in items:
        item = _clean_search(raw)
        if not item or item["id"] in ids or item["name"].lower() in names:
            continue
        ids.add(item["id"])
        names.add(item["name"].lower())
        out.append(item)
    return out[:MAX_SEARCHES]


def searches(person: str = accents.ME) -> Dict[str, List[Dict[str, Any]]]:
    stored = _read("saved-searches", person)
    stored = stored if isinstance(stored, dict) else {}
    return {s: clean_searches(stored.get(s)) for s in SEARCH_SECTIONS if stored.get(s)}


def put_searches(section: str, items: object, person: str = accents.ME) -> List[Dict[str, Any]]:
    """Replace one section's searches, for this person. The other sections' are
    untouched, so two devices saving in different sections never undo each other."""
    if section not in SEARCH_SECTIONS:
        raise ValueError(f"no saved searches in {section!r}")
    if not isinstance(items, list):
        raise ValueError("searches must be a list")
    clean = clean_searches(items)
    with _lock:
        current = _read("saved-searches", person)
        current = current if isinstance(current, dict) else {}
        if clean:
            current[section] = clean
        else:
            current.pop(section, None)
        _write("saved-searches", {s: v for s, v in current.items() if s in SEARCH_SECTIONS}, person)
    return clean


# ── Arrangements sent to the other devices ───────────────────────────────────

def _ids(value: object) -> List[str]:
    if not isinstance(value, list):
        return []
    out: List[str] = []
    for item in value[:MAX_IDS]:
        if isinstance(item, str) and SCOPE.match(item) and item not in out:
            out.append(item)
    return out


def layouts(person: str = accents.ME) -> Dict[str, Dict[str, Any]]:
    stored = _read("layouts", person)
    if not isinstance(stored, dict):
        return {}
    return {k: v for k, v in stored.items() if SCOPE.match(k) and isinstance(v, dict)}


def send_layout(scope: str, order: object, hidden: object, device: str,
                now: Optional[datetime] = None, person: str = accents.ME) -> Dict[str, Any]:
    """Keep one device's arrangement of `scope` for this person's other devices to
    take. It replaces nothing on any device by itself: each one asks first."""
    if not isinstance(scope, str) or not SCOPE.match(scope):
        raise ValueError("unknown arrangement")
    clean_order = _ids(order)
    if not clean_order:
        raise ValueError("an arrangement needs its order")
    entry = {
        "order": clean_order,
        "hidden": [i for i in _ids(hidden) if i in clean_order],
        "from": (device or "A device")[:40],
        "at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
    }
    with _lock:
        current = layouts(person)
        current[scope] = entry
        _write("layouts", current, person)
    return entry
