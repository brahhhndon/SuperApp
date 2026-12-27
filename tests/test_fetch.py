"""Tests for `core/fetch.py`.

Sync test functions driving `asyncio.run` on purpose: there is no async pytest
plugin in this repo's requirements, and adding one to test four coroutines is a
dependency bought for nothing.
"""

from __future__ import annotations

import asyncio
import gzip
import time

import httpx
import pytest

from core import fetch


def run(coro):
    return asyncio.run(coro)


def fetcher(handler, **kwargs) -> fetch.AsyncFetcher:
    return fetch.AsyncFetcher(transport=httpx.MockTransport(handler), **kwargs)


# ── The redirect default ─────────────────────────────────────────────────────


class TestRedirects:
    """The single most dangerous difference between `requests` and `httpx`.

    requests follows redirects unless told not to; httpx does the opposite. A
    port that misses this raises no error and logs nothing — it parses the empty
    body of a 301 and reports zero events, which is indistinguishable from a
    source having a quiet day. That is precisely the failure the whole fixture
    suite exists to catch, so it is pinned here at the layer that decides it.
    """

    def test_a_redirect_is_followed_to_its_destination(self):
        seen = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(str(request.url))
            if request.url.path == "/events":
                return httpx.Response(301, headers={"Location": "https://x.test/events/"})
            return httpx.Response(200, text="<html>the real page</html>")

        resp = run(fetcher(handler).get("https://x.test/events"))
        assert resp.status_code == 200
        assert "the real page" in resp.text
        assert seen == ["https://x.test/events", "https://x.test/events/"]


# ── Per-host concurrency ─────────────────────────────────────────────────────


class TestPerHostLimit:
    def test_no_more_than_per_host_requests_are_in_flight_at_once(self):
        state = {"now": 0, "peak": 0}

        async def handler(request: httpx.Request) -> httpx.Response:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
            await asyncio.sleep(0.01)
            state["now"] -= 1
            return httpx.Response(200, text="ok")

        client = fetch.AsyncFetcher(transport=httpx.MockTransport(handler), per_host=2)
        run(fetch.gather_map(lambda i: client.get(f"https://x.test/{i}"), range(8)))
        assert state["peak"] <= 2

    def test_the_cap_is_per_host_so_other_hosts_are_not_held_up(self):
        """A slow origin must not serialize the rest of the fan-out. city reads
        ten sources at once and one of them is routinely the slowest."""
        hosts = {"slow.test": 0, "fast.test": 0}
        concurrent = {"fast.test": 0}

        async def handler(request: httpx.Request) -> httpx.Response:
            host = request.url.host
            hosts[host] += 1
            if host == "slow.test":
                await asyncio.sleep(0.05)
            else:
                concurrent["fast.test"] = max(concurrent["fast.test"], hosts["fast.test"])
            return httpx.Response(200, text="ok")

        client = fetch.AsyncFetcher(transport=httpx.MockTransport(handler), per_host=1)
        urls = ["https://slow.test/a", "https://slow.test/b"] + [
            f"https://fast.test/{i}" for i in range(4)
        ]
        run(fetch.gather_map(client.get, urls))
        assert hosts["slow.test"] == 2
        assert hosts["fast.test"] == 4

    def test_semaphores_are_rebuilt_when_the_loop_changes(self):
        """Under WSGI every request gets its own `asyncio.run`, so the loop the
        semaphores were created for is gone by the next one. Reusing a semaphore
        across loops is the classic way this breaks — and it breaks on the second
        request, not the first, which makes it a production-only failure."""
        client = fetcher(lambda request: httpx.Response(200, text="ok"), per_host=1)
        for _ in range(3):
            assert run(client.get("https://x.test/")).status_code == 200


# ── gather_map ───────────────────────────────────────────────────────────────


class TestGatherMap:
    def test_results_keep_the_order_of_their_inputs(self):
        """`pool.map` guaranteed this and the callers rely on it — eventbrite
        appends pages 2..N in order and de-duplicates on the assumption that
        page edges overlap with their neighbors."""

        async def slow_first(n: int) -> int:
            await asyncio.sleep(0.02 if n == 0 else 0)
            return n * 10

        assert run(fetch.gather_map(slow_first, range(5))) == [0, 10, 20, 30, 40]

    def test_one_failure_does_not_take_down_the_batch(self):
        async def sometimes(n: int) -> int:
            if n == 2:
                raise ValueError("page 2 is broken")
            return n

        assert run(fetch.gather_map(sometimes, range(4))) == [0, 1, None, 3]

    def test_an_empty_batch_does_no_work(self):
        async def never(_):  # pragma: no cover - must not run
            raise AssertionError("called with nothing to do")

        assert run(fetch.gather_map(never, [])) == []

    def test_cancellation_is_not_swallowed(self):
        """Turning CancelledError into None would report a canceled search as a
        batch of empty pages and let it keep going."""

        async def canceled(_):
            raise asyncio.CancelledError()

        with pytest.raises(asyncio.CancelledError):
            run(fetch.gather_map(canceled, [1]))


# ── gather_labeled ──────────────────────────────────────────────────────────


