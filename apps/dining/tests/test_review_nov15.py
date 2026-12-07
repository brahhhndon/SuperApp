"""The Date Night backend review of 2026-11-15 (review-nov-15/dining-backend.md):
one regression test per finding not covered in the suite it belongs to
(test_board, test_surprise, test_link_check, test_live_check, test_notion_sync
and test_news_search carry the rest)."""

import threading
from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.models import (DropAlarm, DropObservation, OwnerReleasePush, PartnerCalendarAccount, PartnerDropAlarm,
                        PartnerReleasePush, PlannedNight, Restaurant, Scan)
from app.services import drop_alarms
from app.services.booking_window import now_local, today_local
from core import access

REAL_AFTER_CHANGE = drop_alarms.after_change       # conftest stubs it for every test


class her:
    def __enter__(self):
        self.token = access.set_viewer(access.PARTNER)

    def __exit__(self, *exc):
        access.reset_viewer(self.token)


@pytest.fixture
def place(db):
    row = Restaurant(name="ZZ Review Place", platform="resy", drop_type="rolling", days_out=60, drop_hour=9,
                     drop_minute=0, speed_tier=1, booking_url="https://resy.com/cities/ny/zz-review-place")
    db.add(row)
    db.commit()
    yield row
    db.rollback()
    for model in (Scan, DropAlarm, PartnerDropAlarm, DropObservation, OwnerReleasePush, PartnerReleasePush):
        for r in db.scalars(select(model).where(model.restaurant_id == row.id)).all():
            db.delete(r)
    for r in db.scalars(select(PlannedNight).where(PlannedNight.restaurant_id == row.id)).all():
        db.delete(r)
    for r in db.scalars(select(PlannedNight).where(PlannedNight.custom_name == "ZZ Review")).all():
        db.delete(r)
    db.delete(db.get(Restaurant, row.id))
    db.commit()


# ── H1: the scan queue ───────────────────────────────────────────────────────


def test_the_scan_queue_names_no_scan_of_a_surprise_evening_to_her(db, place):
    from app.routers import scans
    from app.schemas import ScanQueueRequest

    night = today_local() + timedelta(days=20)
    db.add(Scan(date=night, restaurant_id=place.id, result="open", detail="7:15pm, 7:45pm for 2 on Resy",
                checked_at=now_local()))
    db.add(PlannedNight(date=night, restaurant_id=place.id, surprise=True))
    db.commit()
    ask = ScanQueueRequest(dates=[night], restaurant_ids=[place.id])
    mine = scans.build_queue(ask, db)
    assert "7:15pm" in str(mine.entries[0].remembered)                     # the check is real
    with her():
        hers = scans.build_queue(ask, db)
    assert hers.entries[0].remembered == [] and "7:15pm" not in hers.checklist
    assert all(c["scans_on_record"] == 0 for c in hers.entries[0].candidates)


# ── H2: pending drop checks ──────────────────────────────────────────────────


def test_her_pending_drop_checks_are_her_own_alarms_never_his(db, place):
    from app.routers import drop_checks

    passed = now_local() - timedelta(hours=1)
    db.add(DropAlarm(restaurant_id=place.id, drop_at=passed, target_dates="[]"))
    db.commit()
    assert place.id in [p.restaurant_id for p in drop_checks.pending(db)]
    with her():
        assert place.id not in [p.restaurant_id for p in drop_checks.pending(db)]
    db.add(PartnerDropAlarm(restaurant_id=place.id, drop_at=passed - timedelta(days=1), target_dates="[]"))
    db.commit()
    with her():
        assert [p.expected_at for p in drop_checks.pending(db) if p.restaurant_id == place.id] == [
            passed - timedelta(days=1)]


# ── H4: the OAuth callback ───────────────────────────────────────────────────


