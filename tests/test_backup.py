"""Backups for every feature, including the ones that never had any."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tarfile
import time

import pytest

from core.backup import (
    DIRECTORY,
    SQLITE,
    BackupError,
    BackupStore,
    BackupTarget,
    default_directory,
)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "tracker.db"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE scans (id INTEGER PRIMARY KEY, note TEXT)")
    conn.executemany("INSERT INTO scans (note) VALUES (?)", [("6pm check",), ("8pm check",)])
    conn.commit()
    conn.close()
    return str(path)


@pytest.fixture
def digests(tmp_path):
    path = tmp_path / "digests" / "u_abc123"
    path.mkdir(parents=True)
    (path / "2026-09-01.json").write_text(json.dumps({"events": [{"title": "A show"}]}))
    (path / "2026-08-30.json").write_text(json.dumps({"events": []}))
    return str(tmp_path / "digests")


@pytest.fixture
def store(tmp_path, db, digests):
    return BackupStore(
        directory=str(tmp_path / "backups"),
        targets=[
            BackupTarget("tracker", SQLITE, db, keep=3),
            BackupTarget("digests", DIRECTORY, digests, keep=2),
        ],
    )


# ── SQLite ───────────────────────────────────────────────────────────────────


class TestSqlite:
    def test_a_backup_is_a_readable_database_with_the_data_in_it(self, store, tmp_path):
        created = store.create("tracker")
        conn = sqlite3.connect(os.path.join(store.directory, created.name))
        rows = conn.execute("SELECT note FROM scans ORDER BY id").fetchall()
        conn.close()
        assert [r[0] for r in rows] == ["6pm check", "8pm check"]

    def test_a_snapshot_is_taken_while_a_writer_holds_the_database(self, store, db):
        """The reason this uses the online backup API and not a file copy: with
        WAL on, copying while a write is open loses whatever is in the -wal."""
        writer = sqlite3.connect(db)
        writer.execute("INSERT INTO scans (note) VALUES ('mid-flight')")
        writer.commit()
        try:
            created = store.create("tracker")
        finally:
            writer.close()
        conn = sqlite3.connect(os.path.join(store.directory, created.name))
        count = conn.execute("SELECT count(*) FROM scans").fetchone()[0]
        conn.close()
        assert count == 3

    def test_a_corrupt_source_does_not_leave_a_backup_behind(self, tmp_path):
        """A half-written file that looks like a backup is worse than none: it
        is the one that gets restored."""
        broken = tmp_path / "broken.db"
        broken.write_bytes(b"this is not a database")
        store = BackupStore(
            str(tmp_path / "backups"), [BackupTarget("tracker", SQLITE, str(broken))]
        )
        with pytest.raises(Exception):  # noqa: B017 — any refusal will do
            store.create("tracker")
        assert store.list("tracker") == []


    def test_a_snapshot_that_fails_its_check_is_removed(self, tmp_path, monkeypatch):
        """Pages that copy but don't add up: the copy finishes, integrity_check refuses it."""
        path = tmp_path / "hurt.db"
        conn = sqlite3.connect(str(path))
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.execute("CREATE INDEX i ON t (v)")
        conn.executemany("INSERT INTO t (v) VALUES (?)", [("v%d" % i,) for i in range(50)])
        conn.execute("PRAGMA writable_schema = ON")
        conn.execute("UPDATE sqlite_master SET sql = 'CREATE INDEX i ON t (v DESC)' WHERE name = 'i'")
        conn.commit()
        conn.close()
        store = BackupStore(directory=str(tmp_path / "out"), targets=[BackupTarget("hurt", SQLITE, str(path))])
        with pytest.raises(BackupError, match="integrity check"):
            store.create("hurt")
        assert os.listdir(tmp_path / "out") == []

    def test_a_missing_database_is_an_error_not_an_empty_backup(self, tmp_path):
        """review Nov 15 F9: connect() created the file, and the empty database it
        made passed integrity_check: a "verified" backup of nothing, every night."""
        missing = tmp_path / "moved" / "dining.db"
        store = BackupStore(str(tmp_path / "backups"), [BackupTarget("dining", SQLITE, str(missing))])
        with pytest.raises(BackupError, match="no database"):
            store.create("dining")
        assert not missing.exists() and store.list("dining") == []

    def test_a_database_with_no_tables_is_refused(self, tmp_path):
        empty = tmp_path / "empty.db"
        sqlite3.connect(str(empty)).close()
        store = BackupStore(str(tmp_path / "backups"), [BackupTarget("dining", SQLITE, str(empty))])
        with pytest.raises(BackupError, match="no tables"):
            store.create("dining")
        assert store.list("dining") == []


