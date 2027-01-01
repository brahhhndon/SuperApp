"""The day in one sentence and its morning push (server/brief.py), without
the app. The endpoint is covered in test_merged.py."""

from __future__ import annotations

import os
import sys
from datetime import date

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for path in (REPO, os.path.join(REPO, "server")):
    if path not in sys.path:
        sys.path.insert(0, path)

from server import brief  # noqa: E402

DAY = date(2026, 11, 12)


def facts(**over):
    base = dict(today=DAY, built={}, attention=None, nights=[], meals=[], saved=[])
    base.update(over)
    return base


class TestTheSentence:
    def test_the_spec_s_example_shape(self):
        out = brief.answer(**facts(
            nights=[{"date": "2026-11-12", "name": "Lilia", "status": "confirmed", "time": "20:00"}],
            attention={"items": [{"id": "drop:1:x", "section": "dining", "title": "Torrisi releases tables at 10:00am"}]},
        ))
        assert out["sentence"] == "Dinner 8:00pm at Lilia · Torrisi releases tables at 10:00am · nothing else planned here."

    def test_a_meal_at_home_when_there_is_no_table_and_never_a_canceled_night(self):
        out = brief.answer(**facts(
            nights=[{"date": "2026-11-12", "name": "Gone", "status": "cancelled", "time": "19:00"}],
            meals=[{"date": "2026-11-12", "title": "Short ribs"}],
        ))
        assert out["sentence"] == "Cooking Short ribs · nothing else planned here."

    def test_events_releases_and_what_needs_you(self):
        out = brief.answer(**facts(
            saved=[{"date": "2026-11-12", "title": "Jazz on the Roof", "time": "21:00"}],
            attention={"counts": {"now": 2}, "items": [
                {"id": "drop:1:a", "section": "dining", "title": "Torrisi releases tables at 10:00am"},
                {"id": "drop:2:b", "section": "dining", "title": "Don Angie releases tables at 9:00am"}]},
        ))
        assert out["parts"] == ["Torrisi releases tables at 10:00am (+1 more)", "Jazz on the Roof 9:00pm",
                                "2 things need you"]

    def test_a_day_with_nothing_says_so(self):
        assert brief.answer(**facts())["sentence"] == "Nothing planned here today."

    def test_no_24_hour_time(self):
        import re

        text = brief.answer(**facts(saved=[{"date": "2026-11-12", "title": "Show", "time": "19:30"}]))["sentence"]
        assert not re.search(r"\b(1[3-9]|2[0-3]):[0-5]\d\b", text)


class TestASurprise:
    """A surprise night is not named where someone else can read it."""

    SURPRISE = {"date": "2026-11-12", "name": "Lilia", "status": "confirmed", "time": "19:30",
                "surprise": True, "notes": "Conf #A1B2C3"}
    # The partner's view of the same night (seen.night_view).
    HERS = {"date": "2026-11-12", "name": "Busy", "status": "confirmed", "time": None,
            "surprise": False, "locked": True, "notes": ""}

    def test_the_owner_s_lock_screen_push_says_date_night_and_the_time_only(self, monkeypatch):
        monkeypatch.setattr(brief, "GATHER", lambda day: brief.answer(**facts(nights=[self.SURPRISE])))
        sent = []
        brief.run_brief_job(DAY, send=lambda *a, **kw: sent.append(a) or {"sent": 1})
        (title, body), = sent
        assert body == "Date night tonight, 7:30pm · nothing else planned here."
        assert "Lilia" not in title + body and "A1B2C3" not in body

    def test_inside_his_app_the_sentence_still_names_it(self):
        assert brief.answer(**facts(nights=[self.SURPRISE]))["sentence"] == "Dinner 7:30pm at Lilia · nothing else planned here."

    def test_her_today_reads_naturally_not_dinner_at_busy(self):
        out = brief.answer(**facts(nights=[self.HERS]))
        assert out["sentence"] == "Date night tonight: it's a surprise · nothing else planned here."
        assert "Busy" not in out["sentence"] and "Busy" not in out["push"]

    def test_an_ordinary_night_is_named_in_the_push_as_before(self):
        night = {"date": "2026-11-12", "name": "Lilia", "status": "confirmed", "time": "20:00"}
        assert brief.answer(**facts(nights=[night]))["push"] == "Dinner 8:00pm at Lilia · nothing else planned here."

    def test_no_lock_screen_wording_means_no_push(self, monkeypatch):
        monkeypatch.setattr(brief, "GATHER", lambda day: {"parts": ["Dinner at Lilia"], "sentence": "Dinner at Lilia."})
        sent = []
        with pytest.raises(RuntimeError):
            brief.run_brief_job(DAY, send=lambda *a, **kw: sent.append(a))
        assert sent == []