class TestTheCallback:
    @pytest.fixture(autouse=True)
    def nothing_pending(self, monkeypatch):
        from app.routers import auth

        monkeypatch.setattr(auth, "_pending_state", None)
        monkeypatch.setattr(auth, "_pending_verifier", None)
        return auth

    def test_a_callback_nobody_started_is_refused_and_swaps_no_token(self, client, monkeypatch):
        from app.services import google_calendar

        called = []
        monkeypatch.setattr(google_calendar, "finish_web_flow", lambda *a, **k: called.append(a))
        r = client.get("/auth/google/callback?code=attackers&state=x")
        assert r.status_code == 400 and called == []

    def test_nothing_from_the_link_is_written_as_markup(self, client, nothing_pending, monkeypatch):
        r = client.get("/auth/google/callback", params={"error": "<script>alert(1)</script>"})
        assert "<script>alert" not in r.text
        monkeypatch.setattr(nothing_pending, "_pending_state", "s1")
        r = client.get("/auth/google/callback", params={"error": "<script>alert(1)</script>", "state": "s1"})
        assert r.status_code == 400 and "<script>alert" not in r.text and "&lt;script&gt;" in r.text

    def test_an_exceptions_text_is_escaped(self, client, nothing_pending, monkeypatch):
        from app.services import google_calendar

        def boom(*a, **k):
            raise RuntimeError("<img src=x onerror=alert(1)>")

        monkeypatch.setattr(google_calendar, "finish_web_flow", boom)
        monkeypatch.setattr(nothing_pending, "_pending_state", "s2")
        r = client.get("/auth/google/callback", params={"code": "c", "state": "s2"})
        assert "<img" not in r.text and "&lt;img" in r.text


# ── A cancelled surprise, to her ─────────────────────────────────────────────


class TestACancelledSurpriseIsNothingToHer:
    @pytest.fixture
    def gone(self, db, place):
        row = PlannedNight(date=today_local() + timedelta(days=30), restaurant_id=place.id, notes="the ring",
                           surprise=True, status="cancelled")
        db.add(row)
        db.commit()
        return row

    def test_not_in_her_list_not_openable_and_not_on_the_night(self, db, gone):
        from fastapi import HTTPException

        from app.routers import calendar, planned_nights

        with her():
            listed = planned_nights.list_nights(db, include_past=False, include_canceled=True)
            assert gone.id not in [n.id for n in listed]
            with pytest.raises(HTTPException) as err:
                planned_nights.get_night(gone.id, db)
            assert err.value.status_code == 404
            assert calendar.night_detail(gone.date, db).plan is None
        assert gone.id in [n.id for n in planned_nights.list_nights(db, include_past=False, include_canceled=True)]

    def test_she_may_plan_that_evening_and_nothing_of_his_is_left(self, db, gone):
        from app.routers import planned_nights
        from app.schemas import PlannedNightCreate

        with her():
            made = planned_nights.create_night(PlannedNightCreate(date=gone.date, custom_name="ZZ Review"), db)
        assert (made.surprise, made.notes, made.status) == (False, None, "planned")

    def test_a_locked_night_shows_her_no_status(self, db, place):
        from app import viewer

        row = PlannedNight(date=today_local() + timedelta(days=31), restaurant_id=place.id, surprise=True,
                           status="confirmed")
        with her():
            assert viewer.night(row).status == "planned"


# ── M5: a deleted night's hold ───────────────────────────────────────────────


def test_removing_a_night_removes_its_hold(db, place, monkeypatch):
    from app.routers import planned_nights
    from app.services import google_calendar

    removed = []
    monkeypatch.setattr(google_calendar, "delete_hold", lambda db, event_id, **k: removed.append(event_id))
    one = PlannedNight(date=today_local() + timedelta(days=32), restaurant_id=place.id, calendar_event_id="h1")
    two = PlannedNight(date=today_local() + timedelta(days=33), restaurant_id=place.id, calendar_event_id="h2")
    db.add_all([one, two])
    db.commit()
    planned_nights.delete_by_date(one.date, db)                   # the card's "✓ Planned" toggle
    with her():
        planned_nights.delete_night(two.id, db, remove_hold=False)   # she is refused remove_hold itself
    assert removed == ["h1", "h2"]


# ── L2: a night's time and restaurant ────────────────────────────────────────


def test_a_reservation_time_must_be_a_time(db, place):
    from fastapi import HTTPException

    from app.routers import planned_nights
    from app.schemas import PlannedNightUpdate

    with pytest.raises(ValidationError):
        PlannedNightUpdate(reservation_time="7:30pm")
    assert PlannedNightUpdate(reservation_time="7:30").reservation_time == "07:30"
    row = PlannedNight(date=today_local() + timedelta(days=34), restaurant_id=place.id)
    db.add(row)
    db.commit()
    with pytest.raises(HTTPException) as err:
        planned_nights.update_night(row.id, PlannedNightUpdate(restaurant_id=987654), db)
    assert err.value.status_code == 422


