"""A database that lost its rows, or was made again empty, is caught before its good copies go
(core/backup_loss.py): the nightly check, the off-site set, the drill and pruning all ask it."""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime, timedelta

import pytest

from core import backup_loss, offsite, restore_drill, shared_stores, sync_notes
from core.backup import SQLITE, BackupStore, BackupTarget
from fake_s3 import FakeS3  # tests/fake_s3.py
from server import capture

NOW = datetime(2026, 12, 25, 4, 52)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    for setting, _ in restore_drill.LIVE.values():
        monkeypatch.setenv(setting, str(tmp_path / "absent" / setting))
    monkeypatch.delenv("BACKUP_CHECK_IGNORE", raising=False)
    monkeypatch.delenv("BACKUP_MAX_AGE_HOURS", raising=False)
    path = tmp_path / "backups"
    path.mkdir()
    monkeypatch.setenv("BACKUP_DIR", str(path))
    return path


def fill(path, tables, began=None):
    conn = sqlite3.connect(str(path))
    for table, rows in tables.items():
        conn.execute("CREATE TABLE {} (id INTEGER PRIMARY KEY)".format(table))
        conn.executemany("INSERT INTO {} VALUES (?)".format(table), [(i,) for i in range(rows)])
    if began:
        conn.execute("CREATE TABLE schema_migrations (name TEXT, applied_at TEXT)")
        conn.execute("INSERT INTO schema_migrations VALUES ('001.sql', ?)", (began,))
    conn.commit()
    conn.close()


def night(folder, days_ago, tables, began=None, target="money"):
    at = NOW - timedelta(days=days_ago, minutes=30)
    path = folder / "{}-{}.db".format(target, at.strftime("%Y%m%d-%H%M%S"))
    fill(path, tables, began)
    return path.name


def test_an_ordinary_run_of_nights_has_lost_nothing(folder):
    for ago, rows in ((3, 100), (2, 104), (1, 90), (0, 96)):
        night(folder, ago, {"tx": rows}, began="2026-09-01 10:00:00")
    assert backup_loss.lost(str(folder), "money") == []
    assert offsite.run_backup_check(now=NOW).startswith("1 targets fresh")


@pytest.mark.parametrize("rows", [0, 49])
def test_a_table_that_lost_over_half_its_rows_fails_the_check(folder, rows):
    night(folder, 1, {"tx": 100})
    night(folder, 0, {"tx": rows})
    with pytest.raises(offsite.BackupCheckFailed, match=r"money: lost rows: tx has {} rows, 100 in ".format(rows)):
        offsite.run_backup_check(now=NOW)


def test_it_still_fails_when_last_night_was_empty_too(folder):
    """Compared only with the night before, a lost database passes from its second night on."""
    good = night(folder, 5, {"tx": 100})
    for ago in (4, 3, 2, 1, 0):
        night(folder, ago, {"tx": 0})
    assert good in backup_loss.lost(str(folder), "money")[0]


def test_a_database_made_anew_is_caught_however_few_rows_it_had(folder):
    night(folder, 1, {"tx": 3}, began="2026-09-01 10:00:00")
    night(folder, 0, {"tx": 3}, began="2026-12-24 22:00:00")
    assert "made anew on 2026-12-24" in backup_loss.lost(str(folder), "money")[0]


def test_what_shrinks_in_an_ordinary_week_is_no_loss(folder):
    night(folder, 1, {"small": 19, "once": 200, "dropped": 50, "tx": 30})
    night(folder, 0, {"small": 0, "once": 0, "tx": 30})
    assert backup_loss.lost(str(folder), "money") == []


def fill_kinds(path, table, column, rows):
    """`table` with `rows[value]` rows of each value in `column`."""
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE {} (id INTEGER PRIMARY KEY, {} TEXT)".format(table, column))
    for value, count in rows.items():
        conn.executemany("INSERT INTO {} ({}) VALUES (?)".format(table, column), [(value,)] * count)
    conn.commit()
    conn.close()


CLEARED = [("recipes", "shopping_items", "source", {"plan": 32}, {"plan": 9}),
           ("trip", "calendar_events", "trip_id", {"a": 40}, {}),
           ("trip", "findings", "kind", {"event": 30, "hours": 25}, {"event": 2, "hours": 25}),
           ("capture", "captures", "status", {"draft": 14, "saved": 10, "discarded": 8, "kept": 3}, {"kept": 3}),
           ("sync-notes", "notes", "level", {"fyi": 24}, {"fyi": 1})]


