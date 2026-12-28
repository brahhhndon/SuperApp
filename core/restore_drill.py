"""The weekly restore drill: prove the newest backups restore, not just exist.

`core/backup.py` checks each file the moment it is written. Nothing ever
opened one again, and a backup nobody has restored is a hope. This does,
every Sunday at 07:30 (after the host's Appdata Backup has brought the
container back), and by hand with ``scripts/restore-drill.sh``:

  1. Take the newest set: from R2 when off-site backup is configured (download,
     check each object's SHA-256 against the manifest, decrypt — which also
     proves the key in `.env` opens what was uploaded), otherwise the newest
     local backup of each target, copied.
  2. Into a 0700 scratch directory under ``/data/.restore-drill`` (never the
     container's shared /tmp), always removed afterwards; anything a killed
     run left there is removed by the next.
  3. Open each SQLite file read-only: `PRAGMA integrity_check`, then a row count
     per table, compared with the live database. A table that has lost more
     than half its rows, on either side, is a problem; a little drift is a
     night's edits and is only reported. So is a live database with rows that
     the set does not hold at all.
  4. Read every member of the digests tarball back and compare the file count;
     count the keys in the restored `.env` (names counted, never read out).

No model, no network beyond R2, and nothing live is written: live databases
are opened with ``mode=ro``. The last report (table names and counts only) is
kept at ``/data/restore-drill.json``.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from core import offsite, shared_stores
from core.backup_loss import SHRINK_MIN_ROWS, SHRINK_RATIO, lasting_counts, lost, open_ro, shrunk, table_counts

log = logging.getLogger("core.restore_drill")

FEATURE = "platform"

# Backup target -> (environment variable, default) of the live file it copies.
# The same variables and defaults the sections themselves read.
LIVE: Dict[str, Tuple[str, str]] = {
    "tracker": ("DINING_DB_PATH", "/data/dining/tracker.db"),
    "recipes": ("KITCHEN_DB_PATH", "/data/kitchen/recipes.db"),
    "career": ("CAREER_DB_PATH", "/data/career/career.db"),
    "trip": ("TRIP_DB_PATH", "/data/trip/trip.db"),
    "money": ("MONEY_DB_PATH", "/data/money/money.db"),
    "push": ("PUSH_DB_PATH", "/data/push.db"),
    "saved-events": ("SAVED_DB", "/data/saved_events.db"),
    "source-health": ("HEALTH_DB", "/data/source_health.db"),
    "digests": ("DIGEST_DIR", "/data/digests"),
    # Beside schedules.db, all of them: live_path asks shared_stores.
    **{name: ("SCHEDULES_DB_PATH", "/data/{}.db".format(name)) for name in shared_stores.STORES},
}

# An R2 set older than this is itself a finding: the nightly upload stopped.
MAX_SET_AGE_HOURS = 36


class DrillFailed(RuntimeError):
    pass


def live_path(target: str) -> Optional[str]:
    entry = LIVE.get(target)
    if entry is None:
        return None
    if target in shared_stores.STORES:
        return shared_stores.path(target)
    if target == "source-health" and not os.environ.get(entry[0]):
        # city.py keeps it beside the digests directory (apps/city/backups.py
        # health_db), and compose sets only DIGEST_DIR, /data/city/digests:
        # the fixed default named a file that never exists there.
        return os.path.join(os.path.dirname((live_path("digests") or "").rstrip("/")) or ".",
                            "source_health.db")
    return os.environ.get(entry[0]) or entry[1]


def data_dir() -> str:
    """The app's data directory: the one that holds `BACKUP_DIR` (/data)."""
    return os.path.dirname(os.path.abspath(offsite.backup_dir()))


def default_scratch_root() -> str:
    """Where restored plaintext goes: a 0700 folder in the app's data dir.

    Not the container's /tmp, which is the image's writable layer, shared with
    every process in it and kept until the container is recreated: a drill
    killed mid-run (the 05:00 Appdata Backup stop, an OOM) left decrypted
    money and career databases there with nothing to remove them.
    """
    return os.path.join(data_dir(), ".restore-drill")


def _private_root(root: str) -> str:
    """Create `root` 0700 and remove anything a killed drill left in it."""
    os.makedirs(root, mode=0o700, exist_ok=True)
    os.chmod(root, 0o700)
    for name in os.listdir(root):
        if name.startswith("restore-drill-"):
            shutil.rmtree(os.path.join(root, name), ignore_errors=True)
    return root


def report_path() -> str:
    return os.environ.get("RESTORE_DRILL_REPORT") or os.path.join(data_dir(), "restore-drill.json")


