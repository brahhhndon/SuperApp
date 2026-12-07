"""Today's interactive week strip (`GET /api/week-strip`) and `event_key` on `/api/day/{date}`."""

from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "server") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "server"))

OWNER_EMAIL = "owner@example.invalid"
PARTNER_EMAIL = "partner@example.invalid"
OUTSIDE_IP = "203.0.113.9"
WRITE_HEADER = {"X-Requested-With": "XMLHttpRequest"}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    root = tmp_path_factory.mktemp("week_strip")
    values = {
        "DINING_DB_PATH": str(root / "dining.db"),
        "KITCHEN_DB_PATH": str(root / "kitchen.db"),
        "PUSH_DB_PATH": str(root / "push.db"),
        "DIGEST_DIR": str(root / "digests"),
        "SCHEDULES_DB_PATH": str(root / "schedules.db"),
        "TRIP_DB_PATH": str(root / "trip.db"),
        "MONEY_DB_PATH": str(root / "money.db"),
        "MONEY_SYNC_ENABLED": "false",
        "MIRROR_DB_PATH": str(root / "mirror.db"),
        "SEED_ON_STARTUP": "false",
        "BACKUP_ENABLED": "false",
        "MIRROR_SYNC_ENABLED": "false",
        "BRIEF_PUSH_ENABLED": "false",
        "MODEL_CHECK_ENABLED": "false",
    }
    saved = {k: os.environ.get(k) for k in values}
    for k, v in values.items():
        os.environ.setdefault(k, v)
    yield values
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture(scope="module")
def app(env):
    import main
    from apps.money import db as money_db
    from apps.trip import db as trip_db

    before = (money_db._booted, trip_db._booted)
    money_db._booted = trip_db._booted = False
    with TestClient(main.app):
        yield main.app
    money_db._booted, trip_db._booted = before


