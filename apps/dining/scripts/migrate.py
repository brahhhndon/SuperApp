#!/usr/bin/env python3
"""Run schema migrations by hand.

The app migrates itself on startup, so this is for the times you want to look
before you leap:

    python3 scripts/migrate.py --status     # what's applied, what's pending
    python3 scripts/migrate.py              # apply anything outstanding

On the server, inside the container:

    docker compose exec date-night python scripts/migrate.py --status
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import settings  # noqa: E402
from app.database import engine  # noqa: E402
from app.migrations import MIGRATIONS, current_version, migrate  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--status", action="store_true", help="Report and exit without writing")
    args = parser.parse_args()

    print("database: {}".format(settings.db_path))
    version = current_version(engine)
    latest = MIGRATIONS[-1].version if MIGRATIONS else 0
    print("at version {} of {}".format(version, latest))

    pending = [m for m in MIGRATIONS if m.version > version]

    if args.status:
        if pending:
            print("\npending:")
            for migration in pending:
                print("  {:>3}  {}".format(migration.version, migration.name))
        else:
            print("up to date")
        return 0

    ran = migrate(engine)
    if ran:
        print("applied: {}".format(", ".join(ran)))
    else:
        print("nothing to do")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
