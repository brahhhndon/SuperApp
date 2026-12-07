"""boot() migrates the database it is pointed at, not only the first one in the process (Nov 19).

It kept one flag, so a second app start in one test process, pointed at its own file, found no tables;
money's boot() had the same flag (apps/money/tests/test_review_fixes.py)."""

from __future__ import annotations

import sqlite3

from apps.trip import db as trip_db


def test_boot_migrates_each_database_it_is_pointed_at(tmp_path, monkeypatch):
    first, second = tmp_path / "first.db", tmp_path / "second.db"
    monkeypatch.setattr(trip_db, "_booted", False)
    monkeypatch.setattr(trip_db, "DB_PATH", str(first))
    trip_db.boot()
    monkeypatch.setattr(trip_db, "DB_PATH", str(second))
    trip_db.boot()
    tables = {r[0] for r in sqlite3.connect(str(second)).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"trips", "pages", "syncs"} <= tables