def check_sqlite(path: str, live: Optional[str]) -> Dict[str, Any]:
    result: Dict[str, Any] = {"kind": "sqlite", "problems": [], "notes": []}
    target = _target_of(os.path.basename(path))
    try:
        conn = open_ro(path)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            result["integrity"] = row[0] if row else "no answer"
            backup_counts = table_counts(conn)
            backup_lasting = lasting_counts(conn, target)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        result["problems"].append("does not open: {}: {}".format(type(exc).__name__, exc))
        return result
    if result["integrity"] != "ok":
        result["problems"].append("integrity_check: {}".format(result["integrity"]))
    result["tables"] = len(backup_counts)
    result["rows"] = sum(c for c in backup_counts.values() if c)

    if not live or not os.path.isfile(live):
        result["notes"].append("no live database to compare with")
        return result
    try:
        conn = open_ro(live, immutable=False)
        try:
            live_counts = table_counts(conn)
            live_lasting = lasting_counts(conn, target)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        result["notes"].append("live database not readable: {}".format(type(exc).__name__))
        return result
    result["live_rows"] = sum(c for c in live_counts.values() if c)
    compared = {}
    for table, live_count in live_counts.items():
        backup_count = backup_counts.get(table)
        compared[table] = [backup_count, live_count]
        if table not in backup_counts:
            result["notes"].append("{}: in live, not in the backup (a migration since?)".format(table))
    for table, live_count in live_lasting.items():
        backup_count = backup_lasting.get(table)
        if shrunk(table, live_count, backup_count):
            result["problems"].append("{}: {} rows in the backup, {} live".format(
                table, backup_count, live_count))
        elif shrunk(table, backup_count, live_count):
            # The backup is the good one: the live file was lost and made again empty.
            result["problems"].append("{}: only {} rows live, {} in the backup".format(
                table, live_count, backup_count))
    for table in backup_counts:
        if table not in live_counts:
            result["notes"].append("{}: in the backup, not live".format(table))
    result["compared"] = compared
    return result


def check_archive(path: str, live_dir: Optional[str]) -> Dict[str, Any]:
    result: Dict[str, Any] = {"kind": "archive", "problems": [], "notes": []}
    files = 0
    try:
        with tarfile.open(path, "r:gz") as archive:
            for member in archive:
                if member.isfile():
                    files += 1
                    handle = archive.extractfile(member)
                    if handle is not None:
                        while handle.read(1 << 20):
                            pass
    except (tarfile.TarError, OSError, EOFError) as exc:
        result["problems"].append("does not open: {}: {}".format(type(exc).__name__, exc))
        return result
    result["files"] = files
    if live_dir and os.path.isdir(live_dir):
        live_files = sum(len(names) for _root, _dirs, names in os.walk(live_dir))
        result["live_files"] = live_files
        if live_files >= SHRINK_MIN_ROWS and files < live_files * SHRINK_RATIO:
            result["problems"].append("{} files in the backup, {} live".format(files, live_files))
    return result


def check_env(path: str) -> Dict[str, Any]:
    """Counts keys; never reads a value out."""
    result: Dict[str, Any] = {"kind": "env", "problems": [], "notes": []}
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        result["keys"] = offsite._count_env_keys(handle.read())
    live = offsite.host_env_path()
    if os.path.isfile(live) and os.access(live, os.R_OK):
        with open(live, "r", encoding="utf-8", errors="replace") as handle:
            result["live_keys"] = offsite._count_env_keys(handle.read())
        if result["keys"] < result["live_keys"]:
            result["notes"].append("{} keys in the backup, {} live".format(result["keys"], result["live_keys"]))
    if result["keys"] == 0:
        result["problems"].append("the restored .env has no KEY=value lines")
    return result


def _target_of(filename: str) -> str:
    if filename == ".env":
        return "host-env"
    match = offsite.BACKUP_NAME.match(filename)
    return match.group("target") if match else filename


def _gather_local(scratch: str, directory: Optional[str]) -> Tuple[Dict[str, str], List[str]]:
    files: Dict[str, str] = {}
    problems: List[str] = []
    for target, items in sorted(offsite.scan(directory).items()):
        newest = items[0]
        destination = os.path.join(scratch, newest.name)
        shutil.copyfile(newest.path, destination)
        files[target] = destination
    if not files:
        problems.append("no local backups in {}".format(directory or offsite.backup_dir()))
    return files, problems


def _gather_r2(scratch: str, config: offsite.Config, client: Any,
               now: datetime) -> Tuple[Dict[str, str], List[str], str]:
    folder = offsite.latest_set(client, config.prefix)
    if folder is None:
        return {}, ["no finished set in the bucket"], ""
    manifest, problems = offsite.download_set(client, folder, config.encryption_key, scratch)
    try:
        created = datetime.fromisoformat(manifest.get("created_at", ""))
        age = (now - created.replace(tzinfo=None)).total_seconds() / 3600.0
        if age > MAX_SET_AGE_HOURS:
            problems.append("the newest set is {:.0f}h old: the nightly upload has stopped".format(age))
    except ValueError:
        problems.append("the manifest has no readable date")
    if not manifest.get("complete", True):
        problems.append("the newest set was marked incomplete when it was uploaded")
    files = {_target_of(name): os.path.join(scratch, name)
             for name in os.listdir(scratch)}
    return files, problems, folder


