"""The weekly restore drill: local and R2 sources, live comparison, cleanup."""

from __future__ import annotations

import json
import os
import sqlite3
import tarfile
from datetime import datetime

import pytest

from core import offsite, restore_drill
from fake_s3 import FakeS3  # tests/fake_s3.py

KEY = "correct-horse-battery-staple-0123456789"


def make_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.execute("DELETE FROM t")
    conn.executemany("INSERT INTO t (v) VALUES (?)", [("r%d" % i,) for i in range(rows)])
    conn.commit()
    conn.close()


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Live files and last night's backups of them."""
    for name in ("R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_ENDPOINT", "R2_BUCKET",
                 "BACKUP_ENCRYPTION_KEY", "OFFSITE_BACKUP_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    for setting, _ in restore_drill.LIVE.values():      # no live file of another test's
        monkeypatch.setenv(setting, str(tmp_path / "absent" / setting))
    live = tmp_path / "live"
    live.mkdir()
    backups = tmp_path / "backups"
    backups.mkdir()
    monkeypatch.setenv("BACKUP_DIR", str(backups))
    monkeypatch.setenv("MONEY_DB_PATH", str(live / "money.db"))
    monkeypatch.setenv("TRIP_DB_PATH", str(live / "trip.db"))
    digests = live / "digests"
    digests.mkdir()
    for i in range(3):
        (digests / "d{}.json".format(i)).write_text("{}")
    monkeypatch.setenv("DIGEST_DIR", str(digests))
    env = tmp_path / "host.env"
    env.write_text("A=1\nB=2\n")
    monkeypatch.setenv("HOST_ENV_PATH", str(env))
    monkeypatch.setenv("RESTORE_DRILL_REPORT", str(tmp_path / "restore-drill.json"))

    make_db(live / "money.db", 30)
    make_db(live / "trip.db", 4)
    make_db(backups / "money-20261114-041500.db", 29)
    make_db(backups / "trip-20261114-043000.db", 4)
    with tarfile.open(str(backups / "digests-20261114-044500.tar.gz"), "w:gz") as archive:
        archive.add(str(digests), arcname="digests")
    return tmp_path


def test_a_local_drill_restores_and_compares(world):
    report = restore_drill.run_drill(source="local", scratch_root=str(world))
    assert report["ok"], report["problems"]
    money = report["targets"]["money"]
    assert money["integrity"] == "ok"
    assert money["compared"]["t"] == [29, 30]
    assert report["targets"]["digests"]["files"] == 3
    assert report["targets"]["digests"]["live_files"] == 3
    assert "money" in restore_drill.summarize(report)


def test_the_scratch_directory_is_always_removed(world):
    restore_drill.run_drill(source="local", scratch_root=str(world))
    assert not [p for p in os.listdir(str(world)) if p.startswith("restore-drill-")]


def test_a_backup_that_lost_most_rows_is_a_problem(world):
    make_db(world / "backups" / "money-20261114-041500.db", 3)
    report = restore_drill.run_drill(source="local", scratch_root=str(world))
    assert not report["ok"]
    assert any("money: t: 3 rows in the backup, 30 live" in p for p in report["problems"])


def test_a_corrupt_newest_backup_fails_the_drill(world):
    (world / "backups" / "trip-20261114-043000.db").write_bytes(b"x" * 4096)
    report = restore_drill.run_drill(source="local", scratch_root=str(world))
    assert any(p.startswith("trip:") for p in report["problems"])


def test_live_databases_are_not_written(world):
    live = world / "live" / "money.db"
    before = (live.stat().st_mtime, live.stat().st_size)
    restore_drill.run_drill(source="local", scratch_root=str(world))
    assert (live.stat().st_mtime, live.stat().st_size) == before
    assert not os.path.exists(str(live) + "-journal")


def test_the_job_saves_a_report_and_raises_on_problems(world):
    assert restore_drill.run_drill_job().startswith("Restore drill (local")
    saved = json.loads((world / "restore-drill.json").read_text())
    assert saved["ok"] is True
    make_db(world / "backups" / "money-20261114-041500.db", 1)
    with pytest.raises(restore_drill.DrillFailed, match="money"):
        restore_drill.run_drill_job()


def _configure(monkeypatch):
    for name, value in {"R2_ACCESS_KEY_ID": "AKIDTEST", "R2_SECRET_ACCESS_KEY": "s",
                        "R2_ENDPOINT": "https://acct.r2.cloudflarestorage.com",
                        "R2_BUCKET": "backups", "BACKUP_ENCRYPTION_KEY": KEY}.items():
        monkeypatch.setenv(name, value)
    return offsite.Config.from_env()


def test_an_r2_drill_downloads_decrypts_and_checks(monkeypatch, world):
    config = _configure(monkeypatch)
    fake = FakeS3()
    client = offsite.R2Client(config.endpoint, "backups", "AKIDTEST", "s", http=fake)
    when = datetime(2026, 11, 14, 4, 52)
    offsite.run_offsite_job(config, client, now=when)
    report = restore_drill.run_drill(config=config, client=client, scratch_root=str(world),
                                     now=datetime(2026, 11, 15, 7, 30))
    assert report["source"] == "r2" and report["set"] == "super-app/daily/2026-11-14/"
    assert report["ok"], report["problems"]
    assert report["targets"]["host-env"]["keys"] == 2
    assert report["targets"]["host-env"]["live_keys"] == 2
    assert report["targets"]["money"]["compared"]["t"] == [29, 30]
    # Values never reach the report.
    assert "A=1" not in json.dumps(report)


def test_an_r2_set_that_is_too_old_is_a_problem(monkeypatch, world):
    config = _configure(monkeypatch)
    fake = FakeS3()
    client = offsite.R2Client(config.endpoint, "backups", "AKIDTEST", "s", http=fake)
    offsite.run_offsite_job(config, client, now=datetime(2026, 11, 1, 4, 52))
    report = restore_drill.run_drill(config=config, client=client, scratch_root=str(world),
                                     now=datetime(2026, 11, 15, 7, 30))
    assert any("nightly upload has stopped" in p for p in report["problems"])


def test_an_r2_drill_with_the_wrong_key_fails(monkeypatch, world):
    config = _configure(monkeypatch)
    fake = FakeS3()
    client = offsite.R2Client(config.endpoint, "backups", "AKIDTEST", "s", http=fake)
    offsite.run_offsite_job(config, client, now=datetime(2026, 11, 14, 4, 52))
    config.encryption_key = "a-different-key-than-uploaded"
    report = restore_drill.run_drill(config=config, client=client, scratch_root=str(world),
                                     now=datetime(2026, 11, 14, 7, 30))
    assert not report["ok"]
    assert any("wrong key" in p for p in report["problems"])


def test_an_empty_bucket_fails(monkeypatch, world):
    config = _configure(monkeypatch)
    client = offsite.R2Client(config.endpoint, "backups", "AKIDTEST", "s", http=FakeS3())
    report = restore_drill.run_drill(config=config, client=client, scratch_root=str(world))
    assert "no finished set in the bucket" in report["problems"]


def test_r2_on_request_without_keys_is_refused(world):
    with pytest.raises(restore_drill.DrillFailed, match="not configured"):
        restore_drill.run_drill(source="r2")


def test_the_cli_exits_nonzero_on_a_problem(world, capsys):
    assert restore_drill.main(["--source", "local"]) == 0
    capsys.readouterr()
    make_db(world / "backups" / "money-20261114-041500.db", 0)
    assert restore_drill.main(["--source", "local", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


# ── Review fix (2026-11-15): plaintext never in the shared /tmp, never left ──


def _watch_scratch(monkeypatch):
    seen = []
    real = restore_drill.check_sqlite

    def spy(path, live):
        folder = os.path.dirname(path)
        seen.append((folder, os.stat(folder).st_mode & 0o777))
        return real(path, live)

    monkeypatch.setattr(restore_drill, "check_sqlite", spy)
    return seen


def test_the_default_scratch_is_private_and_inside_the_data_dir(monkeypatch, world):
    seen = _watch_scratch(monkeypatch)
    report = restore_drill.run_drill(source="local")
    assert report["ok"], report["problems"]
    folder, mode = seen[0]
    assert os.path.realpath(folder).startswith(os.path.realpath(str(world)) + os.sep)
    assert mode == 0o700
    root = os.path.dirname(folder)
    assert os.stat(root).st_mode & 0o777 == 0o700
    assert os.listdir(root) == []


def test_plaintext_left_by_a_killed_drill_is_removed_by_the_next(monkeypatch, world):
    root = restore_drill.default_scratch_root()
    os.makedirs(os.path.join(root, "restore-drill-killed"), mode=0o700)
    with open(os.path.join(root, "restore-drill-killed", "money-20261114-041500.db"), "wb") as fh:
        fh.write(b"decrypted bytes")
    restore_drill.run_drill(source="local")
    assert os.listdir(root) == []


def test_the_scratch_is_removed_when_a_check_raises(monkeypatch, world):
    def boom(path, live):
        raise RuntimeError("check blew up")

    monkeypatch.setattr(restore_drill, "check_sqlite", boom)
    with pytest.raises(RuntimeError):
        restore_drill.run_drill(source="local", scratch_root=str(world / "s"))
    assert os.listdir(str(world / "s")) == []