@pytest.mark.parametrize("target,table,column,before,after", CLEARED, ids=[c[1] for c in CLEARED])
def test_what_the_app_clears_itself_is_no_loss(folder, tmp_path, monkeypatch, target, table, column, before, after):
    """A big week's shopping list and then a small one; the trip calendar switched off; old captures let go."""
    fill_kinds(folder / "{}-20261224-042200.db".format(target), table, column, before)
    fill_kinds(folder / "{}-20261225-042200.db".format(target), table, column, after)
    assert backup_loss.lost(str(folder), target) == []
    assert offsite.run_backup_check(now=NOW).startswith("1 targets fresh")
    # Nor in the Sunday drill, whichever side was cleared.
    for live, name in ((before, "before.db"), (after, "after.db")):
        fill_kinds(tmp_path / name, table, column, live)
        monkeypatch.setattr(restore_drill, "live_path",
                            lambda t, at=str(tmp_path / name): at if t == target else None)
        assert drill(tmp_path) == []


@pytest.mark.parametrize("target,table,column,before,after,says", [
    ("capture", "captures", "status", {"kept": 30, "draft": 5}, {"kept": 2, "draft": 40}, "captures (status = 'kept')"),
    ("trip", "findings", "kind", {"hours": 30, "event": 5}, {"hours": 2, "event": 40}, "findings (kind <> 'event')"),
    # Career's notes are the owner's own words; only the sync's notes run out.
    ("career", "notes", "body", {"a": 30}, {"a": 2}, "notes")])
def test_what_should_last_is_still_missed(folder, target, table, column, before, after, says):
    fill_kinds(folder / "{}-20261224-042200.db".format(target), table, column, before)
    fill_kinds(folder / "{}-20261225-042200.db".format(target), table, column, after)
    assert backup_loss.lost(str(folder), target) == [
        "{} has 2 rows, 30 in {}-20261224-042200.db".format(says, target)]


@pytest.mark.parametrize("target,table,column,before,after", [
    ("capture", "captures", "status", {"kept": 15, "draft": 25}, {}),
    ("capture", "captures", "status", {"kept": 15, "draft": 25}, {"kept": 2, "draft": 1}),    # used again since
    ("capture", "captures", "status", {"kept": 1, "saved": 19}, {}),
    ("trip", "findings", "kind", {"hours": 10, "event": 15}, {}),
    # The filter itself no longer fits the table: judged whole, not passed over.
    ("capture", "captures", "state", {"kept": 15, "draft": 25}, {})])
def test_a_few_rows_that_should_last_are_missed_when_the_table_goes_with_them(
        folder, tmp_path, monkeypatch, target, table, column, before, after):
    fill_kinds(folder / "{}-20261224-042200.db".format(target), table, column, before)
    fill_kinds(tmp_path / "live.db", table, column, after)
    monkeypatch.setattr(restore_drill, "live_path", lambda t: str(tmp_path / "live.db") if t == target else None)
    assert any(table in p for p in drill(tmp_path)), "the drill, with the live file the empty one"
    fill_kinds(folder / "{}-20261225-042200.db".format(target), table, column, after)
    assert table in "".join(backup_loss.lost(str(folder), target))


def test_a_kept_note_let_go_by_hand_is_no_loss(folder):
    fill_kinds(folder / "capture-20261224-042200.db", "captures", "status", {"kept": 3, "draft": 25})
    fill_kinds(folder / "capture-20261225-042200.db", "captures", "status", {"kept": 1, "draft": 25})
    assert backup_loss.lost(str(folder), "capture") == []


@pytest.mark.parametrize("target,table", [("recipes", "shopping_items"), ("trip", "calendar_events")])
def test_an_exempt_table_does_not_hide_a_database_made_anew(folder, target, table):
    night(folder, 1, {table: 30}, began="2026-09-01 10:00:00", target=target)
    night(folder, 0, {table: 0}, began="2026-12-24 22:00:00", target=target)
    assert "made anew on 2026-12-24" in backup_loss.lost(str(folder), target)[0]


