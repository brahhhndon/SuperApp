"""Serve recorded HTTP responses instead of reaching the network.

The other half of `scripts/record_fixtures.py`. That script captured what each
recorded source actually returned on a fixed date; this replays it, so the
scraper tests are deterministic and offline. `SOURCES` below is the list.

Why a snapshot rather than live calls: a test that talks to Eventbrite fails
when Eventbrite has a quiet Tuesday, changes its markup, or rate-limits the
runner — none of which is a defect in this repo. Freezing the input is the only
way "did the parser change" becomes answerable.

Lookup is by source, then URL plus request body. The body matters because
Resident Advisor is a single GraphQL endpoint where the query is the request:
key on URL alone and every page overwrites the last.

An unrecorded request raises rather than returning empty. A parser quietly
receiving nothing looks like a source with no events that day, which is exactly
the failure this suite exists to catch.

**Why this patches `app._http.get` and not an httpx transport.** A transport
would be the more faithful seam — it would exercise redirect following and the
per-host gate as well — but the fixture key is built from the *keyword
arguments*, specifically `params` serialized as JSON, and by the time a request
reaches a transport those are folded into the URL's query string as strings.
`{"limit": 25}` no longer hashes like `limit=25`, so every fixture recorded so
far would become unfindable, and re-recording them is not possible: they are a
snapshot of ten live sites on one particular Saturday. The transport-level
behavior is covered where it belongs, in `tests/test_fetch.py` against
`httpx.MockTransport`.
"""

from __future__ import annotations

import asyncio
import datetime
import gzip
import hashlib
import json
import os
from typing import Any, Dict, List, Optional

import httpx

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

SOURCES = [
    "eventbrite",
    "nyc_events",
    "nyc_parks",
    "reddit",
    "resident_advisor",
    "luma",
    "meetup",
    "donyc",
    "dice",
    "songkick",
    "skint",
]


class MissingFixture(AssertionError):
    """A request nobody recorded. Loud on purpose."""


def _key(url: str, body: str = "") -> str:
    return hashlib.sha1((url + "\x00" + body).encode("utf-8")).hexdigest()[:20]


def _request_body(kwargs: Dict[str, Any]) -> str:
    """Mirrors the recorder's own keying, exactly."""
    for field in ("json", "data", "params"):
        if kwargs.get(field) is not None:
            return json.dumps(kwargs[field], sort_keys=True, default=str)
    return ""


def _response(url: str, status: int, text: str,
              headers: Optional[Dict[str, str]] = None) -> httpx.Response:
    """A real `httpx.Response`, not a stand-in.

    The hand-rolled fake this replaces had to keep pace with whichever attributes
    the parsers happened to touch — and `raise_for_status`, `.json()` and header
    lookup all have real behavior worth replaying rather than approximating.

    Headers are load-bearing, not decoration: reddit treats a non-XML
    content-type as the login wall and returns nothing, so serving empty headers
    made its whole fixture replay as zero events.

    `content-encoding` is the exception, and dropping it is not a shortcut.
    The recorder saved `content-encoding: gzip` truthfully — that is what the
    wire carried — but it saved `response.text`, which is the body *after*
    decompression. Handing httpx both means it tries to gunzip plain HTML and
    fails with "incorrect header check". `requests` never re-applied the header
    to an already-decoded body, so this only surfaced at the conversion, and it
    surfaced as eight sources returning zero events rather than as an error:
    every one of those fetchers wraps its request in `except: return []`.
    The header stays in the fixture as an accurate record of the response; it
    just does not describe the bytes stored beside it.
    """
    replayed = {
        k: v for k, v in (headers or {}).items()
        if k.lower() not in ("content-encoding", "content-length")
    }
    return httpx.Response(
        status_code=status,
        text=text,
        headers=replayed,
        request=httpx.Request("GET", url),
    )


def load(source: str) -> Dict[str, Dict[str, Any]]:
    """Every recorded exchange for one source, keyed for lookup."""
    directory = os.path.join(FIXTURES, source)
    if not os.path.isdir(directory):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for name in os.listdir(directory):
        if not name.endswith(".json.gz"):
            continue
        with gzip.open(os.path.join(directory, name), "rt", encoding="utf-8") as handle:
            payload = json.load(handle)
        out[_key(payload["url"], payload.get("request_body", ""))] = payload
    return out


def available() -> List[str]:
    """Sources with at least one recorded exchange."""
    return [s for s in SOURCES if load(s)]


