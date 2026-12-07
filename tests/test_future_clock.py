"""The future clock (tests/support/future_clock.py) moves every clock the app reads.

It is a diagnostic: `scripts/test-in-the-future.sh` runs the suites with it, and a clock it misses
means the code behind that clock is never tested in the future. Until Nov 20 it missed
`date.today()`, which 53 product paths ask. Each case runs in a fresh interpreter, since the plugin
patches `datetime` on import.
"""

import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

SUPPORT = Path(__file__).parent / "support"

PROBE = """
import datetime, json, time
real_date = datetime.date
before = datetime.date.today()    # the real day: the plugin moves it on import
import future_clock

# SQLAlchemy's SQLite Date binding reads `datetime.date` and refuses anything else: a replaced class
# made it refuse every real date (Nov 20, 26 failures and 39 errors in the core run).
def sqlite_binds(value):
    try:
        from sqlalchemy.dialects.sqlite.base import DATE
    except ImportError:
        return True
    return DATE().bind_processor(None)(value) == "2020-01-02"
from datetime import date, datetime as dt
# A class that derives from date with a metaclass of its own, as pydantic declares one on import:
# a first fix gave a date subclass a metaclass, and every suite failed to collect.
class Constrained(date, metaclass=type("Meta", (type,), {})):
    pass
print(json.dumps({
    "real": before.isoformat(),
    "today": date.today().isoformat(),
    "date_today_via_module": datetime.date.today().isoformat(),
    "now": dt.now(datetime.timezone.utc).date().isoformat(),
    "time": datetime.datetime.fromtimestamp(time.time(), datetime.timezone.utc).date().isoformat(),
    "date_is_date": isinstance(date(2020, 1, 2), date),
    "datetime_is_date": isinstance(dt(2020, 1, 2), date),
    "today_is_real_date": type(date.today()) is real_date,
    "date_class_untouched": datetime.date is real_date,
    "sqlite_binds_a_real_date": sqlite_binds(dt(2020, 1, 2).date()),
}))
"""


def _probe(days):
    env = {**os.environ, "OFFSET_DAYS": str(days), "PYTHONPATH": str(SUPPORT)}
    out = subprocess.run([sys.executable, "-c", PROBE], env=env, capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout)


def _ahead(got, days):
    # From the probe's own real day, not this process's: under the future clock this process is
    # moved too (scripts/test-in-the-future.sh runs this file). Local days for today(), UTC for now();
    # either side of midnight the two differ by one.
    base = date.fromisoformat(got["real"])
    return {(base + timedelta(days=days + d)).isoformat() for d in (-1, 0, 1)}


def test_date_today_moves_with_the_rest():
    got = _probe(200)
    # Within a day, not exactly +200: the clock moves by 200 x 86,400 seconds, and when daylight saving
    # differs between the two dates that lands an hour off on the wall. At 11:02pm EST on Dec 6 it is
    # 12:02am EDT on June 25 (failed Dec 6). The bug this guards left today() months behind.
    assert got["today"] in _ahead(got, 200)
    assert got["date_today_via_module"] == got["today"]
    assert got["now"] in _ahead(got, 200)
    assert got["time"] in _ahead(got, 200)


def test_a_shifted_date_is_still_a_date_both_ways():
    # And the probe ran at all: a library's own date subclass still imports.
    got = _probe(45)
    assert got["date_is_date"] and got["datetime_is_date"] and got["today_is_real_date"]
    assert got["date_class_untouched"] and got["sqlite_binds_a_real_date"]


def test_off_by_default():
    got = _probe(0)
    assert got["today"] == got["real"]
