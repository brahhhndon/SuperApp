"""Check our nights: one press, one read of Resy's calendar, and which free evenings have a table.

Resy is replaced at `core.availability.days_with_tables`; what it really sends is pinned in
tests/test_availability.py.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import delete

from core import access
from core import availability as av

from app.database import SessionLocal
from app.models import CalendarBlock, PlannedNight, Restaurant, Scan
from app.services.booking_window import now_local

KEEP = ("last_live_check", "link_status", "link_checked_at", "platform_venue_id")


def day(ahead):
    return now_local().date() + timedelta(days=ahead)


@pytest.fixture
def place(client):
    """A Resy place with a known id, and an empty calendar."""
    with SessionLocal() as db:
        db.execute(delete(CalendarBlock))
        db.execute(delete(PlannedNight))
        r = Restaurant(name="Our Nights Bistro", booking_url="https://resy.com/cities/new-york-ny/venues/our-nights",
                       platform="resy", drop_type="rolling", days_out=90, drop_hour=0, drop_minute=0,
                       platform_venue_id="4242")
        db.add(r)
        db.commit()
        rid = r.id
    yield rid
    with SessionLocal() as db:
        db.execute(delete(CalendarBlock))
        db.execute(delete(PlannedNight))
        db.execute(delete(Restaurant).where(Restaurant.id == rid))
        db.commit()


@pytest.fixture
def resy(monkeypatch):
    """Resy's answer, by how many days ahead. `asked` is every request it got."""
    class Answer:
        days, last, error, asked = {}, None, None, []

    answer = Answer()
    answer.asked = []

    def fake(url, today, party=2, http=None, venue_id=None):
        answer.asked.append((url, today, party, venue_id))
        if answer.error:
            raise answer.error
        return av.Days(days={day(n): word for n, word in answer.days.items()},
                       last_day=day(answer.last) if answer.last else None)

    monkeypatch.setattr(av, "days_with_tables", fake)
    return answer


def check(client, place):
    return client.post("/api/restaurants/{}/check-nights".format(place))


def said(out):
    return {n["date"]: n["says"] for n in out["nights"]}


def every(word, upto=59):
    return {n: word for n in range(1, upto + 1)}


def test_the_free_evenings_with_a_table_from_one_request(client, place, resy):
    with SessionLocal() as db:
        db.add(CalendarBlock(date=day(2), block_type="busy", label="Work"))
        db.add(CalendarBlock(date=day(3), block_type="maybe", label="Drinks?"))
        db.add(PlannedNight(date=day(4), custom_name="Elsewhere", status="planned"))
        db.commit()
    resy.days, resy.last = {**every("sold_out"), 1: "table", 2: "table", 3: "table", 4: "table", 5: "closed"}, 90
    out = check(client, place).json()
    assert resy.asked == [("https://resy.com/cities/new-york-ny/venues/our-nights", day(0), 2, "4242")]
    nights = said(out)
    assert nights[str(day(1))] == nights[str(day(3))] == "table"
    assert str(day(2)) not in nights and str(day(4)) not in nights, "busy, or already planned"
    assert [n["block_type"] for n in out["nights"]][:2] == [None, "maybe"]
    assert [n["date"] for n in out["nights"]] == sorted(nights)
    assert out["message"].startswith("Resy has a table for 2 on 2 of your 57 free evenings through ")
    assert out["rest"] == "54 sold out, 1 closed"
    assert out["asked"] and out["checked_label"]


def test_nothing_is_saved(client, place, resy):
    resy.days = every("table")
    with SessionLocal() as db:
        before = [getattr(db.get(Restaurant, place), k) for k in KEEP], db.query(Scan).count()
    assert check(client, place).status_code == 200
    resy.error = av.LinkUnknown("Resy doesn't know that page.")
    assert check(client, place).status_code == 422
    with SessionLocal() as db:
        assert ([getattr(db.get(Restaurant, place), k) for k in KEEP], db.query(Scan).count()) == before


def test_all_sold_out_is_no_table(client, place, resy):
    resy.days, resy.last = every("sold_out"), 90
    out = check(client, place).json()
    assert out["message"].startswith("Resy has no table for 2 on your 59 free evenings")


def test_an_evening_without_an_answer_is_never_no_table(client, place, resy):
    resy.days, resy.last = every("sold_out", 57), 90
    out = check(client, place).json()
    assert said(out)[str(day(58))] == "unknown"
    assert out["message"] == "Resy has no table for 2 on the 57 of your 59 free evenings it answered for."
    assert out["rest"] == "57 sold out, 2 without an answer"


def test_past_the_last_day_it_books_is_not_released_yet(client, place, resy):
    resy.days, resy.last = every("sold_out"), 20
    out = check(client, place).json()
    assert said(out)[str(day(20))] == "sold_out" and said(out)[str(day(21))] == "not_yet"
    assert out["message"] == "Resy has no table for 2 on the 20 of your 59 free evenings it is booking."
    assert out["rest"] == "20 sold out, 39 not released yet"


def test_without_a_last_day_the_saved_release_decides(client, place, resy):
    with SessionLocal() as db:
        db.get(Restaurant, place).days_out = 20
        db.commit()
    resy.days = {**every("sold_out"), 30: "table"}
    nights = said(check(client, place).json())
    assert nights[str(day(20))] == "sold_out" and nights[str(day(25))] == "not_yet"
    assert nights[str(day(30))] == "table", "what Resy says it has is believed"


def test_an_answer_about_no_free_evening_says_so(client, place, resy):
    resy.days = {0: "table"}
    out = check(client, place).json()
    assert out["message"] == "Resy didn’t say whether your 59 free evenings have a table."


def test_no_free_evening_asks_nobody(client, place, resy):
    with SessionLocal() as db:
        db.add_all([CalendarBlock(date=day(n), block_type="busy", label="Away") for n in range(1, 61)])
        db.commit()
    out = check(client, place).json()
    assert resy.asked == [] and out["asked"] is False and out["nights"] == []


@pytest.mark.parametrize("error, status", [(av.CheckFailed("Resy answered 500."), 502), (av.CannotCheck("No."), 422)])
def test_a_failure_is_a_failure(client, place, resy, error, status):
    resy.error = error
    answer = check(client, place)
    assert answer.status_code == status and answer.json()["detail"] == str(error)


def test_a_closed_place_and_no_place_are_not_asked(client, place, resy):
    assert client.post("/api/restaurants/999999/check-nights").status_code == 404
    with SessionLocal() as db:
        db.get(Restaurant, place).closed = True
        db.commit()
    assert check(client, place).status_code == 422 and resy.asked == []


def test_a_surprise_is_only_an_evening_that_is_not_free(client, place, resy, monkeypatch):
    """The partner's check says nothing of it, as the card's own nights don't."""
    with SessionLocal() as db:
        db.add(PlannedNight(date=day(1), restaurant_id=place, status="planned", surprise=True))
        db.commit()
    resy.days = every("table")
    monkeypatch.setattr(access, "viewer", lambda: "partner")
    answer = check(client, place)
    assert str(day(1)) not in answer.text and "surprise" not in answer.text.lower()