def manifest() -> Dict[str, Any]:
    path = os.path.join(FIXTURES, "manifest.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


class Replayer:
    """Stands in for `app._http.get` and `app._http.post`."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.recorded = load(source)
        self.requested: List[str] = []
        # Misses are counted as well as raised. Several fetchers wrap their
        # request in a bare `except: return []`, which swallows the exception
        # and turns a missing fixture into "this source had no events today" —
        # indistinguishable from success. Tests assert this is empty.
        self.misses: List[str] = []

    async def __call__(self, url: str, **kwargs: Any) -> httpx.Response:
        body = _request_body(kwargs)
        self.requested.append(url)
        found = self.recorded.get(_key(url, body))
        if found is None:
            self.misses.append(url)
            raise MissingFixture(
                "No recorded response for {} {}{}\n"
                "Re-record with:\n"
                "  python3 scripts/record_fixtures.py --date <date> --only {}".format(
                    self.source,
                    url,
                    " (with body)" if body else "",
                    self.source,
                )
            )
        return _response(
            found["url"], found["status"], found["body"], found.get("headers")
        )


# The day the fixtures were captured. Songkick walks ?page=N forward through
# time and estimates which page holds the target date, so *which pages it asks
# for* depends on the current date — pin the clock or the recorded fixtures stop
# matching as real days pass.
RECORDED_ON = "2026-09-02"


def recorded_on() -> str:
    return manifest().get("recorded_on") or RECORDED_ON


# How many subreddits the recorded corpus covers. Raise this only by recording
# the missing ones — see the note in `install`.
RECORDED_REDDIT_SUBS = 3


def install(monkeypatch, source: str) -> Replayer:
    """Point `app`'s HTTP at the recordings for one source, and stop the clock.

    Both verbs, because Resident Advisor is a POST and wrapping only `get` is
    how its fixture came to be empty while it still reported eight events.

    The clock matters as much as the network. A suite that is offline but still
    reads `datetime.now()` is not deterministic: songkick asked for pages 1-4 on
    the day of recording, pages 1-3 nine days later, and would return nothing at
    all once the target date passed. Both are pinned here, together, because
    both are the same promise.
    """
    import city as app

    replayer = Replayer(source)
    monkeypatch.setattr(app._http, "get", replayer)
    monkeypatch.setattr(app._http, "post", replayer)
    # Politeness delays are for a live server. Reading from disk there is
    # nothing to be polite to, and reddit's 1.5s between subreddits took this
    # suite from 2.4 seconds to 24 the moment it was added. A slow suite is a
    # suite that gets run less.
    monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 0)

    # The corpus was recorded when a search polled three subreddits. It polls
    # six now, and the three without a recording arrive as misses — which the
    # suite is right to report, because a missing fixture is otherwise
    # swallowed by a fetcher's `except: return []` and reads as a quiet day.
    #
    # Pinned rather than re-recorded, for the same reason `_today` is pinned:
    # the fixtures are a snapshot of one moment and the harness holds the world
    # still around them. Re-recording would extend the coverage to all six and
    # is the right move next time the corpus is refreshed — the constant here
    # is what keeps the two in step until then.
    monkeypatch.setattr(app, "REDDIT_MAX_SUBS", RECORDED_REDDIT_SUBS)

    # The per-subreddit cache is a live-server optimization and would make one
    # test's fetch satisfy the next one's, so replays stop being independent.
    app._reddit_cache.clear()

    pinned = datetime.date.fromisoformat(recorded_on())
    monkeypatch.setattr(app, "_today", lambda: pinned)
    # Midday rather than midnight: reddit's window is 21 days wide, so the hour
    # is immaterial to the result, and a midpoint cannot land on the wrong side
    # of a boundary the way 00:00 can.
    monkeypatch.setattr(
        app, "_now_utc",
        lambda: datetime.datetime.combine(
            pinned, datetime.time(12, 0), tzinfo=datetime.timezone.utc
        ),
    )
    return replayer


def run(coro):
    """Drive one coroutine to completion.

    The fetchers are coroutines since the async conversion; the tests around them
    stayed synchronous rather than acquiring an async pytest plugin to await ten
    functions. This is also exactly what `app.search_events_free` does under
    WSGI, so the tests exercise the same entry shape production uses.
    """
    return asyncio.run(coro)


def clear_caches() -> None:
    """Reset the in-process caches between tests.

    city keeps a search cache and a 6MB Dice sitemap in memory on purpose — they
    are why it runs one worker with many threads. Left alone between tests, the
    second test for a source would silently read the first one's result and
    assert nothing.
    """
    import city as app

    # The two real ones, by name rather than by guessing: `_cache` is the shared
    # search-result cache, `_dice_sitemap_cache` holds the ~6MB sitemap with a
    # one-hour TTL. Both are deliberate — they are why the app runs one worker
    # with many threads — and both would let a second test read the first one's
    # result and assert nothing.
    app._cache.clear()
    # Reset to its initial shape, not `.clear()`. The sitemap cache is read as
    # `_dice_sitemap_cache["fetched_at"]` without a default, so emptying the
    # dict turns a stale-cache check into a KeyError.
    app._dice_sitemap_cache["fetched_at"] = 0.0
    app._dice_sitemap_cache["urls"] = []