# ── After a booking, his alarms ──────────────────────────────────────────────


def test_a_change_to_a_night_reconciles_his_alarms_soon(db, place, monkeypatch):
    from app.services import google_calendar

    started = []

    class FakeTimer:
        def __init__(self, seconds, run):
            self.seconds, self.run, self.daemon = seconds, run, False

        def start(self):
            started.append(self)

        def cancel(self):
            pass

    monkeypatch.setattr(drop_alarms, "after_change", REAL_AFTER_CHANGE)
    monkeypatch.setattr(threading, "Timer", FakeTimer)
    monkeypatch.setattr(google_calendar, "token_available", lambda: True)
    synced = []
    monkeypatch.setattr(drop_alarms, "sync_alarms", lambda session: synced.append(1) or drop_alarms.AlarmSyncResult(
        ok=True, message="ok"))
    drop_alarms.after_change()
    assert len(started) == 1 and started[0].seconds <= 10
    started[0].run()
    assert synced == [1]


def test_confirm_and_the_mail_booking_reconcile_his_alarms(client, db, place, monkeypatch):
    from app.services import partner_calendar
    from core import mail
    from server import mail_nights

    calls = []
    monkeypatch.setattr(drop_alarms, "after_change", lambda: calls.append("alarms"))
    monkeypatch.setattr(partner_calendar, "after_change", lambda: calls.append("hers"))
    row = PlannedNight(date=today_local() + timedelta(days=35), restaurant_id=place.id)
    db.add(row)
    db.commit()
    assert client.post("/api/planned-nights/{}/confirm".format(row.id),
                       json={"reservation_time": "19:30"}).status_code == 200
    assert "alarms" in calls
    calls.clear()
    row.status, row.reservation_time = "planned", None
    db.commit()
    item = mail.Item(message_id="m1", kind="reservation", source="test",
                     fields={"restaurant": place.name, "date": row.date.isoformat(), "time": "20:00"})
    out = mail_nights.handle(item)
    assert out.status == "applied", out
    assert "alarms" in calls and "hers" in calls


# ── M1: a drop hour outside the day ──────────────────────────────────────────


def test_a_seen_drop_time_must_be_a_time_of_day():
    from app.routers.drop_checks import ObservationIn

    for bad in ("25:00", "9am", "9:60"):
        with pytest.raises(ValidationError):
            ObservationIn(restaurant_id=1, expected_at=datetime(2026, 11, 1, 9), outcome="late", dropped_at=bad)
    assert ObservationIn(restaurant_id=1, expected_at=datetime(2026, 11, 1, 9), outcome="late",
                         dropped_at="10:00").dropped_at == "10:00"


def test_a_notion_drop_hour_outside_the_day_keeps_the_apps():
    from app.services import notion_sync

    out = notion_sync.local_of({"props": {"Name": "X", "Drop hour": 930, "Drop minute": 75}})
    assert "drop_hour" not in out and "drop_minute" not in out
    out = notion_sync.local_of({"props": {"Name": "X", "Drop hour": 9, "Drop minute": 30}})
    assert (out["drop_hour"], out["drop_minute"]) == (9, 30)


# ── M3: accept and import go to Notion ───────────────────────────────────────


def test_an_accepted_drop_time_and_an_import_go_to_notion(db, place, monkeypatch):
    from app.routers import drop_checks, restaurants
    from app.schemas import ImportRequest
    from app.services import drop_verify, notion_sync

    sent = []
    monkeypatch.setattr(notion_sync, "after_change", lambda r, deleted=False, fields=None: sent.append(
        (getattr(r, "name", None), deleted)))
    for day in (1, 2):
        drop_verify.record(db, place.id, datetime(2026, 11, day, 9), outcome="late", dropped_at="10:00")
    db.commit()
    drop_checks.accept(place.id, db)
    assert ("ZZ Review Place", False) in sent and db.get(Restaurant, place.id).drop_hour == 10

    sent.clear()
    restaurants.import_restaurants(ImportRequest(restaurants=[{"name": "ZZ Imported", "drop_type": "rolling",
                                                               "days_out": 14}], dry_run=False), db)
    try:
        assert ("ZZ Imported", False) in sent
    finally:
        made = db.scalar(select(Restaurant).where(Restaurant.name == "ZZ Imported"))
        if made is not None:
            db.delete(made)
            db.commit()


