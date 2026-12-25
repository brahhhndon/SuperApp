"""docs/runbooks/restore.md, run. A restore command nobody has run is found wrong on the worst day: the
old one could not be pasted into the Mac's own shell, and left the app stopped when a file was missing."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import sqlite3
import subprocess

import pytest

from core import offsite, restore_drill, shared_stores
from fake_s3 import FakeS3  # tests/fake_s3.py

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNBOOK = ROOT / "docs" / "runbooks" / "restore.md"


def commands():
    blocks = re.findall(r"^ *```bash\n(.*?)^ *```", RUNBOOK.read_text(encoding="utf-8"), re.S | re.M)
    return [b.strip() for b in blocks]


def fill(path, rows, wal=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    if wal:
        conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("CREATE TABLE kept (id INTEGER PRIMARY KEY)")
    conn.executemany("INSERT INTO kept VALUES (?)", [(i,) for i in range(rows)])
    conn.commit()
    return conn


def rows(path):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT COUNT(*) FROM kept").fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def server(tmp_path):
    """The app's folder, with a `docker` and a `chown` that only write down what they were asked."""
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("docker", "chown"):
        (tools / name).write_text('#!/bin/sh\necho "{} $*" >> "$ASKED"\n'.format(name))
        (tools / name).chmod(0o755)
    app = tmp_path / "app"
    (app / "data" / "backups").mkdir(parents=True)
    (app / "docker-compose.yml").write_text("")
    env = {**os.environ, "PATH": "{}:{}".format(tools, os.environ["PATH"]), "ASKED": str(tmp_path / "asked")}

    def run(command):
        return subprocess.run(["bash", "-c", command], cwd=app, env=env, capture_output=True, text=True, timeout=60)

    run.app, run.asked = app, lambda: (tmp_path / "asked").read_text() if (tmp_path / "asked").exists() else ""
    return run


def restore_command(backup, live):
    (command,) = [c for c in commands() if ".restoring" in c]
    inner = re.fullmatch(r"ssh root@<server> '(.*)'", command)[1]
    inner = inner.replace("cd /mnt/user/appdata/super-app && ", "", 1)
    return inner.replace("B=career-YYYYMMDD-HHMMSS.db", "B=" + backup).replace("L=career/career.db", "L=" + live)


def test_restoring_one_section_swaps_the_file_and_sets_the_old_three_aside(server):
    data = server.app / "data"
    fill(data / "backups" / "career-20261224-040000.db", 7).close()
    fill(data / "career" / "career.db", 2, wal=True).close()
    # What a stop that was cut short leaves: a write-ahead log beside the file.
    (data / "career" / "career.db-wal").write_bytes(b"newest edits")
    result = server(restore_command("career-20261224-040000.db", "career/career.db"))
    assert result.returncode == 0, result.stderr
    assert rows(data / "career" / "career.db") == 7
    assert os.listdir(data / "career") == ["career.db"]
    (aside,) = (data / "before-restore").iterdir()
    assert {p.name for p in aside.iterdir()} == {"career.db", "career.db-wal"}
    asked = server.asked()
    assert asked.index("compose stop") < asked.index("compose start")


def test_a_wrong_backup_name_changes_nothing_and_leaves_the_app_running(server):
    live = server.app / "data" / "career" / "career.db"
    fill(live, 2).close()
    server(restore_command("career-20260101-000000.db", "career/career.db"))
    assert rows(live) == 2 and "compose stop" not in server.asked()


def test_a_section_whose_file_is_gone_can_be_restored(server):
    data = server.app / "data"
    fill(data / "backups" / "career-20261224-040000.db", 7).close()
    (data / "career").mkdir()
    assert server(restore_command("career-20261224-040000.db", "career/career.db")).returncode == 0
    assert rows(data / "career" / "career.db") == 7


@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_every_command_can_be_pasted_into_either_shell(shell):
    if not shutil.which(shell):
        pytest.skip("no " + shell)
    assert len(commands()) > 8
    for command in commands():
        plain = re.sub(r"<[a-zA-Z_-]+>", "X", command)
        result = subprocess.run([shell, "-n", "-c", plain], capture_output=True, text=True)
        assert result.returncode == 0, (command, result.stderr)
        if not command.startswith("ssh "):            # typed on the Mac, whose zsh reads -p as a coprocess
            assert not re.search(r"\bread\b[^&|;]*-\w*p", command), command


# ── The whole way: upload, download, a new server, the drill ─────────────────