@pytest.fixture
def gate(monkeypatch, app):
    import main
    from core import access

    for name, value in {
        "CF_TEAM_DOMAIN": "someteam",
        "CF_ACCESS_AUD": "aud",
        "CF_ACCESS_ALLOWED_EMAILS": OWNER_EMAIL,
        "CF_ACCESS_PARTNER_EMAILS": PARTNER_EMAIL,
        "TRUSTED_NETWORKS": "100.64.0.0/10",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("TRUST_LOOPBACK", raising=False)
    monkeypatch.setattr(main, "_shadow", None)

    emails = {"owner": OWNER_EMAIL, "partner": PARTNER_EMAIL}

    def verify(token, cfg):
        if token not in emails:
            raise ValueError("bad token")
        return {"email": emails[token]}

    monkeypatch.setattr(access, "verify_jwt", verify)
    return app


def _tunnel(app, token):
    return TestClient(app, client=(OUTSIDE_IP, 5000), headers={**WRITE_HEADER, "Cf-Access-Jwt-Assertion": token})


@pytest.fixture
def owner(gate):
    return _tunnel(gate, "owner")


@pytest.fixture
def partner(gate):
    return _tunnel(gate, "partner")


class TestWeekStrip:
    def test_bad_around_returns_400(self, owner):
        for bad in ("not-a-date", "2033-13-45"):
            r = owner.get("/api/week-strip", params={"around": bad})
            assert r.status_code == 400, (bad, r.status_code, r.text)
            assert "error" in r.json()

    def test_owner_week_strip_has_seven_mon_sun_days_across_sections(self, owner, monkeypatch):
        from apps.trip import trips as trip_trips

        # Week of Mon 2033-05-09 through Sun 2033-05-15 (anchor Wed 2033-05-11).
        recipe = owner.post("/api/kitchen/recipes", json={
            "title": "Strip Pasta", "cat": "Dinner", "status": "In rotation",
            "cuisine": "Italian", "ingredients": "pasta", "instructions": "boil",
        }).json()
        meal_a = owner.post("/api/kitchen/planned", json={"date": "2033-05-10", "recipeId": recipe["id"]}).json()
        meal_b = owner.post("/api/kitchen/planned", json={"date": "2033-05-10", "recipeId": recipe["id"]}).json()
        meal_c = owner.post("/api/kitchen/planned", json={"date": "2033-05-11", "recipeId": recipe["id"]}).json()

        place = owner.post("/api/dining/restaurants", json={
            "name": "Torrisi Strip", "drop_type": "rolling", "days_out": 30, "drop_hour": 10, "drop_minute": 0,
        }).json()
        night = owner.post("/api/dining/planned-nights", json={
            "date": "2033-05-12", "restaurant_id": place["id"], "status": "confirmed",
        }).json()
        owner.patch("/api/dining/planned-nights/{}".format(night["id"]), json={"reservation_time": "19:30"})

        block = owner.post("/api/dining/calendar/blocks", json={
            "date": "2033-05-13", "block_type": "busy", "label": "Dentist Visit",
        }).json()

        saved = owner.post("/api/city/saved", json={
            "title": "Strip Jazz Show", "_event_date": "2033-05-11",
            "venue": "Public Records", "address": "233 Butler St", "time": "8:00 PM",
            "source": "Dice.fm", "category": "Music", "price": "$25",
            "neighborhood": "Gowanus", "description": "Late set in the sound room",
        }).json()

        monkeypatch.setattr(trip_trips, "current_plan", lambda _d: {
            "synced": True,
            "days": [
                {"date": "2033-05-14", "stops": [{"id": "s1"}, {"id": "s2"}]},
                {"date": "2033-05-15", "stops": []},
            ],
        })

        try:
            day_res = owner.get("/api/day/2033-05-11")
            assert day_res.status_code == 200
            day_saved = day_res.json()["city"]["saved"]
            assert len(day_saved) == 1
            assert day_saved[0]["event_key"] == saved["event_key"]
            assert day_saved[0]["address"] == "233 Butler St"
            assert day_saved[0]["category"] == "Music"
            assert day_saved[0]["price"] == "$25"
            assert day_saved[0]["neighborhood"] == "Gowanus"
            assert day_saved[0]["description"] == "Late set in the sound room"

            # Unsave + Undo via /saved preserves event_key and metadata (H6/R2).
            assert owner.delete("/api/city/saved/{}".format(saved["event_key"])).status_code == 200
            restored = owner.post("/api/city/saved", json=day_saved[0])
            assert restored.status_code == 200
            assert restored.json()["event_key"] == saved["event_key"]
            after_restore = owner.get("/api/city/saved").json()["events"]
            match = [e for e in after_restore if e["event_key"] == saved["event_key"]][0]
            assert match["address"] == "233 Butler St"
            assert match["neighborhood"] == "Gowanus"
            assert match["category"] == "Music"

            res = owner.get("/api/week-strip", params={"around": "2033-05-11"})
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["start"] == "2033-05-09"
            assert body["end"] == "2033-05-15"
            assert [d["date"] for d in body["days"]] == [
                "2033-05-09", "2033-05-10", "2033-05-11", "2033-05-12",
                "2033-05-13", "2033-05-14", "2033-05-15",
            ]
            by_date = {d["date"]: d for d in body["days"]}

            assert by_date["2033-05-10"]["has_meal"] is True
            assert by_date["2033-05-10"]["meal_count"] == 2
            assert by_date["2033-05-11"]["has_meal"] is True
            assert by_date["2033-05-11"]["meal_count"] == 1
            assert by_date["2033-05-11"]["has_event"] is True
            assert by_date["2033-05-11"]["event_count"] == 1

            thu = by_date["2033-05-12"]
            assert thu["has_dining"] is True
            assert thu["dining_label"] == "Torrisi Strip"
            assert thu["dining_time"] == "19:30"
            assert thu["dining_locked"] is False

            assert by_date["2033-05-13"]["has_block"] is True
            assert "Dentist Visit" not in res.text

            assert by_date["2033-05-14"]["has_trip"] is True
            assert by_date["2033-05-14"]["trip_stops"] == 2
            assert by_date["2033-05-15"]["has_trip"] is False
            assert by_date["2033-05-15"]["trip_stops"] == 0
        finally:
            owner.delete("/api/kitchen/planned/{}".format(meal_a["id"]))
            owner.delete("/api/kitchen/planned/{}".format(meal_b["id"]))
            owner.delete("/api/kitchen/planned/{}".format(meal_c["id"]))
            owner.delete("/api/kitchen/recipes/{}".format(recipe["id"]))
            owner.delete("/api/dining/planned-nights/{}".format(night["id"]))
            owner.delete("/api/dining/calendar/blocks/{}".format(block["id"]))
            owner.delete("/api/dining/restaurants/{}".format(place["id"]))
            owner.delete("/api/city/saved/{}".format(saved["event_key"]))

    def test_partner_sees_busy_locked_surprise_and_only_her_own_events(self, owner, partner):
        # Week of Mon 2033-05-16 through Sun 2033-05-22.
        place = owner.post("/api/dining/restaurants", json={
            "name": "Secret Anniversary Bistro", "drop_type": "rolling", "days_out": 30, "drop_hour": 9, "drop_minute": 0,
        }).json()
        night = owner.post("/api/dining/planned-nights", json={
            "date": "2033-05-19", "restaurant_id": place["id"], "status": "confirmed", "surprise": True,
        }).json()
        owner.patch("/api/dining/planned-nights/{}".format(night["id"]), json={"reservation_time": "20:00"})

        block = owner.post("/api/dining/calendar/blocks", json={
            "date": "2033-05-20", "block_type": "busy", "label": "Private Appointment",
        }).json()

        his_event = owner.post("/api/city/saved", json={
            "title": "His Show", "_event_date": "2033-05-17", "venue": "Elsewhere",
        }).json()
        her_event = partner.post("/api/city/saved", json={
            "title": "Her Show", "_event_date": "2033-05-18", "venue": "Smalls",
        }).json()

        try:
            r = partner.get("/api/week-strip", params={"around": "2033-05-19"})
            assert r.status_code == 200, r.text
            assert "Secret Anniversary Bistro" not in r.text
            assert "20:00" not in r.text
            assert "Private Appointment" not in r.text

            body = r.json()
            assert body["start"] == "2033-05-16"
            assert body["end"] == "2033-05-22"
            assert len(body["days"]) == 7
            by_date = {d["date"]: d for d in body["days"]}

            thu = by_date["2033-05-19"]
            assert thu["has_dining"] is True
            assert thu["dining_label"] == "Busy"
            assert thu["dining_time"] is None
            assert thu["dining_locked"] is True

            assert by_date["2033-05-20"]["has_block"] is True
            assert by_date["2033-05-17"]["has_event"] is False
            assert by_date["2033-05-17"]["event_count"] == 0
            assert by_date["2033-05-18"]["has_event"] is True
            assert by_date["2033-05-18"]["event_count"] == 1

            # Owner still sees the real name, time and his own saved event.
            his_res = owner.get("/api/week-strip", params={"around": "2033-05-19"})
            assert his_res.status_code == 200
            his_by_date = {d["date"]: d for d in his_res.json()["days"]}
            assert his_by_date["2033-05-19"]["dining_label"] == "Secret Anniversary Bistro"
            assert his_by_date["2033-05-19"]["dining_time"] == "20:00"
            assert his_by_date["2033-05-19"]["dining_locked"] is False
            assert his_by_date["2033-05-17"]["has_event"] is True
            assert his_by_date["2033-05-18"]["has_event"] is False

            # A called-off surprise is free to her.
            owner.patch("/api/dining/planned-nights/{}".format(night["id"]), json={"status": "cancelled"})
            after = partner.get("/api/week-strip", params={"around": "2033-05-19"}).json()
            thu_after = next(d for d in after["days"] if d["date"] == "2033-05-19")
            assert thu_after["has_dining"] is False
            assert thu_after["dining_label"] == ""
            assert thu_after["dining_locked"] is False
        finally:
            owner.delete("/api/dining/planned-nights/{}".format(night["id"]))
            owner.delete("/api/dining/calendar/blocks/{}".format(block["id"]))
            owner.delete("/api/dining/restaurants/{}".format(place["id"]))
            owner.delete("/api/city/saved/{}".format(his_event["event_key"]))
            partner.delete("/api/city/saved/{}".format(her_event["event_key"]))
