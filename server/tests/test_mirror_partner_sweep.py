"""The mirror, booted in the merged app with a real surprise night and a real private trip, read as the partner
through the gate (security review, 2026-11-14, before MIRROR_SYNC_ENABLED is ever true).

The fixture rows are what a mirror of the live Notion would hold: the surprise's restaurant with a live check that
names its evening, the surprise night itself (Notion's Planned nights has the restaurant's name and his notes, and
no "Surprise" property), his Career role, his saved event, and a private trip's places. Her /api/sync and her event
stream are searched for every secret; the owner's are searched too, so the sweep is not vacuous."""

from __future__ import annotations

import json

import pytest

from core.notion import normalize_id

from server.tests.test_partner_access import (  # noqa: F401
    NIGHT, SECRET_NOTE, SECRET_PLACE, CAREER_ROW, env, app, gate, partner, owner, tunnel, refused, evening, _leaks)

RESTAURANTS = "c1" * 16
NIGHTS = "c2" * 16
CAREER = "c3" * 16
SAVED = "c4" * 16
KYOTO = "c5" * 16
LIVE_CHECK = "Fri Nov 7 for 2: 7:30pm · checked 14:02"
KYOTO_TRIP = "f0f0f0f0-0000-0000-0000-00000000c0de"
KYOTO_PLACE = "Honeymoon ryokan Zeta"
SAVED_EVENT = "His saved show Zeta"


def _title(value):
    return {"type": "title", "title": [{"plain_text": value, "text": {"content": value}}]}


def _text(value):
    return {"type": "rich_text", "rich_text": [{"plain_text": value, "text": {"content": value}}]}


def _page(pid, props):
    return {"id": pid * 32, "last_edited_time": "2031-01-01T00:00:00.000Z", "properties": props}


@pytest.fixture
def booted(env, evening):
    """The mirror holding every kind of row, with the surprise from `evening` and a private trip in the Trip section."""
    from apps.trip import db as trip_db
    from core import mirror, mirror_partner

    trips = trip_db.connect()
    trips.execute("INSERT INTO trips (id, name, kind, places_ds, private, discovered_at) "
                  "VALUES (?, 'Kyoto', 'planned', ?, 1, '2031-01-01T00:00:00Z')", (KYOTO_TRIP, KYOTO))
    trips.commit()
    rows = (
        (RESTAURANTS, "dining / Restaurants", "6", {
            "Name": _title(SECRET_PLACE), "Cuisine": _text("Seafood"),
            "App id": {"type": "number", "number": evening["place"]["id"]},
            "Last live check": _text(LIVE_CHECK), "Starred": {"type": "checkbox", "checkbox": True},
            "Planned nights": {"type": "relation", "relation": [{"id": "7" * 32}]}}),
        (NIGHTS, "dining / Planned nights", "7", {
            "Name": _title(SECRET_PLACE), "Date": {"type": "date", "date": {"start": NIGHT}},
            "Status": {"type": "select", "select": {"name": "Planned"}}, "Notes": _text(SECRET_NOTE),
            "Restaurant": {"type": "relation", "relation": [{"id": "6" * 32}]},
            "App id": {"type": "number", "number": evening["night"]["id"]}}),
        (CAREER, "career / Roles", "8", {"Name": _title(CAREER_ROW)}),
        (SAVED, "city / Saved events", "9", {"Name": _title(SAVED_EVENT)}),
        (KYOTO, "trip: Kyoto / Places", "a", {"Name": _title(KYOTO_PLACE)}),
    )
    conn = mirror.connect()
    try:
        for ds, label, pid, props in rows:
            mirror.upsert(conn, ds, _page(pid, props), "sweep")
            mirror._advance(conn, ds, [], label=label)
        conn.commit()
        mirror_partner.forget()
        yield
    finally:
        sources = [r[0] for r in rows]
        conn.execute("DELETE FROM rows WHERE data_source IN ({})".format(",".join("?" * len(sources))), sources)
        conn.execute("DELETE FROM sync_cursors WHERE data_source IN ({})".format(",".join("?" * len(sources))), sources)
        conn.commit()
        conn.close()
        trips.execute("DELETE FROM trips WHERE id = ?", (KYOTO_TRIP,))
        trips.commit()
        trips.close()
        mirror_partner.forget()


SECRETS = (SECRET_NOTE, "the ring", LIVE_CHECK, "Fri Nov 7", CAREER_ROW, "Zyntrax", SAVED_EVENT, KYOTO_PLACE)


