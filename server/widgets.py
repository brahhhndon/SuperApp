"""What a widget on the iPhone's Home Screen shows (`GET /api/widgets`).

iOS gives a web app no widgets of its own, so a widget is drawn by an app
that can fetch a URL (Scriptable; web/public/widgets/superapp-widget.js) from
this short answer: Home's hero and four of its tiles, as plain lines.

A Home Screen is seen by whoever is nearby, so less is on it than in the app:

  * no Money and no Career, which are not even read for it;
  * a surprise night says "A surprise" rather than where (Date Night's
    Surprise, server/nights.py), and no night's notes are on it at all
    (they hold confirmation numbers; server/home.py leaves them off the hero);
  * when the thing up next is Money or Career needing you ("checking runs
    short on the 11th"), it says only that, not what;
  * a table release that is for a surprise night says "A table releases at
    10:00am", not where (the partner's own bell leaves that drop out for the
    same reason, drop_alarms.for_viewer): its name and the night it opens
    would tell her the surprise.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional, Set

from core import clock

SECTIONS = ("today", "dining", "kitchen", "city", "trip")
SURPRISE = "A surprise"
KEPT_IN_APP = {"money": "Money", "career": "Career"}


RELEASE = "A table releases at {}"


def _surprise_release_ids(now=None) -> Set[str]:
    """The Needs-you ids ("drop:<restaurant>:<moment>", server/attention.py)
    of his drops that open a surprise night."""
    from app.database import SessionLocal
    from app.services import drop_alarms

    db = SessionLocal()
    try:
        return {"drop:{}:{}".format(a.restaurant.id, a.drop_at.isoformat())
                for a in drop_alarms.plan_alarms(db, now) if a.surprise_dates}
    finally:
        db.close()


def quiet_releases(attention: Optional[Dict[str, Any]], hidden: Optional[Set[str]] = None) -> Optional[Dict[str, Any]]:
    """Needs-you as a widget may show it: a release for a surprise night names
    no restaurant and no night. A drop says so itself (`surprise`, set by
    server/attention.dining_drops from the alarm it was made from); for one
    that does not, `hidden` (else the alarms as planned now) says which ids
    are. If that cannot be read, no release names one (the widget is the one
    place it would be glanced at)."""
    if not attention or not attention.get("items"):
        return attention
    unread = object()
    items = []
    for one in attention["items"]:
        key = str(one.get("id", ""))
        if not key.startswith("drop:"):
            items.append(one)
            continue
        if not one.get("surprise") and hidden is None:
            try:
                hidden = _surprise_release_ids()
            except Exception:                         # noqa: BLE001 — unknown means every drop
                hidden = unread
        if one.get("surprise") or hidden is unread or key in hidden:
            try:
                title = RELEASE.format(clock.at(datetime.fromisoformat(one.get("at") or "")))
            except (TypeError, ValueError):
                title = "A table releases today"
            # Its link names the restaurant too, by id.
            one = {**one, "title": title, "detail": "", "actions": [{"label": "Book", "href": "/dining#board"}]}
        items.append(one)
    return {**attention, "items": items}


def unnamed(night: Dict[str, Any]) -> Dict[str, Any]:
    """A planned night as a widget may show it."""
    if not night.get("surprise"):
        return night
    return {**night, "name": SURPRISE, "notes": ""}


def _line(tile: Dict[str, Any]) -> Dict[str, Any]:
    return {k: tile.get(k) for k in ("line", "more", "href", "quiet") if k in tile}


def from_home(answer: Dict[str, Any]) -> Dict[str, Any]:
    hero = dict(answer.get("hero") or {})
    if hero.get("section") in KEPT_IN_APP:
        hero.update(title="{} needs you".format(KEPT_IN_APP[hero["section"]]), detail="", time="")
    out = {
        "date": answer.get("date"),
        "at": answer.get("at"),
        "hero": {k: hero.get(k) for k in ("kind", "label", "title", "time", "detail", "href", "section", "starts_at")
                 if hero.get(k) not in (None, "")},
        "tiles": {s: _line(answer["tiles"][s]) for s in SECTIONS if s in (answer.get("tiles") or {})},
    }
    if answer.get("trip"):
        out["trip"] = answer["trip"]
    if answer.get("errors"):
        out["errors"] = sorted(answer["errors"])
    return out