# ── Directories — what city never had ────────────────────────────────────────


class TestDirectory:
    def test_digests_are_archived(self, store):
        created = store.create("digests")
        assert created.name.endswith(".tar.gz")
        with tarfile.open(os.path.join(store.directory, created.name), "r:gz") as archive:
            names = archive.getnames()
        assert any(n.endswith("2026-09-01.json") for n in names)

    def test_the_archive_round_trips(self, store, tmp_path):
        created = store.create("digests")
        out = tmp_path / "restored"
        with tarfile.open(os.path.join(store.directory, created.name), "r:gz") as archive:
            # Python 3.14 filters extracted archives by default and 3.12 warns
            # until told which filter; 3.9 has no such argument.
            if hasattr(tarfile, "data_filter"):
                archive.extractall(str(out), filter="data")
            else:
                archive.extractall(str(out))
        restored = out / "digests" / "u_abc123" / "2026-09-01.json"
        assert json.loads(restored.read_text())["events"][0]["title"] == "A show"

    def test_a_missing_directory_fails_loudly(self, tmp_path):
        store = BackupStore(
            str(tmp_path / "backups"),
            [BackupTarget("digests", DIRECTORY, str(tmp_path / "nope"))],
        )
        with pytest.raises(BackupError, match="not a directory"):
            store.create("digests")


# ── Pruning ──────────────────────────────────────────────────────────────────


class TestPruning:
    def test_prune_keeps_the_newest(self, store):
        for _ in range(5):
            store.create("tracker", keep=99)
        names_before = [f.name for f in store.list("tracker")]
        store.prune("tracker", keep=2)
        names_after = [f.name for f in store.list("tracker")]
        assert names_after == names_before[:2]

    def test_create_prunes_to_the_targets_limit(self, store):
        for _ in range(6):
            store.create("tracker")
        assert len(store.list("tracker")) == 3  # the target's keep

    def test_pruning_is_per_target(self, store):
        """A nightly directory archive must not evict the database snapshots
        just by being more numerous."""
        for _ in range(3):
            store.create("tracker", keep=99)
        for _ in range(6):
            store.create("digests")
        assert len(store.list("tracker")) == 3
        assert len(store.list("digests")) == 2

    def test_keep_zero_prunes_nothing(self, store):
        """Zero means "no limit configured", not "delete everything"."""
        store.create("tracker", keep=99)
        assert store.prune("tracker", keep=0) == []
        assert len(store.list("tracker")) == 1


# ── Name safety ──────────────────────────────────────────────────────────────


class TestResolve:
    @pytest.mark.parametrize(
        "name",
        [
            "",
            "../../etc/passwd",
            "..%2Ftracker-1.db",
            "subdir/tracker-1.db",
            "tracker-1.db/../../x",
            "notes.txt",
            "tracker.txt",
            "digests-1.db",
        ],
    )
    def test_refuses_anything_that_is_not_ours(self, store, name):
        """The name arrives from a URL, so it is treated as hostile."""
        with pytest.raises((ValueError, FileNotFoundError)):
            store.resolve(name)

    def test_resolves_a_real_backup(self, store):
        created = store.create("tracker")
        assert os.path.isfile(store.resolve(created.name))

    def test_a_well_formed_name_that_does_not_exist_is_not_found(self, store):
        with pytest.raises(FileNotFoundError):
            store.resolve("tracker-20260101-000000.db")

    def test_delete_removes_it(self, store):
        created = store.create("tracker")
        store.delete(created.name)
        assert store.list("tracker") == []


