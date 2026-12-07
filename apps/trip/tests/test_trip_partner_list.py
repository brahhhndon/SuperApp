"""What the trips list carries for the partner (second review, R2-4): the trip, its dates and where it is,
but not the owner's Notion page links, not the raw text of a failed setup (page ids, the integration's
name) and not the owner's settings warnings. The owner's list is unchanged."""

from __future__ import annotations

import pytest

from apps.trip import creation, scope, trips
from apps.trip.tests.test_trip_list import TODAY, add, conn  # noqa: F401  (the fixtures and helpers of the list's tests)
from core import access

B = "bbbbbbbb-0000-0000-0000-000000000001"
URL = "https://www.notion.so/Surprise-Lisbon-abc123"
RAW = "object_not_found for page 1234 integration 'SuperApp'"


@pytest.fixture
def lisbon(conn, monkeypatch):
    add(conn, B, "Lisbon", "2026-12-01", "2026-12-08", plan=True, url=URL, where_="Lisbon, Portugal",
        timezone="Europe/Lisbon", currency="EUR")
    monkeypatch.setattr(creation, "status", lambda c, t: {"state": "failed", "step": "places", "error": RAW,
                                                           "done": 2, "total": 5, "by_app": True} if t == B else None)
    monkeypatch.setattr(trips, "_warning", lambda c, r: "Its time zone could not be read: using Mexico City's")
    return conn


def _item(conn):
    return next(t for t in trips.listing(TODAY, conn)["trips"] if t["id"] == B)


def test_the_owner_keeps_the_link_the_error_and_the_warning(lisbon):
    t = _item(lisbon)
    assert t["url"] == URL
    assert t["setup"]["error"] == RAW and t["setup"]["step"] == "places"
    assert t["settings"]["warning"]


def test_the_partner_gets_the_trip_without_the_machinery(lisbon):
    token = access.set_viewer(access.PARTNER)
    try:
        t = _item(lisbon)
    finally:
        access.reset_viewer(token)
    assert (t["name"], t["start"], t["end"]) == ("Lisbon", "2026-12-01", "2026-12-08")
    assert t["settings"]["where"] == "Lisbon, Portugal"
    assert t["url"] is None
    assert t["setup"] == {"state": "failed", "done": 2, "total": 5}
    assert t["settings"]["warning"] is None
    assert RAW not in str(t) and "notion.so" not in str(t)
