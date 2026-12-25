"""Alerts to the phone: what is due in a five-minute window, said once.

The plan is the trip's own shape; times are minutes on the trip's clock. The
push store is a temporary file and delivery is a recorder.
"""

import json
from datetime import date, datetime

import pytest

from core import push

from apps.trip import alerts, db as trip_db, digest, plan, when

TODAY = date(2026, 10, 28)
ZONE = when.zone()


@pytest.fixture(autouse=True)
def own_push(tmp_path, monkeypatch):
    monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))
    monkeypatch.setenv("PUSH_CONTACT", "mailto:me@example.com")


def stop(sid, name, starts, **extra):
    base = {"id": sid, "name": name, "starts": starts, "exact": True, "optional": False, "time": "",
            "address": "", "places": [], "booking": {"status": "none-needed"}, "reservation": {}}
    base.update(extra)
    return base


EM = stop("em", "Em: kitchen counter", 21 * 60 + 30, time="21:30", address="Av. Ámsterdam 76, Condesa",
          booking={"status": "booked"}, reservation={"number": "TOCK-R-EXAMPLE1", "platform": "Tock", "name": "Alex Rivera"})
BUILT = {"days": [{"date": "2026-10-28", "stops": [
    EM,
    stop("walk", "Noche de Museos", 19 * 60, exact=False, optional=True),
    stop("casa", "Casa Azul (outside)", 11 * 60, exact=True),
]}], "reminders": [
    {"stop": "Em", "stop_id": "em", "date": "2026-10-28", "minute": 21 * 60 + 30, "kind": "reconfirm", "task": True,
     "text": "Reconfirm the booking: +52 55 5010 2030"},
    {"stop": "Rosetta", "stop_id": "r", "date": "2026-10-28", "minute": 14 * 60, "kind": "cancel", "task": False,
     "text": "Last moment to cancel."},
    {"stop": "Madre", "stop_id": "m", "date": "2026-10-28", "minute": None, "kind": "note", "task": True,
     "text": "Cancel whichever isn't used."},
]}


class TestWhatIsDue:
    def test_a_booked_stop_an_hour_out_with_what_the_door_asks(self):
        found = alerts.due(BUILT, TODAY, 20 * 60 + 31)
        # Em's reconfirmation is due an hour before 21:30 too: both, once each.
        assert [m["once"] for m in found] == ["stop:em:2026-10-28:60", "deadline:em:2026-10-28:reconfirm"]
        assert found[0]["title"] == "In an hour: Em: kitchen counter"
        assert found[0]["body"] == "9:30pm · Av. Ámsterdam 76, Condesa · #TOCK-R-EXAMPLE1 · Tock · under Alex Rivera"

    def test_fifteen_minutes_and_an_exact_unbooked_stop_count_an_optional_one_does_not(self):
        # The reconfirmation is still due until 9:30pm (its once-key keeps it to one message).
        assert [m["once"] for m in alerts.due(BUILT, TODAY, 21 * 60 + 15)] == [
            "stop:em:2026-10-28:15", "deadline:em:2026-10-28:reconfirm"]
        assert [m["once"] for m in alerts.due(BUILT, TODAY, 10 * 60)] == [
            "stop:casa:2026-10-28:60", "deadline:m:2026-10-28:note"]
        assert alerts.due(BUILT, TODAY, 18 * 60) == []

    def test_a_canceled_or_sold_out_stop_rings_nothing_however_exact(self):
        """Oct 25: Handshake was canceled in Notion (Reservation status) while
        its Booking column still said Booked. Exact time, not optional: the
        alert would have said "In an hour" for a table that no longer exists."""
        for status in ("cancelled", "sold-out"):
            built = {"days": [{"date": "2026-10-28", "stops": [
                stop("hs", "Handshake speakeasy", 22 * 60 + 30, booking={"status": status})]}], "reminders": []}
            assert alerts.due(built, TODAY, 21 * 60 + 31) == []

    def test_the_window_runs_until_the_next_alert_so_a_missed_run_is_caught_up(self):
        """Review 2026-11-15: a window of one job interval was missed whole by a restart. Due from its time until
        the next alert replaces it; the once-key says it one time."""
        def stops(at):
            return [m["once"] for m in alerts.due(BUILT, TODAY, at) if m["once"].startswith("stop:")]
        assert stops(20 * 60 + 29) == []
        assert stops(20 * 60 + 34) == stops(20 * 60 + 35) == stops(21 * 60 + 14) == ["stop:em:2026-10-28:60"]
        assert stops(21 * 60 + 15) == stops(21 * 60 + 29) == ["stop:em:2026-10-28:15"]
        assert stops(21 * 60 + 30) == []

    def test_deadlines_a_task_rings_a_term_does_not(self):
        at_2030 = alerts.due(BUILT, TODAY, 20 * 60 + 30)
        assert [m["title"] for m in at_2030] == ["In an hour: Em: kitchen counter", "Reconfirm by 9:30pm: Em"]
        assert alerts.due(BUILT, TODAY, 13 * 60) == []                       # the cancel-by is a term
        ten = alerts.due(BUILT, TODAY, 10 * 60 + 2)
        assert [m["title"] for m in ten] == ["In an hour: Casa Azul (outside)", "Deadline today: Madre"]


