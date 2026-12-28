"""scripts/fuzz-api.py still starts and still asks.

It read the route map from the running app, which stopped serving it on Nov 5, and nothing noticed
until December that the script could no longer run. One small section here; the whole app takes a minute.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]


def run(*args):
    return subprocess.run([sys.executable, "scripts/fuzz-api.py", *args],
                          cwd=REPO, capture_output=True, text=True, timeout=300)


def test_it_finds_the_routes_and_sends_them_writes():
    result = run("--only", "/api/timers")
    assert result.returncode == 0, (result.stdout + result.stderr)[-3000:]
    gets, bodies = map(int, re.search(r"(\d+) GET routes, \d+ query values, (\d+) hostile bodies", result.stdout).groups())
    assert gets and bodies and "no 500." in result.stdout


def test_it_takes_no_address():
    """It sends deletes: an address could be the deployment's."""
    result = run("http://127.0.0.1:8090")
    assert result.returncode == 2 and "unrecognized arguments" in result.stderr