def test_a_partial_write_to_notion_sends_only_its_columns_and_creates_no_page(monkeypatch):
    from app.services import notion_sync

    seen = []
    monkeypatch.setattr(notion_sync.notion_hub, "configured", lambda: True)
    monkeypatch.setattr(notion_sync, "inline", True)
    monkeypatch.setattr(notion_sync, "_write", lambda *a: seen.append(a))
    r = Restaurant(id=5, name="ZZ", link_status="ok", meals="dinner")
    notion_sync.after_change(r, fields=notion_sync.APP_OWNED)
    app_id, props, partial = seen[-1]
    assert set(props) == set(notion_sync.APP_OWNED) and partial is True

    class Client:
        made = []

        def query(self, source, filter=None):
            return []

        def create_page(self, source, props):
            self.made.append(props)

    class Hub:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def with_source(self, section, title, run):
            return run(Client(), "src")

    monkeypatch.setattr(notion_sync, "_write", REAL_WRITE)
    monkeypatch.setattr(notion_sync.notion_hub, "Hub", Hub)
    notion_sync._write(5, {"Link status": {}}, True)
    assert Client.made == []
    notion_sync._write(5, {"Name": {}})
    assert Client.made == [{"Name": {}}]


from app.services import notion_sync as _ns  # noqa: E402

REAL_WRITE = _ns._write


# ── M6: his pushes without the calendar ──────────────────────────────────────


def test_his_release_push_goes_with_no_calendar_ledger_row(db, place, monkeypatch):
    from core import notify

    now = datetime(2026, 11, 20, 8, 50)
    # A planned night is chased whatever the calendar says (other tests leave blocks behind).
    db.add(PlannedNight(date=now.date() + timedelta(days=60), restaurant_id=place.id))
    db.commit()
    sent = []
    monkeypatch.setattr(notify, "send", lambda title, body, **k: sent.append((title, k.get("person"))) or True)
    out = drop_alarms.push_due_alarms(db, now)
    mine = [s for s in sent if "ZZ Review Place" in s[0]]
    assert mine and all(p == "owner" for _, p in mine), out
    count = len(sent)
    drop_alarms.push_due_alarms(db, now + timedelta(minutes=1))
    assert len([s for s in sent[count:] if "ZZ Review Place" in s[0]]) == 0      # once


# ── M7: an event gone, a calendar changed ────────────────────────────────────


def test_a_patch_to_an_event_gone_writes_it_again_and_a_new_calendar_moves_it(db, place, monkeypatch):
    from app.services import google_calendar

    now = datetime(2026, 11, 20, 6, 0)
    db.add(PlannedNight(date=now.date() + timedelta(days=60), restaurant_id=place.id))
    db.commit()
    desired = {a.key: a for a in drop_alarms.plan_alarms(db, now) if a.restaurant.id == place.id}
    assert desired
    key, alarm = next(iter(desired.items()))
    db.add(DropAlarm(restaurant_id=place.id, drop_at=alarm.drop_at, target_dates="[]",
                     calendar_event_id="old", calendar_id="cal-a"))
    db.commit()
    calls = []

    def insert(db, body):
        calls.append(("insert",))
        return "new{}".format(len(calls))

    def patch(db, event_id, body, **k):
        calls.append(("patch", event_id))
        raise google_calendar.EventGone("gone")

    def delete(db, event_id, **k):
        calls.append(("delete", event_id, k.get("calendar")))

    monkeypatch.setattr(google_calendar, "calendar_id", lambda db=None: "cal-a")
    result = drop_alarms._reconcile(db, desired, DropAlarm, insert, patch, delete, (), "{}")
    assert result.ok and ("patch", "old") in calls and ("insert",) in calls
    row = db.scalar(select(DropAlarm).where(DropAlarm.restaurant_id == place.id))
    assert row.calendar_event_id.startswith("new") and row.calendar_id == "cal-a"

    calls.clear()
    monkeypatch.setattr(google_calendar, "calendar_id", lambda db=None: "cal-b")
    assert drop_alarms._reconcile(db, desired, DropAlarm, insert, patch, delete, (), "{}").ok
    assert calls[0][0] == "delete" and calls[0][2] == "cal-a" and calls[1] == ("insert",)
    db.refresh(row)
    assert row.calendar_id == "cal-b"