@pytest.mark.parametrize("target", ["capture", "sync-notes"])
def test_a_store_with_no_migrations_made_anew_is_caught(folder, tmp_path, monkeypatch, target):
    """Only drafts, or a sync's notes: rows that may all go, so only the file's own date can tell."""
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    module = capture if target == "capture" else sync_notes

    def copy(day):
        module._connect().close()
        made = folder / shared_stores.store().create(target).name
        made.rename(folder / "{}-202612{}-042200.db".format(target, day))

    clock = [1_790_000_000]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    copy(23)
    clock[0] += 86_400
    copy(24)
    assert backup_loss.lost(str(folder), target) == [], "the same file, opened again"
    os.unlink(module.path())
    copy(25)
    assert "made anew on" in backup_loss.lost(str(folder), target)[0]


@pytest.fixture(params=["capture", "sync-notes"])
def small_store(request, folder, tmp_path, monkeypatch):
    """(its module, `copy(day)`: open it as the app does that day, then back it up)."""
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    module = capture if request.param == "capture" else sync_notes

    def copy(day, opened=True):
        monkeypatch.setattr(time, "time", lambda: 1_790_000_000 + day * 86_400)
        if opened:
            module._connect().close()
        made = folder / shared_stores.store().create(request.param).name
        return made.rename(folder / "{}-202612{}-042200.db".format(request.param, day))

    return request.param, module, copy


def before_stamps(module):
    """The file as the code before `stamp` made it, with five rows."""
    module._connect().close()
    with sqlite3.connect(module.path()) as conn:
        conn.execute("PRAGMA user_version = 0")
        if module is capture:
            conn.executemany("INSERT INTO captures (id, at, source, text, status, filed) "
                             "VALUES (?, '2026-12-20', 'text', 'x', 'kept', '{}')", [(str(i),) for i in range(5)])
        else:
            conn.executemany("INSERT INTO notes (key, section, level, title, at) "
                             "VALUES (?, 'dining', 'fyi', 'x', '2026-12-20')", [(str(i),) for i in range(5)])
    conn.close()


def test_restoring_a_copy_from_before_stamps_is_no_new_database(folder, small_store):
    target, module, copy = small_store
    before_stamps(module)
    old = copy(22, opened=False).read_bytes()          # by the code before stamps
    copy(23)
    with open(module.path(), "wb") as live:
        live.write(old)
    copy(24)
    assert backup_loss.lost(str(folder), target) == []


def test_a_small_file_lost_before_its_first_start_with_stamps_is_caught(folder, small_store):
    target, module, copy = small_store
    before_stamps(module)
    copy(23, opened=False)
    os.unlink(module.path())
    copy(24)
    assert "made anew on" in "".join(backup_loss.lost(str(folder), target))


def test_a_store_that_gains_migrations_is_not_made_anew(folder, small_store):
    target, module, copy = small_store
    before_stamps(module)
    copy(23, opened=False)
    with sqlite3.connect(module.path()) as conn:
        conn.execute("CREATE TABLE schema_migrations (name TEXT, applied_at TEXT)")
        conn.execute("INSERT INTO schema_migrations VALUES ('001.sql', '2026-12-24 10:00:00')")
    conn.close()
    copy(24)
    assert backup_loss.lost(str(folder), target) == []
    os.unlink(module.path())
    copy(25)
    assert "made anew on" in "".join(backup_loss.lost(str(folder), target)), "still caught by its stamp"


def test_accepting_a_loss_stops_it_and_a_later_one_is_caught(folder, capsys):
    night(folder, 2, {"tx": 100})
    night(folder, 1, {"tx": 40})
    assert offsite.main(["accept", "money"]) == 0
    assert backup_loss.lost(str(folder), "money") == []
    night(folder, 0, {"tx": 5})
    assert "5 rows, 40 in" in backup_loss.lost(str(folder), "money")[0]
    assert offsite.main(["accept", "nothing"]) == 1
    assert "no backup of 'nothing'" in capsys.readouterr().out


def store(folder, live, keep=2):
    return BackupStore(directory=str(folder), targets=[BackupTarget("money", SQLITE, str(live), keep=keep)])


