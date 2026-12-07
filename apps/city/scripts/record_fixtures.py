#!/usr/bin/env python3
"""Record real HTTP responses from the ten event sources, once.

This is the Phase 3 entry requirement. `apps/city/app.py` is ~2,000 lines of
parsing against live websites with nothing checking it, and the rewrite cannot
be verified without a frozen copy of what those sites actually return.

    python3 apps/city/scripts/record_fixtures.py --date 2026-09-12

Every outbound request goes through one pooled `core.fetch.AsyncFetcher` as
`app._http`, so wrapping its two verbs catches all of them. Each response is
written to
`apps/city/tests/fixtures/<source>/<sha1-of-url>.json.gz` with its URL, status
and body. `tests/test_sources.py` then replays them with no network at all.

**Run this rarely.** It hits ten public sites for real. The recorded snapshot is
the point: tests must not depend on what Eventbrite is showing today, and a
scraper test that talks to the internet fails for reasons that have nothing to
do with the code.

Sources that fail are reported and skipped rather than aborting the run — a
site being down today should not stop the other nine being captured.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import asyncio
import sys
import time
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
CITY = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(CITY))
sys.path.insert(0, CITY)
sys.path.insert(0, REPO)

FIXTURES = os.path.join(CITY, "tests", "fixtures")

# Bodies above this are stored but flagged. Dice's sitemap is ~6MB of XML and
# the app caches it in process memory for exactly that reason; it compresses to
# a fraction of that, but it is worth knowing which fixture is the heavy one.
LARGE_BODY = 1_000_000


def url_key(url: str, body: str = "") -> str:
    """A stable filename for a request.

    Hashed rather than sanitized: these carry query strings, and a readable name
    would collide. The body is part of the key because Resident Advisor is a
    GraphQL endpoint — one URL, many different queries, completely different
    responses. Keying on the URL alone would have every RA page overwrite the
    last.
    """
    return hashlib.sha1((url + "\x00" + body).encode("utf-8")).hexdigest()[:20]


class Recorder:
    """Wraps `req.get`, passes calls through, and writes what came back."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.saved = 0
        self.bytes = 0

    def wrap(self, real, method: str):
        """The fetchers are coroutines now, so the wrapper is one too.

        Deliberately wrapping the fetcher's `get`/`post` rather than installing
        an httpx transport: the fixture key is built from the *kwargs* — the
        `params` dict as JSON — and by the time a request reaches a transport
        those have been folded into the URL's query string with their types
        flattened to strings. `{"limit": 25}` and `limit=25` do not hash alike,
        and every existing fixture would stop being findable.
        """

        async def call(url, **kwargs):
            response = await real(url, **kwargs)
            try:
                self._save(url, response, method, kwargs)
            except Exception as exc:  # never let recording break the fetch
                print("      ! could not save {}: {}".format(url[:60], exc))
            return response

        return call

    # Only headers a parser actually branches on. Reddit rejects anything whose
    # content-type is not XML -- that is how it tells a feed from a login wall --
    # so dropping headers made its fixture replay as zero events. Deliberately an
    # allow-list rather than everything: Set-Cookie and auth headers have no
    # business being committed to a repository.
    KEEP_HEADERS = ("content-type", "content-encoding", "content-language")

    @classmethod
    def safe_headers(cls, response) -> Dict[str, str]:
        return {
            k.lower(): v
            for k, v in response.headers.items()
            if k.lower() in cls.KEEP_HEADERS
        }

    @staticmethod
    def request_body(kwargs: Dict[str, Any]) -> str:
        """What distinguishes two POSTs to the same endpoint. `json=` is what
        the GraphQL sources use; `data=` and `params=` are covered for
        completeness so a future source cannot silently collide."""
        for field in ("json", "data", "params"):
            if kwargs.get(field) is not None:
                return json.dumps(kwargs[field], sort_keys=True, default=str)
        return ""

    def _save(self, url: str, response, method: str, kwargs: Dict[str, Any]) -> None:
        directory = os.path.join(FIXTURES, self.source)
        os.makedirs(directory, exist_ok=True)
        body = response.text
        request_body = self.request_body(kwargs)
        payload = {
            "url": url,
            "method": method,
            "request_body": request_body,
            "status": response.status_code,
            "headers": self.safe_headers(response),
            "body": body,
        }
        path = os.path.join(directory, url_key(url, request_body) + ".json.gz")
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            json.dump(payload, handle)
        self.saved += 1
        self.bytes += len(body)
        flag = "  (large)" if len(body) > LARGE_BODY else ""
        print("      saved {:>8,} bytes  {} {}{}".format(len(body), method, url[:60], flag))


