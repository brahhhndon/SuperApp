"""Confirming a real reservation time, and the reverse lookup."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import PlannedNight
from app.services import google_calendar
from app.services.booking_window import today_local


@pytest.fixture()
def plan(client):
    """A planned night that cleans up after itself."""
    date = (today_local() + timedelta(days=45)).isoformat()
    created = client.post(
        "/api/planned-nights", json={"date": date, "custom_name": "Test night"}
    ).json()
    yield created
    client.delete("/api/planned-nights/{}".format(created["id"]))


# ── Confirming ───────────────────────────────────────────────────────────────


def test_confirming_records_the_time_and_the_status(client, plan):
    body = client.post(
        "/api/planned-nights/{}/confirm".format(plan["id"]), json={"reservation_time": "18:45"}
    ).json()

    assert body["reservation_time"] == "18:45"
    assert body["status"] == "confirmed"

    listed = client.get("/api/planned-nights").json()
    assert [n["reservation_time"] for n in listed if n["id"] == plan["id"]] == ["18:45"]


def test_confirming_accepts_notes_and_normalizes_the_time(client, plan):
    body = client.post(
        "/api/planned-nights/{}/confirm".format(plan["id"]),
        json={"reservation_time": "9:05", "notes": "Bar seats"},
    ).json()
    assert body["reservation_time"] == "09:05"
    assert body["notes"] == "Bar seats"


@pytest.mark.parametrize("value", ["7pm", "25:00", "19:75", "", "half seven"])
def test_nonsense_times_are_rejected(client, plan, value):
    response = client.post(
        "/api/planned-nights/{}/confirm".format(plan["id"]), json={"reservation_time": value}
    )
    assert response.status_code == 422


def test_confirming_updates_the_calendar_event_to_the_real_time(client, plan, monkeypatch):
    """The placeholder says 7 PM. The reservation is 6:45. The calendar should
    not be the last to know."""
    patched = {}

    monkeypatch.setattr(google_calendar, "token_available", lambda: True)
    monkeypatch.setattr(
        google_calendar,
        "insert_event",
        lambda db, body: "evt-confirm",
    )
    monkeypatch.setattr(
        google_calendar,
        "patch_event",
        lambda db, event_id, body: patched.update({"id": event_id, "body": body}),
    )

    client.post("/api/planned-nights/{}/hold".format(plan["id"]))
    body = client.post(
        "/api/planned-nights/{}/confirm".format(plan["id"]),
        json={"reservation_time": "18:45", "duration_minutes": 90},
    ).json()

    assert body["reservation_time"] == "18:45"
    assert patched["id"] == "evt-confirm"
    assert patched["body"]["start"]["dateTime"].endswith("T18:45:00")
    assert patched["body"]["end"]["dateTime"].endswith("T20:15:00")
    assert patched["body"]["status"] == "confirmed"
    assert patched["body"]["summary"].startswith("Dinner —")


def test_a_hold_created_after_confirming_uses_the_real_time(client, plan, monkeypatch):
    created = {}
    monkeypatch.setattr(google_calendar, "token_available", lambda: True)
    monkeypatch.setattr(
        google_calendar,
        "insert_event",
        lambda db, body: created.update({"body": body}) or "evt-2",
    )

    client.post(
        "/api/planned-nights/{}/confirm".format(plan["id"]), json={"reservation_time": "20:15"}
    )
    client.post("/api/planned-nights/{}/hold".format(plan["id"]))

    assert created["body"]["start"]["dateTime"].endswith("T20:15:00")
    assert created["body"]["end"]["dateTime"].endswith("T22:15:00")


def test_confirming_still_records_when_the_calendar_refuses(client, plan, monkeypatch, db):
    """A booking you made is a fact. A calendar that won't update is a
    nuisance, and shouldn't cost you the record of it."""
    monkeypatch.setattr(google_calendar, "token_available", lambda: True)
    monkeypatch.setattr(google_calendar, "insert_event", lambda db_, body: "evt-3")

    def boom(db_, event_id, body):
        raise RuntimeError("500 backend error")

    monkeypatch.setattr(google_calendar, "patch_event", boom)

    client.post("/api/planned-nights/{}/hold".format(plan["id"]))
    response = client.post(
        "/api/planned-nights/{}/confirm".format(plan["id"]), json={"reservation_time": "19:30"}
    )

    # 500, not 502: Cloudflare swallows origin 502s and shows its own branded
    # page, so a 502 detail message never reaches the browser via the tunnel.
    assert response.status_code == 500
    assert "wasn't updated" in response.json()["detail"]

    row = db.scalar(select(PlannedNight).where(PlannedNight.id == plan["id"]))
    db.refresh(row)
    assert row.reservation_time == "19:30"
    assert row.status == "confirmed"


# ── Reverse lookup ───────────────────────────────────────────────────────────


def test_nights_for_a_restaurant_answers_when_to_set_an_alarm(client):
    torrisi = client.get("/api/restaurants", params={"q": "Torrisi"}).json()[0]
    body = client.get("/api/restaurants/{}/nights".format(torrisi["id"])).json()

    assert body["restaurant_name"] == "Torrisi"
    assert body["nights"]
    assert len(body["nights"]) <= 8

    upcoming = [n for n in body["nights"] if n["state"] == "upcoming"]
    assert upcoming, "a 30-day window should have winnable nights in range"
    assert body["message"].startswith("Next winnable:")
    assert upcoming[0]["opens_label"] and upcoming[0]["drop_label"]