class TestTheJob:
    @pytest.fixture
    def synced(self, tmp_path, monkeypatch):
        monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        conn = trip_db.connect()
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('itinerary', 'em', NULL, NULL, ?)", (json.dumps(
            {"Stop": "Em", "Booking": "Booked", "Date": {"start": "2026-10-29T03:30:00.000Z"}}),))
        conn.execute("INSERT INTO syncs (finished_at, ok, trip_name, missing_properties) "
                     "VALUES ('2026-10-18T10:00:00Z', 1, 'Mexico City', '[]')")
        conn.commit()
        conn.close()

    def test_quiet_without_a_phone_and_off_trip_days(self, synced):
        assert alerts.run_alerts_for(datetime(2026, 10, 28, 20, 30, tzinfo=ZONE)) == "no phone has alerts on"
        push.subscribe({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "p", "auth": "a"}})
        assert alerts.run_alerts_for(datetime(2026, 11, 20, 20, 30, tzinfo=ZONE)) == "not a trip day"

    def test_sends_once_and_a_refusal_is_a_red_run(self, synced, monkeypatch):
        push.subscribe({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "p", "auth": "a"}})
        sent = []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a: sent.append(json.loads(payload)) or "ok")
        at = datetime(2026, 10, 28, 20, 31, tzinfo=ZONE)
        assert alerts.run_alerts_for(at) == "sent: In an hour: Em"
        assert sent[0]["url"] == "/trip#plan"
        assert alerts.run_alerts_for(at) == "already sent"
        monkeypatch.setattr(push, "_push", lambda *a: "failed")
        with pytest.raises(alerts.AlertsFailed):
            alerts.run_alerts_for(datetime(2026, 10, 28, 21, 16, tzinfo=ZONE))


    @pytest.mark.parametrize("private", [True, False])
    def test_a_private_trips_alert_is_the_owners_and_the_job_does_not_name_the_stop(self, synced, monkeypatch, private):
        from apps.trip import trips

        monkeypatch.setattr(trips, "is_private", lambda trip_id, conn=None: private)
        push.subscribe({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "p", "auth": "a"}})
        to = []
        monkeypatch.setattr(push, "send", lambda title, body, **k: to.append((title, k.get("person"))) or {"sent": 1})
        at = datetime(2026, 10, 28, 20, 31, tzinfo=ZONE)
        said = alerts.run_alerts_for(at)
        assert to == [("In an hour: Em", push.OWNER if private else None)]
        assert ("Em" in said) is not private
        monkeypatch.setattr(push, "send", lambda *a, **k: {"failed": 1})
        with pytest.raises(alerts.AlertsFailed) as failed:
            alerts.run_alerts_for(at)
        assert ("Em" in str(failed.value)) is not private


class TestTheDigestPushesToo:
    def test_a_phone_alone_is_enough_to_send(self, monkeypatch, tmp_path):
        monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        monkeypatch.delenv("NOTIFY_URL", raising=False)
        monkeypatch.setattr(digest, "_refresh", lambda trip_id=None: None)
        monkeypatch.setattr(digest, "compose", lambda p, t: ("Mexico City: 1 thing to do", "Reconfirm Em."))
        monkeypatch.setattr(plan, "build", lambda today, **kw: {"synced": True})
        push.subscribe({"endpoint": "https://web.push.apple.com/x", "keys": {"p256dh": "p", "auth": "a"}})
        sent = []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a: sent.append(json.loads(payload)) or "ok")
        assert digest.run_digest_for(TODAY) == "sent: Mexico City: 1 thing to do"
        assert sent[0]["url"] == "/trip#book"

    def test_neither_channel_is_said_not_raised(self, monkeypatch, tmp_path):
        monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        monkeypatch.delenv("NOTIFY_URL", raising=False)
        monkeypatch.setattr(digest, "_refresh", lambda trip_id=None: None)
        monkeypatch.setattr(digest, "compose", lambda p, t: ("T", "B"))
        monkeypatch.setattr(plan, "build", lambda today, **kw: {"synced": True})
        assert digest.run_digest_for(TODAY).startswith("a message was due but")


class TestTheTimeColumn:
    """A bare "9:00" in Notion's Time column is a clock (Oct 26: the Plan
    showed it raw); pushes and the digest say it as the alert reads it."""

    def test_bare_times_from_the_reading_and_words_as_written(self):
        from apps.trip import when
        assert when.time_column("9:00", 540) == "9:00am"
        assert when.time_column("9:00", None) == "9:00am"
        assert when.time_column("~4:15", 255) == "~4:15am"
        assert when.time_column("22:30", 1350) == "10:30pm"
        assert when.time_column("11:00–14:30", 660) == "11:00am–2:30pm"
        assert when.time_column("", 1290) == "9:30pm"
        assert when.time_column(None, None) == ""
