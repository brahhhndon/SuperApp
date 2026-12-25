"""Serving a stale answer while fetching a fresh one behind it.

The TTL is fifteen minutes and a full harvest is twelve sources over the
network, so every visit outside that window paid the whole wait — which is most
visits, because nobody opens this app four times an hour. A scheduled pre-warm
would have helped for fifteen minutes a day.

What is tested here is mostly the edges, because the happy path is obvious and
the edges are where this pattern goes wrong: a stampede of refreshes, a stale
answer served forever, a background failure taking down the request that
triggered it, or the cached payload being mutated so every later reader is told
it is stale.
"""

from __future__ import annotations

import asyncio

import pytest

import city as app


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    app._cache.clear()
    app._refreshing.clear()
    monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 0)
    yield
    app._cache.clear()
    app._refreshing.clear()


def stub_sources(monkeypatch, counter=None):
    """Every fetcher returns nothing, and counts how often it was asked."""
    async def nothing(*a, **k):
        if counter is not None:
            counter.append(1)
        return []

    for name in ("_fetch_eventbrite", "_fetch_nyc_parks", "_fetch_nyc_parks_programs",
                 "_fetch_ra", "_fetch_luma", "_fetch_meetup",
                 "_fetch_donyc", "_fetch_dice", "_fetch_songkick",
                 "_fetch_ticketmaster", "_fetch_skint"):
        monkeypatch.setattr(app, name, nothing)


def age_the_cache(seconds):
    """Push every cached entry back in time."""
    import time

    with app._cache_lock:
        for key, (stored_at, payload) in list(app._cache.items()):
            app._cache[key] = (stored_at - seconds, payload)


async def search():
    return await app.search_events_free("greenpoint", "2026-09-12")


class TestAFreshAnswerIsJustServed:
    def test_a_second_search_inside_the_ttl_does_not_refetch(self, monkeypatch):
        calls = []
        stub_sources(monkeypatch, calls)
        asyncio.run(search())
        before = len(calls)
        asyncio.run(search())
        assert len(calls) == before

    def test_a_fresh_answer_is_not_marked_stale(self, monkeypatch):
        stub_sources(monkeypatch)
        asyncio.run(search())
        out = asyncio.run(search())
        assert "stale_seconds" not in out["data"]


class TestAStaleAnswerIsServedImmediately:
    def test_it_comes_back_without_refetching_first(self, monkeypatch):
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._CACHE_TTL_SECONDS + 60)

        async def drive():
            calls = []
            stub_sources(monkeypatch, calls)
            out = await search()
            # Answered before the refresh has had a chance to run.
            assert calls == []
            return out

        out = asyncio.run(drive())
        assert out["success"] is True
        assert out["data"]["stale_seconds"] >= app._CACHE_TTL_SECONDS

    def test_the_cached_copy_is_not_marked(self, monkeypatch):
        """The payload in the cache is shared. Marking it in place would make
        every later hit — including fresh ones after a refresh — claim to be
        stale."""
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._CACHE_TTL_SECONDS + 60)
        asyncio.run(search())
        cached, _age = app._cache_peek(app._cache_key("greenpoint", "2026-09-12", False, app._ticketmaster_key()))
        assert "stale_seconds" not in cached["data"]

    def test_something_too_old_is_not_served_at_all(self, monkeypatch):
        """There is an age past which a stale answer is worse than a wait —
        last night's listings shown as tonight's is a wrong answer, not a fast
        one."""
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._STALE_MAX_SECONDS + 60)

        calls = []
        stub_sources(monkeypatch, calls)
        out = asyncio.run(search())
        assert calls, "it should have refetched rather than serving something ancient"
        assert "stale_seconds" not in out["data"]