# ── Listing and ownership ────────────────────────────────────────────────────


class TestListing:
    def test_targets_do_not_claim_each_others_files(self, store):
        store.create("tracker")
        store.create("digests")
        assert len(store.list("tracker")) == 1
        assert len(store.list("digests")) == 1
        assert len(store.list()) == 2

    def test_unrelated_files_in_the_directory_are_ignored(self, store):
        store.create("tracker")
        os.makedirs(store.directory, exist_ok=True)
        with open(os.path.join(store.directory, "README.txt"), "w") as handle:
            handle.write("not a backup")
        assert [f.name for f in store.list()] == [f.name for f in store.list("tracker")]

    def test_listing_a_missing_directory_is_empty_not_an_error(self, tmp_path):
        store = BackupStore(str(tmp_path / "never-created"), [])
        assert store.list() == []

    def test_names_break_ties_when_mtimes_are_identical(self, store):
        """Ordering normally comes from the mtime, which has sub-second
        precision, so the name tiebreak only engages when two files genuinely
        share a timestamp. Forced here, because otherwise this test passes
        without ever exercising the thing it is named after."""
        names = [store.create("tracker", keep=99).name for _ in range(3)]
        for name in names:
            os.utime(os.path.join(store.directory, name), (1_700_000_000, 1_700_000_000))

        listed = [f.name for f in store.list("tracker")]
        assert sorted(listed) == sorted(names)
        assert listed == sorted(names, reverse=True)

    def test_ordering_is_newest_first(self, store):
        first = store.create("tracker", keep=99).name
        last = store.create("tracker", keep=99).name
        assert [f.name for f in store.list("tracker")][0] == last
        assert [f.name for f in store.list("tracker")][-1] == first


# ── Running everything ───────────────────────────────────────────────────────


class TestCreateAll:
    def test_backs_up_every_target(self, store):
        results = store.create_all()
        assert set(results) == {"tracker", "digests"}
        assert all(r["ok"] for r in results.values())

    def test_one_failure_does_not_stop_the_others(self, tmp_path, db):
        """A job that gives up after the first error is how city's digests
        would stay unprotected because the database had a bad night."""
        store = BackupStore(
            str(tmp_path / "backups"),
            [
                BackupTarget("tracker", SQLITE, db),
                BackupTarget("digests", DIRECTORY, str(tmp_path / "missing")),
            ],
        )
        results = store.create_all()
        assert results["tracker"]["ok"] is True
        assert results["digests"]["ok"] is False
        assert "not a directory" in results["digests"]["message"]

    def test_an_unknown_target_is_refused(self, store):
        with pytest.raises(BackupError, match="no such backup target"):
            store.create("nonexistent")

    def test_an_unknown_kind_is_refused(self, tmp_path):
        store = BackupStore(
            str(tmp_path / "backups"), [BackupTarget("weird", "magnetic-tape", "/tmp")]
        )
        with pytest.raises(BackupError, match="unknown backup kind"):
            store.create("weird")


def test_default_directory_sits_beside_the_database(tmp_path):
    """On the server that is the bind mount, so backups outlive the container."""
    assert default_directory(str(tmp_path / "data" / "tracker.db")) == str(
        tmp_path / "data" / "backups"
    )


