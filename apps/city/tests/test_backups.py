"""city's backups — the ones it has never had.

The digests are the point. Everything else in this app is derived from ten
public sources and can be rebuilt by asking again; a digest a person saved
cannot.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tarfile

import pytest

import backups


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    backups.reset()
    monkeypatch.setenv("BACKUP_ENABLED", "false")  # no threads unless a test asks
    yield
    backups.reset()


@pytest.fixture
def paths(tmp_path, monkeypatch):
    digests = tmp_path / "digests" / "u_abc123"
    digests.mkdir(parents=True)
    (digests / "2026-09-01.json").write_text(json.dumps({"events": [{"title": "A show"}]}))

    health = tmp_path / "source_health.db"
    conn = sqlite3.connect(str(health))
    conn.execute("CREATE TABLE runs (source TEXT, found INTEGER)")
    conn.execute("INSERT INTO runs VALUES ('dice', 12)")
    conn.commit()
    conn.close()

    monkeypatch.setenv("DIGEST_DIR", str(tmp_path / "digests"))
    monkeypatch.setenv("HEALTH_DB", str(health))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    return tmp_path


class TestTargets:
    def test_digests_and_health_are_both_covered(self, paths):
        assert sorted(backups.store().targets) == ["digests", "source-health"]

    def test_a_missing_health_database_is_not_a_target(self, paths, monkeypatch):
        """A fresh container has never written one. Failing every night for a
        file that is meant to be absent trains you to ignore the log."""
        monkeypatch.setenv("HEALTH_DB", str(paths / "never-written.db"))
        assert sorted(backups.store().targets) == ["digests"]

    def test_backups_land_beside_the_data_not_inside_the_container(self, paths):
        assert backups.backup_dir().startswith(str(paths))


def _unarchivable(monkeypatch, paths):
    """A digests directory that exists and cannot be written out.

    Needed because "the directory is not there" is no longer a failure — it is
    a container nobody has saved a digest to yet, which used to report a failed
    backup every night. A real failure has to be a target that is present and
    goes wrong.
    """
    real = backups.BackupStore.create_all

    def half_broken(self):
        results = real(self)
        results["digests"] = {"ok": False, "message": "Backup failed: disk full"}
        return results

    monkeypatch.setattr(backups.BackupStore, "create_all", half_broken)


class TestRunning:
    def test_digests_are_archived_and_readable(self, paths):
        backups.run_backup()
        store = backups.store()
        archives = store.list("digests")
        assert len(archives) == 1
        with tarfile.open(os.path.join(store.directory, archives[0].name), "r:gz") as tar:
            assert any(n.endswith("2026-09-01.json") for n in tar.getnames())

    def test_the_health_database_round_trips(self, paths):
        backups.run_backup()
        store = backups.store()
        snapshot = store.list("source-health")[0]
        conn = sqlite3.connect(os.path.join(store.directory, snapshot.name))
        rows = conn.execute("SELECT source, found FROM runs").fetchall()
        conn.close()
        assert rows == [("dice", 12)]

    def test_the_summary_names_what_was_backed_up(self, paths):
        message = backups.run_backup()
        assert "digests" in message and "source-health" in message

    def test_one_failing_target_does_not_stop_the_other(self, paths, monkeypatch):
        _unarchivable(monkeypatch, paths)
        message = backups.run_backup()
        assert "source-health" in message
        assert "failed: digests" in message

    def test_a_directory_nobody_has_written_to_yet_is_not_a_failure(
            self, paths, monkeypatch):
        """The rule this module states for its other two targets, finally
        applied to the one it was written about.

        A container that has never had a digest saved to it reported a failed
        backup every night — and, once failures started reaching a phone, would
        have pushed a notification about it every night too. That is how an
        alert becomes something you swipe away without reading.
        """
        monkeypatch.setenv("DIGEST_DIR", str(paths / "gone"))
        message = backups.run_backup()
        assert "failed" not in message
        # Said rather than silently omitted, so a directory that *vanished* is
        # still distinguishable from one nobody has written to.
        assert "no digests saved yet" in message

    def test_nothing_configured_is_reported_not_crashed(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DIGEST_DIR", str(tmp_path / "nope"))
        monkeypatch.setenv("HEALTH_DB", str(tmp_path / "nope.db"))
        monkeypatch.setenv("SAVED_DB", str(tmp_path / "nope-saved.db"))
        monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
        assert backups.run_backup() == "nothing to back up yet"

    def test_the_scheduled_run_fails_when_a_target_did_not_get_archived(
            self, paths, monkeypatch):
        """The two callers want opposite things, and conflating them hid a
        real failure.

        `core/scheduler.py` decides whether a run succeeded by whether the body
        raised — a returned string is recorded as the *success* message,
        however grim it reads. So a nightly run that failed to archive the
        digests showed as "last run fine" on the schedules screen, in green,
        and announced nothing. The digests are the one thing in this app a
        person actually made.
        """
        _unarchivable(monkeypatch, paths)
        with pytest.raises(backups.BackupIncomplete) as caught:
            backups.run_backup_job()
        # And it says which, so the notification is worth reading.
        assert "digests" in str(caught.value)

    def test_the_scheduled_run_is_quiet_when_everything_worked(self, paths):
        message = backups.run_backup_job()
        assert "digests" in message and "source-health" in message
        assert "failed" not in message

    def test_the_endpoint_still_reports_rather_than_raising(self, paths, monkeypatch):
        """`POST /api/city/backups` is a person asking what happened. It wants
        a report, not a 500 — which is why the raising half is separate."""
        _unarchivable(monkeypatch, paths)
        message = backups.run_backup()
        assert "failed: digests" in message
        assert "source-health" in message

    def test_old_backups_are_pruned(self, paths, monkeypatch):
        monkeypatch.setenv("BACKUP_KEEP", "2")
        for _ in range(4):
            backups.run_backup()
        assert len(backups.store().list("digests")) == 2


class TestScheduling:
    @pytest.fixture(autouse=True)
    def _no_probe(self, monkeypatch):
        # Each test here names the one job it expects; the probe and follows have their own below.
        monkeypatch.setenv("SOURCE_PROBE_ENABLED", "false")
        monkeypatch.setenv("FOLLOWS_ENABLED", "false")

    def test_the_backup_flag_no_longer_gates_the_whole_scheduler(self, paths, monkeypatch):
        monkeypatch.setenv("CITY_NOTION_SNAPSHOT_ENABLED", "false")
        """It used to. That meant `BACKUP_ENABLED=false` also switched off
        anything else registered here — a coupling nobody would choose, and
        nobody would notice until a second job existed."""
        monkeypatch.setenv("BACKUP_ENABLED", "false")
        monkeypatch.setenv("SOURCE_CHECK_ENABLED", "true")
        monkeypatch.setenv("SAVED_REMINDER_ENABLED", "false")
        scheduler = backups.start_scheduler()
        try:
            assert scheduler is not None
            ids = {job["id"] for job in scheduler.describe()}
            assert ids == {"city_source_check"}
        finally:
            backups.reset()

    def test_nothing_enabled_registers_nothing(self, paths, monkeypatch):
        monkeypatch.setenv("CITY_NOTION_SNAPSHOT_ENABLED", "false")
        monkeypatch.setenv("BACKUP_ENABLED", "false")
        monkeypatch.setenv("SOURCE_CHECK_ENABLED", "false")
        monkeypatch.setenv("SAVED_REMINDER_ENABLED", "false")
        assert backups.start_scheduler() is None

    def test_the_saved_event_reminder_is_on_by_default_and_has_its_own_switch(self, paths, monkeypatch):
        monkeypatch.setenv("CITY_NOTION_SNAPSHOT_ENABLED", "false")
        monkeypatch.setenv("BACKUP_ENABLED", "false")
        monkeypatch.setenv("SOURCE_CHECK_ENABLED", "false")
        scheduler = backups.start_scheduler()
        try:
            assert scheduler is not None
            assert {j["id"] for j in scheduler.describe()} == {"city_saved_today"}
        finally:
            scheduler.shutdown()
            backups._scheduler = None
        monkeypatch.setenv("SAVED_REMINDER_ENABLED", "false")
        assert backups.start_scheduler() is None

    def test_enabled_registers_the_nightly_backup(self, paths, monkeypatch):
        monkeypatch.setenv("CITY_NOTION_SNAPSHOT_ENABLED", "false")
        monkeypatch.setenv("BACKUP_ENABLED", "true")
        monkeypatch.setenv("SOURCE_CHECK_ENABLED", "false")
        monkeypatch.setenv("SAVED_REMINDER_ENABLED", "false")
        scheduler = backups.start_scheduler()
        try:
            assert scheduler is not None
            described = scheduler.describe()
            assert len(described) == 1
            assert described[0]["feature"] == "city"
            assert described[0]["id"] == "city_backup"
        finally:
            backups.reset()

    def test_the_notion_snapshot_is_on_by_default_and_has_its_own_switch(self, paths, monkeypatch):
        monkeypatch.setenv("BACKUP_ENABLED", "false")
        monkeypatch.setenv("SOURCE_CHECK_ENABLED", "false")
        monkeypatch.setenv("SAVED_REMINDER_ENABLED", "false")
        scheduler = backups.start_scheduler()
        try:
            assert {j["id"] for j in scheduler.describe()} == {"city_notion_snapshot"}
            # Without a token the body says so and does not fail the run.
            monkeypatch.delenv("NOTION_TOKEN", raising=False)
            assert "NOTION_TOKEN" in scheduler.run_now("city_notion_snapshot")["message"]
        finally:
            backups.reset()
        monkeypatch.setenv("CITY_NOTION_SNAPSHOT_ENABLED", "false")
        assert backups.start_scheduler() is None

    def test_the_source_probe_is_on_by_default_and_has_its_own_switch(self, paths, monkeypatch):
        """The probe is what gives the 09:10 check runs to judge."""
        for flag in ("CITY_NOTION_SNAPSHOT_ENABLED", "BACKUP_ENABLED", "SOURCE_CHECK_ENABLED",
                     "SAVED_REMINDER_ENABLED"):
            monkeypatch.setenv(flag, "false")
        monkeypatch.delenv("SOURCE_PROBE_ENABLED")
        scheduler = backups.start_scheduler()
        try:
            assert {j["id"] for j in scheduler.describe()} == {"city_source_probe"}
        finally:
            backups.reset()
        monkeypatch.setenv("SOURCE_PROBE_ENABLED", "false")
        assert backups.start_scheduler() is None

    def test_follows_are_on_by_default_at_seven_ten_and_have_their_own_switch(self, paths, monkeypatch):
        """New shows from who you follow: before the 07:30 brief, late enough to push."""
        for flag in ("CITY_NOTION_SNAPSHOT_ENABLED", "BACKUP_ENABLED", "SOURCE_CHECK_ENABLED",
                     "SAVED_REMINDER_ENABLED"):
            monkeypatch.setenv(flag, "false")
        monkeypatch.delenv("FOLLOWS_ENABLED")
        scheduler = backups.start_scheduler()
        try:
            (job,) = scheduler.describe()
            assert job["id"] == "city_follows" and "07:10" in job["description"]
        finally:
            backups.reset()
        monkeypatch.setenv("FOLLOWS_ENABLED", "false")
        assert backups.start_scheduler() is None

    def test_the_two_jobs_do_not_share_a_minute(self, paths, monkeypatch):
        """On a box that sleeps, two jobs at the same moment means the misfire
        grace period decides which one actually runs."""
        monkeypatch.setenv("BACKUP_ENABLED", "true")
        monkeypatch.setenv("SOURCE_CHECK_ENABLED", "true")
        scheduler = backups.start_scheduler()
        try:
            moments = [(j.kwargs.get("hour"), j.kwargs.get("minute"))
                       for j in scheduler.jobs.values()]
            assert len(moments) == len(set(moments))
        finally:
            backups.reset()

    def test_starting_twice_does_not_produce_two_schedulers(self, paths, monkeypatch):
        """Gunicorn imports the module per worker. Two schedulers would mean
        two backups a night, each pruning the other's."""
        monkeypatch.setenv("BACKUP_ENABLED", "true")
        try:
            assert backups.start_scheduler() is backups.start_scheduler()
        finally:
            backups.reset()

    def test_the_job_runs_the_real_backup(self, paths, monkeypatch):
        monkeypatch.setenv("BACKUP_ENABLED", "true")
        scheduler = backups.start_scheduler()
        try:
            result = scheduler.run_now("city_backup")
            assert result["ok"] is True
            assert "digests" in result["message"]
        finally:
            backups.reset()