# ── L1: her "what to check next" ─────────────────────────────────────────────


def test_scan_gaps_show_her_star_not_his(db, place):
    from app.services import prime_speed

    place.starred = True
    db.commit()
    with her():
        gap = next(g for g in prime_speed.scan_gaps(db, limit=1000) if g.restaurant_id == place.id)
    assert gap.starred is False
    place.starred = False
    db.commit()


# ── L5 ───────────────────────────────────────────────────────────────────────


def test_disconnect_with_her_token_expired_keeps_the_alarm_rows(db, place, monkeypatch):
    from app.services import partner_calendar

    monkeypatch.setattr(partner_calendar, "_revoke", lambda token: None)
    monkeypatch.setattr(partner_calendar, "unseal", lambda text: "t")
    db.add(PartnerCalendarAccount(id="partner", sealed="x", state="expired"))
    db.add(PartnerDropAlarm(restaurant_id=place.id, drop_at=datetime(2026, 12, 1, 9), target_dates="[]",
                            calendar_event_id="her-evt"))
    db.commit()
    assert partner_calendar.disconnect(db)["disconnected"] is True
    left = db.scalar(select(PartnerDropAlarm).where(PartnerDropAlarm.restaurant_id == place.id))
    assert left is not None and left.calendar_event_id == "her-evt"


def test_an_unsent_push_of_hers_writes_no_row_and_old_rows_go(db, place, monkeypatch):
    now = datetime(2026, 11, 20, 8, 50)
    place.partner_starred = True
    db.add(PartnerReleasePush(restaurant_id=place.id, drop_at=now - timedelta(days=30), pushed_at=now))
    db.commit()
    monkeypatch.setattr(drop_alarms, "_push_partner", lambda *a: False)
    drop_alarms.push_partner_drops(db, now)
    rows = db.scalars(select(PartnerReleasePush).where(PartnerReleasePush.restaurant_id == place.id)).all()
    assert rows == []
    place.partner_starred = False
    db.commit()


def test_no_scheduled_feed_reaches_a_booking_platform():
    from app.config import Settings

    s = Settings(discovery_direct_feed_urls="https://blog.resy.com/feed/,https://ny.eater.com/rss/index.xml",
                 discovery_research_search_domains="https://blog.resy.com,https://www.bkmag.com,"
                                                   "https://www.opentable.com",
                 discovery_page_urls="https://resy.com/cities/ny/list,https://example.com/x")
    assert s.discovery_direct_feed_url_list == ["https://ny.eater.com/rss/index.xml"]
    assert s.discovery_research_search_domain_list == ["https://www.bkmag.com"]
    assert s.discovery_page_url_list == ["https://example.com/x"]
    assert "resy" not in Settings.model_fields["discovery_direct_feed_urls"].default
    assert "resy" not in Settings.model_fields["discovery_research_search_domains"].default


# ── A link someone will open ─────────────────────────────────────────────────


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "/relative",
                                 "resy.com/x", "https://", "http://exa mple.com"])
def test_a_booking_link_that_is_not_http_is_never_stored(client, db, bad):
    from app.services import notion_sync

    r = client.post("/api/restaurants", json={"name": "ZZ Link", "booking_url": bad})
    assert r.status_code == 422
    made = client.post("/api/restaurants", json={"name": "ZZ Link", "booking_url": "https://resy.com/x"}).json()
    try:
        assert client.patch("/api/restaurants/{}".format(made["id"]), json={"booking_url": bad}).status_code == 422
        assert client.get("/api/restaurants/{}".format(made["id"])).json()["booking_url"] == "https://resy.com/x"
        assert "booking_url" not in notion_sync.local_of({"props": {"Name": "X", "Booking link": bad}})
        row = Restaurant(name="ZZ Backstop", booking_url=bad)
        assert row.booking_url is None                                    # the model's own guard
    finally:
        client.delete("/api/restaurants/{}".format(made["id"]))


def test_a_discovery_source_link_is_http_only():
    from app.models import Discovery

    assert Discovery(name="x", source_url="javascript:alert(1)").source_url is None
    assert Discovery(name="x", source_url="https://ny.eater.com/a").source_url == "https://ny.eater.com/a"
