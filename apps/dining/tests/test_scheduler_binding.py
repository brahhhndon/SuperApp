"""dining's jobs, registered with the shared scheduler.

The scheduler mechanics are tested once, in the repo-root `tests/test_scheduler.py`.
What is dining's own — which jobs it wants under which configuration, and the
shape `app/routers/calendar.py` reads — is tested here.
"""

import pytest

from core.scheduler import Scheduler

from app.config import settings
from app.jobs import scheduler as dining_scheduler


@pytest.fixture(autouse=True)
def _clean():
    dining_scheduler.shutdown()
    yield
    dining_scheduler.shutdown()


@pytest.fixture
def registered(monkeypatch):
    """Register into a bare Scheduler without starting a background thread."""

    def build(**flags):
        for name, value in flags.items():
            monkeypatch.setattr(settings, name, value)
        scheduler = Scheduler(timezone="America/New_York")
        dining_scheduler._register(scheduler)
        return scheduler

    return build


def _no_google(monkeypatch):
    from app.services import google_calendar

    monkeypatch.setattr(google_calendar, "token_available", lambda: False)


def _with_google(monkeypatch):
    from app.services import google_calendar

    monkeypatch.setattr(google_calendar, "token_available", lambda: True)


class TestRegistration:
    def test_backup_is_scheduled_when_enabled(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(backup_enabled=True, discovery_enabled=False)
        assert "nightly_backup" in scheduler.jobs

    def test_backup_is_absent_when_disabled(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(backup_enabled=False, discovery_enabled=False)
        assert "nightly_backup" not in scheduler.jobs

    def test_calendar_sync_needs_a_google_token(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(backup_enabled=False, discovery_enabled=False)
        assert "google_calendar_sync" not in scheduler.jobs

    def test_calendar_sync_is_scheduled_once_authorized(self, registered, monkeypatch):
        _with_google(monkeypatch)
        scheduler = registered(backup_enabled=False, discovery_enabled=False)
        assert "google_calendar_sync" in scheduler.jobs

    def test_discovery_brings_its_research_companion(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(
            backup_enabled=False,
            discovery_enabled=True,
            discovery_research_enabled=True,
            discovery_research_interval_hours=6,
        )
        assert {"daily_discovery", "discovery_research"} <= set(scheduler.jobs)

    def test_research_can_be_turned_off_on_its_own(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(
            backup_enabled=False,
            discovery_enabled=True,
            discovery_research_enabled=False,
        )
        assert "daily_discovery" in scheduler.jobs
        assert "discovery_research" not in scheduler.jobs

    def test_a_zero_research_interval_registers_nothing(self, registered, monkeypatch):
        """An interval trigger with hours=0 would fire continuously."""
        _no_google(monkeypatch)
        scheduler = registered(
            backup_enabled=False,
            discovery_enabled=True,
            discovery_research_enabled=True,
            discovery_research_interval_hours=0,
        )
        assert "discovery_research" not in scheduler.jobs

    def test_research_has_no_timer_of_its_own_unless_given_hours(self, registered, monkeypatch):
        """Off by default (Dec 27 2026): the daily run still researches its share."""
        from apps.dining.app.config import Settings

        assert Settings.model_fields["discovery_research_interval_hours"].default == 0

    def test_nothing_enabled_registers_nothing(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(
            backup_enabled=False, discovery_enabled=False, link_check_enabled=False,
            drop_push_enabled=False, dining_notion_sync_enabled=False,
        )
        assert scheduler.jobs == {}

    def test_the_drop_push_is_registered_and_can_be_turned_off(self, registered, monkeypatch):
        """A second path to a drop alarm, independent of Google Calendar —
        which is the channel this app cannot see the health of."""
        _no_google(monkeypatch)
        on = registered(backup_enabled=False, discovery_enabled=False,
                        link_check_enabled=False, drop_push_enabled=True)
        assert "drop_alarm_push" in on.jobs
        assert on.jobs["drop_alarm_push"].trigger == "interval"
        # Every minute, pinned to :00: the T−2 last call has a two-minute
        # window, which a five-minute tick stepped over more often than not.
        kwargs = on.jobs["drop_alarm_push"].kwargs
        assert kwargs["minutes"] == 1
        assert kwargs["start_date"].endswith("00:00:00")
        assert on.jobs["drop_alarm_push"].quiet, "1,440 runs a day would flood the log at info"

        off = registered(backup_enabled=False, discovery_enabled=False,
                         link_check_enabled=False, drop_push_enabled=False)
        assert "drop_alarm_push" not in off.jobs

    def test_every_job_is_attributed_to_dining(self, registered, monkeypatch):
        """Attribution is what lets one process report which feature scheduled
        what, once all three share it."""
        _with_google(monkeypatch)
        scheduler = registered(
            backup_enabled=True, discovery_enabled=True, discovery_research_enabled=True
        )
        assert {j.feature for j in scheduler.jobs.values()} == {"dining"}


class TestReservationBoundary:
    def test_no_job_touches_a_reservation_platform(self, registered, monkeypatch):
        """SPEC §6: availability is human-run. A scheduled job that reached
        Resy/OpenTable/Tock would make this app a scraper."""
        _with_google(monkeypatch)
        scheduler = registered(
            backup_enabled=True, discovery_enabled=True, discovery_research_enabled=True
        )
        names = " ".join(scheduler.jobs).lower()
        for platform in ("resy", "opentable", "tock", "availability", "scan"):
            assert platform not in names


class TestRouterContract:
    def test_jobs_is_empty_before_starting(self):
        assert dining_scheduler.jobs() == []
        assert dining_scheduler.is_running() is False

    def test_jobs_returns_the_shape_the_calendar_screen_reads(self, monkeypatch):
        """app/routers/calendar.py looks up `id` and reads `next_run`."""
        _no_google(monkeypatch)
        monkeypatch.setattr(settings, "backup_enabled", True)
        monkeypatch.setattr(settings, "discovery_enabled", False)
        started = dining_scheduler.start()
        assert started is not None
        entries = dining_scheduler.jobs()
        assert entries and set(entries[0]) == {"id", "next_run"}
        assert entries[0]["next_run"] is not None
        assert dining_scheduler.is_running() is True

    def test_start_returns_none_when_there_is_nothing_to_run(self, monkeypatch):
        _no_google(monkeypatch)
        monkeypatch.setattr(settings, "backup_enabled", False)
        monkeypatch.setattr(settings, "discovery_enabled", False)
        monkeypatch.setattr(settings, "link_check_enabled", False)
        monkeypatch.setattr(settings, "drop_push_enabled", False)
        monkeypatch.setattr(settings, "dining_notion_sync_enabled", False)
        assert dining_scheduler.start() is None
        assert dining_scheduler.is_running() is False

    def test_shutdown_is_safe_to_call_twice(self):
        dining_scheduler.shutdown()
        dining_scheduler.shutdown()
        assert dining_scheduler.is_running() is False


class TestTheLinkCheckIsRegistered:
    """`booking_url` is the one field with a hard deadline attached, and nothing
    watched it until now."""

    def test_it_runs_nightly_when_enabled(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(
            backup_enabled=False, discovery_enabled=False, link_check_enabled=True
        )
        assert "booking_link_check" in scheduler.jobs

    def test_it_can_be_turned_off(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(
            backup_enabled=False, discovery_enabled=False, link_check_enabled=False
        )
        assert "booking_link_check" not in scheduler.jobs

    def test_it_does_not_share_a_minute_with_the_backup(self, registered, monkeypatch):
        """Two jobs at the same moment on a box that sleeps means the misfire
        grace period decides which one actually runs."""
        _no_google(monkeypatch)
        scheduler = registered(
            backup_enabled=True, discovery_enabled=False, link_check_enabled=True
        )
        # Cron jobs only: the interval ones (drop push, Notion sync) have no
        # minute to share.
        moments = [
            (j.kwargs.get("hour"), j.kwargs.get("minute"))
            for j in scheduler.jobs.values() if j.trigger == "cron"
        ]
        assert len(moments) == len(set(moments))

    def test_the_notion_sync_is_registered_and_can_be_turned_off(self, registered, monkeypatch):
        _no_google(monkeypatch)
        scheduler = registered(backup_enabled=False, discovery_enabled=False, link_check_enabled=False,
                               drop_push_enabled=False)
        assert set(scheduler.jobs) == {"restaurants_notion_sync", "planned_nights_notion_sync"}
        assert scheduler.jobs["restaurants_notion_sync"].trigger == "interval"
        assert scheduler.jobs["planned_nights_notion_sync"].kwargs == {"minutes": 5}
        scheduler = registered(dining_notion_sync_enabled=False)
        assert not {"restaurants_notion_sync", "planned_nights_notion_sync"} & set(scheduler.jobs)


def test_the_drop_push_ticks_on_the_minute():
    """A drop is on a minute, so a tick on :00 hits T−2 to the second. An
    interval counts from its start date, which is what pins it there."""
    from datetime import datetime

    from apscheduler.triggers.interval import IntervalTrigger
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("America/New_York")
    trigger = IntervalTrigger(minutes=1, start_date="2026-01-01 00:00:00", timezone=zone)
    now = datetime(2026, 11, 6, 9, 57, 37, tzinfo=zone)
    fire = trigger.get_next_fire_time(None, now)
    assert (fire.hour, fire.minute, fire.second) == (9, 58, 0)