class TestGatherLabeled:
    def test_every_job_is_keyed_by_its_label(self):
        async def one(x):
            return [x]

        out = run(fetch.gather_labeled([("a", one, (1,)), ("b", one, (2,))]))
        assert out == {"a": [1], "b": [2]}

    def test_a_failing_source_is_reported_and_omitted(self):
        """One source being down is an ordinary Saturday. It must cost that
        source's events and nothing else."""
        errors = []

        async def ok(x):
            return [x]

        async def boom(_):
            raise RuntimeError("songkick timed out")

        out = run(
            fetch.gather_labeled(
                [("good", ok, (1,)), ("bad", boom, (0,))],
                on_error=lambda label, exc: errors.append((label, str(exc))),
            )
        )
        assert out == {"good": [1]}
        assert errors == [("bad", "songkick timed out")]

    def test_jobs_really_do_run_together(self):
        """Ten sources in series would be ten timeouts deep in the worst case."""

        async def slow(_):
            await asyncio.sleep(0.05)
            return 1

        jobs = [(str(i), slow, (i,)) for i in range(6)]
        began = time.monotonic()
        run(fetch.gather_labeled(jobs))
        assert time.monotonic() - began < 0.2


# ── Failure handling stays at the call site ──────────────────────────────────


class TestNoHiddenPolicy:
    def test_a_404_is_returned_not_raised(self):
        """reddit reads 429 itself and skips that subreddit quietly; eventbrite
        returns "" for a bad page. Raising here would overrule both."""
        resp = run(fetcher(lambda r: httpx.Response(429, text="slow down")).get("https://x.test/"))
        assert resp.status_code == 429

    def test_nothing_is_retried(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(503, text="")

        run(fetcher(handler).get("https://x.test/"))
        assert len(calls) == 1


class TestOneSlowJobCannotHoldTheRest:
    """A gather is only as fast as its slowest member.

    That is fine until one member can take minutes. city's search fans out to
    twelve sources, one of which calls a language model and can spend a whole
    provider failover getting there — and Cloudflare returns 524 to the reader
    if the origin takes more than 100 seconds. A per-job deadline is what keeps
    one slow source from emptying the page for every other.
    """

    def test_a_slow_job_is_dropped_and_the_rest_survive(self):
        async def slow():
            await asyncio.sleep(5)
            return ["never arrives"]

        async def quick(value):
            return [value]

        errors = []
        out = asyncio.run(fetch.gather_labeled(
            [("slow", slow, ()), ("fast", quick, ("here",))],
            on_error=lambda label, exc: errors.append((label, type(exc).__name__)),
            timeout=0.05,
        ))
        assert out == {"fast": ["here"]}
        assert errors == [("slow", "TimeoutError")]

    def test_the_deadline_is_per_job_not_for_the_whole_gather(self):
        """Two jobs each just inside the limit must both survive — they run
        concurrently, so the budget is not shared."""
        async def nearly(value):
            await asyncio.sleep(0.05)
            return [value]

        out = asyncio.run(fetch.gather_labeled(
            [("a", nearly, ("a",)), ("b", nearly, ("b",))], timeout=0.5))
        assert out == {"a": ["a"], "b": ["b"]}

    def test_no_timeout_means_no_deadline(self):
        """The parameter is opt-in; existing callers are unchanged."""
        async def slowish():
            await asyncio.sleep(0.05)
            return ["fine"]

        out = asyncio.run(fetch.gather_labeled([("s", slowish, ())]))
        assert out == {"s": ["fine"]}

    def test_a_timed_out_job_is_reported_as_a_timeout(self):
        """city prints a different line for this than for a fetch that raised —
        "gave up after 45s" is a different problem from "the site is down"."""
        async def hangs():
            await asyncio.sleep(5)

        seen = []
        asyncio.run(fetch.gather_labeled(
            [("hangs", hangs, ())],
            on_error=lambda label, exc: seen.append(exc), timeout=0.05))
        assert isinstance(seen[0], asyncio.TimeoutError)


# ── Capped reads ─────────────────────────────────────────────────────────────


class TestGetCapped:
    """For URLs taken from someone else's page: the body is bounded."""

    def test_a_body_under_the_cap_is_returned_whole(self):
        def handler(request):
            return httpx.Response(200, text="<p>short</p>")

        resp = run(fetcher(handler).get_capped("https://x.test/a", max_bytes=100))
        assert resp.status_code == 200
        assert resp.text == "<p>short</p>"

    def test_a_body_over_the_cap_raises(self):
        def handler(request):
            return httpx.Response(200, content=b"x" * 5000)

        with pytest.raises(fetch.ResponseTooLarge):
            run(fetcher(handler).get_capped("https://x.test/big", max_bytes=1000))

    def test_a_redirect_is_handed_back_when_asked_not_to_follow(self):
        def handler(request):
            return httpx.Response(302, headers={"Location": "http://10.0.0.1/"})

        resp = run(fetcher(handler).get_capped("https://x.test/r", max_bytes=100,
                                               follow_redirects=False))
        assert resp.status_code == 302
        assert resp.headers["location"] == "http://10.0.0.1/"

    def test_a_small_reply_that_unpacks_to_a_huge_one_is_stopped(self):
        def handler(request):
            assert request.headers["accept-encoding"] == "gzip, deflate"
            return httpx.Response(200, headers={"content-encoding": "gzip"}, content=gzip.compress(b"x" * 5000))

        with pytest.raises(fetch.ResponseTooLarge):
            run(fetcher(handler).get_capped("https://x.test/big", max_bytes=1000))
        assert run(fetcher(handler).get_capped("https://x.test/ok", max_bytes=5000)).text == "x" * 5000

    def test_it_asks_the_address_that_was_checked_then_the_next(self):
        asked = []

        def handler(request):
            asked.append((request.url.host, request.headers["host"], request.extensions["sni_hostname"]))
            if len(asked) == 1:
                raise httpx.ConnectError("no route")
            return httpx.Response(200, text="ok")

        resp = run(fetcher(handler).get_capped("https://x.test/a", max_bytes=100, addresses=["192.0.2.1", "192.0.2.2"]))
        assert resp.text == "ok"
        assert asked == [("192.0.2.1", "x.test", "x.test"), ("192.0.2.2", "x.test", "x.test")]
