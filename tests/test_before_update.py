"""A database about to be migrated is copied first (core/before_update.py), and a migration already on
main is never edited (scripts/check-migrations.sh)."""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess

import pytest

from core import before_update, migrate, offsite

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "check-migrations.sh"


@pytest.fixture
def steps(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    folder = tmp_path / "steps"
    folder.mkdir()
    (folder / "001_a.sql").write_text("CREATE TABLE a (id INTEGER PRIMARY KEY); INSERT INTO a VALUES (1);")
    return folder


def run(tmp_path, steps, **kwargs):
    conn = sqlite3.connect(str(tmp_path / "career.db"))
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        return migrate.run(conn, str(steps), **kwargs)
    finally:
        conn.close()


def copies(tmp_path):
    folder = tmp_path / "backups" / before_update.FOLDER
    return sorted(os.listdir(folder)) if folder.is_dir() else []


def test_a_new_database_is_not_copied_and_an_old_one_is(tmp_path, steps):
    run(tmp_path, steps)
    assert copies(tmp_path) == []
    run(tmp_path, steps)
    assert copies(tmp_path) == [], "nothing to apply, nothing to copy"
    (steps / "002_b.sql").write_text("DROP TABLE a;")
    assert run(tmp_path, steps) == ["002_b.sql"]
    assert copies(tmp_path) == ["career.002_b.db"]
    path = tmp_path / "backups" / before_update.FOLDER / "career.002_b.db"
    assert path.stat().st_mode & 0o777 == 0o600
    with sqlite3.connect(str(path)) as conn:
        assert conn.execute("SELECT id FROM a").fetchall() == [(1,)]
        assert conn.execute("SELECT name FROM schema_migrations").fetchall() == [("001_a.sql",)]
    conn.close()


def test_only_the_newest_three_are_kept_and_no_check_takes_one_for_a_backup(tmp_path, steps):
    run(tmp_path, steps)
    for n in range(2, 8):
        (steps / "{:03d}_x.sql".format(n)).write_text("CREATE TABLE t{} (id INTEGER);".format(n))
        run(tmp_path, steps)
        path = tmp_path / "backups" / before_update.FOLDER / "career.{:03d}_x.db".format(n)
        os.utime(path, (n, n))
    assert copies(tmp_path) == ["career.005_x.db", "career.006_x.db", "career.007_x.db"]
    assert offsite.scan(str(tmp_path / "backups")) == {}


def test_a_copy_that_fails_does_not_stop_the_start(tmp_path, steps, caplog):
    run(tmp_path, steps)
    (steps / "002_b.sql").write_text("CREATE TABLE b (id INTEGER);")
    (tmp_path / "backups").write_text("a file where the folder goes")
    assert run(tmp_path, steps) == ["002_b.sql"]
    assert "could not copy the database before 002_b.sql" in caplog.text


def test_a_store_in_no_backup_is_not_copied(tmp_path, steps):
    run(tmp_path, steps)
    (steps / "002_b.sql").write_text("CREATE TABLE b (id INTEGER);")
    run(tmp_path, steps, copy_first=False)
    assert copies(tmp_path) == []


# ── The script ───────────────────────────────────────────────────────────────


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "apps" / "x" / "migrations").mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    (root / "apps" / "x" / "migrations" / "001_a.sql").write_text("SELECT 1;\n")
    commit(root)
    git(root, "checkout", "-q", "-b", "topic")
    return root


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                    "-c", "core.hooksPath=/dev/null", *args], cwd=root, env=env, check=True, capture_output=True)


def commit(root):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "x")


def check(root, base="main", **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "CI"}
    return subprocess.run(["bash", str(SCRIPT), base], cwd=root, env={**env, **extra}, capture_output=True, text=True)


def test_a_new_migration_is_fine_and_can_still_be_edited_on_its_branch(repo):
    new = repo / "apps" / "x" / "migrations" / "002_b.sql"
    new.write_text("SELECT 2;\n")
    commit(repo)
    new.write_text("SELECT 3;\n")
    commit(repo)
    assert check(repo).returncode == 0


@pytest.mark.parametrize("how", ["edited", "deleted", "renamed"])
def test_one_that_is_on_main_may_not_change(repo, how):
    old = repo / "apps" / "x" / "migrations" / "001_a.sql"
    if how == "edited":
        old.write_text("SELECT 9;\n")
    elif how == "deleted":
        old.unlink()
    else:
        old.rename(old.with_name("003_c.sql"))
    before = check(repo)
    commit(repo)
    for result in (before, check(repo)):
        assert result.returncode == 1 and "001_a.sql" in result.stderr


def test_no_base_to_compare_with_fails_only_in_ci(repo):
    assert check(repo, "origin/nowhere").returncode == 0
    assert check(repo, "origin/nowhere", CI="true").returncode == 1
