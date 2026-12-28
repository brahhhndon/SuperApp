"""Two test modules that boot the merged app must pass in either order.

`test_partner_access.py` and `test_merged.py` each start the whole app and each
point it at their own temporary databases. A process can only do some of that
once: dining's engine and kitchen's are bound to the first path they are given,
and a section's scheduler is registered in `core.schedules` for as long as the
process lives. Run back to back in one pytest process, the second module found
the first one's leftovers and two of its tests failed. The repo's own run never
showed it because the files sort the other way round.

This runs the pair in a fresh process each way, so it keeps telling the truth
for the next module that boots the app, not only these two.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
# The other way round needs test_merged only to have booted the app on its own files, which any one of
# its classes does. Its 236 tests ran whole in four of five orders here, most of this file's time.
MERGED_FIRST = ("server/tests/test_merged.py::TestStaticAndSpa", "server/tests/test_partner_access.py")
# test_wiring.py boots nothing but imports every module, so it binds dining's database (Nov 19: to the
# checkout's own seeded data/tracker.db, and the partner then saw its scans). It sorts after
# test_partner_access.py, which is how the repo's own run never showed it.
WIRING = ("server/tests/test_wiring.py", "server/tests/test_partner_access.py")
# Career's tests start schedulers of their own; left registered, test_merged listed career's jobs twice.
# Money and Trip migrated once per process: after this module booted the app, test_merged's own Money
# database had no tables (13 failures). "golden" sorts after "merged", so the repo's own run hid it.
# All of these, and the partner's module, leave things behind for whatever boots the app next, so one
# run puts them all ahead of test_merged.
MERGED_LAST = ("server/tests/test_partner_access.py", "apps/career/tests/test_backups.py",
               "apps/career/tests/test_notion_sync.py", "server/tests/test_trip_consumers_golden.py",
               "server/tests/test_merged.py")


@pytest.mark.parametrize("order", [MERGED_LAST, MERGED_FIRST, WIRING],
                         ids=["everything-then-merged", "merged-then-partner", "wiring-then-partner"])
def test_the_modules_that_boot_the_app_pass_in_either_order(order):
    result = subprocess.run(
        [sys.executable, "-m", "pytest", *order, "-q", "-p", "no:cacheprovider"],
        cwd=REPO, capture_output=True, text=True, timeout=300,
    )
    failed = [line for line in result.stdout.splitlines() if line.startswith(("FAILED", "ERROR"))]
    assert result.returncode == 0, "run in this order, these failed:\n" + "\n".join(failed or [result.stdout[-1500:]])


def test_the_scheduler_tests_write_nothing_into_the_directory_they_run_from(tmp_path):
    """core.schedules keeps its file at data/schedules.db under the working directory unless told
    otherwise, and career's tests start real schedulers: run from the checkout, they wrote into its own
    schedules file (Nov 19). Run from a scratch directory, nothing may appear in it."""
    tests = [os.path.join(REPO, "apps", "career", "tests", name) for name in ("test_backups.py", "test_notion_sync.py")]
    # Without this session's own sandbox (conftest.py), which the child would otherwise inherit and pass by.
    env = {k: v for k, v in os.environ.items() if not k.endswith("_DB_PATH")}
    result = subprocess.run(
        [sys.executable, "-m", "pytest", *tests, "-q", "-p", "no:cacheprovider", "--rootdir", REPO,
         "-c", os.path.join(REPO, "pytest.ini")],
        cwd=str(tmp_path), capture_output=True, text=True, timeout=300, env=env,
    )
    assert result.returncode == 0, result.stdout[-1500:]
    assert sorted(p.name for p in tmp_path.iterdir()) == []
