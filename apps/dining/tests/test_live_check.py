"""Check now: one restaurant, one night, asked of the platform and kept as a scan.

The platform is replaced at `core.availability.check`, so these say what the
app does with an answer — the scan it records, the verdict that replaces the
estimate, the sentence it shows — and what it refuses. What a real Resy sends
is pinned in tests/test_availability.py.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from core import availability as av

from app.database import SessionLocal
from app.models import Restaurant, Scan
from app.services.booking_window import now_local


def _night(days=10):
    return (now_local().date() + timedelta(days=days)).isoformat()


@pytest.fixture
def resy_restaurant(client):
    session = SessionLocal()
    r = Restaurant(name="Live Test Bistro", booking_url="https://resy.com/cities/new-york-ny/venues/live-test-bistro",
                   platform="resy", drop_type="rolling", days_out=30, drop_hour=10, drop_minute=0)
    session.add(r)
    session.commit()
    session.refresh(r)
    try:
        yield r.id
    finally:
        session.query(Scan).filter(Scan.restaurant_id == r.id).delete()
        session.query(Restaurant).filter(Restaurant.id == r.id).delete()
        session.commit()
        session.close()


def answering(monkeypatch, times, error=None):
    asked = []

    def fake(url, day, party=2, http=None, venue_id=None):
        asked.append((url, day, party))
        if error:
            raise error
        return av.Result(platform="resy", day=day, party=party, venue_id="4242",
                         slots=[av.Slot(t, "Dining Room") for t in times])

    monkeypatch.setattr(av, "check", fake)
    return asked


@pytest.fixture
def written(monkeypatch):
    """What would have gone to Notion: the restaurant handed to after_change."""
    from app.services import notion_sync

    seen = []
    monkeypatch.setattr(notion_sync, "after_change", lambda r, deleted=False, fields=None: seen.append(
        (r.platform_venue_id, r.last_live_check, r.link_status)))
    return seen


class TestWhatACheckRecords:
    def test_two_prime_times_is_open(self, client, resy_restaurant, monkeypatch):
        asked = answering(monkeypatch, ["17:30", "18:00", "19:45", "21:30"])
        night = _night()
        body = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": night})
        assert body.status_code == 200, body.text
        out = body.json()
        assert out["prime"] == ["18:00", "19:45"]
        assert out["scan"]["result"] == "open" and out["scan"]["checked_by"] == "live"
        assert out["scan"]["detail"] == "5:30pm, 6:00pm, 7:45pm, 9:30pm for 2 on Resy"
        assert out["message"] == "Live Test Bistro: 6:00pm, 7:45pm between 6:00 and 8:00pm"
        assert asked == [("https://resy.com/cities/new-york-ny/venues/live-test-bistro", date.fromisoformat(night), 2)]

    def test_only_late_tables_is_partial(self, client, resy_restaurant, monkeypatch):
        answering(monkeypatch, ["21:45", "22:00"])
        out = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night()}).json()
        assert out["scan"]["result"] == "partial"
        assert out["message"] == "Live Test Bistro: nothing 6:00–8:00pm, but 9:45pm, 10:00pm"

    def test_nothing_is_gone_and_party_size_is_passed(self, client, resy_restaurant, monkeypatch):
        asked = answering(monkeypatch, [])
        out = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night(), "party_size": 4}).json()
        assert out["scan"]["result"] == "gone"
        assert out["message"] == "Live Test Bistro: nothing for 4 that night"
        assert asked[0][2] == 4


    def test_a_listing_the_platform_wont_book_records_no_scan(self, client, resy_restaurant, monkeypatch, written):
        monkeypatch.setattr(av, "check", lambda url, day, party=2, http=None, venue_id=None: av.Result(
            platform="opentable", day=day, party=party, listed=False,
            note="Not on OpenTable: The restaurant does not take online reservations."))
        night = _night()
        out = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": night}).json()
        assert out["scan"] is None and out["listed"] is False
        assert out["message"].startswith("Live Test Bistro isn't bookable on OpenTable: ")
        # No "gone" night: the tables were never offered there.
        session = SessionLocal()
        try:
            assert session.query(Scan).filter(Scan.restaurant_id == resy_restaurant).count() == 0
        finally:
            session.close()
        _, last, status = written[0]
        assert ": Not on OpenTable: The restaurant does not take online reservations. · checked " in last
        assert "nothing" not in last
        assert status == "unbookable (live check): OpenTable won't book this listing or night"


class TestWhatGoesToNotion:
    def test_the_latest_answer_and_the_venue_id(self, client, resy_restaurant, monkeypatch, written):
        answering(monkeypatch, ["18:00", "21:30"])
        client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night()})
        assert len(written) == 1
        venue, last, status = written[0]
        assert venue == "4242"
        assert " for 2: 6:00pm, 9:30pm · checked " in last
        assert status == "ok (live check): Resy knows this page"

    def test_a_link_the_platform_does_not_know_is_recorded_as_dead(self, client, resy_restaurant, monkeypatch, written):
        answering(monkeypatch, [], error=av.LinkUnknown("Resy doesn't know that restaurant page."))
        r = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night()})
        assert r.status_code == 422
        assert written == [(None, None, "dead (live check): Resy doesn't know this page")]

    def test_the_nightly_link_check_does_not_overwrite_a_live_verdict(self, resy_restaurant, monkeypatch):
        from app.services import link_check

        session = SessionLocal()
        try:
            r = session.get(Restaurant, resy_restaurant)
            r.starred = True
            r.link_status = "ok (live check): Resy knows this page"
            session.commit()
            monkeypatch.setattr(link_check, "check_one", lambda url: ("ok: HTTP 200", False))
            link_check.check_links(session)
            session.refresh(r)
            assert r.link_status == "ok (live check): Resy knows this page"
            # Nor does a 404, now: a Resy page is not requested on a schedule
            # at all (review of 2026-11-15, M2); Check now is what asks it.
            monkeypatch.setattr(link_check, "check_one", lambda url: ("dead: HTTP 404", True))
            link_check.check_links(session)
            session.refresh(r)
            assert r.link_status == "ok (live check): Resy knows this page"
        finally:
            session.close()


class TestTheVerdictBecomesTheLiveOne:
    def test_the_night_shows_what_the_platform_said(self, client, resy_restaurant, monkeypatch):
        answering(monkeypatch, ["18:30", "19:00"])
        night = _night()
        client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": night})
        rows = client.get("/api/nights/{}".format(night)).json()
        mine = [row for group in ("alarm", "open_now", "out") for row in rows.get(group) or []
                if row["restaurant"]["id"] == resy_restaurant]
        assert mine, "the restaurant should be on the night"
        verdict = mine[0]["verdict"]
        assert verdict["live"] is True and verdict["cls"] == "ok"
        assert verdict["head"] == "Live: 6:30pm, 7:00pm for 2 on Resy"
        assert verdict["sub"].startswith("Checked ")
        assert mine[0]["restaurant"]["live_check"] is True


class TestWhatItRefuses:
    def test_a_past_night(self, client, resy_restaurant, monkeypatch):
        answering(monkeypatch, ["19:00"])
        past = (now_local().date() - timedelta(days=1)).isoformat()
        r = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": past})
        assert r.status_code == 422 and "already happened" in r.text

    def test_a_link_that_cannot_be_checked_is_a_422_with_the_reason(self, client, resy_restaurant, monkeypatch):
        answering(monkeypatch, [], error=av.CannotCheck("Resy doesn't know that restaurant page any more."))
        r = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night()})
        assert r.status_code == 422 and "doesn't know" in r.json()["detail"]

    def test_the_platform_down_is_a_502_and_records_nothing(self, client, resy_restaurant, monkeypatch):
        answering(monkeypatch, [], error=av.CheckFailed("Resy answered 503 — try again in a minute."))
        r = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night()})
        assert r.status_code == 502
        session = SessionLocal()
        try:
            assert session.query(Scan).filter(Scan.restaurant_id == resy_restaurant).count() == 0
        finally:
            session.close()

    def test_no_such_restaurant(self, client):
        assert client.post("/api/scans/live", json={"restaurant_id": 999999, "date": _night()}).status_code == 404

    def test_an_opentable_restaurant_is_not_offered(self):
        r = Restaurant(name="x", booking_url="https://www.opentable.com/r/somewhere-new-york")
        assert r.live_check is False


class TestANewLinkStartsClean:
    def test_changing_the_booking_link_forgets_the_old_ones_facts(self, resy_restaurant):
        session = SessionLocal()
        try:
            r = session.get(Restaurant, resy_restaurant)
            r.platform_venue_id = "1387"
            r.last_live_check = "Mon Nov 2 for 2: 13:45 · checked Oct 21, 4:10 pm"
            r.link_status = "ok (live check): Resy knows this page"
            r.link_checked_at = now_local()
            session.commit()
            r.tip = "unrelated edit"
            session.commit()
            assert r.platform_venue_id == "1387"  # only the link resets them
            r.booking_url = "https://www.sevenrooms.com/explore/rezdora/reservations/create/search"
            session.commit()
            assert (r.platform_venue_id, r.last_live_check, r.link_status, r.link_checked_at) == (None, None, None, None)
        finally:
            session.close()

    def test_a_link_pulled_from_notion_resets_them_too(self, resy_restaurant):
        from app.services import notion_sync

        session = SessionLocal()
        try:
            r = session.get(Restaurant, resy_restaurant)
            r.platform_venue_id = "1387"
            session.commit()
            notion_sync._apply(r, {"booking_url": "https://www.opentable.com/r/some-other-place"})
            assert r.platform_venue_id is None
        finally:
            session.close()


class TestTockFillsOpenDates:
    def _answer(self, monkeypatch):
        monkeypatch.setattr(av, "check", lambda url, day, party=2, http=None, venue_id=None: av.Result(
            platform="tock", day=day, party=party, slots=[av.Slot("18:00", "Dining Room")],
            open_dates=["2026-11-05", "2026-11-06"], next_release="Nov 15, 9:00 AM ET (through Dec 31)"))

    def _set_link(self, rid, url):
        session = SessionLocal()
        try:
            session.get(Restaurant, rid).booking_url = url
            session.commit()
        finally:
            session.close()

    def test_a_link_to_one_experience_fills_open_dates_and_says_the_next_release(self, client, resy_restaurant, monkeypatch):
        self._set_link(resy_restaurant, "https://www.exploretock.com/bluehillatstonebarns/experience/624918/dining-room")
        self._answer(monkeypatch)
        out = client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night()}).json()
        assert out["message"].endswith(". Next Tock release: Nov 15, 9:00 AM ET (through Dec 31)")
        session = SessionLocal()
        try:
            r = session.get(Restaurant, resy_restaurant)
            assert r.open_dates == "2026-11-05, 2026-11-06"
            assert r.last_live_check.endswith(" · next Tock release Nov 15, 9:00 AM ET (through Dec 31)")
        finally:
            session.close()

    def test_a_link_to_the_whole_place_leaves_open_dates_alone(self, client, resy_restaurant, monkeypatch):
        self._set_link(resy_restaurant, "https://www.exploretock.com/bluehillatstonebarns")
        self._answer(monkeypatch)
        client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night()})
        session = SessionLocal()
        try:
            assert session.get(Restaurant, resy_restaurant).open_dates is None
        finally:
            session.close()


def test_a_check_sends_only_the_apps_own_columns_to_notion(client, resy_restaurant, monkeypatch):
    """Check now changes only app-owned columns, but the whole row went to
    Notion and reverted a newer Notion edit (review of 2026-11-15, M4)."""
    from app.services import notion_sync

    sent = []
    monkeypatch.setattr(notion_sync, "after_change", lambda r, deleted=False, fields=None: sent.append(fields))
    answering(monkeypatch, ["18:00"])
    assert client.post("/api/scans/live", json={"restaurant_id": resy_restaurant, "date": _night()}).status_code == 200
    assert sent and set(sent[-1]) == set(notion_sync.APP_OWNED)