@pytest.fixture
def live(tmp_path, monkeypatch):
    """Every target the app has, live, with last night's backup of each."""
    old = tmp_path / "old"
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for setting, _default in {v for k, v in restore_drill.LIVE.items() if k not in shared_stores.STORES}:
        found = re.search(r"^ +{}: [^/\n]*(/data/[^\"\s}}]+)".format(setting), compose, re.M)
        if found:
            monkeypatch.setenv(setting, str(old) + found[1][len("/data"):])
        else:
            assert setting == "HEALTH_DB", setting      # beside the digests
            monkeypatch.delenv(setting, raising=False)
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(old / "schedules.db"))
    monkeypatch.setenv("BACKUP_DIR", str(old / "backups"))
    monkeypatch.delenv("BACKUP_CHECK_IGNORE", raising=False)
    from core.backup import DIRECTORY, SQLITE, BackupStore, BackupTarget

    targets = []
    for n, target in enumerate(sorted(restore_drill.LIVE)):
        path = pathlib.Path(restore_drill.live_path(target))
        if target == "digests":
            path.mkdir(parents=True)
            (path / "a.json").write_text("{}")
        else:
            fill(path, n + 1).close()
        targets.append(BackupTarget(target, DIRECTORY if target == "digests" else SQLITE, str(path)))
    results = BackupStore(directory=str(old / "backups"), targets=targets).create_all()
    assert all(r["ok"] for r in results.values()), results
    return old


def test_a_lost_server_comes_back_from_the_bucket_alone(live, server, tmp_path, monkeypatch):
    for name, value in {"R2_ACCESS_KEY_ID": "AKIDTEST", "R2_SECRET_ACCESS_KEY": "s", "R2_BUCKET": "backups",
                        "R2_ENDPOINT": "https://acct.r2.cloudflarestorage.com",
                        "BACKUP_ENCRYPTION_KEY": "correct-horse-battery-staple"}.items():
        monkeypatch.setenv(name, value)
    (tmp_path / "host.env").write_text("A=1\n")
    monkeypatch.setenv("HOST_ENV_PATH", str(tmp_path / "host.env"))
    bucket = FakeS3()
    client = offsite.R2Client("https://acct.r2.cloudflarestorage.com", "backups", "AKIDTEST", "s", http=bucket)
    monkeypatch.setattr(offsite.Config, "client", lambda self, http=None: client)
    offsite.run_offsite_job()
    shutil.move(str(live), str(tmp_path / "burned"))

    # On the Mac: only the key is known by heart, and it is asked for.
    monkeypatch.delenv("BACKUP_ENCRYPTION_KEY")
    monkeypatch.setattr("getpass.getpass", lambda prompt: "correct-horse-battery-staple")
    assert offsite.main(["download", str(server.app / "restore")]) == 0

    result = server("bash {} restore".format(ROOT / "scripts" / "place-restore.sh"))
    assert result.returncode == 0, result.stderr
    assert (server.app / ".env").read_text() == "A=1\n" and (server.app / ".env").stat().st_mode & 0o777 == 0o600
    shutil.move(str(server.app / "data"), str(live))         # where the new container has it: /data
    report = restore_drill.run_drill(source="local", scratch_root=str(tmp_path / "drill"))
    assert report["ok"], report["problems"]
    assert set(report["targets"]) == set(restore_drill.LIVE)
    assert not [t for t, r in report["targets"].items() if "no live database to compare with" in r["notes"]]


def test_placing_a_set_touches_nothing_on_a_server_that_has_data(server):
    fill(server.app / "restore" / "career-20261224-040000.db", 7).close()
    fill(server.app / "restore" / "trip-20261224-043000.db", 7).close()
    fill(server.app / "data" / "trip" / "trip.db", 2).close()
    result = server("bash {} restore".format(ROOT / "scripts" / "place-restore.sh"))
    assert result.returncode == 1 and "trip.db is already there" in result.stderr
    assert rows(server.app / "data" / "trip" / "trip.db") == 2 and not (server.app / "data" / "career").exists()


def test_placing_refuses_two_copies_of_one_database(server):
    for stamp in ("20261223-040000", "20261224-040000"):
        fill(server.app / "restore" / "career-{}.db".format(stamp), 7).close()
    result = server("bash {} restore".format(ROOT / "scripts" / "place-restore.sh"))
    assert result.returncode == 1 and "more than one career" in result.stderr
