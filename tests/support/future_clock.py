"""Run a suite as if it were a date in the future.

    OFFSET_DAYS=20 pytest -p tests.support.future_clock apps/dining

Three tests in this repo have expired rather than failed — Today's UTC
fixtures, dining's floor count hard-coded to 20, and the reverse lookup whose
seeded blocks aged past the horizon. Each broke on a date rather than on a
change, and each was found by someone running the suite on the wrong day.

This asks the question in advance. It is not part of any suite and nothing
imports it: it is a plugin you opt into.

Read a failure here as "worth looking at", never as "broken" — but the
qualification has narrowed a lot. The first version of this file produced
twenty-two failures at +45 days, and every single one of them was this file
rather than the app: the patch landed after the app was imported, the shift was
applied to wall-clock time instead of to the instant, and `now()` handed back
the real class where libraries expected the patched one. Each of those is
written up at its cause below. Once they were fixed, all five suites passed at
+45, +200, +400 and +1200 days, and the two real problems left had been hidden
underneath the noise. That pass moved `datetime.now()` and `time.time()` but
not `date.today()` (fixed Nov 20, `_shift_date_today`), so it said less than
it seemed to about the code that asks for today's date.

That is the failure mode to watch for here: a diagnostic loud enough to be
ignored teaches you to discount the thing it was built to find. If this file
starts reporting a list of known artefacts again, fix the file.
"""

import datetime
import os
import time

OFFSET = datetime.timedelta(days=int(os.environ.get("OFFSET_DAYS", "0")))
_real = datetime.datetime
_real_date = datetime.date
_real_time = time.time


class _Shifted(datetime.datetime):
    """`datetime.now` and `utcnow`, moved. Everything else is inherited, so
    arithmetic, parsing and comparison behave normally."""

    @classmethod
    def now(cls, tz=None):
        """Move the instant, not the wall clock.

        `_real.now(tz) + OFFSET` looks equivalent and is not: adding a
        timedelta to an *aware* datetime is wall-clock arithmetic, so 8:42 PM
        in September became 8:42 PM in November — an hour further from UTC
        than the same number of seconds later, because the offset changed from
        EDT to EST in between. A test comparing an app stamp built that way
        against its own `now(timezone.utc)` was off by exactly 3600 seconds,
        and the app's own DST handling was correct all along.

        So shift in UTC, where a day is always 86400 seconds, and convert.
        """
        shifted = _real.now(datetime.timezone.utc) + OFFSET
        if tz is None:
            return cls._as_self(shifted.astimezone().replace(tzinfo=None))
        return cls._as_self(shifted.astimezone(tz))

    @classmethod
    def utcnow(cls):
        return cls._as_self(_real.utcnow() + OFFSET)

    @classmethod
    def today(cls):
        return cls.now()

    @classmethod
    def _as_self(cls, dt):
        """Hand back a `_Shifted`, not a plain datetime.

        Arithmetic on the real class returns the real class, so the obvious
        `_real.now(...) + OFFSET` yields something that is *not* an instance of
        `_Shifted`. Libraries that captured `datetime.datetime` before the
        patch hold the real class and accept either; libraries imported after
        it hold `_Shifted` and reject a real datetime. Returning the subclass
        is the only answer both accept.

        SQLAlchemy is the one that taught this. Its SQLite DATETIME binding
        asks `isinstance(value, datetime)` and falls through to a date-only
        branch when that is false — so every timestamp this app wrote under
        the shift was stored as midnight, and `checked_at` looked 20 hours
        stale. Nothing was wrong with the app.
        """
        return cls(
            dt.year,
            dt.month,
            dt.day,
            dt.hour,
            dt.minute,
            dt.second,
            dt.microsecond,
            dt.tzinfo,
        )


def _shifted_time():
    return _real_time() + OFFSET.total_seconds()


