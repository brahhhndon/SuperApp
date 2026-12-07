"""Her star and his surprise at the same restaurant (the review of 2026-11-15).

Until then, the moment he planned a surprise at a restaurant she had starred,
every drop of hers there vanished: her alarms, her board, her Launch pad,
Needs-you, the brief's line and her calendar's events. That was the surprise
told. The rule now: her drops are exactly what they would be with no surprise,
except the surprise's own night, which is left out the way any busy evening is
left out of every drop of hers.

So each test reads all of her outputs three ways: with nothing planned, with
the surprise, and with no surprise but that evening busy on the calendar. The
surprise must read exactly as the busy evening does, and both must be the
plain reading less that one night.
"""

from datetime import date, datetime

import pytest
from sqlalchemy import select

from app.models import BoardTarget, CalendarBlock, PartnerDropAlarm, PlannedNight, Restaurant
from app.routers import alarms as alarms_router
from app.routers import board as board_router
from app.services import drop_alarms, notion_sync, partner_calendar
from core import access

# Le Bernardin (monthly_1, 7:00) opens a whole month on the 1st: the morning of
# Sep 1 its drop is today's, for many nights at once.
NOW = datetime(2026, 9, 1, 6, 0)
PLACE = "Le Bernardin"


class her:
    def __enter__(self):
        self.token = access.set_viewer(access.PARTNER)

    def __exit__(self, *exc):
        access.reset_viewer(self.token)


@pytest.fixture
def clean(db, monkeypatch):
    for module in (drop_alarms, alarms_router, board_router):
        monkeypatch.setattr(module, "now_local", lambda: NOW)
    monkeypatch.setattr(notion_sync, "after_change", lambda *a, **k: None)
    monkeypatch.setattr(partner_calendar, "after_change", lambda *a, **k: None)
    yield
    db.rollback()
    for model in (PartnerDropAlarm, BoardTarget):
        for row in db.scalars(select(model)).all():
            db.delete(row)
    for row in db.scalars(select(PlannedNight).where(PlannedNight.date >= NOW.date())).all():
        db.delete(row)
    for row in db.scalars(select(CalendarBlock).where(CalendarBlock.source == "parity-test")).all():
        db.delete(row)
    for row in db.scalars(select(Restaurant)).all():
        row.starred = False
        row.partner_starred = False
    db.commit()


def place(db, name=PLACE):
    return db.scalar(select(Restaurant).where(Restaurant.name == name))


def her_calendar(db, monkeypatch):
    """What a reconcile writes to her calendar: each event's body, from empty."""
    for row in db.scalars(select(PartnerDropAlarm)).all():
        db.delete(row)
    db.commit()
    bodies = []
    monkeypatch.setattr(partner_calendar, "connected", lambda db: True)
    monkeypatch.setattr(partner_calendar, "insert_event",
                        lambda db, body: bodies.append(body) or "e{}".format(len(bodies)))
    monkeypatch.setattr(partner_calendar, "patch_event", lambda *a: None)
    monkeypatch.setattr(partner_calendar, "delete_event", lambda *a: None)
    assert drop_alarms.sync_partner_alarms(db, NOW).ok
    return sorted((b["summary"], b["description"], b["start"]["dateTime"]) for b in bodies)


def everything_of_hers(db, monkeypatch):
    """Every output of hers that can name a restaurant, as plain data."""
    from server import attention, brief

    with her():
        planned = [(a.restaurant.name, a.drop_at, list(a.target_dates))
                   for a in drop_alarms.plan_alarms(db, NOW, person=drop_alarms.PARTNER)]
        whole = board_router.get_board(db)
        board = [{k: t[k] for k in ("key", "restaurant_name", "drop_at", "nights", "status", "party", "planned")}
                 for t in whole["targets"] + whole["skipped"]]
        nights = [(n["date"], n["targets"], n["winnable"], n["booked"]) for n in whole["nights"]]
        pad = [(e.restaurant_name, e.drop_at, list(e.target_dates))
               for e in alarms_router.launchpad_upcoming(db, limit=50).entries]
        panel = alarms_router.list_alarms(db)
        pending = sorted((p.restaurant_name, p.drop_at, tuple(p.target_dates)) for p in panel.pending)
        needs_you = attention.dining_drops(NOW)
        line = brief.parts(today=NOW.date(), built={}, attention={"items": needs_you}, nights=[], meals=[], saved=[])
    calendar = her_calendar(db, monkeypatch)
    return {"plan": planned, "board": board, "nights": nights, "pad": pad, "pending": pending,
            "panel_count": panel.starred_count, "needs_you": needs_you, "brief": line, "calendar": calendar}


