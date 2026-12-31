#!/usr/bin/env python3
"""Opens the booking page for a starred restaurant's drop, at the exact second.

Meant to run continuously in the background (see launchd/README.md for
wiring it to launchd), polling this app's GET /api/dining/launchpad/next and
sleeping to the precise moment rather than polling constantly. At T-0 it
does two things, both things a human clicking a bookmark could do too:

  1. opens the booking page a few seconds early, so the tab, DNS, TLS and any
     login session are warm before the second that actually matters
  2. opens it again at the exact drop time with a cache-busting parameter, so
     what's on screen is a fresh load of the live page, not the pre-warmed one

That's the whole trick. Nothing here logs in, fills in a date or party size,
or submits anything — it gets a normal browser to a normal page at the right
second and stops. Same line the rest of this app draws (SPEC §6), walked one
step further: from "tell you when" to "have the page loaded when."

macOS only — it shells out to `open` and `osascript`.

Usage:
    python3 scripts/launchpad_daemon.py                # run the real loop
    python3 scripts/launchpad_daemon.py --dry-run       # log what it would do; never opens a tab
    python3 scripts/launchpad_daemon.py --test-notify   # fire one open + notification right now, to
                                                         # confirm the Mac side works, then exit

Configuration is environment variables — set them in the launchd plist (see
launchd/README.md), or export them before running by hand:

    LAUNCHPAD_BASE_URL       required. e.g. http://<server-tailscale-name>:8090
    LAUNCHPAD_ACCESS_EMAIL   optional. Sets Cf-Access-Authenticated-User-Email —
                             only needed if this Mac reaches the server through
                             the tunnel rather than LAN/Tailscale.
    LAUNCHPAD_LEAD_SECONDS   default 5 — how early to pre-warm the tab.
    LAUNCHPAD_IDLE_SECONDS   default 300 — how often to check when nothing's
                             upcoming.
    LAUNCHPAD_LOG            default ~/Library/Logs/date-night-launchpad.log
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime


def _env(name, default=None):
    value = os.environ.get(name)
    return value if value else default


BASE_URL = _env("LAUNCHPAD_BASE_URL")
ACCESS_EMAIL = _env("LAUNCHPAD_ACCESS_EMAIL")
LEAD_SECONDS = float(_env("LAUNCHPAD_LEAD_SECONDS", "5"))
IDLE_SECONDS = float(_env("LAUNCHPAD_IDLE_SECONDS", "300"))
LOG_PATH = os.path.expanduser(_env("LAUNCHPAD_LOG", "~/Library/Logs/date-night-launchpad.log"))

# Polling gets tighter as a drop approaches: cheap on the server for the days
# it's far out, precise once it matters. (seconds-out-above-this, sleep-for) —
# below the last threshold, the loop moves to a single precise sleep instead.
BACKOFF = [
    (3600, 300),  # more than an hour out: check every 5 min
    (300, 30),    # more than 5 min out: check every 30s
    (30, 5),      # more than 30s out: check every 5s
]


def log(message):
    line = "{} {}".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message)
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a") as fh:
            fh.write(line + "\n")
    except OSError:
        pass  # logging is a nicety, never the reason this loop dies


def fetch_next():
    url = BASE_URL.rstrip("/") + "/api/dining/launchpad/next"
    request = urllib.request.Request(url)
    if ACCESS_EMAIL:
        request.add_header("Cf-Access-Authenticated-User-Email", ACCESS_EMAIL)
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def open_url(url, dry_run):
    if dry_run:
        log("  (dry run — would open) {}".format(url))
        return
    try:
        subprocess.run(["open", url], check=False, timeout=10)
    except Exception as exc:
        log("  ! 'open' failed: {}".format(exc))


def notify(title, body, dry_run):
    if dry_run:
        log("  (dry run — would notify) {}: {}".format(title, body))
        return
    script = "display notification {} with title {}".format(
        json.dumps(body), json.dumps(title)
    )
    try:
        subprocess.run(["osascript", "-e", script], check=False, timeout=10)
    except Exception as exc:
        log("  ! notification failed: {}".format(exc))


def cache_busted(url):
    """Force a fresh navigation rather than resurfacing the pre-warmed tab."""
    separator = "&" if "?" in url else "?"
    return "{}{}_t={}".format(url, separator, int(time.time() * 1000))


def poll_delay(seconds_until):
    """How long to sleep before checking again — None once it's time for the
    final precise countdown rather than another poll."""
    for threshold, delay in BACKOFF:
        if seconds_until > threshold:
            return delay
    return None


def run(dry_run):
    if not BASE_URL:
        log("LAUNCHPAD_BASE_URL is not set — nothing to poll against. Exiting.")
        sys.exit(1)

    log("starting — base_url={} dry_run={}".format(BASE_URL, dry_run))
    fired = set()  # (restaurant_id, drop_at) already handled this run

    while True:
        try:
            body = fetch_next()
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            log("couldn't reach the app ({}) — retrying in {:.0f}s".format(exc, IDLE_SECONDS))
            time.sleep(IDLE_SECONDS)
            continue

        entry = body.get("entry")
        if entry is None:
            time.sleep(IDLE_SECONDS)
            continue

        key = (entry["restaurant_id"], entry["drop_at"])
        if key in fired:
            # Already fired; server will start returning the *next* drop once
            # this one's drop_at is behind "now" (plan_alarms only offers
            # upcoming ones) — a short sleep gives it a moment to catch up.
            time.sleep(5)
            continue

        seconds_until = entry["seconds_until"]
        delay = poll_delay(seconds_until)
        if delay is not None:
            time.sleep(min(delay, max(seconds_until, 0.1)))
            continue

        # Inside the final window. Sleep to the lead point, then warm the tab.
        lead_at = seconds_until - LEAD_SECONDS
        if lead_at > 0:
            time.sleep(lead_at)

        log("warming: {} — {}".format(entry["restaurant_name"], entry["booking_url"]))
        open_url(entry["booking_url"], dry_run)

        # Re-check once before committing to the exact moment, in case the
        # plan changed in the last few seconds — unstarred, night filled.
        try:
            refreshed = fetch_next()
            if refreshed.get("entry") and refreshed["entry"]["restaurant_id"] == entry["restaurant_id"]:
                entry = refreshed["entry"]
        except Exception:
            pass  # fall back to what we already have rather than losing the moment

        remaining = entry["seconds_until"]
        if remaining > 0:
            time.sleep(remaining)

        log("GO: {} — {}".format(entry["restaurant_name"], entry["booking_url"]))
        open_url(cache_busted(entry["booking_url"]), dry_run)
        notify(
            "{} is open".format(entry["restaurant_name"]),
            "Books open now for {}.".format(", ".join(entry["target_labels"])),
            dry_run,
        )
        fired.add(key)


def test_notify():
    log("test: opening a page and firing a notification")
    open_url("https://www.google.com", dry_run=False)
    notify(
        "Date Night launchpad",
        "This is a test. If you see a new tab and this notification, the Mac side works.",
        dry_run=False,
    )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Log what would happen; never opens a tab"
    )
    parser.add_argument(
        "--test-notify",
        action="store_true",
        help="Fire one open + notification right now, then exit — confirms the Mac side works",
    )
    args = parser.parse_args()

    if args.test_notify:
        test_notify()
        return

    run(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
