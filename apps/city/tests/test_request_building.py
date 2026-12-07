"""What actually goes on the wire.

The fixture suite proves the parsers still parse. It cannot prove the *requests*
are unchanged: fixtures are keyed on the URL as passed plus the `params` dict, so
a change in how those params are encoded would produce a different real URL while
every fixture still matched and every test still passed.

That matters because the port swapped `requests` for `httpx`, and the two build
requests independently — query encoding, list parameters, JSON bodies. The URLs
below were verified byte-for-byte against `requests.PreparedRequest` at the time
of the conversion and frozen here. `requests` is not imported: it is no longer a
dependency, and pinning the strings is what makes this a regression test rather
than a re-derivation.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

import city as app


class Spy:
    """Record the outbound calls and stop the fetcher immediately after."""

    class Stop(Exception):
        pass

    def __init__(self) -> None:
        self.calls = []

    async def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        raise Spy.Stop()

    def urls(self):
        """The URL httpx will actually request, params folded in."""
        return [
            str(httpx.Request("GET", url, params=kw.get("params")).url)
            for url, kw in self.calls
        ]


@pytest.fixture
def spy(monkeypatch):
    """Record the outbound calls, and stop the clock while doing it.

    The clock is pinned for the same reason `replay.install` pins it: songkick
    decides *which pages to ask for* from the current date, so the URLs frozen
    below would drift by one page every five days and eventually stop being
    requested at all. This suite is about what goes on the wire; leaving it
    coupled to the wall clock made it a test of what day it is.
    """
    import datetime

    from tests import replay

    s = Spy()
    monkeypatch.setattr(app._http, "get", s)
    monkeypatch.setattr(app._http, "post", s)
    # Nothing leaves the process here, so there is nobody to be polite to.
    # Reddit's between-subreddit delay is real time and this suite asks only
    # what goes on the wire.
    monkeypatch.setattr(app, "REDDIT_REQUEST_GAP_SECONDS", 0)
    monkeypatch.setattr(app, "_today", lambda: datetime.date.fromisoformat(replay.recorded_on()))
    return s


def drive(coro):
    try:
        asyncio.run(coro)
    except Exception:
        # Every fetcher swallows its own failures; Spy.Stop rides out through
        # whichever `except` that fetcher already had.
        pass


class TestQueryEncoding:
    def test_socrata_where_clause_survives_encoding(self, spy):
        """NYC Open Data's `$where` is a SoQL expression full of characters a
        query encoder has opinions about — `$`, spaces, quotes, `>=`. Getting it
        wrong returns an error document that parses to zero events."""
        drive(app._fetch_nyc_parks("2026-09-12", False))
        url = spy.urls()[0]
        assert url.startswith("https://data.cityofnewyork.us/resource/tvpp-9vvx.json?")
        assert "%24where=" in url and "%24limit=200" in url
        assert "%3E%3D" in url          # >= encoded, not passed through raw
        assert "2026-09-12T00%3A00%3A00" in url

    def test_reddit_params_are_flat_and_ordered(self, spy):
        """Named neighborhood, because Reddit is the one source scoped to the
        borough being searched rather than to every enabled one.

        Without it the first sub is whichever borough happens to sort last in
        the registry, which is a fact about dict ordering rather than about
        query encoding — and this test is about encoding.

        r/greenpoint rather than r/brooklyn since the neighborhood's own
        subreddit leads: `REDDIT_MAX_SUBS` truncates the list, so the order is
        what decides whether the most local source is asked at all.
        """
        drive(app._fetch_reddit("2026-09-12", False, "greenpoint"))
        assert spy.urls()[0] == (
            "https://www.reddit.com/r/greenpoint/search.rss"
            "?q=events&restrict_sr=1&sort=new&limit=25&t=month"
        )

    def test_songkick_pages_are_numbered_one_through_four(self, spy):
        drive(app._fetch_songkick("2026-09-12", False))
        base = "https://www.songkick.com/metro-areas/7644-us-new-york?page="
        assert spy.urls() == [base + str(n) for n in (1, 2, 3, 4)]

    def test_luma_asks_for_the_new_york_place_id(self, spy):
        drive(app._fetch_luma("2026-09-12", False))
        assert spy.urls()[0] == (
            "https://api.lu.ma/discover/get-paginated-events"
            "?period=future&pagination_limit=100&place_api_id=place_nyc"
        )

    def test_donyc_path_carries_the_date_and_the_page(self, spy):
        """The SvelteKit loader behind the page, not the page: the HTML has had
        no event cards since the 2026-10-29 rebuild."""
        drive(app._fetch_donyc("2026-09-12", False))
        assert spy.urls()[0] == "https://donyc.com/events/2026/9/12/__data.json?page=1&page_size=50"


class TestPostBodies:
    def test_resident_advisor_sends_its_graphql_query_as_json(self, spy):
        """The one place the two libraries genuinely differ, and it is cosmetic.

        `requests` serializes JSON with `", "` separators and httpx uses compact
        ones, so the bytes differ by whitespace. RA parses JSON rather than
        matching it, so this is recorded rather than corrected — and the
        *content* is asserted, which is the part that matters.
        """
        drive(app._fetch_ra("2026-09-12", False))
        url, kwargs = spy.calls[0]
        assert url == "https://ra.co/graphql"
        body = kwargs["json"]
        assert "query EventListings" in body["query"]
        assert body["variables"]["filters"]
        # Valid JSON either way, which is the actual requirement.
        assert json.loads(json.dumps(body)) == body

    def test_resident_advisor_declares_a_json_content_type(self, spy):
        drive(app._fetch_ra("2026-09-12", False))
        headers = {k.lower(): v for k, v in spy.calls[0][1]["headers"].items()}
        assert headers["content-type"] == "application/json"
        # RA serves a different response to a request with no browser Referer.
        assert "ra.co" in headers["referer"]

    def test_resident_advisor_filters_to_new_york_with_an_operator(self, spy):
        """`areas: {"id": 8}` was ignored by RA and returned the whole world;
        the area takes an operator, as `listingDate` does."""
        drive(app._fetch_ra("2026-09-12", False))
        filters = spy.calls[0][1]["json"]["variables"]["filters"]
        assert filters["areas"] == {"eq": 8}
        assert spy.calls[0][1]["json"]["variables"]["page"] == 1


class TestResidentAdvisorPaging:
    def _page(self, n, total, address="99 Scott Ave, Brooklyn, NY 11237"):
        return {"data": {"eventListings": {"totalResults": total, "data": [
            {"id": str(n * 100 + i), "event": {"id": str(n * 100 + i), "title": "Party {}-{}".format(n, i),
                                               "date": "2026-09-12T00:00:00.000",
                                               "startTime": "2026-09-12T23:00:00.000",
                                               "venue": {"name": "Venue", "address": address},
                                               "contentUrl": "/events/{}".format(n * 100 + i)}}
            for i in range(min(app.RA_PAGE_SIZE, total - (n - 1) * app.RA_PAGE_SIZE))]}}}

    def test_it_reads_every_page_up_to_the_total(self, monkeypatch):
        asked = []

        async def post(url, **kwargs):
            page = kwargs["json"]["variables"]["page"]
            asked.append(page)
            return httpx.Response(200, json=self._page(page, 94), request=httpx.Request("POST", url))

        monkeypatch.setattr(app._http, "post", post)
        events = asyncio.run(app._fetch_ra("2026-09-12", False))
        assert asked == [1, 2]
        assert len(events) == 94


class TestTicketmaster:
    """It never ran: the key only ever came from the browser, and the screen
    that collected it is gone. And its window was UTC midnight to UTC
    midnight, which is 8pm the evening before to 8pm on the day in New York."""

    def test_the_servers_key_is_sent(self, spy, monkeypatch):
        monkeypatch.setenv("TICKETMASTER_API_KEY", "test-key")
        drive(app._fetch_ticketmaster("", "2026-09-12", False))
        assert spy.calls, "Ticketmaster was not asked"
        assert spy.calls[0][1]["params"]["apikey"] == "test-key"

    def test_without_a_key_it_is_not_asked(self, spy, monkeypatch):
        monkeypatch.delenv("TICKETMASTER_API_KEY", raising=False)
        drive(app._fetch_ticketmaster("", "2026-09-12", False))
        assert spy.calls == []

    def test_the_window_is_a_new_york_day(self, spy, monkeypatch):
        monkeypatch.setenv("TICKETMASTER_API_KEY", "test-key")
        drive(app._fetch_ticketmaster("", "2026-09-12", False))
        params = spy.calls[0][1]["params"]
        # EDT: New York's midnight is 04:00 UTC, so a 9pm show (01:00 UTC the
        # next day) is inside the window.
        assert (params["startDateTime"], params["endDateTime"]) == ("2026-09-12T04:00:00Z", "2026-09-13T04:00:00Z")

    def test_the_window_follows_the_clock_change(self):
        # EST in November: midnight is 05:00 UTC. A weekend runs Friday to Monday night.
        assert app._ticketmaster_window("2026-11-14", True) == ("2026-11-13T05:00:00Z", "2026-11-17T05:00:00Z")
