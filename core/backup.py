"""Backups, for every feature rather than one.

dining had a nightly SQLite snapshot. kitchen had a similar one in JavaScript.
city had none at all — its saved digests and its source-health database have
never been backed up, and the digests are the one thing in that app a person
actually created rather than the app deriving it.

So this generalizes dining's implementation twice over: it takes explicit
configuration rather than reaching into one app's settings, and it can archive a
**directory** as well as snapshot a database, which is what city's digests need.

**SQLite is snapshotted through the online backup API, never copied.** With WAL
enabled — and it is — copying the file while anything holds a write lock gives
you a database missing whatever lives in the ``-wal``, and you find out on the
day you need it. The backup API takes a consistent snapshot of a live database
with no downtime.

**Every backup is verified when it is written.** A file nobody opens until
disaster strikes should be checked on the day it is created, not on that day.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import tarfile
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Dict, List, Optional

log = logging.getLogger(__name__)

SQLITE = "sqlite"
DIRECTORY = "directory"

_SUFFIXES = {SQLITE: ".db", DIRECTORY: ".tar.gz"}


class BackupError(RuntimeError):
    """A backup could not be written, or could not be trusted once written."""


@dataclass(frozen=True)
class BackupTarget:
    """One thing worth protecting.

    `prefix` is what makes several targets able to share a directory: pruning is
    per target, so a nightly digests archive can never evict the database
    snapshots simply by being more numerous.
    """

    name: str
    kind: str
    source: str
    keep: int = 14
    # Writes this target's copy itself, (source, destination), when a whole snapshot
    # would hold something a backup must not (core/records.py).
    write: Optional[Callable[[str, str], None]] = None

    @property
    def prefix(self) -> str:
        return "{}-".format(self.name)

    @property
    def suffix(self) -> str:
        try:
            return _SUFFIXES[self.kind]
        except KeyError:
            raise BackupError("unknown backup kind: {!r}".format(self.kind))

    def owns(self, filename: str) -> bool:
        return filename.startswith(self.prefix) and filename.endswith(self.suffix)


@dataclass
class BackupFile:
    name: str
    size_bytes: int
    created_at: datetime
    target: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "size_bytes": self.size_bytes,
            "created_at": self.created_at,
        }


# Taken while a filename is claimed, so "is this name free" and "it is mine
# now" are one step. See `_reserve`.
_reserve_lock = threading.Lock()

# Names handed out and not yet finished with, in this process.
#
# The filesystem alone cannot answer this. A reservation marks its name by
# creating `<name>.partial`, and `os.replace` *consumes* that file when the
# write finishes — so there is an instant where the final does not exist yet
# and the partial no longer does. A second caller checking the final, being
# overtaken by the first caller's replace, and then creating the partial lands
# exactly in it: both O_EXCL calls succeed, both get the same name, and the
# second archive silently overwrites the first. Both report success.
#
# One process holds all three doors into this — the nightly job, "Run now" and
# the HTTP endpoint — because the image runs a single uvicorn worker on
# purpose. So an in-process set is enough, and O_EXCL stays as the backstop
# for anything outside it.
_in_flight: set = set()


class BackupStore:
    """A directory of backups, and the targets written into it."""

    def __init__(self, directory: str, targets: Optional[List[BackupTarget]] = None) -> None:
        self.directory = directory
        self.targets: Dict[str, BackupTarget] = {t.name: t for t in (targets or [])}

    # ── Targets ──────────────────────────────────────────────────────────────

    def add(self, target: BackupTarget) -> None:
        self.targets[target.name] = target

    def target_for(self, filename: str) -> Optional[BackupTarget]:
        for target in self.targets.values():
            if target.owns(filename):
                return target
        return None

    def is_backup_file(self, filename: str) -> bool:
        return self.target_for(filename) is not None

    # ── Listing ──────────────────────────────────────────────────────────────

    def list(self, target: Optional[str] = None) -> List[BackupFile]:
        """Newest first. Name is the tiebreak, because two backups written in
        the same second share an mtime and `prune` needs a stable idea of which
        one is newer."""
        if not os.path.isdir(self.directory):
            return []

        files: List[BackupFile] = []
        for name in os.listdir(self.directory):
            owner = self.target_for(name)
            if owner is None or (target is not None and owner.name != target):
                continue
            full = os.path.join(self.directory, name)
            try:
                if not os.path.isfile(full):
                    continue
                stat = os.stat(full)
            except FileNotFoundError:
                # Deleted between the directory scan and the stat. Another
                # caller's `prune` does exactly this, and a listing that raises
                # because a file it is *about* to report as old has already
                # gone is complaining that it got what it wanted. Skipped, not
                # an error — `prune` calls this, so the alternative was a
                # backup that had been written perfectly well reporting
                # FileNotFoundError on the way out.
                continue
            files.append(
                BackupFile(
                    name=name,
                    size_bytes=stat.st_size,
                    created_at=datetime.fromtimestamp(stat.st_mtime),
                    target=owner.name,
                )
            )
        files.sort(key=lambda f: (f.created_at, f.name), reverse=True)
        return files

    def resolve(self, name: str) -> str:
        """Path for a backup file, refusing anything that is not one of ours.

        The name reaches this from a URL, so it is treated as hostile: no
        separators, no traversal, and the resolved path has to land inside the
        directory. Checked after `abspath`, because that is what actually
        collapses a `..` rather than trusting the string not to contain one.
        """
        if not name or "/" in name or "\\" in name or name != os.path.basename(name):
            raise ValueError("Not a valid backup name: {!r}".format(name))
        if not self.is_backup_file(name):
            raise ValueError("Not a backup file: {!r}".format(name))

        directory = os.path.abspath(self.directory)
        full = os.path.abspath(os.path.join(directory, name))
        if os.path.dirname(full) != directory:
            raise ValueError("Not a valid backup name: {!r}".format(name))
        if not os.path.isfile(full):
            raise FileNotFoundError(name)
        return full

    def delete(self, name: str) -> None:
        os.unlink(self.resolve(name))

    # ── Writing ──────────────────────────────────────────────────────────────

    def _reserve(self, target: BackupTarget) -> str:
        """A free filename, claimed rather than merely observed to be free.

        Second-granularity stamps collide when someone presses "Back up now"
        twice, and this already walked past a name that existed. What it did
        not do was *take* the name: two callers in the same second both saw the
        path was free, both returned it, both wrote the same `.partial`, and
        the one that lost the `os.replace` raised FileNotFoundError. Eight
        concurrent backups produced one archive and seven errors.

        Now the `.partial` is created with O_EXCL while holding the lock, so
        claiming a name and finding it free are the same step. O_EXCL rather
        than the lock alone because the lock is per-process and the file is
        not — a second container pointed at the same volume would still be
        refused.
        """
        os.makedirs(self.directory, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        counter = 1
        with _reserve_lock:
            while True:
                suffix = "" if counter == 1 else "-{}".format(counter)
                path = os.path.join(
                    self.directory,
                    "{}{}{}{}".format(target.prefix, stamp, suffix, target.suffix),
                )
                if path not in _in_flight and not os.path.exists(path):
                    try:
                        handle = os.open(
                            path + ".partial",
                            os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    except FileExistsError:
                        pass                      # someone else is mid-write
                    else:
                        os.close(handle)
                        _in_flight.add(path)
                        return path
                counter += 1

    def create(self, target_name: str, keep: Optional[int] = None) -> BackupFile:
        target = self.targets.get(target_name)
        if target is None:
            raise BackupError("no such backup target: {!r}".format(target_name))

        final_path = self._reserve(target)
        tmp_path = final_path + ".partial"

        try:
            return self._write(target, final_path, tmp_path, keep)
        finally:
            # Held from the moment the name was handed out until the write is
            # over, however it ends. The `.partial` cannot do this job: the
            # successful path *consumes* it.
            with _reserve_lock:
                _in_flight.discard(final_path)

    def _write(self, target: BackupTarget, final_path: str, tmp_path: str,
               keep: Optional[int]) -> BackupFile:
        try:
            if target.kind == SQLITE:
                if target.write:
                    self._chosen_sqlite(target.write, target.source, tmp_path)
                else:
                    self._snapshot_sqlite(target.source, tmp_path)
            elif target.kind == DIRECTORY:
                self._archive_directory(target.source, tmp_path)
            else:
                raise BackupError("unknown backup kind: {!r}".format(target.kind))
        except Exception:
            # A half-written file that looks like a backup is worse than no
            # backup: it is the one that gets restored.
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise

        # Any sidecar the temporary file acquired goes with it. `os.replace`
        # moves only the file it is given, and anything left under the
        # `.partial` name is invisible to `prune`, which recognizes backups by
        # their own naming.
        for suffix in ("-wal", "-shm", "-journal"):
            stray = tmp_path + suffix
            if os.path.exists(stray):
                try:
                    os.unlink(stray)
                except OSError:
                    pass

        # Measured before the move, not after. `prune` runs below and another
        # caller's prune can delete this file between the replace and the stat
        # — which it did, raising FileNotFoundError for a backup that had been
        # written perfectly well. The bytes are the same either side of a
        # rename, so there is nothing to learn from asking afterwards.
        stat = os.stat(tmp_path)
        os.replace(tmp_path, final_path)
        log.info("wrote backup %s (%s bytes)", os.path.basename(final_path), stat.st_size)

        self.prune(target.name, keep if keep is not None else target.keep)

        return BackupFile(
            name=os.path.basename(final_path),
            size_bytes=stat.st_size,
            created_at=datetime.fromtimestamp(stat.st_mtime),
            target=target.name,
        )

    @staticmethod
    def _snapshot_sqlite(source_path: str, destination_path: str) -> None:
        """A snapshot is one file, deliberately.

        `source.backup()` carries the source's journal mode across, and dining,
        kitchen and career all run in WAL. That left every snapshot marked WAL,
        so SQLite created `<name>.partial-wal` and `<name>.partial-shm` beside
        it — and `create` renames only the `.partial`, while `prune` only ever
        removes files it recognizes as backups. Two orphans per target per
        night, accumulating in the backup directory forever.

        The data was never at risk: the snapshot's own `.db` restores complete
        and passes `integrity_check` on its own. But a backup that is secretly
        three files is a bad artifact to hand someone in a hurry, and an
        unbounded pile of `-shm` files is a bad thing to keep on a NAS.

        DELETE mode checkpoints the WAL into the main file and removes the
        sidecars, which is what makes the result a single portable file.
        """
        # Read-only, so a missing source is an error, not a new empty database:
        # `connect` creates the file, and an empty database passes integrity_check,
        # so a wrong path wrote a "verified" empty backup every night (review
        # Nov 15, core F9). And a snapshot with no tables at all is refused.
        if not os.path.isfile(source_path):
            raise BackupError("no database at {!r}".format(source_path))
        from urllib.parse import quote

        try:
            source = sqlite3.connect("file:{}?mode=ro".format(quote(os.path.abspath(source_path))), uri=True)
        except sqlite3.Error as exc:
            raise BackupError("could not open {!r}: {}".format(source_path, exc))
        try:
            destination = sqlite3.connect(destination_path)
            try:
                source.backup(destination)
                result = destination.execute("PRAGMA integrity_check").fetchone()
                if not result or result[0] != "ok":
                    raise BackupError("backup failed integrity check: {}".format(result))
                tables = destination.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
                if not tables:
                    raise BackupError("{!r} holds no tables: not backed up".format(source_path))
                destination.execute("PRAGMA journal_mode = DELETE")
            finally:
                destination.close()
        finally:
            source.close()

    @staticmethod
    def _chosen_sqlite(write: Callable[[str, str], None], source_path: str, destination_path: str) -> None:
        """A database's own copy of itself, held to what a snapshot is: a source that
        exists, tables, and a file that checks out."""
        if not os.path.isfile(source_path):
            raise BackupError("no database at {!r}".format(source_path))
        try:
            write(source_path, destination_path)
            conn = sqlite3.connect(destination_path)
            try:
                result = conn.execute("PRAGMA integrity_check").fetchone()
                tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise BackupError("could not copy {!r}: {}".format(source_path, exc))
        if not result or result[0] != "ok":
            raise BackupError("backup failed integrity check: {}".format(result))
        if not tables:
            raise BackupError("{!r} holds no tables: not backed up".format(source_path))

    @staticmethod
    def _archive_directory(source_path: str, destination_path: str) -> None:
        """Tar a directory, then read the archive back to prove it opens.

        city's digests are plain JSON files on disk, so there is no equivalent
        of `PRAGMA integrity_check` — reading the member list back is the
        cheapest thing that would actually catch a truncated write.
        """
        if not os.path.isdir(source_path):
            raise BackupError("not a directory: {!r}".format(source_path))

        with tarfile.open(destination_path, "w:gz") as archive:
            archive.add(source_path, arcname=os.path.basename(source_path.rstrip("/")) or "data")

        with tarfile.open(destination_path, "r:gz") as archive:
            if archive.getmembers() is None:
                raise BackupError("archive verification failed: {}".format(destination_path))

    def prune(self, target_name: str, keep: int) -> List[str]:
        """Delete all but the newest `keep` backups *of one target*.

        Per target on purpose: a nightly directory archive must not be able to
        evict the database snapshots just by being more numerous. Nothing goes
        while the newest has lost rows the others still have.
        """
        if keep <= 0:
            return []
        removed: List[str] = []
        old = self.list(target_name)[keep:]
        if old and self._lost(target_name):
            return removed
        for backup in old:
            try:
                os.unlink(os.path.join(self.directory, backup.name))
                removed.append(backup.name)
            except OSError as exc:
                log.warning("could not remove old backup %s: %s", backup.name, exc)
        if removed:
            log.info("pruned %s old %s backup(s)", len(removed), target_name)
        return removed

    def _lost(self, target_name: str) -> bool:
        """The newest copy lost rows the older ones have: those are the good ones (core/backup_loss.py)."""
        from core import backup_loss

        lost = backup_loss.lost(self.directory, target_name)
        if lost:
            log.warning("kept every old %s backup, since the newest has lost rows: %s", target_name, "; ".join(lost))
        return bool(lost)

    def create_all(self) -> Dict[str, dict]:
        """Back up every target. One failure never stops the rest.

        A scheduled job that gives up after the first error is how city's
        digests would keep going unprotected because the database snapshot had
        a bad night.
        """
        results: Dict[str, dict] = {}
        for name in self.targets:
            try:
                created = self.create(name)
                results[name] = {
                    "ok": True,
                    "name": created.name,
                    "size_bytes": created.size_bytes,
                    "created_at": created.created_at,
                    "message": "Backed up to {}".format(created.name),
                }
            except Exception as exc:
                log.exception("backup failed for target %s", name)
                results[name] = {
                    "ok": False,
                    "name": None,
                    "message": "Backup failed: {}".format(exc),
                }
        return results


def default_directory(db_path: str) -> str:
    """A sibling of the database file, which on the server is the bind mount —
    so backups survive the container that wrote them."""
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