class TestTheRefreshBehindIt:
    def test_it_actually_refetches(self, monkeypatch):
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._CACHE_TTL_SECONDS + 60)

        calls = []
        stub_sources(monkeypatch, calls)

        async def drive():
            await search()
            # Let the background task run to completion.
            for _ in range(50):
                await asyncio.sleep(0)
                if not app._refreshing:
                    break

        asyncio.run(drive())
        assert calls, "the background refresh never ran"

    def test_ten_stale_hits_start_one_refresh(self, monkeypatch):
        """Without the in-flight set, every page load inside a stale window
        starts a full harvest — the stampede the cache exists to prevent,
        arriving through a different door.

        Counted as *harvests*, not as entries in `_refreshing`. The first
        version of this test asserted `len(_refreshing) <= 1`, which is a set
        holding one key and is therefore true with the guard removed: it passed
        against the bug it was written for.
        """
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._CACHE_TTL_SECONDS + 60)

        harvests = []

        async def counting_fetch(*a, **k):
            harvests.append(1)
            return []

        monkeypatch.setattr(app, "_fetch_dice", counting_fetch)

        async def drive():
            for _ in range(10):
                await search()
            for _ in range(200):
                await asyncio.sleep(0)
                if not app._refreshing:
                    break

        asyncio.run(drive())
        assert len(harvests) == 1, (
            "ten stale hits started {} harvests — the in-flight guard is not "
            "holding".format(len(harvests)))

    def test_a_failing_refresh_does_not_break_the_request(self, monkeypatch):
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._CACHE_TTL_SECONDS + 60)

        async def boom(*a, **k):
            raise RuntimeError("the network fell over")

        monkeypatch.setattr(app, "_fetch_dice", boom)

        async def drive():
            out = await search()
            for _ in range(50):
                await asyncio.sleep(0)
                if not app._refreshing:
                    break
            return out

        out = asyncio.run(drive())
        assert out["success"] is True

    def test_a_refresh_leaves_no_key_stuck_in_flight(self, monkeypatch):
        """A key never removed from `_refreshing` means that search is never
        refreshed again for the life of the process."""
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._CACHE_TTL_SECONDS + 60)

        async def drive():
            await search()
            for _ in range(50):
                await asyncio.sleep(0)
                if not app._refreshing:
                    break

        asyncio.run(drive())
        assert app._refreshing == set()

    def test_the_refresh_does_not_serve_itself_from_the_cache(self, monkeypatch):
        """`_bypass_cache` exists for exactly this: without it the background
        task reads the stale entry it was sent to replace and returns happily
        without fetching anything."""
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._CACHE_TTL_SECONDS + 60)

        calls = []
        stub_sources(monkeypatch, calls)

        async def drive():
            await search()
            for _ in range(50):
                await asyncio.sleep(0)
                if not app._refreshing:
                    break

        asyncio.run(drive())
        assert calls, "the refresh short-circuited on the entry it was replacing"


class TestOpeningTheTabAsksNoSource:
    """2026-11-06: "I would also love if NYC Today didn't run until I
    told it to." Opening the tab asks for `cached_only`: the answer already
    here, or none, and never a source."""

    def peek(self):
        return asyncio.run(app.search_events_free("greenpoint", "2026-09-12", _cached_only=True))

    def test_with_nothing_cached_it_says_so_and_asks_nobody(self, monkeypatch):
        calls = []
        stub_sources(monkeypatch, calls)
        out = self.peek()
        assert out["success"] and out["data"]["not_searched"] and out["data"]["events"] == []
        assert calls == [] and app._refreshing == set()

    def test_a_fresh_answer_is_served(self, monkeypatch):
        stub_sources(monkeypatch)
        asyncio.run(search())
        out = self.peek()
        assert "not_searched" not in out["data"] and "stale_seconds" not in out["data"]
        assert out["data"]["refreshing"] is False

    def test_a_stale_answer_is_served_without_a_refresh_behind_it(self, monkeypatch):
        calls = []
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(2 * 3600)
        stub_sources(monkeypatch, calls)
        out = self.peek()
        assert out["data"]["stale_seconds"] >= 2 * 3600 and out["data"]["refreshing"] is False
        assert calls == [] and app._refreshing == set()

    def test_too_old_is_not_served(self, monkeypatch):
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(app._STALE_MAX_SECONDS + 60)
        assert self.peek()["data"]["not_searched"]

    def test_a_search_that_serves_stale_says_it_is_refreshing(self, monkeypatch):
        stub_sources(monkeypatch)
        asyncio.run(search())
        age_the_cache(2 * 3600)
        assert asyncio.run(search())["data"]["refreshing"] is True

    def test_the_route_doesnt_count_a_peek_as_a_search(self, monkeypatch):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        stub_sources(monkeypatch)
        monkeypatch.setattr(app, "_rate_limited", lambda ip: True)
        api = FastAPI()
        api.include_router(app.api_router, prefix="/api/city")
        client = TestClient(api)
        assert client.post("/api/city/events", json={"date": "2026-09-12", "cached_only": True}).json()["success"]
        assert client.post("/api/city/events", json={"date": "2026-09-12"}).status_code == 429


