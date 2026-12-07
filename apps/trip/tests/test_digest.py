"""The morning message: said on the mornings something changes, and only then."""

from datetime import date

import pytest

from apps.trip import digest
from apps.trip.notion import NotionError


def stop(name, on, status, by, detail=""):
    return {"name": name, "date": on, "booking": {"status": status, "by": by, "detail": detail}}


def plan_on(*to_book):
    return {"synced": True, "trip": {"name": "Mexico City", "start": "2026-10-23", "end": "2026-11-02"},
            "to_book": list(to_book)}


PUJOL = stop("Pujol", "2026-10-28", "late", "2026-07-30", "usually fills 3 months ahead — 15 days left")
LUCHA = stop("Lucha libre at Arena México", "2026-10-30", "open", "2026-10-23")
LUCHA_BEFORE = stop("Lucha libre at Arena México", "2026-10-30", "opens", "2026-10-23")
PLONK = stop("Plonk", "2026-10-31", "upcoming", "2026-10-28")
PLONK_DUE = stop("Plonk", "2026-10-31", "due", "2026-10-28")


class TestWhatItSays:
    def test_a_window_opening_today(self):
        # Oct 23 is the trip's first day, so the morning reads as a trip day:
        # the day's title, and the news inside it.
        title, body = digest.compose(plan_on(LUCHA, PUJOL), date(2026, 10, 23))
        assert title == "Day 1: Mexico City"
        assert "Booking opens today: Lucha libre at Arena México (Fri Oct 30)" in body
        assert "1 thing to do today" in body


    def test_a_book_by_date_tomorrow_then_today(self):
        _, body = digest.compose(plan_on(PLONK), date(2026, 10, 27))
        assert "Book by tomorrow: Plonk (Sat Oct 31)" in body
        _, body = digest.compose(plan_on(PLONK_DUE), date(2026, 10, 28))
        assert "Book by today: Plonk (Sat Oct 31)" in body

    def test_crossing_the_window_is_news_the_day_after_and_never_again(self):
        rosetta = stop("Restaurante Rosetta", "2026-10-29", "late", "2026-09-17", "usually fills 6 weeks ahead")
        _, body = digest.compose(plan_on(rosetta), date(2026, 9, 18))
        assert "Now past its usual window: Restaurante Rosetta (Thu Oct 29)" in body
        assert digest.compose(plan_on(rosetta), date(2026, 9, 19)) is None


class TestWhenItStaysQuiet:
    def test_something_merely_still_late_is_not_a_message(self):
        """Pujol has been late for weeks. Saying so daily is how the message
        gets ignored on the morning it matters."""
        assert digest.compose(plan_on(PUJOL), date(2026, 10, 13)) is None

    def test_a_window_not_yet_open(self):
        assert digest.compose(plan_on(LUCHA_BEFORE), date(2026, 10, 20)) is None

    @pytest.mark.parametrize("today", [date(2026, 9, 1), date(2026, 11, 3)])
    def test_outside_the_run_up(self, today):
        assert digest.compose(plan_on(LUCHA), today) is None

    def test_before_any_sync(self):
        assert digest.compose({"synced": False}, date(2026, 10, 23)) is None


class TestTheJob:
    @pytest.fixture
    def wired(self, monkeypatch):
        sent = []
        from core import notify
        monkeypatch.setattr(notify, "listening", lambda kind=None: True)
        monkeypatch.setattr(notify, "send", lambda title, body, **kw: sent.append((title, body)) or True)
        monkeypatch.setattr(digest.sync, "configured", lambda: {"ok": True})
        monkeypatch.setattr(digest.sync, "run", lambda **kw: None)
        monkeypatch.setattr(digest.plan, "build", lambda today, **kw: plan_on(LUCHA))
        # The brief asks for the weather; these mornings are about the sending.
        from apps.trip import outside
        monkeypatch.setattr(outside, "forecast", lambda **kw: {})
        monkeypatch.setattr(outside, "weather_for", lambda iso, trip_id=None: None)
        return sent

    def test_sends_on_a_morning_with_news(self, wired):
        assert digest.run_digest_for(date(2026, 10, 23)).startswith("sent:")
        assert len(wired) == 1

    def test_a_quiet_morning_sends_nothing(self, wired):
        assert digest.run_digest_for(date(2026, 10, 20)) == "nothing new to book today"
        assert wired == []

    def test_notion_down_still_sends_then_fails_the_run(self, wired, monkeypatch):
        def down(**kw):
            raise NotionError("Could not reach Notion: timed out")
        monkeypatch.setattr(digest.sync, "run", down)
        with pytest.raises(digest.DigestFailed, match="Notion sync failed"):
            digest.run_digest_for(date(2026, 10, 23))
        assert len(wired) == 1
        assert "Couldn't refresh from Notion" in wired[0][1]

    def test_a_message_that_did_not_go_is_a_failure(self, wired, monkeypatch):
        from core import notify
        monkeypatch.setattr(notify, "send", lambda *a, **k: False)
        with pytest.raises(digest.DigestFailed, match="did not send"):
            digest.run_digest_for(date(2026, 10, 23))

    def test_no_channel_is_not_a_failure(self, wired, monkeypatch):
        from core import notify
        monkeypatch.setattr(notify, "listening", lambda kind=None: False)
        assert "NOTIFY_URL is not set" in digest.run_digest_for(date(2026, 10, 23))

    def test_a_phone_gets_the_digest_once_and_not_when_it_said_no(self, wired, monkeypatch, tmp_path):
        """Through the real notify and push, with only delivery replaced: the
        digest used to go to the phone twice, once from notify and once from
        push. A phone with Trip days off gets none, and that is no failure."""
        from core import notify, push
        monkeypatch.undo()                                   # the real notify, not the fixture's
        monkeypatch.setattr(digest.sync, "configured", lambda: {"ok": True})
        monkeypatch.setattr(digest.sync, "run", lambda **kw: None)
        monkeypatch.setattr(digest.plan, "build", lambda today, **kw: plan_on(LUCHA))
        from apps.trip import outside
        monkeypatch.setattr(outside, "forecast", lambda **kw: {})
        monkeypatch.setattr(outside, "weather_for", lambda iso, trip_id=None: None)
        monkeypatch.delenv("NOTIFY_URL", raising=False)
        monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))
        monkeypatch.setenv("PUSH_CONTACT", "mailto:me@example.com")
        phone = {"endpoint": "https://web.push.apple.com/p", "keys": {"p256dh": "k", "auth": "a"}}
        push.subscribe(phone)
        delivered = []
        monkeypatch.setattr(push, "_push", lambda sub, payload, *a, **k: delivered.append(payload) or "ok")
        assert digest.run_digest_for(date(2026, 10, 23)).startswith("sent:")
        assert len(delivered) == 1
        push.set_prefs(phone["endpoint"], {"trip": "off"})
        assert "Trip days" in digest.run_digest_for(date(2026, 10, 23))
        assert len(delivered) == 1