def _shift_date_today():
    """`date.today()`, moved, on the real class (Nov 20).

    `datetime.date.today()` is C code that reads the system clock, so moving
    `datetime.datetime` and `time.time` left it in the present: at +200 days
    `date.today()` said 2026-11-20 while `datetime.now()` said 2027-06-08,
    and the 53 product paths that ask `date.today()` never ran in the future.

    Two cleaner ways were tried first, and each failed the suites for a
    reason of its own, which is this file's history repeating:

      - a `date` subclass with a metaclass, so `isinstance(x, date)` held for
        real dates too: pydantic declares `class ConstrainedDate(date,
        metaclass=...)` on import, the metaclasses conflict, and every suite
        failed to collect
      - a plain subclass assigned to `datetime.date`: SQLAlchemy's SQLite
        Date binding reads `datetime.date` and refuses a real date (every
        `.date()` of a datetime is one), so 26 tests failed and 39 errored

    So `today` is replaced in the real class's own dictionary, and the type's
    method cache is told. Every `date` stays the real class, and every
    caller, whenever it imported `date`, gets the moved day. `datetime.today`
    is inherited from it, so that moves too. Blunt, as this file says it is,
    and confined to a diagnostic nothing imports by default.
    """
    import ctypes
    import gc

    def today(cls):
        return cls.fromtimestamp(_shifted_time())

    gc.get_referents(_real_date.__dict__)[0]["today"] = classmethod(today)
    ctypes.pythonapi.PyType_Modified(ctypes.py_object(_real_date))


def _install():
    """Patch at import time, not in `pytest_configure`.

    A `-p` plugin is imported before any conftest; `pytest_configure` runs
    after. dining's conftest builds a TestClient, so it imports the whole app
    at collection — and every app module that says `from datetime import
    datetime` binds the real class. Patching in `pytest_configure` therefore
    shifted the *tests* and left the *app* in the present, which is the
    opposite of the question being asked, and it manufactured a failure for
    every test that compares a stamp the app wrote against one the test took.

    Two of dining's "real" failures were exactly that: test_ics_export's
    DTSTAMP was off by precisely the offset.
    """
    datetime.datetime = _Shifted
    time.time = _shifted_time
    _shift_date_today()


if OFFSET:
    _install()


def pytest_configure(config):
    """Move both clocks, not one.

    Shifting only `datetime.now` made every JWT test fail: PyJWT validates
    `exp` against `time.time()`, so a token minted in the shifted future was
    compared against the real present and read as a token from the future.
    Seven failures that were entirely about this file.

    Three bugs in this harness, each of which manufactured failures that read
    convincingly as product bugs. They are recorded at their causes:

      `_install`     patching in `pytest_configure`, which runs *after* a
                     conftest has already imported the app under test
      `_Shifted.now` wall-clock arithmetic across a DST boundary
      `_as_self`     handing back the real class where a library holds the
                     patched one — this is the one that wrote every timestamp
                     in dining as midnight
      `_shift_date_today`  `date.today()` left in the present (Nov 20)

    What remains genuinely outside this file's reach: a library that captured
    `time.time` or `datetime.datetime` before the plugin was imported, which
    means anything imported by pytest itself.

    The right tool for this is freezegun, which handles all of it properly.
    It is not installed in any of the five virtualenvs here, and adding a
    dependency to all five for a diagnostic that runs by hand is not a trade
    worth making — so this is the blunt version, and it says where it is blunt.
    """
    config.addinivalue_line("markers", _MARK + ": the test compares a stamp SQLite wrote with its own "
                            "clock against Python's; skipped under the future clock, which cannot move SQLite's")
    if OFFSET:
        print("\n[future-clock] running as {:+d} days from now\n".format(OFFSET.days))


_MARK = "sqlite_clock"


def pytest_collection_modifyitems(config, items):
    """SQLite's own clock stays in the present (Nov 20).

    A column with `DEFAULT CURRENT_TIMESTAMP` or `strftime(..., 'now')` is
    stamped by SQLite, which reads the system clock in C; nothing here can
    move it. A test that then compares that stamp with Python's moved clock
    fails on the harness, not the app: a kitchen recipe trashed "now" read as
    trashed 45 days ago and was purged, and a trip finding checked "now" read
    as stale. Those tests carry `@pytest.mark.sqlite_clock` and are skipped
    here, by name, rather than read as findings every run.
    """
    if not OFFSET:
        return
    import pytest

    skip = pytest.mark.skip(reason="future clock: SQLite's own clock is not moved (future_clock.py)")
    for item in items:
        if item.get_closest_marker(_MARK):
            item.add_marker(skip)
