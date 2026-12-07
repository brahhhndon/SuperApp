"""Meals and the Measure mark (2026-11-04).

Meals says which of breakfast, brunch, lunch and dinner a place serves, from
Notion's Meals. Empty means nobody has checked, and the app keeps assuming
dinner, as it did before the field. A place whose meals are known and don't
include dinner is "daytime only": Check now asks about its day instead of
6:00–8:00pm, and the 6:00–8:00pm scan queue leaves it out.

The Measure mark is `needs_measure`: a rolling Resy place whose Days out
Measure on Resy hasn't read, which the research rules leave to the button.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from core import availability as av
from core import notion_hub

from app.database import SessionLocal
from app.models import Restaurant, Scan, meals_to_column
from app.services import notion_sync
from app.services.booking_window import now_local

RESY = "https://resy.com/cities/new-york-ny/venues/ramen-by-ra"


def _night(days=10):
    return (now_local().date() + timedelta(days=days)).isoformat()


@pytest.fixture
def made(client):
    """Restaurants made through the API, deleted afterwards."""
    ids = []

    def make(**body):
        body.setdefault("name", "Meals Test {}".format(len(ids)))
        body.setdefault("drop_type", "none")
        out = client.post("/api/restaurants", json=body)
        assert out.status_code == 201, out.text
        ids.append(out.json()["id"])
        return out.json()

    yield make
    session = SessionLocal()
    try:
        session.query(Scan).filter(Scan.restaurant_id.in_(ids)).delete(synchronize_session=False)
        session.query(Restaurant).filter(Restaurant.id.in_(ids)).delete(synchronize_session=False)
        session.commit()
    finally:
        session.close()


class TestTheColumn:
    def test_meals_keep_the_order_of_the_day(self):
        assert meals_to_column(["dinner", "Brunch", "lunch"]) == "brunch,lunch,dinner"
        assert meals_to_column("Lunch, Breakfast") == "breakfast,lunch"

    def test_anything_else_is_dropped_and_none_is_unchecked(self):
        assert meals_to_column(["supper", "lunch"]) == "lunch"
        assert meals_to_column([]) is None
        assert meals_to_column(None) is None

    def test_unknown_meals_still_mean_dinner(self):
        assert Restaurant(name="x").daytime_only is False
        assert Restaurant(name="x", meals=["lunch", "dinner"]).daytime_only is False
        assert Restaurant(name="x", meals=["breakfast", "lunch"]).daytime_only is True


class TestTheApi:
    def test_meals_are_saved_and_read_back_in_order(self, client, made):
        out = made(meals=["lunch", "breakfast"])
        assert out["meals"] == ["breakfast", "lunch"] and out["daytime_only"] is True
        again = client.patch("/api/restaurants/{}".format(out["id"]), json={"meals": ["brunch", "dinner"]}).json()
        assert again["meals"] == ["brunch", "dinner"] and again["daytime_only"] is False

    def test_a_meal_that_isnt_one_is_refused(self, client):
        out = client.post("/api/restaurants", json={"name": "Bad meal", "drop_type": "none", "meals": ["supper"]})
        assert out.status_code == 422 and "meals must be among" in out.text

    def test_none_ticked_is_unchecked(self, made):
        assert made(meals=[])["meals"] is None

    def test_the_edit_screen_can_send_the_row_back(self, client, made):
        # The form sends back what it was given, computed fields included.
        out = made(meals=["lunch"])
        back = client.patch("/api/restaurants/{}".format(out["id"]), json={**out, "tip": "Window bao."})
        assert back.status_code == 200, back.text

    def test_export_and_import_carry_meals(self, client, made):
        out = made(name="Meals Export", meals=["breakfast", "lunch"])
        listed = [r for r in client.get("/api/restaurants/export").json()["restaurants"] if r["name"] == "Meals Export"]
        assert listed[0]["meals"] == ["breakfast", "lunch"]
        preview = client.post("/api/restaurants/import", json={"restaurants": listed, "dry_run": True}).json()
        assert [c["action"] for c in preview["changes"] if c["name"] == "Meals Export"] == ["unchanged"]
        assert out["id"]


class TestTheMeasureMark:
    def test_an_unmeasured_rolling_resy_place_needs_measuring(self, made):
        assert made(platform="resy", booking_url=RESY, drop_type="rolling", days_out=14, drop_hour=9)["needs_measure"]

    def test_other_places_dont(self, made):
        assert not made(platform="resy", booking_url=RESY, drop_type="monthly_1", drop_hour=9)["needs_measure"]
        assert not made(platform="opentable", booking_url="https://www.opentable.com/r/x", drop_type="rolling",
                        days_out=30, drop_hour=0)["needs_measure"]
        assert not made(platform="resy", booking_url=RESY, drop_type="rolling", days_out=14, drop_hour=9,
                        closed=True)["needs_measure"]

    def test_a_measured_window_clears_it_and_a_new_number_brings_it_back(self, client, made):
        out = made(platform="resy", booking_url=RESY, drop_type="rolling", days_out=14, drop_hour=9)
        session = SessionLocal()
        try:
            row = session.get(Restaurant, out["id"])
            row.measured_days_out, row.measured_at = 14, datetime(2026, 11, 4, 13, 0)
            session.commit()
        finally:
            session.close()
        read = lambda: [r for r in client.get("/api/restaurants").json() if r["id"] == out["id"]][0]
        assert read()["needs_measure"] is False
        client.patch("/api/restaurants/{}".format(out["id"]), json={"days_out": 13})
        assert read()["needs_measure"] is True


class TestNotion:
    def test_meals_go_to_notion_by_name_and_come_back(self):
        r = Restaurant(name="Ramen by Ra", meals=["breakfast", "lunch"], drop_minute=0)
        props = notion_sync.props_of(r)
        assert [o["name"] for o in props["Meals"]["multi_select"]] == ["Breakfast", "Lunch"]
        back = notion_sync.local_of({"props": {"Name": "Ramen by Ra", "Meals": ["Lunch", "Brunch", "Supper"]}})
        assert back["meals"] == "brunch,lunch"

    def test_a_save_never_empties_meals_the_app_hasnt_pulled(self, monkeypatch):
        """Research fills Meals in Notion; a save before the next sync must not
        send the app's empty value over it."""
        sent = []
        monkeypatch.setattr(notion_sync, "inline", True)
        monkeypatch.setenv("NOTION_TOKEN", "secret_test")
        monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "4c0ffee0-1234-4abc-8def-0123456789ab")
        monkeypatch.setattr(notion_sync, "_write", lambda app_id, props: sent.append(props))
        notion_sync.after_change(Restaurant(id=7, name="Unchecked", drop_minute=0))
        notion_sync.after_change(Restaurant(id=8, name="Checked", drop_minute=0, meals=["dinner"]))
        assert "Meals" not in sent[0]
        assert [o["name"] for o in sent[1]["Meals"]["multi_select"]] == ["Dinner"]
        assert notion_hub.configured()