class TestABusyEvening:
    """An evening the calendar marks busy, on screen and in the push (the owner,
    2027-01-01): that it is busy, and never what it is."""

    def test_it_is_said_on_screen_and_in_the_push(self):
        for block in ("busy", "booked"):
            out = brief.answer(**facts(block=block))
            assert out["sentence"] == out["push"] == "Busy this evening · nothing else planned here."

    def test_it_is_pushed_on_a_morning_with_nothing_else(self, monkeypatch):
        monkeypatch.setattr(brief, "GATHER", lambda day: brief.answer(**facts(block="busy")))
        sent = []
        brief.run_brief_job(DAY, send=lambda *a, **kw: sent.append(a) or {"sent": 1})
        assert [body for _, body in sent] == ["Busy this evening · nothing else planned here."]

    def test_a_maybe_is_not_busy_and_a_table_says_the_evening_is_taken_itself(self):
        night = {"date": "2026-11-12", "name": "Lilia", "status": "confirmed", "time": "20:00"}
        assert brief.answer(**facts(block="maybe"))["sentence"] == "Nothing planned here today."
        assert "Busy" not in brief.answer(**facts(block="booked", nights=[night]))["sentence"]
        assert brief.answer(**facts(block="busy", nights=[{**night, "status": "cancelled"}]))["parts"] == ["Busy this evening"]

    def test_beside_a_meal_it_says_both(self):
        out = brief.answer(**facts(block="busy", meals=[{"date": "2026-11-12", "title": "Short ribs"}]))
        assert out["parts"] == ["Cooking Short ribs", "Busy this evening"]


class TestThePieces:
    """What Today leaves out under its top card (TodayBrief.jsx sentenceUnder)."""

    def test_each_part_says_which_one_plan_it_names(self):
        out = brief.answer(unread=["Trip"], **facts(
            nights=[{"date": "2026-11-12", "name": "Lilia", "status": "confirmed", "time": "20:00"}],
            saved=[{"date": "2026-11-12", "title": "Jazz", "time": "22:00"}],
            attention={"counts": {"now": 1}, "items": [
                {"id": "drop:1:a", "section": "dining", "level": "now", "title": "Torrisi releases tables at 10:00am"}]}))
        assert out["titles"] == ["Lilia", "Torrisi releases tables at 10:00am", "Jazz", "Torrisi releases tables at 10:00am"]
        assert len(out["titles"]) == len(out["parts"]) and out["ending"] == "Trip couldn't be read"

    def test_a_part_about_several_things_or_her_surprise_names_none(self):
        hers = {"date": "2026-11-12", "name": "Busy", "status": "planned", "time": None, "locked": True}
        out = brief.answer(**facts(nights=[hers], attention={"counts": {"now": 2}, "items": [
            {"id": "drop:1:a", "section": "dining", "title": "A"}, {"id": "drop:2:b", "section": "dining", "title": "B"}]}))
        assert out["titles"] == ["", "", ""]


class TestThePush:
    def test_sent_once_as_the_brief_kind_to_today(self, monkeypatch):
        monkeypatch.setattr(brief, "GATHER", lambda day: brief.answer(**facts(
            meals=[{"date": "2026-11-12", "title": "Short ribs"}])))
        sent = []
        outcome = brief.run_brief_job(DAY, send=lambda *a, **kw: sent.append((a, kw)) or {"sent": 1})
        (args, kw), = sent
        assert args == ("Thursday, November 12", "Cooking Short ribs · nothing else planned here.")
        assert kw == {"url": "/today", "tag": "brief", "once": "brief:2026-11-12", "kind": "brief"}
        assert outcome.startswith("sent")

    def test_quiet_on_a_day_with_nothing_and_on_a_trip_day(self, monkeypatch):
        sent = []
        monkeypatch.setattr(brief, "GATHER", lambda day: brief.answer(**facts()))
        assert "no push" in brief.run_brief_job(DAY, send=lambda *a, **kw: sent.append(a))
        trip = {"synced": True, "trip": {"name": "Kyoto", "start": "2026-11-10", "end": "2026-11-15"}}
        monkeypatch.setattr(brief, "GATHER", lambda day: brief.answer(**facts(
            built=trip, meals=[{"date": "2026-11-12", "title": "Ramen"}])))
        assert "trip day" in brief.run_brief_job(DAY, send=lambda *a, **kw: sent.append(a))
        assert sent == []

    def test_unwired_facts_fail_loudly(self, monkeypatch):
        monkeypatch.setattr(brief, "GATHER", None)
        with pytest.raises(RuntimeError):
            brief.run_brief_job(DAY)