def _missing(there: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Live data the set does not hold. A database with no rows yet is not missed."""
    out = []
    for target in sorted(set(LIVE) - set(there) - set(offsite._ignored())):
        live = live_path(target)
        if not live or not os.path.exists(live):
            continue
        if os.path.isfile(live):
            try:
                conn = open_ro(live, immutable=False)
                try:
                    if not any(n for t, n in table_counts(conn).items() if t != "schema_migrations"):
                        continue
                finally:
                    conn.close()
            except sqlite3.Error:
                pass
        out.append((target, live))
    return out


def run_drill(source: str = "auto", directory: Optional[str] = None,
              config: Optional[offsite.Config] = None, client: Any = None,
              scratch_root: Optional[str] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    config = config or offsite.Config.from_env()
    now = now or datetime.now()
    if source == "auto":
        source = "r2" if config.configured else "local"
    if source == "r2" and not config.configured:
        raise DrillFailed("R2 is not configured: " + "; ".join(config.problems))

    report: Dict[str, Any] = {"source": source, "ran_at": now.isoformat(timespec="seconds"),
                              "targets": {}, "problems": []}
    # mkdtemp makes it 0700; the root is made 0700 and swept of leftovers.
    root = _private_root(scratch_root or default_scratch_root())
    scratch = tempfile.mkdtemp(prefix="restore-drill-", dir=root)
    try:
        if source == "r2":
            files, problems, folder = _gather_r2(scratch, config, client or config.client(), now)
            report["set"] = folder
        else:
            files, problems = _gather_local(scratch, directory)
            report["set"] = directory or offsite.backup_dir()
        report["problems"].extend(problems)
        for target, path in sorted(files.items()):
            if target == "host-env":
                checked = check_env(path)
            elif path.endswith(".tar.gz"):
                checked = check_archive(path, live_path(target))
            else:
                checked = check_sqlite(path, live_path(target))
            checked["file"] = os.path.basename(path) if target != "host-env" else ".env"
            report["targets"][target] = checked
            report["problems"].extend("{}: {}".format(target, p) for p in checked["problems"])
            if source == "local" and checked["kind"] == "sqlite":
                report["problems"].extend("{}: lost rows: {}".format(target, why)
                                          for why in lost(directory or offsite.backup_dir(), target))
        report["problems"].extend("{}: not in the set, while its data is at {}".format(target, live)
                                  for target, live in _missing(report["targets"]))
        if source == "r2" and "host-env" not in report["targets"]:
            report["problems"].append("host-env: no .env in the set")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    report["ok"] = not report["problems"]
    return report


def summarize(report: Dict[str, Any]) -> str:
    lines = ["Restore drill ({}: {}): {} files, {}".format(
        report["source"], report.get("set") or "-", len(report["targets"]),
        "all restore" if report["ok"] else "{} problem(s)".format(len(report["problems"])))]
    for target, checked in report["targets"].items():
        bad = "FAIL" if checked["problems"] else "ok"
        if checked["kind"] == "sqlite":
            detail = "{} tables, {} rows".format(checked.get("tables", "?"), checked.get("rows", "?"))
            if "live_rows" in checked:
                detail += " (live {})".format(checked["live_rows"])
        elif checked["kind"] == "archive":
            detail = "{} files".format(checked.get("files", "?"))
            if "live_files" in checked:
                detail += " (live {})".format(checked["live_files"])
        else:
            detail = "{} keys".format(checked.get("keys", "?"))
            if "live_keys" in checked:
                detail += " (live {})".format(checked["live_keys"])
        lines.append("  {:<14} {:<4} {}".format(target, bad, detail))
    for problem in report["problems"]:
        lines.append("  PROBLEM: " + problem)
    return "\n".join(lines)


def _save(report: Dict[str, Any]) -> None:
    path = report_path()
    try:
        tmp = path + ".partial"
        with open(tmp, "w") as handle:
            json.dump(report, handle, indent=2)
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("restore drill: could not save the report to %s: %s", path, exc)


def run_drill_job() -> str:
    report = run_drill()
    _save(report)
    text = summarize(report)
    log.info("%s", text)
    if not report["ok"]:
        raise DrillFailed("; ".join(report["problems"])[:280])
    first = text.splitlines()[0]
    return first


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m core.restore_drill",
                                     description="Restore the newest backups into a scratch "
                                                 "directory, check them, compare with live.")
    parser.add_argument("--source", choices=("auto", "local", "r2"), default="auto",
                        help="auto: R2 when configured, else the local backups")
    parser.add_argument("--backup-dir", default=None, help="local backups (default: BACKUP_DIR)")
    parser.add_argument("--json", action="store_true", help="print the whole report as JSON")
    parser.add_argument("--save", action="store_true",
                        help="also write the report where the weekly job does")
    args = parser.parse_args(argv)
    report = run_drill(source=args.source, directory=args.backup_dir)
    if args.save:
        _save(report)
    print(json.dumps(report, indent=2) if args.json else summarize(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(main())