class TestTheKeyFollowsTheScopedSources:
    """The local blogs are asked per neighborhood, so the cache
    cannot be shared between neighborhoods that ask different ones (review of
    2026-11-20, L5)."""

    @staticmethod
    def _key(hood):
        return app._cache_key(hood, "2026-09-12", False, "")

    def test_the_key_carries_what_the_blogs_were_asked(self):
        for hood in app.NEIGHBORHOOD_BOROUGH:
            scoped = app._boroughs_for_search(hood)
            outlets = app._blog_outlets(scoped, hood)
            key = self._key(hood)
            assert key[-1] == tuple(o.key for o in outlets[:app.LOCAL_BLOGS_MAX_SOURCES]), hood

    def test_another_neighborhood_is_not_served_greenpoints_answer(self, monkeypatch):
        other = next(h for h in app.NEIGHBORHOOD_BOROUGH if self._key(h) != self._key("greenpoint"))
        monkeypatch.setattr(app, "_ticketmaster_key", lambda: "")
        calls = []
        stub_sources(monkeypatch, calls)
        asyncio.run(app.search_events_free("greenpoint", "2026-09-12"))
        before = len(calls)
        asyncio.run(app.search_events_free(other, "2026-09-12"))
        assert len(calls) > before, "{} was served Greenpoint's cached answer".format(other)


class TestAnOutageKeepsTheLastAnswer:
    GOOD = {"success": True, "data": {"events": [{"title": "A show"}], "summary": "Found 1"}}

    def key(self):
        return app._cache_key("greenpoint", "2026-09-12", False, app._ticketmaster_key())

    def test_an_empty_refresh_does_not_replace_it(self, monkeypatch):
        stub_sources(monkeypatch)
        monkeypatch.setattr(app, "_fetch_local_blogs", app._fetch_skint)
        app._cache_put(self.key(), self.GOOD)
        age_the_cache(3600)
        got = asyncio.run(app.search_events_free("greenpoint", "2026-09-12", _bypass_cache=True))
        assert got["data"]["events"] == self.GOOD["data"]["events"]
        assert got["data"]["stale_seconds"] >= 3600
        assert app._cache_peek(self.key())[0] is self.GOOD

    def test_an_empty_answer_with_a_failed_source_is_not_kept(self, monkeypatch):
        stub_sources(monkeypatch)
        monkeypatch.setattr(app, "_fetch_local_blogs", app._fetch_skint)

        async def down(*a, **k):
            raise RuntimeError("down")

        monkeypatch.setattr(app, "_fetch_luma", down)
        assert asyncio.run(search())["data"]["events"] == []
        assert app._cache_peek(self.key()) == (None, None)

    def test_two_identical_searches_ask_once(self, monkeypatch):
        asked = []
        stub_sources(monkeypatch)
        monkeypatch.setattr(app, "_fetch_local_blogs", app._fetch_skint)

        async def slow(*a, **k):
            asked.append(1)
            await asyncio.sleep(0.02)
            return []

        monkeypatch.setattr(app, "_fetch_luma", slow)

        async def both():
            return await asyncio.gather(search(), search())

        first, second = asyncio.run(both())
        assert first is second and asked == [1] and not app._harvests