def record(date: str, weekend: bool, only: List[str]) -> Dict[str, Any]:
    import city as app

    real_get = app._http.get
    real_post = app._http.post
    results: Dict[str, Any] = {}

    jobs = [
        ("eventbrite", app._fetch_eventbrite, ("greenpoint", date, weekend)),
        ("nyc_events", app._fetch_nyc_parks, (date, weekend)),
        ("nyc_parks", app._fetch_nyc_parks_programs, (date, weekend)),
        ("reddit", app._fetch_reddit, ("greenpoint", date, weekend)),
        ("resident_advisor", app._fetch_ra, (date, weekend)),
        ("luma", app._fetch_luma, (date, weekend)),
        ("meetup", app._fetch_meetup, (date, weekend)),
        ("donyc", app._fetch_donyc, (date, weekend)),
        ("dice", app._fetch_dice, (date, weekend)),
        ("songkick", app._fetch_songkick, (date, weekend)),
        # The skint records only its feed. The extraction is a model call, not
        # HTTP, so there is nothing to snapshot there — and a recorded model
        # answer would pin the model rather than the parsing.
        ("skint", app._fetch_skint, (date, weekend)),
    ]
    if only:
        jobs = [j for j in jobs if j[0] in only]

    for name, fn, args in jobs:
        print("\n[{}]".format(name))
        recorder = Recorder(name)
        # Both verbs: Resident Advisor is a GraphQL POST, and wrapping only
        # `get` recorded nothing for it while still reporting eight events —
        # a source that looked captured and was not.
        app._http.get = recorder.wrap(real_get, "GET")
        app._http.post = recorder.wrap(real_post, "POST")
        started = time.time()
        try:
            events = asyncio.run(fn(*args))
            results[name] = {
                "ok": True,
                "date": date,
                "events": len(events),
                "requests": recorder.saved,
                "seconds": round(time.time() - started, 1),
            }
            print("      -> {} events from {} request(s) in {}s".format(
                len(events), recorder.saved, results[name]["seconds"]))
        except Exception as exc:
            results[name] = {
                "ok": False,
                "error": "{}: {}".format(type(exc).__name__, exc),
                "requests": recorder.saved,
            }
            print("      -> FAILED {}".format(results[name]["error"]))
        finally:
            app._http.get = real_get
            app._http.post = real_post
        # Ten sources in quick succession from one IP is what gets an address
        # rate-limited. The app itself caps concurrency for the same reason.
        time.sleep(2)

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date",
        required=True,
        help="the day to record, YYYY-MM-DD. Pick one a week or two out so the "
             "sources have events to return.",
    )
    parser.add_argument("--weekend", action="store_true", help="record a Fri-Mon range")
    parser.add_argument(
        "--only", default="", help="comma-separated source names, for re-recording one"
    )
    args = parser.parse_args()

    only = [s.strip() for s in args.only.split(",") if s.strip()]
    print("Recording fixtures for {}{}".format(args.date, " (weekend)" if args.weekend else ""))
    print("into {}".format(FIXTURES))

    results = record(args.date, args.weekend, only)

    manifest_path = os.path.join(FIXTURES, "manifest.json")
    os.makedirs(FIXTURES, exist_ok=True)
    manifest: Dict[str, Any] = {}
    if os.path.exists(manifest_path):
        with open(manifest_path, encoding="utf-8") as handle:
            manifest = json.load(handle)
    manifest.setdefault("recordings", {})
    # Re-recording one source (`--only`) after its site changed cannot go back
    # to the corpus's day: a past date's listings are gone (Do NYC answers a
    # bare shell for one). So that source keeps its own `date` in its entry and
    # the corpus's date stays the one every other recording was taken on.
    if not only or "date" not in manifest:
        manifest["date"] = args.date
        manifest["weekend"] = args.weekend
    manifest["recordings"].update(results)
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)

    print("\n" + "=" * 60)
    ok = [n for n, r in results.items() if r.get("ok")]
    bad = [n for n, r in results.items() if not r.get("ok")]
    for name in sorted(ok):
        print("  ok    {:<18} {:>4} events, {} request(s)".format(
            name, results[name]["events"], results[name]["requests"]))
    for name in sorted(bad):
        print("  FAIL  {:<18} {}".format(name, results[name]["error"]))
    print("\n{} of {} sources recorded".format(len(ok), len(results)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
