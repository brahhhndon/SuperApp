"""Saying something when a scraper stops producing.

`source_health` has been able to answer this since it was written, and nothing
ever asked it. That is exactly how Reddit stayed blocked for three days: every
fetcher fails silently by design — right for resilience, useless for
maintenance — so a dead source looks precisely like a quiet Tuesday unless
something compares it against its own history.

What is tested here is the restraint, because a daily alarm about a source that
has been down all week is the kind of message you filter, and a filtered
channel is worse than no channel.
"""

from __future__ import annotations

import pytest

import backups
from core import notify


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    notify.reset()
    monkeypatch.setenv("NOTIFY_URL", "https://ntfy.example/topic")
    yield
    notify.reset()


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(notify, "send",
                        lambda title, body, **k: out.append((title, body, k)) or True)
    return out


def health(monkeypatch, sources, needs_attention):
    monkeypatch.setattr(backups, "source_health", None, raising=False)
    import city

    monkeypatch.setattr(city, "source_health", lambda *a, **k: {
        "success": True,
        "needs_attention": needs_attention,
        "sources": sources,
    })


def a_source(name, status="ok", recent=5.0, baseline=6.0, last="2026-09-06T12:00:00"):
    return {"source": name, "status": status, "recent_median": recent,
            "baseline_median": baseline, "recent_runs": 3, "baseline_runs": 20,
            "last_nonzero": last}


class TestWhatItReports:
    def test_a_source_that_has_gone_silent(self, monkeypatch, sent):
        health(monkeypatch, [a_source("Reddit", "silent", 0.0)], ["Reddit"])
        line = backups.run_source_check()
        assert len(sent) == 1
        assert "Reddit" in sent[0][0]
        assert "stopped producing" in sent[0][0]
        assert sent[0][2]["priority"] == "high"
        assert "Reddit" in line

    def test_the_message_carries_the_numbers_worth_seeing(self, monkeypatch, sent):
        health(monkeypatch, [a_source("Reddit", "silent", 0.0, 9.0, "2026-09-01T10:00:00")],
               ["Reddit"])
        backups.run_source_check()
        body = sent[0][1]
        assert "silent" in body
        assert "9.0" in body
        assert "2026-09-01" in body

    def test_a_source_that_never_produced_says_never(self, monkeypatch, sent):
        health(monkeypatch,
               [a_source("the skint", "never returned anything", 0.0, 0.0, None)],
               ["the skint"])
        backups.run_source_check()
        assert "never" in sent[0][1]

    def test_recovery_is_reported(self, monkeypatch, sent):
        health(monkeypatch, [a_source("Reddit", "silent", 0.0)], ["Reddit"])
        backups.run_source_check()
        health(monkeypatch, [a_source("Reddit")], [])
        backups.run_source_check()
        assert len(sent) == 2
        assert "producing again" in sent[1][0]


class TestRestraint:
    def test_a_healthy_day_says_nothing(self, monkeypatch, sent):
        health(monkeypatch, [a_source("Reddit"), a_source("Dice.fm")], [])
        assert backups.run_source_check().startswith("0 source")
        assert sent == []

    def test_a_source_down_all_week_is_announced_once(self, monkeypatch, sent):
        """A daily alarm about a known problem is the kind you filter, and a
        filtered channel is worse than no channel."""
        health(monkeypatch, [a_source("Reddit", "silent", 0.0)], ["Reddit"])
        for _ in range(7):
            backups.run_source_check()
        assert len(sent) == 1

    def test_two_sources_are_tracked_apart(self, monkeypatch, sent):
        health(monkeypatch, [a_source("Reddit", "silent", 0.0), a_source("Dice.fm")],
               ["Reddit"])
        backups.run_source_check()
        health(monkeypatch, [a_source("Reddit", "silent", 0.0),
                             a_source("Dice.fm", "silent", 0.0)],
               ["Reddit", "Dice.fm"])
        backups.run_source_check()
        assert len(sent) == 2
        assert "Dice.fm" in sent[1][0]


class TestItCannotBreakTheScheduler:
    def test_an_unavailable_health_database_is_a_line_not_an_exception(self, monkeypatch, sent):
        import city

        monkeypatch.setattr(city, "source_health",
                            lambda *a, **k: {"success": False, "error": "no such table"})
        assert "unavailable" in backups.run_source_check()
        assert sent == []

    def test_a_report_with_no_sources_yet_is_fine(self, monkeypatch, sent):
        health(monkeypatch, [], [])
        assert backups.run_source_check().startswith("0 source")
        assert sent == []


class TestNothingMeasuredIsSaid:
    def test_no_runs_at_all_is_announced_once(self, monkeypatch, sent):
        import city

        monkeypatch.setattr(city, "source_health", lambda *a, **k: {
            "success": True, "stale": True, "note": "No source has been asked in the last 24 hours.",
            "needs_attention": [], "sources": []})
        assert backups.run_source_check().startswith("nothing measured")
        assert [t for t, _b, _k in sent] == ["NYC Today's sources have not been checked"]
        backups.run_source_check()
        assert len(sent) == 1, "said once, not every morning"

    def test_a_source_nobody_asked_says_so_rather_than_stopped(self, monkeypatch, sent):
        health(monkeypatch, [a_source("Do NYC", status="no recent runs", recent=0.0, baseline=33.0)], ["Do NYC"])
        backups.run_source_check()
        assert [t for t, _b, _k in sent] == ["Do NYC has not been checked"]

    def test_an_off_city_source_names_the_share(self, monkeypatch, sent):
        entry = a_source("Resident Advisor", status="off-city")
        entry["last_probe"] = {"count": 50, "off_city": 44, "error": None, "at": "2026-11-14T03:30:00"}
        health(monkeypatch, [entry], ["Resident Advisor"])
        backups.run_source_check()
        assert sent[0][0] == "Resident Advisor is returning events outside New York"
        assert "44 of its 50" in sent[0][1]