class TestEndpoints:
    @pytest.fixture
    def client(self, paths):
        import city as city_app
        from fastapi.testclient import TestClient

        # FastAPI's TestClient, not Flask's. It is httpx-backed, so responses
        # answer `.json()` rather than `.json()`, and it drives the ASGI app
        # through a real event loop — which is the only way the async routes and
        # the per-loop search semaphore get exercised at all.
        return TestClient(city_app.app)

    def test_listing_is_empty_before_anything_runs(self, client):
        body = client.get("/api/backups").json()
        assert body["files"] == []
        assert "digests" in body["targets"]

    def test_running_a_backup_then_listing_it(self, client):
        assert client.post("/api/backups").status_code == 200
        body = client.get("/api/backups").json()
        assert {f["target"] for f in body["files"]} == {"digests", "source-health"}

    def test_a_failing_backup_reports_rather_than_500s(self, client, paths, monkeypatch):
        _unarchivable(monkeypatch, paths)
        response = client.post("/api/backups")
        assert response.status_code == 200
        assert "failed: digests" in response.json()["message"]


class TestTheHealthDatabaseWhereTheAppWritesIt:
    """Neon review Nov 22 #14: compose sets DIGEST_DIR=/data/city/digests and no
    HEALTH_DB, so city.py writes /data/city/source_health.db (beside the digests),
    while the backup, the backup check and the drill all looked for
    /data/source_health.db, and the source-health backup was skipped every night."""

    def _layout(self, tmp_path, monkeypatch):
        digests = tmp_path / "city" / "digests"
        digests.mkdir(parents=True)
        health = tmp_path / "city" / "source_health.db"
        sqlite3.connect(str(health)).execute("CREATE TABLE runs (source TEXT)").connection.close()
        monkeypatch.setenv("DIGEST_DIR", str(digests))
        monkeypatch.delenv("HEALTH_DB", raising=False)
        monkeypatch.setenv("SAVED_DB", str(tmp_path / "nope-saved.db"))
        monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
        return health

    def test_the_backup_finds_it_beside_the_digests(self, tmp_path, monkeypatch):
        health = self._layout(tmp_path, monkeypatch)
        assert backups.health_db() == str(health)
        assert "source-health" in backups.store().targets

    def test_the_drill_and_the_check_look_in_the_same_place(self, tmp_path, monkeypatch):
        from core import restore_drill

        health = self._layout(tmp_path, monkeypatch)
        assert restore_drill.live_path("source-health") == str(health)

    def test_an_explicit_setting_still_wins(self, tmp_path, monkeypatch):
        from core import restore_drill

        self._layout(tmp_path, monkeypatch)
        monkeypatch.setenv("HEALTH_DB", str(tmp_path / "elsewhere.db"))
        assert backups.health_db() == str(tmp_path / "elsewhere.db")
        assert restore_drill.live_path("source-health") == str(tmp_path / "elsewhere.db")


class TestTheScheduledRunBacksUpOnce:
    """Neon review Nov 22 #15: run_backup_job archived everything, then called
    run_backup, which archived everything again: two snapshots a night (half
    the BACKUP_KEEP history), and a verdict from the first run on the second's message."""

    def test_one_snapshot_per_target_per_run(self, paths, monkeypatch):
        calls = []
        real = backups.BackupStore.create_all

        def counted(self, *a, **k):
            calls.append(1)
            return real(self, *a, **k)

        monkeypatch.setattr(backups.BackupStore, "create_all", counted)
        message = backups.run_backup_job()
        assert len(calls) == 1
        assert "digests" in message and "source-health" in message
