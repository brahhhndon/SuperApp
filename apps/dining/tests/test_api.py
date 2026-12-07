"""End-to-end tests over the HTTP API, against a seeded scratch database."""

from datetime import date, timedelta

import pytest

from app.services.booking_window import today_local


def test_healthz(client):
    assert client.get("/healthz").json() == {"ok": True}


# ── Seed data ────────────────────────────────────────────────────────────────


def test_seeded_restaurants_match_the_artifact(client):
    rows = client.get("/api/restaurants").json()
    assert len(rows) == 24

    by_name = {row["name"]: row for row in rows}

    # The corrections SPEC §7 calls out by name.
    assert by_name["San Sabino"]["days_out"] == 6
    assert by_name["The Corner Store"]["drop_type"] == "rolling"
    assert by_name["The Corner Store"]["days_out"] == 14
    assert by_name["Raoul's"]["drop_hour"] == 8
    assert by_name["Don Angie"]["days_out"] == 6
    assert by_name["Rezdôra"]["days_out"] == 29

    # Recovered from v5 — v9 dropped the note but kept the disputed time.
    assert "9 AM" in by_name["Torrisi"]["flag_note"]

    # Drop labels derive from the hour, written the app's way (core/clock.py).
    assert by_name["Eleven Madison Park"]["drop_label"] == "12:00am (midnight)"
    assert by_name["Confidant"]["drop_label"] == "12:00pm (noon)"
    assert by_name["Le Bernardin"]["drop_label"] == "7:00am"


def test_prime_speed_tiers_seeded_from_findings(client):
    by_name = {row["name"]: row for row in client.get("/api/restaurants").json()}

    assert by_name["Chez Ma Tante"]["prime_speed_tier"] == 3
    assert by_name["Fausto"]["prime_speed_tier"] == 3
    assert by_name["Confidant"]["prime_speed_tier"] == 0
    assert by_name["Theodora"]["prime_speed_tier"] == 0
    assert by_name["Le Chêne"]["prime_speed_tier"] == 1

    # The distinction the column exists for.
    assert by_name["Raoul's"]["speed_tier"] == 2
    assert by_name["Raoul's"]["prime_speed_tier"] == 0
    assert by_name["Raoul's"]["effective_speed_tier"] == 0
    assert by_name["Borgo"]["speed_tier"] == 2
    assert by_name["Borgo"]["prime_speed_tier"] == 0

    # No evidence means no override, not a guess.
    assert by_name["Carbone"]["prime_speed_tier"] is None
    assert by_name["Carbone"]["effective_speed_tier"] == 0


def test_seeded_calendar_blocks(client):
    blocks = client.get("/api/calendar/blocks").json()
    assert len(blocks) == 13
    by_date = {row["date"]: row for row in blocks}
    assert by_date["2026-08-07"]["block_type"] == "busy"
    assert by_date["2026-08-13"]["block_type"] == "booked"
    assert by_date["2026-08-21"]["block_type"] == "maybe"
    assert all(row["source"] == "manual" for row in blocks)


def test_seeded_scans_are_labeled_as_reconstructed(client):
    scans = client.get("/api/scans").json()
    assert len(scans) == 16
    assert all(row["checked_by"] == "seed" for row in scans)
    assert all("SPEC §7" in (row["detail"] or "") for row in scans)


# ── Restaurants CRUD ─────────────────────────────────────────────────────────


