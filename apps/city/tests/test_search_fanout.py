"""The fan-out that replaced the thread pool.

`search_events_free` used to submit eleven fetchers to a `ThreadPoolExecutor`
and merge them in completion order. It is a coroutine now that awaits them all
on the caller's loop and merges in `jobs` order. This covers the seam itself —
the pieces either side of it are covered by `test_sources.py` (parsing) and
`tests/test_fetch.py` in the repo root (transport behavior).

Nothing here touches the network: every source is replaced by a coroutine that
returns a fixed list.
"""

from __future__ import annotations

import asyncio

import pytest

import city as app
from tests import replay


SOURCES = [
    "_fetch_eventbrite", "_fetch_nyc_parks", "_fetch_nyc_parks_programs",
    "_fetch_reddit", "_fetch_ra", "_fetch_luma", "_fetch_meetup",
    "_fetch_donyc", "_fetch_dice", "_fetch_songkick", "_fetch_ticketmaster",
]


def event(title: str, source: str, date: str = "2026-09-12") -> dict:
    return {
        "title": title,
        "source": source,
        "_event_date": date,
        "date": date,
        "venue": "Somewhere",
        "address": "123 Franklin St, Brooklyn, NY 11222",
        "zip_code": "11222",
        "category": "Music",
        "url": "https://example.test/" + title.replace(" ", "-"),
        "price": "Free",
    }


@pytest.fixture(autouse=True)
def _clean():
    replay.clear_caches()
    yield
    replay.clear_caches()


def stub_all(monkeypatch, batches: dict) -> None:
    """Replace every fetcher with a coroutine returning a canned batch.

    A source absent from `batches` returns []. Anything that raises is passed
    through as a coroutine that raises, so failure paths can be exercised too.
    """
    for name in SOURCES:
        payload = batches.get(name, [])

        async def fetcher(*args, _payload=payload, **kwargs):
            if isinstance(_payload, Exception):
                raise _payload
            return list(_payload)

        monkeypatch.setattr(app, name, fetcher)


def search(**kwargs):
    """Run a search and hand back the events. `search_events_free` answers
    `{"success": True, "data": {...}}` — the envelope the route returns."""
    defaults = dict(
        neighborhood="greenpoint",
        date_str="2026-09-12",
    )
    defaults.update(kwargs)
    payload = replay.run(app.search_events_free(**defaults))
    assert payload["success"] is True
    return payload["data"]


# ── The seam ─────────────────────────────────────────────────────────────────


class TestFanOut:
    def test_every_source_contributes(self, monkeypatch):
        stub_all(monkeypatch, {
            "_fetch_luma": [event("Luma show", "Luma")],
            "_fetch_donyc": [event("DoNYC show", "Do NYC")],
        })
        titles = {e["title"] for e in search()["events"]}
        assert titles == {"Luma show", "DoNYC show"}

    def test_a_failing_source_costs_only_its_own_events(self, monkeypatch):
        """One site being down is an ordinary Saturday. It must not empty the
        page — which is what an unhandled exception in the old pool would have
        done had the fetchers not each swallowed their own."""
        stub_all(monkeypatch, {
            "_fetch_songkick": RuntimeError("songkick timed out"),
            "_fetch_luma": [event("Luma show", "Luma")],
        })
        assert [e["title"] for e in search()["events"]] == ["Luma show"]

    def test_sources_merge_in_a_deterministic_order(self, monkeypatch):
        """The behavior change worth knowing about.

        Under threads, sources merged in *completion* order — whichever site
        answered first. `_dedupe_events` keeps the first of a duplicate pair, so
        two identical searches could credit the same event to different sources
        depending on network timing. Now the order is the `jobs` list, every
        time.
        """
        same = "Bar Night"
        stub_all(monkeypatch, {
            # Eventbrite is first in `jobs`, Songkick is tenth.
            "_fetch_eventbrite": [event(same, "Eventbrite")],
            "_fetch_songkick": [event(same, "Songkick")],
        })
        for _ in range(5):
            replay.clear_caches()
            events = search()["events"]
            assert len(events) == 1
            assert events[0]["source"] == "Eventbrite"

    def test_a_source_that_found_nothing_is_not_a_broken_source(self, monkeypatch):
        """`gather_labelled` omits a source that *raised* and keeps one that
        returned []. `raw_source_counts` depends on the difference: a quiet
        Saturday and an outage look identical in the health table otherwise."""
        stub_all(monkeypatch, {"_fetch_luma": [event("Luma show", "Luma")]})
        data = search()
        assert [e["title"] for e in data["events"]] == ["Luma show"]
        # The summary counts sources that contributed, and a source that ran and
        # found nothing is not one of them — but neither is it an outage.
        assert "1 event" in data["summary"]

    def test_two_searches_in_a_row_both_succeed(self, monkeypatch):
        """The search slot semaphore is per running loop and rebuilt when the
        loop changes. Each `replay.run` here is its own loop — the same shape a
        second request takes — and reusing a semaphore across loops is exactly
        the bug that would show up on the second one, never the first."""
        stub_all(monkeypatch, {"_fetch_luma": [event("Luma show", "Luma")]})
        assert search()["events"]
        replay.clear_caches()
        assert search()["events"]

    def test_the_concurrency_cap_yields_rather_than_blocking(self, monkeypatch):
        """`MAX_CONCURRENT_SEARCHES` is an asyncio semaphore now, not a threading
        one.

        This is the property that makes Phase 4 safe: a threading semaphore
        acquired inside a coroutine blocks the whole event loop while it waits,
        so a fourth concurrent search would stall every other request in the
        process — dining's included. Four searches with a cap of one must
        interleave with the other work on the loop, not freeze it.
        """
        monkeypatch.setattr(app, "MAX_CONCURRENT", 1)
        app._search_slot_state.clear()              # force a rebuild at that size
        stub_all(monkeypatch, {"_fetch_luma": [event("Luma show", "Luma")]})

        ticks = []

        async def heartbeat():
            for _ in range(20):
                ticks.append(1)
                await asyncio.sleep(0)

        async def drive():
            beat = asyncio.ensure_future(heartbeat())
            await asyncio.gather(*(
                app.search_events_free(
                    neighborhood="greenpoint", date_str=f"2026-09-1{n}",
                ) for n in range(4)
            ))
            await beat

        asyncio.run(drive())
        # The heartbeat ran while the capped searches were queued. Under a
        # threading semaphore the loop would have been blocked and these ticks
        # could not have happened until every search finished.
        assert len(ticks) == 20


