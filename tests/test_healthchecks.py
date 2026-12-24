"""Healthchecks.io dead-man's pings, and the platform backup jobs that send them."""

from __future__ import annotations

import pytest

from core import backup_jobs, healthchecks
from core.healthchecks import Skipped
from core.scheduler import Scheduler

NAMES = ("HEALTHCHECKS_PING_BASE", "HEALTHCHECKS_URL_BACKUP", "HEALTHCHECKS_URL_OFFSITE_BACKUP",
         "HEALTHCHECKS_URL_RESTORE_DRILL", "HEALTHCHECKS_URL_NYC_SOURCE_PROBE")


@pytest.fixture(autouse=True)
def no_urls(monkeypatch):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)


class Recorder:
    def __init__(self, status=200, raises=None):
        self.sent = []
        self.status = status
        self.raises = raises

    def __call__(self, url, content=b"", timeout=None):
        self.sent.append((url, content))
        if self.raises:
            raise self.raises
        return type("R", (), {"status_code": self.status})()


def test_nothing_is_sent_when_unset():
    post = Recorder()
    assert healthchecks.ping("backup", True, "ok", post=post) is False
    assert post.sent == []
    assert healthchecks.describe() == {s: False for s in healthchecks.JOB_CHECKS.values()}


def test_the_base_takes_each_slug(monkeypatch):
    monkeypatch.setenv("HEALTHCHECKS_PING_BASE", "https://hc-ping.com/pingkey/")
    post = Recorder()
    healthchecks.ping("nyc-source-probe", True, "12 sources", post=post)
    healthchecks.ping("backup", False, "money stale", post=post)
    assert post.sent == [("https://hc-ping.com/pingkey/nyc-source-probe", b"12 sources"),
                         ("https://hc-ping.com/pingkey/backup/fail", b"money stale")]


def test_a_per_check_url_wins(monkeypatch):
    monkeypatch.setenv("HEALTHCHECKS_PING_BASE", "https://hc-ping.com/pingkey")
    monkeypatch.setenv("HEALTHCHECKS_URL_OFFSITE_BACKUP", "https://hc-ping.com/uuid-1")
    assert healthchecks.url_for("offsite-backup") == "https://hc-ping.com/uuid-1"
    assert healthchecks.url_for("restore-drill") == "https://hc-ping.com/pingkey/restore-drill"


def test_a_failed_ping_never_raises(monkeypatch, caplog):
    monkeypatch.setenv("HEALTHCHECKS_PING_BASE", "https://hc-ping.com/secret-key")
    assert healthchecks.ping("backup", True, post=Recorder(raises=OSError("down"))) is False
    assert healthchecks.ping("backup", True, post=Recorder(status=404)) is False
    assert "secret-key" not in caplog.text


def test_a_skipped_job_is_not_pinged_but_a_failure_is(monkeypatch):
    monkeypatch.setenv("HEALTHCHECKS_PING_BASE", "https://hc-ping.com/k")
    post = Recorder()
    assert healthchecks.ping_job("offsite_backup", True, "not configured", Skipped("not configured"),
                                 post=post) is False
    assert healthchecks.ping_job("some_other_job", True, "ok", post=post) is False
    assert healthchecks.ping_job("offsite_backup", False, "boom", post=post) is True
    assert post.sent == [("https://hc-ping.com/k/offsite-backup/fail", b"boom")]


def test_the_body_is_capped(monkeypatch):
    monkeypatch.setenv("HEALTHCHECKS_PING_BASE", "https://hc-ping.com/k")
    post = Recorder()
    healthchecks.ping("backup", True, "x" * 50000, post=post)
    assert len(post.sent[0][1]) == healthchecks.BODY_LIMIT


# ── Through the scheduler wrapper ────────────────────────────────────────────


@pytest.fixture
def pings(monkeypatch):
    sent = []
    monkeypatch.setattr(healthchecks, "ping",
                        lambda check, ok, message="", post=None: sent.append((check, ok, message)) or True)
    monkeypatch.setattr(Scheduler, "_announce", staticmethod(lambda job, ok, message: None))
    return sent


def test_a_mapped_job_pings_on_success_and_failure(pings):
    scheduler = Scheduler()
    scheduler.add("city_source_probe", "city", lambda: "12 asked", "cron", hour=3)
    scheduler.add("restore_drill", "platform", lambda: 1 / 0, "cron", hour=7)
    scheduler.add("unmapped", "x", lambda: "ok", "cron", hour=1)
    scheduler.run_now("city_source_probe")
    scheduler.run_now("restore_drill")
    scheduler.run_now("unmapped")
    assert pings == [("nyc-source-probe", True, "12 asked"),
                     ("restore-drill", False, "ZeroDivisionError: division by zero")]


def test_a_skipped_result_is_a_clean_run_without_a_ping(pings):
    scheduler = Scheduler()
    scheduler.add("offsite_backup", "platform", lambda: Skipped("not configured: R2_BUCKET is not set"),
                  "cron", hour=4)
    result = scheduler.run_now("offsite_backup")
    assert result["ok"] is True and result["message"].startswith("not configured")
    assert pings == []


def test_a_ping_that_raises_cannot_break_the_job(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("ping broke")

    monkeypatch.setattr(healthchecks, "ping_job", boom)
    monkeypatch.setattr(Scheduler, "_announce", staticmethod(lambda job, ok, message: None))
    scheduler = Scheduler()
    scheduler.add("backup_check", "platform", lambda: "fine", "cron", hour=4)
    assert scheduler.run_now("backup_check")["ok"] is True


# ── The platform's backup jobs ───────────────────────────────────────────────


def _ids(scheduler):
    return {job["id"]: job for job in scheduler.describe()}


def test_the_four_jobs_are_registered_and_say_not_configured(monkeypatch, tmp_path):
    from core import schedules as coreschedules

    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    for name in ("R2_BUCKET", "BACKUP_ENABLED", "BACKUP_CHECK_ENABLED", "OFFSITE_BACKUP_ENABLED", "RESTORE_DRILL_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    scheduler = backup_jobs.build()
    try:
        jobs = _ids(scheduler)
        assert set(jobs) == {"shared_backup", "backup_check", "offsite_backup", "restore_drill"}
        assert "(not configured)" in jobs["offsite_backup"]["description"]
        assert jobs["restore_drill"]["kwargs"]["day_of_week"] == "sun"
        assert (jobs["backup_check"]["kwargs"]["hour"], jobs["backup_check"]["kwargs"]["minute"]) == (4, 50)
    finally:
        coreschedules.unregister(scheduler)


def test_each_job_has_its_own_switch(monkeypatch, tmp_path):
    from core import schedules as coreschedules

    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setenv("RESTORE_DRILL_ENABLED", "false")
    monkeypatch.setenv("OFFSITE_BACKUP_ENABLED", "false")
    monkeypatch.setenv("BACKUP_ENABLED", "false")
    scheduler = backup_jobs.build()
    try:
        assert set(_ids(scheduler)) == {"backup_check"}
    finally:
        coreschedules.unregister(scheduler)
