"""Pure-logic tests for the Mac-side daemon.

Not part of the FastAPI app's test client — this exercises the standalone
script directly, loaded from its file path since scripts/ isn't a package.
Only the parts with no side effects (no subprocess, no network) are tested
here; the open/notify/network paths were verified live against this repo's
dev server and this Mac's `open`/`osascript` during development.
"""

import importlib.util
import os
import sys

import pytest

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "launchpad_daemon.py")
_spec = importlib.util.spec_from_file_location("launchpad_daemon", _PATH)
daemon = importlib.util.module_from_spec(_spec)
sys.modules["launchpad_daemon"] = daemon
_spec.loader.exec_module(daemon)


@pytest.mark.parametrize(
    "seconds_until,expected",
    [
        (7200, 300),   # more than an hour out: check every 5 min
        (3601, 300),
        (3600, 30),    # exactly at a threshold falls into the tighter bucket
        (400, 30),
        (301, 30),
        (300, 5),
        (60, 5),
        (31, 5),
        (30, None),    # inside the final window: no more polling, go precise
        (10, None),
        (0, None),
    ],
)
def test_poll_delay_tightens_as_the_drop_approaches(seconds_until, expected):
    assert daemon.poll_delay(seconds_until) == expected


def test_cache_busted_appends_a_query_param_that_changes_over_time():
    import time

    first = daemon.cache_busted("https://resy.com/cities/new-york-ny")
    assert first.startswith("https://resy.com/cities/new-york-ny?_t=")

    time.sleep(0.01)
    second = daemon.cache_busted("https://resy.com/cities/new-york-ny")
    # Real usage calls this once per drop, seconds apart at minimum — the
    # property that matters is that it's not a constant, not sub-millisecond
    # uniqueness.
    assert first != second


def test_cache_busted_respects_an_existing_query_string():
    busted = daemon.cache_busted("https://x.com/y?z=1")
    assert busted.startswith("https://x.com/y?z=1&_t=")
    assert busted.count("?") == 1


def test_dry_run_never_shells_out(monkeypatch):
    """The one safety property that matters most in this file: --dry-run must
    never touch subprocess, so it's safe to run against real upcoming data
    without opening anything."""
    calls = []
    monkeypatch.setattr(daemon.subprocess, "run", lambda *a, **k: calls.append(a))

    daemon.open_url("https://example.com", dry_run=True)
    daemon.notify("title", "body", dry_run=True)

    assert calls == []


def test_live_mode_does_shell_out(monkeypatch):
    """The inverse check — without dry_run, it does call out. Confirms the
    dry_run flag is actually gating something, not a no-op."""
    calls = []
    monkeypatch.setattr(daemon.subprocess, "run", lambda *a, **k: calls.append(a))

    daemon.open_url("https://example.com", dry_run=False)
    daemon.notify("title", "body", dry_run=False)

    assert len(calls) == 2