class TestGatherSources:
    def test_labels_map_to_their_own_batches(self):
        async def one(x):
            return [x]

        out = replay.run(app._gather_sources([("A", one, (1,)), ("B", one, (2,))]))
        assert out == {"A": [1], "B": [2]}

    def test_a_raising_job_is_omitted_rather_than_returned_empty(self):
        async def boom(_):
            raise ValueError("down")

        async def ok(x):
            return [x]

        out = replay.run(app._gather_sources([("bad", boom, (0,)), ("good", ok, (1,))]))
        assert "bad" not in out
        assert out["good"] == [1]


class TestTicketmasterIsConfiguredOnTheServer:
    def test_no_key_reads_as_not_configured(self, monkeypatch):
        monkeypatch.delenv("TICKETMASTER_API_KEY", raising=False)
        stub_all(monkeypatch, {})
        assert "Ticketmaster" in search()["sources"]["unconfigured"]

    def test_a_server_key_turns_it_on(self, monkeypatch):
        monkeypatch.setenv("TICKETMASTER_API_KEY", "test-key")
        stub_all(monkeypatch, {"_fetch_ticketmaster": [event("Arena show", "Ticketmaster")]})
        data = search()
        assert "Ticketmaster" not in data["sources"]["unconfigured"]
        assert [e["title"] for e in data["events"]] == ["Arena show"]


class TestWhatASearchHandsOn:
    """Nov 15 review #8: a model's reading of a blog post reached the follows
    matcher (a push "New: … announced") and Date Night's discovery seeder."""

    def test_model_read_events_are_not_published_and_only_follow_sources_match(self, monkeypatch):
        stub_all(monkeypatch, {
            "_fetch_donyc": [event("DoNYC show", "Do NYC")],
            "_fetch_luma": [event("Luma show", "Luma")],
        })

        async def skint(*a, **kw):
            return [event("Model read show", "the skint")]

        async def blogs(*a, **kw):
            return [event("Blog read show", app.LOCAL_BLOGS_LABEL)]

        monkeypatch.setattr(app, "_fetch_skint", skint)
        monkeypatch.setattr(app, "_fetch_local_blogs", blogs)
        published, matched = [], []
        monkeypatch.setattr(app, "EVENT_LISTENERS", [lambda evs, d: published.extend(evs)])
        monkeypatch.setattr(app, "_match_follows", lambda evs: matched.extend(evs))
        titles = {e["title"] for e in search()["events"]}
        assert {"Model read show", "DoNYC show", "Luma show"} <= titles   # still shown
        assert {e["title"] for e in published} >= {"DoNYC show", "Luma show"}
        assert not {"Model read show", "Blog read show"} & {e["title"] for e in published}
        assert [e["title"] for e in matched] == ["DoNYC show"]


class TestAJobHasItsOwnClient:
    """Nov 15 review #11: the scheduler's jobs ran `asyncio.run` on loops of
    their own through the one shared client, whose pooled connections belong
    to the loop that opened them."""

    def test_a_job_gets_a_client_of_its_own_and_closes_it(self):
        shared = app._http._shared
        seen = {}

        async def job():
            seen["client"] = app._job_http.get()
            return "done"

        assert app.run_job(job) == "done"
        own = seen["client"]
        assert own is not None and own is not shared
        assert own._client.is_closed
        assert not shared._client.is_closed
        assert app._job_http.get() is None              # the app's requests use the shared one again

    def test_each_loop_keeps_its_own_search_slots(self):
        async def slots():
            return app._search_slots()

        main_loop = asyncio.new_event_loop()
        try:
            first = main_loop.run_until_complete(slots())
            app.run_job(slots)                            # a job on another loop
            assert main_loop.run_until_complete(slots()) is first
        finally:
            main_loop.close()