class TestASnapshotIsOneFile:
    """`source.backup()` carries the source's journal mode across, and dining,
    kitchen and career all run in WAL. Every snapshot came out marked WAL, so
    SQLite made `-wal` and `-shm` files beside the `.partial` — which `create`
    does not rename and `prune` does not recognize. Two orphans per target per
    night, forever, on a NAS.
    """

    def _wal_source(self, tmp_path, rows=50):
        source = tmp_path / "source.db"
        conn = sqlite3.connect(str(source))
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE roles (id INTEGER PRIMARY KEY, company TEXT)")
        for i in range(rows):
            conn.execute("INSERT INTO roles (company) VALUES (?)", ("C{}".format(i),))
        conn.commit()
        conn.close()
        return source

    def test_backing_up_a_wal_database_leaves_no_sidecars(self, tmp_path):
        source = self._wal_source(tmp_path)
        store = BackupStore(
            directory=str(tmp_path / "backups"),
            targets=[BackupTarget("career", SQLITE, str(source), keep=5)],
        )
        store.create_all()

        left = sorted(p.name for p in (tmp_path / "backups").iterdir())
        assert len(left) == 1, "backup directory holds {}".format(left)
        assert left[0].endswith(".db")

    def test_the_pile_does_not_grow_across_nights(self, tmp_path):
        """The failure was unbounded, not one-off: prune keeps two snapshots
        and would have left six orphans behind them."""
        source = self._wal_source(tmp_path)
        store = BackupStore(
            directory=str(tmp_path / "backups"),
            targets=[BackupTarget("career", SQLITE, str(source), keep=2)],
        )
        for _ in range(4):
            store.create_all()
            time.sleep(1.05)          # stamps are second-granular

        left = sorted(p.name for p in (tmp_path / "backups").iterdir())
        assert len(left) == 2, "backup directory holds {}".format(left)

    def test_the_snapshot_alone_restores_completely(self, tmp_path):
        """The reassuring half, and the reason this was clutter rather than
        data loss: the `.db` was always complete on its own."""
        source = self._wal_source(tmp_path)
        store = BackupStore(
            directory=str(tmp_path / "backups"),
            targets=[BackupTarget("career", SQLITE, str(source), keep=5)],
        )
        store.create_all()

        snapshot = next((tmp_path / "backups").glob("career-*.db"))
        restored = tmp_path / "restored.db"
        shutil.copy(str(snapshot), str(restored))

        conn = sqlite3.connect(str(restored))
        try:
            assert conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 50
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            # Not WAL: that is what makes it one portable file.
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        finally:
            conn.close()


class TestTwoAtOnce:
    """Backups have three doors — the nightly job, "Run now", and
    `POST /api/city/backups` — and none of them knew about the others.

    `_reserve` already walked past a filename that existed, because
    second-granularity stamps collide when someone presses the button twice.
    What it did not do was *claim* the name: two callers in the same second
    both saw the path was free, both returned it, both wrote the same
    `.partial`, and whichever lost the `os.replace` raised FileNotFoundError.
    Measured before the fix: eight concurrent backups, one archive, seven
    errors.
    """

    def test_eight_at_once_each_get_their_own_name(self, store):
        """Asserted on what each caller was *given*, with pruning kept out of it.

        Two earlier versions of this test were wrong in opposite directions.
        The first counted the files left afterwards, which measures the
        retention policy rather than the reservation. The second asserted all
        eight names were distinct while `prune` was still running — and a name
        genuinely can be reused once the file holding it has been pruned away,
        so that failed about one run in three, on the code being correct.

        `keep` high enough that nothing is pruned isolates the one thing this
        is about: two callers must never be handed the same name *at the same
        time*.
        """
        import threading

        errors = []
        names = []

        def go():
            try:
                names.append(store.create("digests", keep=1000).name)
            except Exception as exc:                # noqa: BLE001
                errors.append("{}: {}".format(type(exc).__name__, exc))

        threads = [threading.Thread(target=go) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)

        assert errors == []
        assert len(names) == 8
        assert len(set(names)) == 8, "two callers were handed the same filename"

    def test_no_half_written_file_is_left_behind(self, store, tmp_path):
        """"A half-written file that looks like a backup is worse than no
        backup: it is the one that gets restored." — this module, about a
        different cause."""
        import threading

        threads = [threading.Thread(target=lambda: store.create("digests"))
                   for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)

        leftovers = [f for f in os.listdir(store.directory) if f.endswith(".partial")]
        assert leftovers == []

    def test_every_archive_is_readable(self, store):
        """Eight writers sharing one `.partial` is how a corrupt archive gets
        written. They must not share it."""
        import tarfile
        import threading

        threads = [threading.Thread(target=lambda: store.create("digests"))
                   for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)

        for entry in store.list("digests"):
            with tarfile.open(store.resolve(entry.name)) as archive:
                assert archive.getmembers()