def test_nothing_is_pruned_while_the_newest_has_lost_rows(folder, tmp_path):
    good = [night(folder, ago, {"tx": 100}) for ago in (4, 3, 2)]
    live = tmp_path / "money.db"
    fill(live, {"tx": 0})
    for _ in range(3):
        store(folder, live).create("money")
    kept = os.listdir(folder)
    assert set(good) <= set(kept) and len(kept) == 6
    backup_loss.accept(str(folder), "money")
    store(folder, live).create("money")
    assert len([n for n in os.listdir(folder) if n.endswith(".db")]) == 2, "accepted, so the old ones go again"


def _r2(monkeypatch, tmp_path):
    for name, value in {"R2_ACCESS_KEY_ID": "AKIDTEST", "R2_SECRET_ACCESS_KEY": "s", "R2_BUCKET": "backups",
                        "R2_ENDPOINT": "https://acct.r2.cloudflarestorage.com",
                        "BACKUP_ENCRYPTION_KEY": "correct-horse-battery-staple"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("OFFSITE_BACKUP_ENABLED", raising=False)
    env = tmp_path / "host.env"
    env.write_text("A=1\n")
    monkeypatch.setenv("HOST_ENV_PATH", str(env))
    config = offsite.Config.from_env()
    return config, offsite.R2Client(config.endpoint, "backups", "AKIDTEST", "s", http=FakeS3())


def _say(monkeypatch, tmp_path, folder, case):
    """One way tonight falls short of a whole set; returns what the failure says."""
    if case == "lost rows":
        night(folder, 0, {"tx": 0})
        return "money: lost rows"
    if case == "stale":
        night(folder, 2, {"plans": 5}, target="trip")
        return "trip: newest good backup is"
    fill(tmp_path / "career.db", {"roles": 3})
    monkeypatch.setenv("CAREER_DB_PATH", str(tmp_path / "career.db"))
    return "career: no backup at all"


@pytest.mark.parametrize("case", ["lost rows", "stale", "missing"])
def test_a_short_set_is_sent_but_is_not_the_one_to_restore(monkeypatch, tmp_path, folder, case):
    config, client = _r2(monkeypatch, tmp_path)
    night(folder, 1, {"tx": 100})
    offsite.run_offsite_job(config, client, now=NOW - timedelta(days=1))
    good = offsite.latest_set(client, config.prefix)
    if case != "lost rows":
        night(folder, 0, {"tx": 100})
    says = _say(monkeypatch, tmp_path, folder, case)
    with pytest.raises(offsite.OffsiteIncomplete, match=says):
        offsite.run_offsite_job(config, client, now=NOW)
    assert "super-app/daily/2026-12-25/manifest.json" in client.list("super-app/daily/"), "sent all the same"
    assert offsite.latest_set(client, config.prefix) == good


def test_a_new_month_gets_no_copy_from_a_short_night(monkeypatch, tmp_path, folder):
    config, client = _r2(monkeypatch, tmp_path)
    night(folder, 1, {"tx": 100})
    night(folder, 0, {"tx": 0})
    with pytest.raises(offsite.OffsiteIncomplete):
        offsite.run_offsite_job(config, client, now=NOW)
    assert client.list("super-app/monthly/") == []


# ── The Sunday drill ─────────────────────────────────────────────────────────


def drill(tmp_path):
    return restore_drill.run_drill(source="local", scratch_root=str(tmp_path / "drill"))["problems"]


def test_the_drill_reports_live_data_no_set_holds(monkeypatch, tmp_path, folder):
    night(folder, 0, {"tx": 5})
    fill(tmp_path / "career.db", {"roles": 3})
    monkeypatch.setenv("CAREER_DB_PATH", str(tmp_path / "career.db"))
    fill(tmp_path / "trip.db", {"plans": 0}, began="2026-12-01")      # made, never used
    monkeypatch.setenv("TRIP_DB_PATH", str(tmp_path / "trip.db"))
    assert [p.split(",")[0] for p in drill(tmp_path)] == ["career: not in the set"]
    monkeypatch.setenv("BACKUP_CHECK_IGNORE", "career")
    assert drill(tmp_path) == []


def test_the_drill_reports_a_live_database_that_is_the_empty_one(monkeypatch, tmp_path, folder):
    night(folder, 0, {"tx": 100})
    fill(tmp_path / "money.db", {"tx": 0})
    monkeypatch.setenv("MONEY_DB_PATH", str(tmp_path / "money.db"))
    assert drill(tmp_path) == ["money: tx: only 0 rows live, 100 in the backup"]