def test_soonest_gives_the_next_nights_in_order(client):
    """The Restaurants card plans from these: a place that releases 30 days ahead
    still offers this weekend (2026-12-28)."""
    place = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]
    url = "/api/restaurants/{}/nights".format(place["id"])
    nights = client.get(url, params={"soonest": True, "limit": 5}).json()["nights"]
    every = client.get(url, params={"soonest": True, "limit": 40}).json()["nights"]
    dates = [n["date"] for n in nights]
    assert len(dates) == 5 and dates == sorted(dates) == [n["date"] for n in every][:5]


def test_reverse_lookup_skips_nights_you_cannot_use(client):
    fausto = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]
    body = client.get(
        "/api/restaurants/{}/nights".format(fausto["id"]), params={"limit": 40}
    ).json()

    dates = {night["date"] for night in body["nights"]}
    blocks = client.get("/api/calendar/blocks").json()
    unavailable = {b["date"] for b in blocks if b["block_type"] in ("busy", "booked")}
    assert dates & unavailable == set()


def test_reverse_lookup_can_include_unavailable_nights(client):
    """A night you are busy on, inside the span being offered, shows up.

    Built rather than taken from the seed. The original asserted that *some*
    seeded block landed in the answer, which was true when it was written and
    quietly stopped being true as the seed aged past the horizon — the answer
    for Fausto now starts fifteen days out, and every seeded block is nearer
    than that. A test whose premise expires is worse than no test: it fails on
    a date, not on a change, and the failure says nothing about what broke.
    """
    fausto = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]
    plain = client.get(
        "/api/restaurants/{}/nights".format(fausto["id"]), params={"limit": 40}
    ).json()["nights"]
    assert plain, "no nights offered at all — the fixture has drifted further than this"

    # Block one of the nights it just offered, then ask again including them.
    blocked_on = plain[len(plain) // 2]["date"]
    client.post("/api/calendar/blocks",
                json={"date": blocked_on, "block_type": "busy", "label": "made up"})

    body = client.get(
        "/api/restaurants/{}/nights".format(fausto["id"]),
        params={"limit": 40, "include_unavailable": "true"},
    ).json()

    shown = {n["date"]: n["block_type"] for n in body["nights"]}
    assert shown.get(blocked_on) == "busy"


def test_a_blocked_night_does_not_displace_an_opportunity(client):
    """It is context, not a candidate. Asking to see busy nights should not
    cost you one of the nights you could actually book."""
    fausto = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]
    url = "/api/restaurants/{}/nights".format(fausto["id"])

    before = client.get(url, params={"limit": 6}).json()["nights"]
    blocked_on = before[len(before) // 2]["date"]
    client.post("/api/calendar/blocks",
                json={"date": blocked_on, "block_type": "busy", "label": "made up"})

    after = client.get(url, params={"limit": 6, "include_unavailable": "true"}).json()["nights"]
    bookable = [n for n in after if n["block_type"] not in ("busy", "booked")]
    assert len(bookable) == 6, "a blocked night took an opportunity's place"
    assert any(n["date"] == blocked_on for n in after), "and it should still be shown"


def test_with_every_night_blocked_it_still_shows_them(client):
    """The third shape of this bug, and the one the fix left behind.

    Adding blocked nights back required a span of bookable nights to sit
    inside, so a restaurant with *no* bookable night got an empty list and
    "no free nights coming up that it is even open for" — while being open on
    every night in range. The parameter did nothing and said nothing, which is
    what the two tests above exist to prevent.
    """
    from datetime import timedelta

    from app.services.booking_window import today_local

    chene = client.get("/api/restaurants", params={"q": "Chêne"}).json()[0]
    url = "/api/restaurants/{}/nights".format(chene["id"])
    assert client.get(url, params={"limit": 8}).json()["nights"], "fixture drifted"

    today = today_local()
    have = {b["date"] for b in client.get("/api/calendar/blocks").json()}
    for step in range(1, 200):
        day = (today + timedelta(days=step)).isoformat()
        if day not in have:
            client.post("/api/calendar/blocks",
                        json={"date": day, "block_type": "busy", "label": "away"})

    assert client.get(url, params={"limit": 8}).json()["nights"] == []

    body = client.get(url, params={"limit": 8, "include_unavailable": "true"}).json()
    nights = body["nights"]
    assert nights, "asked to see blocked nights and was handed none"
    assert all(n["block_type"] in ("busy", "booked") for n in nights)
    # And the reason given is the calendar, not the drop time.
    assert "busy or booked" in body["message"]


def test_reverse_lookup_respects_closed_days(client):
    """Le Chêne is Tue-Sat; Sundays and Mondays shouldn't appear at all."""
    from datetime import date

    chene = client.get("/api/restaurants", params={"q": "Chêne"}).json()[0]
    body = client.get(
        "/api/restaurants/{}/nights".format(chene["id"]), params={"limit": 20}
    ).json()

    for night in body["nights"]:
        assert date.fromisoformat(night["date"]).weekday() not in (6, 0)


def test_reverse_lookup_404s_for_an_unknown_restaurant(client):
    assert client.get("/api/restaurants/999999/nights").status_code == 404