def test_restaurant_crud_round_trip(client):
    created = client.post(
        "/api/restaurants",
        json={
            "name": "Test Osteria",
            "platform": "resy",
            "drop_type": "rolling",
            "days_out": 21,
            "drop_hour": 9,
            "open_days": [4, 5, 6],
            "speed_tier": 2,
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["open_days"] == [4, 5, 6]
    assert body["drop_label"] == "9:00am"

    patched = client.patch(
        "/api/restaurants/{}".format(body["id"]), json={"prime_speed_tier": 0}
    )
    assert patched.json()["effective_speed_tier"] == 0

    assert client.delete("/api/restaurants/{}".format(body["id"])).status_code == 204
    assert client.get("/api/restaurants/{}".format(body["id"])).status_code == 404


def test_the_row_the_api_gave_can_be_sent_straight_back(client):
    """What the edit screen does: GET a restaurant, change a field, PATCH the
    whole row back. Every computed field must be dropped, not refused — the
    day `live_check` was added, a hand-kept list missed it and every save in
    Admin failed. Unknown fields are still refused."""
    created = client.post("/api/restaurants", json={
        "name": "Round Trip", "booking_url": "https://resy.com/cities/new-york-ny/venues/round-trip",
        "drop_type": "rolling", "days_out": 14, "drop_hour": 10, "flag_note": "old"}).json()
    row = client.get("/api/restaurants/{}".format(created["id"])).json()
    assert "live_check" in row and "drop_label" in row
    row["flag_note"] = None
    patched = client.patch("/api/restaurants/{}".format(created["id"]), json=row)
    assert patched.status_code == 200, patched.text
    assert patched.json()["flag_note"] is None
    refused = client.patch("/api/restaurants/{}".format(created["id"]), json={"flag_nite": "typo"})
    assert refused.status_code == 422
    client.delete("/api/restaurants/{}".format(created["id"]))


def test_rolling_without_days_out_is_rejected(client):
    response = client.post(
        "/api/restaurants", json={"name": "Bad", "drop_type": "rolling"}
    )
    assert response.status_code == 422


def test_a_rolling_place_without_days_out_can_still_be_starred(client, db):
    """Notion can hold a rolling place with no days out, which the API would
    never create. Starring it, or any change that leaves the window alone,
    must still save; a change to the window must still be refused."""
    from app.models import Restaurant
    row = Restaurant(name="Imported Rolling", drop_type="rolling", days_out=None)
    db.add(row)
    db.commit()
    starred = client.patch("/api/restaurants/{}".format(row.id), json={"starred": True})
    assert starred.status_code == 200, starred.text
    assert starred.json()["starred"] is True
    assert client.patch("/api/restaurants/{}".format(row.id), json={"open_days": [2, 3, 4]}).status_code == 200
    assert client.patch("/api/restaurants/{}".format(row.id), json={"drop_type": "rolling"}).status_code == 422
    assert client.patch("/api/restaurants/{}".format(row.id), json={"days_out": 21}).status_code == 200
    client.delete("/api/restaurants/{}".format(row.id))


def test_unknown_platform_is_rejected(client):
    response = client.post(
        "/api/restaurants", json={"name": "Bad", "platform": "yelp"}
    )
    assert response.status_code == 422


# ── Calendar ─────────────────────────────────────────────────────────────────


def test_month_grid_shape_and_winnable_counts(client, monkeypatch):
    # The grid's clock is held at 2026-08-10, before most seeded blocks. It used to read real time and guard
    # each `selectable` check on `is_past`, so once August 2026 went by every check was skipped (Nov 2026).
    from datetime import datetime

    from app.routers import calendar as calendar_router

    monkeypatch.setattr(calendar_router, "today_local", lambda: date(2026, 8, 10))
    monkeypatch.setattr(calendar_router, "now_local", lambda: datetime(2026, 8, 10, 10, 0))

    months = client.get("/api/calendar/months", params={"start": "2026-08", "count": 2}).json()
    assert len(months) == 2

    august = months[0]
    assert august["month_name"] == "August"
    assert len(august["days"]) == 31
    # 2026-08-01 is a Saturday → six blank cells before it.
    assert august["lead_blanks"] == 6

    by_date = {day["date"]: day for day in august["days"]}
    assert by_date["2026-08-10"]["is_today"] is True

    busy = by_date["2026-08-18"]
    assert busy["block_type"] == "busy"
    assert busy["block_label"] == "Work conference"
    assert busy["selectable"] is False
    assert busy["winnable"] == 0

    # A 'maybe' day stays selectable — that's the whole point of 'maybe'.
    maybe = by_date["2026-08-21"]
    assert maybe["block_type"] == "maybe" and maybe["is_past"] is False
    assert maybe["selectable"] is True

    # Free and still ahead ⇒ selectable; free and gone by ⇒ not, with nothing winnable.
    ahead = [d for d in august["days"] if d["date"] > "2026-08-10" and d["block_type"] is None]
    assert ahead and all(d["selectable"] is True and d["winnable"] >= 0 for d in ahead)
    gone = by_date["2026-08-05"]
    assert gone["is_past"] is True and gone["selectable"] is False and gone["winnable"] == 0


def test_calendar_block_manual_crud(client):
    target = "2027-03-04"
    created = client.post(
        "/api/calendar/blocks",
        json={"date": target, "block_type": "busy", "label": "Test trip"},
    )
    assert created.status_code == 201
    block_id = created.json()["id"]

    # Posting the same date edits rather than duplicating — one row per day.
    again = client.post(
        "/api/calendar/blocks",
        json={"date": target, "block_type": "maybe", "label": "Actually maybe"},
    )
    assert again.json()["id"] == block_id
    assert again.json()["block_type"] == "maybe"

    patched = client.patch("/api/calendar/blocks/{}".format(block_id), json={"label": "Edited"})
    assert patched.json()["label"] == "Edited"

    assert client.delete("/api/calendar/blocks/{}".format(block_id)).status_code == 204


def test_editing_a_synced_block_makes_it_manual(client):
    created = client.post(
        "/api/calendar/blocks",
        json={
            "date": "2027-04-05",
            "block_type": "busy",
            "label": "From Google",
            "source": "google_sync",
        },
    ).json()
    patched = client.patch(
        "/api/calendar/blocks/{}".format(created["id"]), json={"block_type": "maybe"}
    ).json()
    # Otherwise the next sync would silently undo the edit.
    assert patched["source"] == "manual"
    client.delete("/api/calendar/blocks/{}".format(created["id"]))


def test_sync_without_credentials_fails_politely(client):
    response = client.post("/api/calendar/sync")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "authoriz" in body["message"].lower() or "token" in body["message"].lower()


def test_auth_status_reports_unauthorized(client):
    body = client.get("/api/auth/google/status").json()
    assert body["authorized"] is False
    assert body["configured"] is False


# ── One night ────────────────────────────────────────────────────────────────


def test_night_detail_buckets_every_restaurant(client):
    target = (today_local() + timedelta(days=25)).isoformat()
    body = client.get("/api/nights/{}".format(target)).json()

    total = len(body["alarm"]) + len(body["open_now"]) + len(body["out"])
    assert total == 24
    assert body["date_label"]
    assert body["days_out"] == 25

    for row in body["alarm"]:
        assert row["window"]["state"] == "upcoming"
        assert row["verdict"]["head"]
    for row in body["open_now"]:
        assert row["window"]["state"] == "open"


def test_night_detail_surfaces_the_prime_override(client):
    """Find a night where Raoul's window is open and check the wording."""
    target = today_local() + timedelta(days=3)
    body = client.get("/api/nights/{}".format(target.isoformat())).json()

    raouls = [
        row
        for row in body["open_now"] + body["alarm"]
        if row["restaurant"]["name"] == "Raoul's"
    ]
    assert raouls, "Raoul's should appear on a night three days out"
    verdict = raouls[0]["verdict"]
    assert verdict["speed_used"] == 0
    assert "6-8 PM" in (verdict["prime_override"] or "")


# ── Planned nights ───────────────────────────────────────────────────────────


def test_plan_unplan_and_ics_export(client):
    target = (today_local() + timedelta(days=40)).isoformat()
    restaurant_id = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]["id"]

    created = client.post(
        "/api/planned-nights", json={"date": target, "restaurant_id": restaurant_id}
    )
    assert created.status_code == 201
    assert created.json()["display_name"] == "Fausto"

    # One plan per night: posting again replaces it.
    replaced = client.post(
        "/api/planned-nights", json={"date": target, "custom_name": "Somewhere else"}
    ).json()
    assert replaced["id"] == created.json()["id"]
    assert replaced["display_name"] == "Somewhere else"

    ics = client.get("/api/planned-nights/export.ics")
    assert ics.status_code == 200
    assert ics.headers["content-type"].startswith("text/calendar")
    text = ics.text
    assert "BEGIN:VCALENDAR" in text and "END:VCALENDAR" in text
    assert "SUMMARY:Date night — Somewhere else" in text
    assert "DTSTART:" in text and text.count("BEGIN:VEVENT") == 1

    assert client.delete("/api/planned-nights/by-date/{}".format(target)).status_code == 204
    assert client.get("/api/planned-nights").json() == []


def test_plan_requires_a_subject(client):
    response = client.post(
        "/api/planned-nights", json={"date": (today_local() + timedelta(days=5)).isoformat()}
    )
    assert response.status_code == 422


def test_hold_creation_without_google_is_a_clear_error(client):
    target = (today_local() + timedelta(days=41)).isoformat()
    night = client.post(
        "/api/planned-nights", json={"date": target, "custom_name": "Test night"}
    ).json()

    response = client.post("/api/planned-nights/{}/hold".format(night["id"]))
    assert response.status_code == 400
    assert "authoriz" in response.json()["detail"].lower()

    client.delete("/api/planned-nights/{}".format(night["id"]))


# ── Scans ────────────────────────────────────────────────────────────────────


def test_scan_queue_produces_a_human_checklist(client):
    dates = [
        (today_local() + timedelta(days=2)).isoformat(),
        (today_local() + timedelta(days=4)).isoformat(),
    ]
    body = client.post("/api/scans/queue", json={"dates": dates}).json()

    assert len(body["entries"]) == 2
    assert body["checklist"].startswith("DATE SCAN REQUEST")
    assert "Party of 2" in body["checklist"]
    assert "6:00pm–8:00pm" in body["checklist"]
    assert "specifically is open" in body["checklist"]
    assert body["total_checks"] == sum(len(e["candidates"]) for e in body["entries"])

    for entry in body["entries"]:
        for candidate in entry["candidates"]:
            assert candidate["platform"] == "resy"
            assert candidate["reason"]


def test_logging_a_scan(client):
    restaurant_id = client.get("/api/restaurants", params={"q": "Borgo"}).json()[0]["id"]
    # Far enough out to never collide with the seeded Aug 7/10/11 scans, which
    # today's date will eventually walk into.
    target = (today_local() + timedelta(days=120)).isoformat()

    created = client.post(
        "/api/scans",
        json={
            "date": target,
            "restaurant_id": restaurant_id,
            "result": "partial",
            "detail": "6:15 and 7:45 showing, nothing between",
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["restaurant_name"] == "Borgo"
    assert body["window_start"] == "18:00"

    listed = client.get("/api/scans", params={"date": target}).json()
    assert [row["id"] for row in listed] == [body["id"]]

    client.delete("/api/scans/{}".format(body["id"]))


def test_scan_result_must_be_a_known_value(client):
    restaurant_id = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]["id"]
    response = client.post(
        "/api/scans",
        json={
            "date": today_local().isoformat(),
            "restaurant_id": restaurant_id,
            "result": "probably fine",
        },
    )
    assert response.status_code == 422


# ── Prime speed recompute ────────────────────────────────────────────────────


def seeded_window():
    """A recency window wide enough to still contain the seeded scans.

    The seed is a snapshot: its scans were run on a fixed day in Jul 2026 and
    its calendar blocks are real commitments from that autumn, so neither can
    be shifted forward without inventing history. But the default window is
    365 days, so some time in Jul 2027 the seeded evidence ages out and every
    sample size in this file silently drops — a test that fails on the
    calendar rather than on a change.

    Asking for a window measured from the anchor says what these tests
    actually mean: the arithmetic over *this* evidence, whenever it is run.
    The app aging that evidence out is correct behavior, and is covered
    separately by the window tests.
    """
    from app.seed.data import SEED_SCAN_CHECKED_AT

    return (today_local() - SEED_SCAN_CHECKED_AT).days + 1


def test_prime_speed_preview_changes_nothing(client):
    before = {r["name"]: r["prime_speed_tier"] for r in client.get("/api/restaurants").json()}
    report = client.get(
        "/api/prime-speed", params={"window_days": seeded_window()}
    ).json()

    assert report["applied"] is False
    assert report["changed"] == 0
    after = {r["name"]: r["prime_speed_tier"] for r in client.get("/api/restaurants").json()}
    assert before == after

    by_name = {p["restaurant_name"]: p for p in report["proposals"]}
    # Three seeded scans, all open → confirms tier 3, no change.
    assert by_name["Chez Ma Tante"]["sample_size"] == 3
    assert by_name["Chez Ma Tante"]["proposed_prime_speed_tier"] == 3
    assert by_name["Chez Ma Tante"]["would_change"] is False
    # Two scans is under the threshold, so the tier is pinned regardless.
    assert by_name["Confidant"]["sample_size"] == 2
    assert by_name["Confidant"]["confidence"] == "insufficient"
    assert by_name["Confidant"]["would_change"] is False


def test_prime_speed_moves_a_tier_once_there_is_enough_evidence(client):
    """Le Chêne is seeded at 1 from two scans. A third open night lifts it."""
    restaurant = client.get("/api/restaurants", params={"q": "Chêne"}).json()[0]
    assert restaurant["prime_speed_tier"] == 1

    scan = client.post(
        "/api/scans",
        json={
            "date": (today_local() + timedelta(days=121)).isoformat(),
            "restaurant_id": restaurant["id"],
            "result": "open",
            "detail": "6:00, 6:30, 7:45 all available",
        },
    ).json()

    window = {"window_days": seeded_window()}
    # try/finally, because the restore used to sit after the assertions: the
    # first one to fail left an extra scan and a moved tier behind, and the
    # next test to read the seeded state failed for a reason that had nothing
    # to do with it. One real failure here used to report as three.
    try:
        preview = client.get("/api/prime-speed", params=window).json()
        proposal = [p for p in preview["proposals"] if p["restaurant_name"] == "Le Chêne"][0]
        assert proposal["sample_size"] == 3
        assert proposal["proposed_prime_speed_tier"] == 2  # (0 + 0.5 + 1) / 3
        assert proposal["would_change"] is True
        assert proposal["confidence"] == "weak"

        applied = client.post(
            "/api/prime-speed/recompute", params=dict(window, apply="true")
        ).json()
        assert applied["applied"] is True
        assert applied["changed"] == 1

        updated = client.get("/api/restaurants/{}".format(restaurant["id"])).json()
        assert updated["prime_speed_tier"] == 2
    finally:
        # Put it back so the rest of the suite sees the seeded state.
        client.delete("/api/scans/{}".format(scan["id"]))
        client.patch(
            "/api/restaurants/{}".format(restaurant["id"]), json={"prime_speed_tier": 1}
        )


# ── Settings ─────────────────────────────────────────────────────────────────


def test_settings_round_trip(client):
    body = client.get("/api/settings").json()
    assert body["party_size"] == 2
    assert body["prime_window_start"] == "18:00"

    updated = client.patch("/api/settings", json={"party_size": 4}).json()
    assert updated["party_size"] == 4
    client.patch("/api/settings", json={"party_size": 2})


def test_calendar_settings_round_trip_through_the_api(client):
    """Every field of SettingsUpdate has to actually survive a save.

    This caught a real one: write_calendar_id was stored under a different key
    than the reader used, so switching which calendar holds land on saved
    cleanly and changed nothing.
    """
    original = client.get("/api/settings").json()

    saved = client.patch(
        "/api/settings",
        json={
            "calendars": [
                {"id": "me@example.com", "label": "Alex"},
                {"id": "partner@example.com", "label": "Sam"},
            ]
        },
    ).json()
    assert [c["label"] for c in saved["calendars"]] == ["Alex", "Sam"]
    # Defaults to the first calendar until told otherwise.
    assert saved["write_calendar_id"] == "me@example.com"

    switched = client.patch(
        "/api/settings", json={"write_calendar_id": "partner@example.com"}
    ).json()
    assert switched["write_calendar_id"] == "partner@example.com"
    assert client.get("/api/settings").json()["write_calendar_id"] == "partner@example.com"

    client.patch(
        "/api/settings",
        json={
            "calendars": original["calendars"] or [{"id": "primary", "label": "Primary"}],
            "write_calendar_id": original["write_calendar_id"],
        },
    )


def test_environment_view_hides_the_secret(client):
    body = client.get("/api/settings/environment").json()
    assert "client_secret" not in str(body).lower()
    assert body["timezone"] == "America/New_York"


class TestMeasureWindow:
    """Measure: Days out from the booking page's own calendar, never saved
    by the measuring itself (the form shows it; Save saves it)."""

    @pytest.fixture()
    def measured(self, monkeypatch):
        from datetime import date, datetime

        from core import availability
        from app.routers import restaurants as router

        state = {"now": datetime(2026, 11, 3, 17, 0), "last": date(2026, 12, 2)}
        monkeypatch.setattr(router, "now_local", lambda: state["now"])
        monkeypatch.setattr(router, "_measured", {})

        def fake(url, today, **_):
            if "opentable" in url:
                raise availability.CannotCheck("Measuring reads Resy's calendar. OpenTable answers one night at a time.")
            return availability.Window(platform="resy", last_day=state["last"], venue_id="1")

        monkeypatch.setattr(availability, "measure_window", fake)
        return state

    URL = "https://resy.com/cities/new-york-ny/venues/golden-diner"

    def measure(self, client, **body):
        return client.post("/api/restaurants/measure-window", json={"booking_url": self.URL, **body}).json()

    def test_after_todays_release_it_is_the_days_to_the_last_table(self, client, measured):
        # Golden Diner, 2026-11-03: midnight release, calendar to Dec 2.
        out = self.measure(client, drop_type="rolling", drop_hour=0)
        assert out["ok"] and out["days_out"] == 29 and out["last_day"] == "2026-12-02"
        assert out["message"] == "Resy has tables through Wed Dec 2: 29 days ahead."

    def test_before_todays_release_the_day_still_to_come_counts(self, client, measured):
        out = self.measure(client, drop_type="rolling", drop_hour=18)
        assert out["days_out"] == 30 and "6:00pm release hasn't happened yet" in out["message"]

    def test_an_unknown_release_time_says_both(self, client, measured):
        out = self.measure(client)
        assert out["days_out"] == 29 and "it's 30" in out["message"]

    def test_a_monthly_release_has_no_days_out(self, client, measured):
        out = self.measure(client, drop_type="monthly_1", drop_hour=10)
        assert out["ok"] and out["days_out"] is None and "monthly" in out["message"]

    def test_a_calendar_that_ends_today_is_not_a_window(self, client, measured):
        from datetime import date
        measured["last"] = date(2026, 11, 3)
        out = self.measure(client, drop_type="rolling")
        assert not out["ok"] and out["days_out"] is None

    def test_saving_the_measured_number_marks_it_measured(self, client, measured, db):
        from app.models import Restaurant
        made = client.post("/api/restaurants", json={"name": "Golden Diner", "platform": "resy",
                                                     "booking_url": self.URL, "drop_type": "rolling",
                                                     "days_out": 30, "drop_hour": 0}).json()
        assert made["id"]
        out = self.measure(client, drop_type="rolling", drop_hour=0)
        assert out["days_out"] == 29
        try:
            client.patch("/api/restaurants/{}".format(made["id"]), json={"days_out": 29})
            row = db.get(Restaurant, made["id"])
            db.refresh(row)
            assert (row.measured_days_out, row.measured_at) == (29, measured["now"])
        finally:
            client.delete("/api/restaurants/{}".format(made["id"]))

    def test_a_typed_number_that_differs_is_not_measured(self, client, measured, db):
        from app.models import Restaurant
        made = client.post("/api/restaurants", json={"name": "Golden Diner", "platform": "resy",
                                                     "booking_url": self.URL + "?date=2026-11-04",
                                                     "drop_type": "rolling", "days_out": 30, "drop_hour": 0}).json()
        try:
            self.measure(client, drop_type="rolling", drop_hour=0)
            client.patch("/api/restaurants/{}".format(made["id"]), json={"days_out": 28})
            row = db.get(Restaurant, made["id"])
            db.refresh(row)
            assert row.measured_days_out is None
        finally:
            client.delete("/api/restaurants/{}".format(made["id"]))

    def test_other_platforms_say_why(self, client, measured):
        out = client.post("/api/restaurants/measure-window",
                          json={"booking_url": "https://www.opentable.com/r/carbone"}).json()
        assert not out["ok"] and "one night at a time" in out["message"]
