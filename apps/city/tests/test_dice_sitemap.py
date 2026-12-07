"""Dice's sitemap cache: overlapping cold-cache searches must both finish.

Until Nov 15 the cache held a `threading.Lock` across the sitemap downloads.
A second coroutine on the same event loop reaching that `with` blocked the
loop's only thread, so the first could never resume to release it, and every
section in the process stopped answering until the container restarted.

The overlap is run in a worker thread with a join timeout: a frozen loop
cannot fire its own `asyncio.wait_for`, so the test would hang instead of fail.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

import city as app


SITEMAP = (
    "<urlset>"
    "<url><loc>https://dice.fm/event/abc-1st-dec-show-new-york-tickets</loc></url>"
    "<url><loc>http://192.168.1.20:8989/event/x</loc></url>"
    "<url><loc>https://evil.example/event/y</loc></url>"
    "<url><loc>https://dice.fm/about</loc></url>"
    "</urlset>"
)


class Resp:
    text = SITEMAP

    def raise_for_status(self):
        pass


@pytest.fixture
def cold_cache(monkeypatch):
    monkeypatch.setitem(app._dice_sitemap_cache, "fetched_at", 0.0)
    monkeypatch.setitem(app._dice_sitemap_cache, "urls", [])
    app._dice_sitemap_inflight.clear()
    yield
    app._dice_sitemap_inflight.clear()


def _run_in_thread(coro_factory, timeout=5.0):
    box = {}

    def target():
        try:
            box["result"] = asyncio.run(coro_factory())
        except BaseException as exc:  # pragma: no cover - reported below
            box["error"] = exc

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(timeout)
    return t.is_alive(), box


class TestOverlappingColdCache:
    def test_two_overlapping_calls_both_finish_and_download_once(self, monkeypatch, cold_cache):
        asked = []

        async def slow_get(url, **kwargs):
            asked.append(url)
            await asyncio.sleep(0.05)
            return Resp()

        monkeypatch.setattr(app._http, "get", slow_get)

        async def both():
            return await asyncio.gather(app._dice_event_urls({}), app._dice_event_urls({}))

        hung, box = _run_in_thread(both)
        assert not hung, "the event loop froze: two cold-cache Dice calls deadlocked"
        assert "error" not in box, box.get("error")
        first, second = box["result"]
        assert first == second
        assert set(first) == {"https://dice.fm/event/abc-1st-dec-show-new-york-tickets"}
        # One download shared by both callers, not two.
        assert len(asked) == len(app._DICE_SITEMAPS)

    def test_a_fresh_cache_is_returned_without_a_request(self, monkeypatch, cold_cache):
        async def explode(url, **kwargs):
            raise AssertionError("fetched with a fresh cache")

        monkeypatch.setattr(app._http, "get", explode)
        monkeypatch.setitem(app._dice_sitemap_cache, "fetched_at", app._time.time())
        monkeypatch.setitem(app._dice_sitemap_cache, "urls", ["https://dice.fm/event/z"])
        assert asyncio.run(app._dice_event_urls({})) == ["https://dice.fm/event/z"]


class TestOnlyDiceEventPagesAreKept:
    @pytest.mark.parametrize("url, ok", [
        ("https://dice.fm/event/abc-new-york-tickets", True),
        ("https://www.dice.fm/event/abc", True),
        ("http://192.168.1.20/event/abc", False),
        ("https://dice.fm.evil.example/event/abc", False),
        ("https://evil.example/dice.fm/event/abc", False),
        ("https://dice.fm/bundle/abc", False),
    ])
    def test_host_and_path(self, url, ok):
        assert app._is_dice_event_url(url) is ok
