"""The databases no section owns are backed up (core/shared_stores.py)."""
from __future__ import annotations

import os
import pathlib
import re
import sqlite3
from datetime import datetime

import pytest

from core import offsite, restore_drill, shared_stores

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def data(tmp_path, monkeypatch):
    for setting, _ in restore_drill.LIVE.values():
        monkeypatch.setenv(setting, str(tmp_path / "absent" / setting))
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.delenv("BACKUP_CHECK_IGNORE", raising=False)
    return tmp_path


def make(data, name, rows=1):
    with sqlite3.connect(str(data / (name + ".db"))) as conn:
        conn.execute("CREATE TABLE kept (id INTEGER PRIMARY KEY)")
        conn.executemany("INSERT INTO kept VALUES (?)", [(i,) for i in range(rows)])
    conn.close()


def test_every_store_that_exists_is_backed_up_checked_and_drilled(data):
    for name in shared_stores.STORES:
        make(data, name)
    assert shared_stores.run_backup_job() == "backed up: " + ", ".join(shared_stores.STORES)
    assert set(offsite.scan()) == set(shared_stores.STORES), "the off-site run sends what this scan finds"
    assert offsite.run_backup_check(now=datetime.now()).startswith("{} targets fresh".format(len(shared_stores.STORES)))
    report = restore_drill.run_drill(source="local", scratch_root=str(data / "drill"))
    assert report["ok"] and all(t["live_rows"] == 1 for t in report["targets"].values())


def test_the_notion_memory_is_copied_before_what_it_describes():
    """And everything is copied before the check, which is before the upload and the host's 05:00 stop."""
    from core import backup_jobs

    def at(text, job):
        call = text[text.index('"{}"'.format(job)):]
        return tuple(int(re.search(r"\b{}=(\d+)".format(k), call)[1]) for k in ("hour", "minute"))

    jobs = pathlib.Path(backup_jobs.__file__).read_text(encoding="utf-8")
    assert at(jobs, "shared_backup") < (3, 0) < at(jobs, "backup_check") < at(jobs, "offsite_backup") < (5, 0)
    from apps.money import backups as money
    from apps.trip import backups as trip
    assert all((b.HOUR, b.MINUTE) < at(jobs, "backup_check") for b in (money, trip))


def test_the_number_kept_is_the_setting(data, monkeypatch):
    make(data, "capture")
    monkeypatch.setenv("BACKUP_KEEP", "2")
    for _ in range(4):
        shared_stores.run_backup_job()
    assert len(offsite.scan()["capture"]) == 2
    monkeypatch.setenv("BACKUP_KEEP", "many")
    assert shared_stores.store().targets["capture"].keep == 14


def test_a_store_not_made_yet_is_not_a_failure(data):
    assert shared_stores.run_backup_job() == "nothing to back up"
    make(data, "capture")
    assert shared_stores.run_backup_job() == "backed up: capture"


def test_the_morning_check_names_a_store_with_no_backup(data):
    make(data, "capture")
    shared_stores.run_backup_job()
    make(data, "review")
    with pytest.raises(offsite.BackupCheckFailed, match="review: no backup at all"):
        offsite.run_backup_check()


def test_a_store_that_fails_is_a_failed_run_and_the_rest_are_kept(data):
    make(data, "capture")
    (data / "review.db").write_bytes(b"not a database" * 100)
    with pytest.raises(shared_stores.BackupIncomplete, match="review"):
        shared_stores.run_backup_job()
    assert set(offsite.scan()) == {"capture"}


def test_every_database_the_app_keeps_is_a_target_or_excused():
    """A new store beside the others is in no backup until someone puts it in one."""
    named = set()
    for top in ("core", "server", "apps"):
        for folder, dirs, files in os.walk(ROOT / top):
            dirs[:] = [d for d in dirs if d not in ("tests", "pytests", "scripts", "node_modules") and not d.startswith(".")]
            for name in files:
                if name.endswith(".py"):
                    text = pathlib.Path(folder, name).read_text(encoding="utf-8")
                    named |= set(re.findall(r"""["'/]([a-z_-]+\.db)["']""", text))
    backed_up = {os.path.basename(default) for _, default in restore_drill.LIVE.values()} \
        | {name + ".db" for name in shared_stores.STORES}
    assert {"capture.db", "today.db", "mirror.db"} <= named, "the search found nothing"
    assert named - backed_up - set(shared_stores.EXCUSED) == set()