def test_her_star_reads_the_same_with_his_surprise_there_but_for_its_night(db, clean, monkeypatch):
    lb = place(db)
    lb.partner_starred = True
    db.commit()
    plain = everything_of_hers(db, monkeypatch)
    first = next(p for p in plain["plan"] if p[0] == PLACE)
    assert first[1] == datetime(2026, 9, 1, 7, 0) and len(first[2]) > 1, "a monthly drop for many nights"
    night = first[2][0]
    # Her own change to that drop: a party of four.
    db.add(BoardTarget(person="partner", restaurant_id=lb.id, drop_at=first[1], party=4,
                       nights='["{}"]'.format(night.isoformat())))
    db.commit()
    plain = everything_of_hers(db, monkeypatch)
    assert PLACE in str(plain["needs_you"]) and PLACE in str(plain["brief"]) and plain["calendar"]

    # The same evening, busy on the calendar and nothing more.
    block = CalendarBlock(date=night, block_type="busy", source="parity-test")
    db.add(block)
    db.commit()
    busy = everything_of_hers(db, monkeypatch)
    db.delete(block)
    db.commit()

    # His surprise there, that evening, with the ring in the notes.
    db.add(PlannedNight(date=night, restaurant_id=lb.id, surprise=True, notes="the ring"))
    db.commit()
    surprised = everything_of_hers(db, monkeypatch)

    assert surprised == busy, "the surprise reads exactly as a busy evening"
    assert "ring" not in str(surprised)

    # And both are the plain reading less that one night.
    def drops(view):
        return {(name, at): [d for d in dates if d != night] for name, at, dates in view["plan"]}
    assert drops(surprised) == drops(plain)
    assert {(n, at) for n, at, _ in surprised["plan"]} == {(n, at) for n, at, _ in plain["plan"]}
    assert [b["key"] for b in surprised["board"]] == [b["key"] for b in plain["board"]]
    assert next(b for b in surprised["board"] if b["drop_at"] == first[1].isoformat())["party"] == 4
    assert [p[:2] for p in surprised["pad"]] == [p[:2] for p in plain["pad"]]
    assert [p[:2] for p in surprised["pending"]] == [p[:2] for p in plain["pending"]]
    assert surprised["panel_count"] == plain["panel_count"]
    assert [i["id"] for i in surprised["needs_you"]] == [i["id"] for i in plain["needs_you"]]
    assert len(surprised["calendar"]) == len(plain["calendar"])
    assert night.isoformat() not in [n[0] for n in surprised["nights"]]


def test_a_rolling_drop_for_only_the_surprise_night_goes_as_a_busy_night_does(db, clean, monkeypatch):
    """Torrisi opens one night per drop: its drop for the surprise's night is
    the one thing gone, and it is gone the same way for a busy evening."""
    torrisi = place(db, "Torrisi")
    torrisi.partner_starred = True
    db.commit()
    plain = everything_of_hers(db, monkeypatch)
    night = date(2026, 10, 10)
    assert any(night in dates for name, _, dates in plain["plan"] if name == "Torrisi")

    block = CalendarBlock(date=night, block_type="busy", source="parity-test")
    db.add(block)
    db.commit()
    busy = everything_of_hers(db, monkeypatch)
    db.delete(block)
    db.commit()

    db.add(PlannedNight(date=night, restaurant_id=torrisi.id, surprise=True))
    db.commit()
    surprised = everything_of_hers(db, monkeypatch)
    assert surprised == busy
    left = [p for p in surprised["plan"] if p[0] == "Torrisi"]
    assert len(left) == len([p for p in plain["plan"] if p[0] == "Torrisi"]) - 1
    assert all(night not in dates for _, _, dates in left)
