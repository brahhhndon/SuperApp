"""verify-deploy.sh says where the Notion mirror stands (docs/runbooks/mirror.md): off, on and not read yet, on and
stale (a FAIL), on with sources failing, or reading. Counts and minutes only."""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify-deploy.sh"
HELPERS = ('FAIL=0\nCONTAINER=super-app\nsay()  { printf "  %-6s %-34s %s\\n" "$1" "$2" "${3:-}"; }\n'
           'bad()  { FAIL=1; say "FAIL" "$@"; }\nwarn() { say "warn" "$@"; }\n')


def _run(*args):
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("mirror_state()")
    end = text.index("\n}\n", start) + 3
    call = "mirror_state " + " ".join('"{}"'.format(a) for a in args)
    out = subprocess.run(["bash", "-c", HELPERS + text[start:end] + "\n" + call + '\necho "FAIL=$FAIL"\n'],
                         capture_output=True, text=True, timeout=20)
    return out.stdout


def test_off_is_fine_and_says_so():
    out = _run("off", "0", "0", "0", "-", "off")
    assert "off: MIRROR_SYNC_ENABLED is not true" in out and "FAIL=0" in out and "not set up" in out


def test_on_with_nothing_read_yet_is_a_warning_not_a_failure():
    out = _run("on", "0", "0", "0", "-", "off")
    assert "warn" in out and "first poll" in out and "FAIL=0" in out


def test_on_and_reading():
    out = _run("on", "14", "1203", "0", "3", "set")
    assert "14 sources, 1203 rows, newest read 3 min ago" in out and "set up" in out and "FAIL=0" in out


def test_on_and_stale_fails():
    out = _run("on", "14", "1203", "0", "45", "off")
    assert "FAIL" in out.splitlines()[0] and "45 min ago" in out and "FAIL=1" in out


def test_sources_failing_is_a_warning():
    out = _run("on", "14", "1203", "2", "3", "waiting")
    assert "2 of 14 sources cannot be read" in out and "waiting for Notion's token" in out and "FAIL=0" in out


def _probe():
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("python -c '", text.index("MIRROR_PROBE=")) + len("python -c '")
    return text[start:text.index("' 2>&1)", start)]


@pytest.mark.parametrize("enabled,word", [("true", "on"), ("false", "off"), ("", "off")])
def test_the_probe_reads_read_only_and_never_creates_the_file(tmp_path, enabled, word):
    missing = tmp_path / "none" / "mirror.db"
    env = {**os.environ, "MIRROR_DB_PATH": str(missing), "MIRROR_SYNC_ENABLED": enabled}
    out = subprocess.run(["python3", "-c", _probe()], env=env, capture_output=True, text=True, timeout=20).stdout
    assert out.split() == [word, "0", "0", "0", "-", "off"] and not missing.exists()


def test_the_probe_counts_and_names_the_webhook(tmp_path):
    db = tmp_path / "mirror.db"
    conn = sqlite3.connect(str(db))
    conn.executescript("CREATE TABLE sync_cursors (data_source TEXT, polled_at TEXT, error TEXT NOT NULL DEFAULT '');"
                       "CREATE TABLE rows (page_id TEXT, in_trash INTEGER);"
                       "INSERT INTO sync_cursors VALUES ('a', '2026-11-14T10:00:00.000Z', ''), "
                       "('b', '2026-11-14T10:05:00.000Z', 'not shared');"
                       "INSERT INTO rows VALUES ('p', 0), ('q', 1);")
    conn.commit()
    conn.close()
    (tmp_path / "notion-webhook.json").write_text("{}")
    env = {**os.environ, "MIRROR_DB_PATH": str(db), "MIRROR_SYNC_ENABLED": "true"}
    out = subprocess.run(["python3", "-c", _probe()], env=env, capture_output=True, text=True, timeout=20).stdout.split()
    assert out[:4] == ["on", "2", "1", "1"] and out[4].isdigit() and out[5] == "set"
