"""The app's own records (core/records.py), and what a backup of them may hold."""
from __future__ import annotations

import pathlib
import shutil
import sqlite3

import pytest

from core import ai_log, records, shared_stores, vitals

WORDS = ("an email with note 7781", "the reply with note 7782", "sealed-token", "body text 7783")


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    return tmp_path


def _fill():
    vitals.record([{"name": "LCP", "value": 1200, "route": "/today", "device": "phone"}])
    ai_log.record("mail", "claude-haiku-5-5", WORDS[0], WORDS[1], 900, "ok", tokens_out=100_000)
    conn = records.connect()
    conn.execute("INSERT INTO mail_account (id, sealed, email, scopes, state, error, connected_at, refreshed_at) "
                 "VALUES ('g', ?, 'a@b.example', '', 'connected', '', '', '')", (WORDS[2].encode(),))
    columns = {r[1]: r for r in conn.execute("PRAGMA table_info(mail_messages)")}
    needed = {name: WORDS[3] if (r[2] or "").upper() == "TEXT" else 0 for name, r in columns.items() if r[3] or r[5]}
    text = next(name for name in columns if name == "raw")
    needed[text] = WORDS[3]
    conn.execute("INSERT INTO mail_messages ({}) VALUES ({})".format(", ".join(needed), ", ".join("?" * len(needed))),
                 list(needed.values()))
    conn.commit()
    conn.close()


def _backup(tmp_path) -> pathlib.Path:
    assert shared_stores.run_backup_job() == "backed up: mirror"
    [copy] = (tmp_path / "backups").glob("mirror-*.db")
    return copy


def test_a_backup_holds_the_costs_and_speeds_and_no_word_of_a_prompt_or_the_mail(db):
    _fill()
    live = (db / "mirror.db").read_bytes()
    assert all(w.encode() in live for w in WORDS), "the search below would find nothing either way"
    copy = _backup(db)
    raw = copy.read_bytes()
    assert not [w for w in WORDS if w.encode() in raw]
    conn = sqlite3.connect(copy)
    assert conn.execute("SELECT count(*) FROM vitals").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM mail_account").fetchone()[0] == 0
    assert conn.execute("SELECT feature, tokens_out, prompt, response FROM ai_log").fetchall() == [("mail", 100_000, "", "")]
    conn.close()


def test_a_backup_put_back_is_the_app_as_it_was(db):
    _fill()
    spent, speeds = ai_log.spent_today(), vitals.summary()["metrics"]
    copy = _backup(db)
    shutil.copy(copy, db / "mirror.db")
    records._migrated.clear()
    assert ai_log.spent_today() == spent > 0 and vitals.summary()["metrics"] == speeds
    ai_log.record("capture", "m", "p", "r", 1, "ok")
    assert [r["feature"] for r in ai_log.recent()] and len(ai_log.recent()) == 2


def test_a_backup_leaves_the_live_file_alone(db):
    _fill()
    before = (db / "mirror.db").read_bytes()
    _backup(db)
    assert (db / "mirror.db").read_bytes() == before


def test_the_file_is_migrated_again_when_it_was_replaced(db):
    records.connect().close()
    (db / "mirror.db").unlink()
    conn = records.connect()
    assert conn.execute("SELECT count(*) FROM ai_log").fetchone()[0] == 0
    conn.close()


def test_the_checks_find_nothing_lost_when_the_mail_is_full_and_old_calls_run_out(db):
    """The backup has no mail and the log drops calls by age: neither is a loss, every Sunday."""
    from core import backup_loss, restore_drill

    _fill()
    conn = records.connect()
    conn.executemany("INSERT INTO mail_messages (message_id, raw) VALUES (?, ?)", [(str(n), WORDS[3]) for n in range(50)])
    conn.commit()
    conn.close()
    copy = _backup(db)
    drill = restore_drill.check_sqlite(str(copy), str(db / "mirror.db"))
    assert drill["problems"] == [] and drill["compared"]["mail_messages"] == [0, 51]
    began = "2026-10-01"

    def facts(name, rows, made):
        return backup_loss.Facts(name, backup_loss.Counts(rows, rows), made, stamped=0)

    many = facts("older", {"ai_log": 3000, "vitals": 400}, began)
    assert backup_loss.compare(facts("newest", {"ai_log": 900, "vitals": 30}, began), [many]) == []
    assert backup_loss.compare(facts("newest", {"ai_log": 0, "vitals": 0}, "2026-12-01"), [many]), \
        "a file made anew is still caught"
