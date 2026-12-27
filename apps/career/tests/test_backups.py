"""career's nightly backup.

career.db is the one database in this app that cannot be rebuilt from anything.
dining's restaurants come back from a scan, kitchen's recipes from a seed file,
city's listings from ten public sources — a career does not come back from
asking again. It was reconstructed once, by hand, from five résumés that
disagreed about nine facts.

It shipped without a backup job for two commits, and nothing failed, because
nothing checked. These are what check.
"""

import sqlite3

import pytest

from apps.career import backups
from core import notify
from apps.career import db as career_db


@pytest.fixture
def booted(tmp_path, monkeypatch):
    monkeypatch.setattr(career_db, "DB_PATH", str(tmp_path / "career.db"))
    monkeypatch.setattr(career_db, "IMPORT_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(career_db, "_booted", False)
    monkeypatch.setattr(backups, "_scheduler", None)
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("BACKUP_ENABLED", "true")
    career_db.boot()
    return tmp_path


class TestTheJobIsRegistered:
    def test_boot_schedules_a_nightly_backup(self, booted):
        """Registered by boot() rather than by a lifespan: career has none, and
        a job nothing starts is worse than no job at all."""
        assert backups._scheduler is not None
        assert "career_backup" in backups._scheduler.jobs

    def test_it_does_not_collide_with_the_other_three(self, booted):
        """kitchen 03:00, dining 03:15, career 04:00, city 04:45. Four sections
        in one process backing up at the same moment is a spike for no reason,
        and BACKUP_HOUR is deliberately not forwarded by compose — so these
        defaults are the whole of the staggering."""
        assert "04:00" in backups._scheduler.jobs["career_backup"].description

    def test_starting_twice_does_not_make_two_schedulers(self, booted):
        first = backups._scheduler
        backups.start_scheduler()
        assert backups._scheduler is first

    def test_it_can_be_turned_off(self, tmp_path, monkeypatch):
        monkeypatch.setattr(career_db, "DB_PATH", str(tmp_path / "career.db"))
        monkeypatch.setattr(backups, "_scheduler", None)
        monkeypatch.setenv("BACKUP_ENABLED", "false")
        assert backups.start_scheduler() is None


class TestItActuallyProtectsTheDatabase:
    def test_the_target_is_career_db(self, booted):
        targets = backups.store().targets
        assert "career" in targets
        assert targets["career"].source == career_db.DB_PATH

    def test_a_backup_is_written_and_restores(self, booted):
        """The claim that matters. A registered job that produces an
        unreadable file is the same as no backup, discovered later."""
        conn = career_db.connect()
        try:
            conn.execute(
                "INSERT INTO roles (company, title, started_on) VALUES ('Northwind','Field CTO','2026-01')")
            conn.commit()
        finally:
            conn.close()

        assert "backed up: career" in backups.run_backup()

        snapshots = list((booted / "backups").glob("career-*.db"))
        assert len(snapshots) == 1

        restored = sqlite3.connect(str(snapshots[0]))
        try:
            assert restored.execute("SELECT company FROM roles").fetchone()[0] == "Northwind"
        finally:
            restored.close()

    def test_the_snapshot_is_a_single_file(self, booted):
        """career.db runs in WAL, and a snapshot that inherits it leaves
        `-wal` and `-shm` files that prune never removes. Fixed in
        core/backup.py; this is career's own guard on it."""
        backups.run_backup()
        left = sorted(p.name for p in (booted / "backups").iterdir())
        assert len(left) == 1, "backup directory holds {}".format(left)

    def test_a_missing_database_is_not_a_nightly_failure(self, tmp_path, monkeypatch):
        """A container that has never booted has no database, and an
        every-night failure for a file meant to be absent trains you to ignore
        the log."""
        monkeypatch.setattr(career_db, "DB_PATH", str(tmp_path / "never-created.db"))
        monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
        assert backups.store().targets == {}
        assert backups.run_backup() == "nothing to back up"


class TestTheMonthlyReview:
    """A standing appointment, not an alert.

    Sent with `notify.send` rather than `state_changed`: a nudge dressed as a
    transition lands in the same channel as "a backup failed", which is how a
    person learns to dismiss both.
    """

    def test_it_is_scheduled_monthly(self, booted):
        job = backups._scheduler.jobs.get("career_review")
        assert job is not None
        assert "monthly" in job.description

    def test_the_scheduled_run_fails_when_the_backup_did_not_happen(
            self, booted, monkeypatch):
        """`core/scheduler.py` decides whether a run succeeded by whether the
        body raised, so a returned string saying "failed" was recorded as the
        success message — a nightly backup that did not happen read as "last
        run fine" and announced nothing.

        career's is the one holding a record that exists nowhere else: it is
        deliberately not in git, so a backup that silently stopped is the whole
        of the safety net gone.
        """
        # A target that exists and cannot be archived, rather than a missing
        # one: a missing file gives *no targets* and "nothing to back up",
        # which is a different state and not what this is about.
        class Refuses:
            @staticmethod
            def create_all():
                return {"career": {"ok": False, "message": "disk full"}}

        monkeypatch.setattr(backups, "store", lambda: Refuses)
        with pytest.raises(backups.BackupIncomplete) as caught:
            backups.run_backup_job()
        assert "career" in str(caught.value)

    def test_the_scheduled_run_returns_the_message_when_it_worked(self, booted):
        message = backups.run_backup_job()
        assert "backed up" in message
        assert "failed" not in message

    def test_the_scheduled_run_archives_once_and_judges_that_pass(self, booted, monkeypatch):
        """Review (Nov 15): the job ran the store twice a night (halving the
        14 nights kept) and judged the first pass by the second's message."""
        calls = []

        class FirstOkThenRefuses:
            @staticmethod
            def create_all():
                calls.append(1)
                ok = len(calls) == 1
                return {"career": {"ok": ok, "message": "" if ok else "disk full"}}

        monkeypatch.setattr(backups, "store", lambda: FirstOkThenRefuses)
        assert backups.run_backup_job() == "backed up: career"
        assert len(calls) == 1

    def test_the_reporting_half_still_does_not_raise(self, booted, monkeypatch):
        """Two entry points, because the scheduler and a person asking what
        happened want opposite things."""
        class Refuses:
            @staticmethod
            def create_all():
                return {"career": {"ok": False, "message": "disk full"}}

        monkeypatch.setattr(backups, "store", lambda: Refuses)
        assert "failed" in backups.run_backup()

    def test_it_can_be_turned_off_without_losing_backups(self, tmp_path, monkeypatch):
        """Each job has its own flag. The backup used to gate the whole
        scheduler in city, which meant switching it off also switched off
        everything else registered there."""
        monkeypatch.setattr(backups, "_scheduler", None)
        monkeypatch.setenv("BACKUP_ENABLED", "true")
        monkeypatch.setenv("CAREER_REVIEW_ENABLED", "false")
        scheduler = backups.start_scheduler()

        assert "career_backup" in scheduler.jobs
        assert "career_review" not in scheduler.jobs

    def test_it_says_so_rather_than_failing_with_no_channel(self, booted, monkeypatch):
        monkeypatch.setattr(notify, "configured", lambda: False)
        assert "no channel" in backups.run_review()

    def test_the_digest_is_not_written_to_the_log(self, booted, monkeypatch, caplog):
        from apps.career import coach
        monkeypatch.setattr(notify, "configured", lambda: False)
        monkeypatch.setattr(coach, "review_message", lambda digest: "Northwind: three questions")
        with caplog.at_level("DEBUG"):
            backups.run_review()
        assert "Northwind" not in caplog.text and "not sent" in caplog.text

    def test_it_sends_when_there_is_a_channel(self, booted, monkeypatch):
        sent = {}
        monkeypatch.setattr(notify, "configured", lambda: True)
        monkeypatch.setattr(notify, "send",
                            lambda title, body, **kw: (sent.update(title=title, body=body), True)[1])

        assert backups.run_review() == "sent"
        assert "career" in sent["title"].lower()
        assert sent["body"]

    def test_the_review_text_goes_to_the_phones_not_the_ntfy_topic(self, booted, monkeypatch):
        """Review (Nov 15): the digest (an employer, the coach's questions) was
        posted to NOTIFY_URL, which anyone with the topic's name can read."""
        posted, pushed = [], []
        monkeypatch.setattr(notify, "_url", lambda: "https://ntfy.example/topic")
        monkeypatch.setattr(notify, "_post", lambda title, body, priority, tags: (posted.append(body), True)[1])
        monkeypatch.setattr(notify, "_push", lambda title, body, *a, **k: (pushed.append(body), True)[1])
        from apps.career import coach
        monkeypatch.setattr(coach, "review_message", lambda digest: "Northwind: three questions about the record")
        assert backups.run_review() == "sent"
        assert pushed == ["Northwind: three questions about the record"]
        assert posted and all("Northwind" not in b for b in posted)

    def test_a_broken_digest_is_a_failed_run(self, booted, monkeypatch):
        """It used to catch and return "review failed: …", so the scheduler
        recorded a successful run whose message said it had failed — "last run
        fine", in green, above the word "failed"."""
        from apps.career import coach
        monkeypatch.setattr(coach, "review", lambda *a, **k: 1 / 0)

        with pytest.raises(backups.ReviewFailed, match="could not build"):
            backups.run_review()

    def test_a_broken_digest_still_cannot_take_the_scheduler_down(self, booted, monkeypatch):
        """The concern the old catch was written for, met where it belongs —
        `core/scheduler.py` catches everything, which is why it exists."""
        from core.scheduler import Scheduler

        from apps.career import coach
        monkeypatch.setattr(coach, "review", lambda *a, **k: 1 / 0)

        scheduler = Scheduler()
        scheduler.add("career_review", "career", backups.run_review, "cron", day=1, hour=9)
        result = scheduler.run_now("career_review")

        assert result["ok"] is False
        assert "could not build" in result["message"]
        # And the scheduler is still usable afterwards.
        assert scheduler.jobs["career_review"].running is False

    def test_a_review_that_was_not_delivered_is_a_failed_run(self, booted, monkeypatch):
        """Different from having no channel. Nothing configured is a normal
        state and says so; an attempted send that did not arrive is a review
        that did not reach you."""
        monkeypatch.setattr(notify, "configured", lambda: True)
        monkeypatch.setattr(notify, "send", lambda *a, **kw: False)

        with pytest.raises(backups.ReviewFailed, match="could not be delivered"):
            backups.run_review()

    def test_no_channel_configured_is_not_a_failure(self, booted, monkeypatch):
        monkeypatch.setattr(notify, "configured", lambda: False)
        assert backups.run_review() == "not sent — no channel configured"