@pytest.fixture
def ramen(client):
    session = SessionLocal()
    r = Restaurant(name="Daytime Test", booking_url=RESY, platform="resy", drop_type="rolling", days_out=30,
                   drop_hour=9, drop_minute=0, meals="breakfast,lunch")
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


class TestADaytimePlace:
    def answer(self, monkeypatch, times):
        monkeypatch.setattr(av, "check", lambda url, day, party=2, http=None, venue_id=None: av.Result(
            platform="resy", day=day, party=party, venue_id="79848",
            slots=[av.Slot(t, "Dining Room") for t in times]))

    def test_check_now_asks_about_its_day_not_the_evening(self, client, ramen, monkeypatch):
        monkeypatch.setattr(notion_sync, "after_change", lambda r, deleted=False, fields=None: None)
        self.answer(monkeypatch, ["09:00", "11:30"])
        out = client.post("/api/scans/live", json={"restaurant_id": ramen, "date": _night()}).json()
        assert out["prime"] == ["09:00", "11:30"] and out["scan"]["result"] == "open"
        assert (out["scan"]["window_start"], out["scan"]["window_end"]) == ("09:00", "16:00")
        assert out["message"] == "Daytime Test: 9:00am, 11:30am between 9:00am and 4:00pm"

    def test_nothing_in_its_day_says_the_day(self, client, ramen, monkeypatch):
        monkeypatch.setattr(notion_sync, "after_change", lambda r, deleted=False, fields=None: None)
        self.answer(monkeypatch, ["17:00"])
        out = client.post("/api/scans/live", json={"restaurant_id": ramen, "date": _night()}).json()
        assert out["message"].startswith("Daytime Test: nothing 9:00am–4:00pm, but")

    def test_the_evening_scan_queue_leaves_it_out(self, client, ramen):
        ask = {"dates": [_night()], "restaurant_ids": [ramen]}
        entries = client.post("/api/scans/queue", json=ask).json()["entries"]
        assert ramen not in [c["restaurant_id"] for e in entries for c in e["candidates"]]