class TestFollowedShows:
    """NYC Today's follows: "New: X announced at Venue, Feb 12" on Today, never
    in this push (the 07:10 follows job sent that person its own)."""

    NEWS = [{"said": "New: Caribou announced at Brooklyn Steel, Feb 12", "title": "Caribou"},
            {"said": "New: Sammy Virji announced at Elsewhere, Mar 1", "title": "Sammy Virji"}]

    def test_on_screen_the_first_and_how_many_more(self):
        out = brief.answer(**facts(announced=self.NEWS, attention={"counts": {"now": 1}}))
        assert out["parts"] == ["New: Caribou announced at Brooklyn Steel, Feb 12 (+1 more)", "1 thing needs you"]
        assert out["push"] == "1 thing needs you · nothing else planned here."

    def test_one_alone(self):
        out = brief.answer(**facts(announced=self.NEWS[:1]))
        assert out["sentence"] == "New: Caribou announced at Brooklyn Steel, Feb 12 · nothing else planned here."

    def test_a_morning_of_only_follows_news_pushes_nothing_more(self, monkeypatch):
        monkeypatch.setattr(brief, "GATHER", lambda day: brief.answer(**facts(announced=self.NEWS)))
        sent = []
        assert "its own push" in brief.run_brief_job(DAY, send=lambda *a, **kw: sent.append(a))
        assert sent == []


class TestASectionThatCouldNotBeRead:
    """An unread section made a full day read as "Nothing fixed today", and
    the push was skipped with the job green (Dec 23)."""

    def test_the_sentence_says_so_instead_of_calling_the_day_free(self):
        out = brief.answer(unread=["Date Night"], **facts())
        assert out["sentence"] == "Date Night couldn't be read."
        out = brief.answer(unread=["Date Night", "NYC Today"], **facts(meals=[{"date": "2026-11-12", "title": "Short ribs"}]))
        assert out["sentence"] == "Cooking Short ribs · Date Night and NYC Today couldn't be read."
        assert out["push"] == out["sentence"]

    def test_with_nothing_else_known_the_job_fails_rather_than_say_nothing_is_fixed(self, monkeypatch):
        monkeypatch.setattr(brief, "GATHER", lambda day: brief.answer(unread=["Date Night"], **facts()))
        with pytest.raises(RuntimeError, match="Date Night"):
            brief.run_brief_job(DAY, send=lambda *a, **k: pytest.fail("nothing to push"))


class TestAMorningThatFailed:
    """The push reached no phone and the run read as fine: no brief that day, and nothing red."""

    def board(self, monkeypatch, last, enabled=True):
        from datetime import datetime
        from types import SimpleNamespace

        runs = []
        job = SimpleNamespace(id="today_brief", enabled=enabled, last_result=last)
        monkeypatch.setattr(brief, "_scheduler", SimpleNamespace(
            jobs={"today_brief": job}, run_now=lambda job_id: runs.append(job_id) or {"message": "sent"}))
        from core import schedules
        monkeypatch.setattr(schedules, "last_runs", lambda: {})
        return runs, lambda hour, day=12: brief.run_retry_job(datetime(2026, 11, day, hour, 40))

    def test_a_push_that_reached_no_phone_is_a_failed_run(self, monkeypatch):
        monkeypatch.setattr(brief, "GATHER", lambda day: brief.answer(**facts(
            meals=[{"date": "2026-11-12", "title": "Short ribs"}])))
        with pytest.raises(RuntimeError, match="no phone"):
            brief.run_brief_job(DAY, send=lambda *a, **kw: {"sent": 0, "failed": 1})

    def test_it_is_tried_again_the_same_morning_only(self, monkeypatch):
        from datetime import datetime

        runs, retry = self.board(monkeypatch, {"ok": False, "ran_at": datetime(2026, 11, 12, 7, 30)})
        retry(12)
        retry(7, day=13)
        assert runs == []
        retry(7)
        assert runs == ["today_brief"]

    def test_a_run_that_was_fine_or_switched_off_is_left(self, monkeypatch):
        from datetime import datetime

        ran = datetime(2026, 11, 12, 7, 30)
        for last, enabled in (({"ok": True, "ran_at": ran}, True), (None, True), ({"ok": False, "ran_at": ran}, False)):
            runs, retry = self.board(monkeypatch, last, enabled)
            retry(7)
            assert runs == []
