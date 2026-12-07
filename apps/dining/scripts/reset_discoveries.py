#!/usr/bin/env python3
"""Resets discovery rows the pipeline has filtered out of the review queue —
dismissed or snoozed — back to "new" with no snooze timer, so they're
reconsidered on the next run.

The pipeline never revisits an existing snooze or dismissal on its own (see
app/services/discoveries.py's _snooze_premature and the dismissed-skip in
_run_batch) — a row filtered before a later pipeline fix landed just sits
exactly as it was. This is the manual escape hatch: e.g. a restaurant
snoozed for 60 days on the strength of a stale "opening announced" article,
from before verdict_is_current started ignoring articles that old.

Dry run by default — prints what it would reset and why, writes nothing.
Pass --apply to commit.

Usage:
    python3 scripts/reset_discoveries.py                     # dry run, everything filtered
    python3 scripts/reset_discoveries.py --apply              # reset everything filtered
    python3 scripts/reset_discoveries.py --name "pizza 4p"    # just rows matching this (case-insensitive substring)
    python3 scripts/reset_discoveries.py --name "pizza 4p" --apply
"""

import argparse
import sys

sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models import Discovery  # noqa: E402


def _filtered_rows(db, name_filter):
    rows = db.scalars(select(Discovery)).all()
    filtered = [row for row in rows if row.status == "dismissed" or row.snoozed_until is not None]
    if name_filter:
        needle = name_filter.lower()
        filtered = [row for row in filtered if needle in row.name.lower()]
    return filtered


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Write the changes (default: dry run, prints only)")
    parser.add_argument("--name", help="Only reset rows whose name contains this (case-insensitive)")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        rows = _filtered_rows(db, args.name)
        if not rows:
            print("Nothing filtered matches {!r}.".format(args.name) if args.name else "Nothing is currently dismissed or snoozed.")
            return 0

        print("{} row(s) to reset:\n".format(len(rows)))
        for row in rows:
            reason = []
            if row.status == "dismissed":
                reason.append("dismissed")
            if row.snoozed_until is not None:
                reason.append("snoozed until {}".format(row.snoozed_until.date()))
            print("RESET    {!r} — was {}".format(row.name, ", ".join(reason)))
            if args.apply:
                row.status = "new"
                row.snoozed_until = None

        if args.apply:
            db.commit()
            print("\nChanges committed.")
        else:
            db.rollback()
            print("\nDry run — nothing was changed. Re-run with --apply to commit.")
    finally:
        db.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
