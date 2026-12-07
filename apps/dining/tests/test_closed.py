"""Closed and Open dates (2026-10-21).

Closed: a restaurant closed for good stays in the book and leaves everything
that plans a night or rings an alarm (Ilis). Open dates: a place that opens
on dates rather than weekdays (Blue Hill at Stone Barns)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from core import availability as av

from app.database import SessionLocal
from app.models import Restaurant
from app.services import drop_alarms, notion_sync
from app.services.booking_window import now_local


def _night(days=10):
    return (now_local().date() + timedelta(days=days)).isoformat()


def _on_night(client, rid, night):
    rows = client.get("/api/nights/{}".format(night)).json()
    return [row for group in ("alarm", "open_now", "out") for row in rows.get(group) or []
            if row["restaurant"]["id"] == rid]


@pytest.fixture
def ilis(client):
    session = SessionLocal()
    r = Restaurant(name="Closed Test Ilis", booking_url="https://resy.com/cities/new-york-ny/venues/closed-test-ilis",
                   platform="resy", drop_type="rolling", days_out=30, drop_hour=10, drop_minute=0, starred=True)
    session.add(r)
    session.commit()
    session.refresh(r)
    try:
        yield r.id
    finally:
        session.query(Restaurant).filter(Restaurant.id == r.id).delete()
        session.commit()
        session.close()


def _close(rid, closed=True):
    session = SessionLocal()
    try:
        session.get(Restaurant, rid).closed = closed
        session.commit()
    finally:
        session.close()


def test_a_closed_restaurant_leaves_the_night_but_stays_in_the_book(client, ilis):
    night = _night()
    assert _on_night(client, ilis, night)
    _close(ilis)
    assert _on_night(client, ilis, night) == []
    listed = [r for r in client.get("/api/restaurants").json() if r["id"] == ilis]
    assert listed and listed[0]["closed"] is True and listed[0]["live_check"] is False


def test_no_check_now_on_a_closed_restaurant(client, ilis, monkeypatch):
    monkeypatch.setattr(av, "check", lambda *a, **k: pytest.fail("a closed restaurant must not be asked about"))
    _close(ilis)
    r = client.post("/api/scans/live", json={"restaurant_id": ilis, "date": _night()})
    assert r.status_code == 422 and "marked Closed" in r.json()["detail"]


def test_no_alarm_and_no_queue_for_a_closed_restaurant(client, ilis):
    session = SessionLocal()
    try:
        assert any(a.restaurant.id == ilis for a in drop_alarms.plan_alarms(session))
    finally:
        session.close()
    ask = {"dates": [_night()], "restaurant_ids": [ilis]}
    queued = lambda: [c["restaurant_id"] for e in client.post("/api/scans/queue", json=ask).json()["entries"]
                      for c in e["candidates"]]
    assert ilis in queued()
    _close(ilis)
    session = SessionLocal()
    try:
        assert not any(a.restaurant.id == ilis for a in drop_alarms.plan_alarms(session))
    finally:
        session.close()
    assert ilis not in queued()


def test_closed_comes_from_notion_and_goes_back(client, ilis):
    session = SessionLocal()
    try:
        r = session.get(Restaurant, ilis)
        assert notion_sync.props_of(r)["Closed"] == {"checkbox": False}
        notion_sync._apply(r, {"closed": True})
        assert r.closed is True
    finally:
        session.close()


class TestOpenDates:
    """Blue Hill at Stone Barns opens on dates, not weekdays."""

    def stub(self, open_dates=None, open_days=(3, 4, 5)):
        from types import SimpleNamespace

        from app.models import parse_open_dates

        return SimpleNamespace(drop_type="rolling", days_out=30, drop_hour=10, drop_minute=0,
                               open_days_list=list(open_days), open_dates_set=parse_open_dates(open_dates))

    def state(self, r, day):
        from datetime import date, datetime

        from app.services.booking_window import window_for

        return window_for(r, date.fromisoformat(day), datetime(2026, 10, 21, 12, 0)).state

    def test_in_a_listed_month_only_the_listed_dates_are_open(self):
        r = self.stub("2026-11-01, 2026-11-07;2026-11-14")
        assert self.state(r, "2026-11-01") != "closed"   # a Sunday, not in Open days
        assert self.state(r, "2026-11-04") == "closed"   # a Wednesday, in Open days but not listed

    def test_a_month_not_yet_listed_falls_back_to_open_days(self):
        r = self.stub("2026-11-01")
        assert self.state(r, "2026-12-02") != "closed"   # Wednesday
        assert self.state(r, "2026-12-07") == "closed"   # Monday

    def test_junk_is_skipped_not_guessed(self):
        from app.models import parse_open_dates

        assert parse_open_dates("Nov 4, 2026-11-05, 2026-13-01") == {__import__("datetime").date(2026, 11, 5)}
        assert parse_open_dates("") is None and parse_open_dates(None) is None

    def test_open_dates_come_from_notion(self, client, ilis):
        session = SessionLocal()
        try:
            r = session.get(Restaurant, ilis)
            notion_sync._apply(r, {"open_dates": "2026-11-04, 2026-11-05"})
            assert len(r.open_dates_set) == 2
            assert notion_sync.props_of(r)["Open dates"]["rich_text"][0]["text"]["content"] == "2026-11-04, 2026-11-05"
        finally:
            session.close()