class TestTheMirrorSweep:
    def test_nothing_revealing_reaches_her_sync(self, partner, owner, booted):
        hers = partner.get("/api/sync")
        assert hers.status_code == 200
        assert _leaks(hers, *SECRETS) == []
        # Not vacuous: his feed carries every one of them.
        assert _leaks(owner.get("/api/sync"), *SECRETS) == list(SECRETS)

    def test_the_surprise_night_is_busy_and_names_no_restaurant(self, partner, booted, evening):
        rows = {r["data_source"]: r for r in partner.get("/api/sync").json()["rows"]}
        night = rows[NIGHTS]["props"]
        assert night["Name"] == "Busy" and night["locked"] is True and night["App id"] == evening["night"]["id"]
        assert set(night) == {"Name", "Date", "Status", "App id", "locked"}
        # The restaurant is a restaurant to her, as /api/dining/restaurants has it, and tied to no night.
        where = {ds for ds, r in rows.items() if SECRET_PLACE in json.dumps(r, ensure_ascii=False)}
        assert where == {RESTAURANTS}
        assert set(rows[RESTAURANTS]["props"]) == {"Name", "Cuisine", "App id"}

    def test_a_private_trip_career_and_his_saved_events_are_not_in_her_sources(self, partner, booted):
        sources = {r["data_source"] for r in partner.get("/api/sync").json()["rows"]}
        assert sources == {RESTAURANTS, NIGHTS}

    def test_his_live_check_moves_his_stream_and_not_hers(self, partner, owner, booted):
        from core import mirror

        first = partner.get("/api/sync").json()
        his = mirror.latest()
        conn = mirror.connect()
        try:
            kept = json.loads(conn.execute("SELECT base_json FROM rows WHERE page_id = ?", (normalize_id("6" * 32),)).fetchone()[0])
            props = {"Name": _title(SECRET_PLACE), "Cuisine": _text("Seafood"),
                     "App id": {"type": "number", "number": kept["App id"]},
                     "Last live check": _text("Sat Nov 8 for 2: 8:00pm")}
            mirror.upsert(conn, RESTAURANTS, {**_page("6", props), "last_edited_time": "2031-01-02T00:00:00.000Z"},
                          "sweep")
            conn.commit()
        finally:
            conn.close()
        assert mirror.latest() > his
        assert mirror.latest(partner=True) == first["latest"]
        assert partner.get("/api/sync", params={"since": first["next"]}).json()["rows"] == []

    def test_her_event_stream_reports_only_her_change_numbers(self, booted):
        import asyncio

        from core import mirror
        from server import sync_api

        async def first_event(partner):
            stream = sync_api.events(lambda: asyncio.sleep(0, result=True), partner=partner)
            return await stream.__anext__()

        hers = asyncio.run(first_event(True))
        his = asyncio.run(first_event(False))
        assert json.loads(hers.split("data: ")[1])["seq"] == mirror.latest(partner=True)
        assert json.loads(his.split("data: ")[1])["seq"] == mirror.latest()

    def test_the_mirrors_status_and_writes_stay_his(self, partner, owner, booted):
        assert refused(partner.get("/api/mirror")) and refused(partner.get("/api/status"))
        status = owner.get("/api/status").json()["mirror"]
        assert status["enabled"] is False and status["running"] is False and status["sources"] >= 5
        assert _leaks(owner.get("/api/status"), *SECRETS) == []
        assert owner.get("/api/mirror").json()["webhook"] == "off"


class TestTheRestaurantRouteToo:
    def test_her_restaurant_has_no_edit_time_that_dates_his_checks(self, partner, owner, evening):
        place = evening["place"]["id"]
        assert partner.get("/api/dining/restaurants/{}".format(place)).json()["updated_at"] is None
        assert owner.get("/api/dining/restaurants/{}".format(place)).json()["updated_at"]
        listed = [r for r in partner.get("/api/dining/restaurants").json() if r["id"] == place]
        assert listed and listed[0]["updated_at"] is None


class TestTheWebhookOverHttp:
    def test_an_unsolicited_verification_token_is_refused_through_the_gate(self, app, env):
        from fastapi.testclient import TestClient

        from core import notion_webhook

        stranger = TestClient(app, client=("203.0.113.50", 5000))
        r = stranger.post("/hooks/notion", content=json.dumps({"verification_token": "secret_planted"}))
        assert r.status_code == 403 and notion_webhook.stored_token() is None
