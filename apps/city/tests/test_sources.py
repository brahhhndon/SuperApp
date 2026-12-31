"""Characterization tests for the ten scrapers.

**This completes the Phase 3 entry requirement.** Until now `app.py`'s ~2,000
lines of parsing against live websites had nothing checking them, and the
rewrite had no way to prove it preserved behavior.

Every response here was recorded from the real sites on one fixed date and is
replayed from disk — no network. See `scripts/record_fixtures.py` for how, and
`replay.py` for why a snapshot rather than live calls.

What these pin is *parsing*, not the sites. A count changing means the parser
changed, which is the only question worth asking during a rewrite. If a site
genuinely changes its markup the fixtures go stale, and the fix is to re-record
deliberately — not to loosen the assertion.

Every test asserts `misses == []`. Several fetchers wrap their request in a bare
`except: return []`, so a missing fixture is swallowed and reads as "no events
today" — indistinguishable from success. That is not hypothetical: it is how
reddit silently replayed as zero while this suite was being written.
"""

from __future__ import annotations

import pytest

import city as app
import event_facts
import ranking
from tests import replay

DATE = "2026-09-12"          # the recorded day, a Saturday
NEIGHBORHOOD = "greenpoint"

# Sources re-recorded on a later day because their site changed after the
# corpus was taken: a past day's listings are gone, so the recording is of the
# day it was made. Resident Advisor's area filter had the wrong shape (it
# returned the whole world) and Do NYC was rebuilt on SvelteKit on 2026-10-29.
SOURCE_DATE = {"resident_advisor": "2026-11-14", "donyc": "2026-11-14"}

# What each source returned on that date. These are the numbers the rewrite has
# to keep producing from the same bytes.
EXPECTED = {
    "eventbrite": 22,
    "nyc_events": 25,
    "nyc_parks": 15,
    "reddit": 6,
    # 8 from page 1 of a worldwide listing; 55 Brooklyn events from New York's
    # own two pages once the filter said `eq`; 60 with the rooms RA writes as a
    # street and nothing else ("153 Morgan Avenue"), dropped until 2026-12-24.
    "resident_advisor": 60,
    "luma": 9,
    # 61 until 2026-11-15, when the listings with no `area_name` stopped being
    # dropped: 68 of the 134 are those (Elsewhere, House of Yes, The Sultan
    # Room...), kept with no address; see TestDoNycKeepsListingsWithNoArea.
    "donyc": 134,
    # 9 until the NYC marker landed, and two of those nine were in Milano and
    # Barcelona. Dice's sitemap is global and the borough tokens are substrings,
    # so a recorded count is not the same as a correct one — this is the
    # characterization suite recording what the code did, which is what it is
    # for, and 7 is the number after the fix. See _DICE_NYC_MARKER for the
    # census: 347 of 1,830 token-matching URLs were not in New York.
    "dice": 7,
    "songkick": 64,
}

# What `_guess_category` actually emits, measured from all ten sources. Not to
# be confused with `app.CATEGORIES`, which is a different list of display labels
# that nothing reads — see TestSourcesParse below.
# What `_classify_time` can return, and therefore the only headings the UI can
# group under. Four values, all of them literals in one function.
TIME_OF_DAY_VOCABULARY = {"Morning", "Afternoon", "Evening", "All Day"}

CATEGORY_VOCABULARY = {
    "Arts", "Comedy", "Community", "Food", "Market",
    "Meetup", "Music", "Other", "Outdoor", "Sports",
}

FETCHERS = {
    "eventbrite": lambda: app._fetch_eventbrite(DATE, False),
    "nyc_events": lambda: app._fetch_nyc_parks(DATE, False),
    "nyc_parks": lambda: app._fetch_nyc_parks_programs(DATE, False),
    "reddit": lambda: app._fetch_reddit(DATE, False),
    "resident_advisor": lambda: app._fetch_ra(SOURCE_DATE["resident_advisor"], False),
    "luma": lambda: app._fetch_luma(DATE, False),
    "donyc": lambda: app._fetch_donyc(SOURCE_DATE["donyc"], False),
    "dice": lambda: app._fetch_dice(DATE, False),
    "songkick": lambda: app._fetch_songkick(DATE, False),
}

pytestmark = pytest.mark.skipif(
    not replay.available(),
    reason="no recorded fixtures — run scripts/record_fixtures.py",
)


# What the fixtures on disk were recorded against.
#
# The recordings *are* the scope: every request a fetcher makes has to be one
# that was captured, and Dice and Eventbrite follow per-event detail links, so
# a search covering Manhattan asks for pages nobody recorded. That shows up as
# `replayer.misses`, which reads like a parser bug and is not one.
#
# So these tests pin the borough set rather than reading the environment. They
# are about whether the parsers still understand a recorded page; how many
# boroughs are switched on is a different question, asked in test_boroughs.py.
# Widening this means re-recording, which needs the network — see
# scripts/record_fixtures.py.
# The fixtures were captured with Brooklyn alone enabled, and the counts in
# EXPECTED are counts *for that configuration*. Widening this does not widen the
# recordings: with all five boroughs on, Dice alone asks for 34 event pages that
# were never captured, the replayer records 34 misses, and the suite fails for a
# reason that has nothing to do with the code under test.
#
# So it stays Brooklyn, and multi-borough behavior is proved two other ways —
# `TestABoroughCanBeAddedWithoutRerecording` below, which uses a source whose
# every request *is* recorded, and live runs against the real sites.
RECORDED_BOROUGHS = ["brooklyn"]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(app, "ENABLED_BOROUGHS", list(RECORDED_BOROUGHS))
    monkeypatch.setattr(app, "DEFAULT_BOROUGH", RECORDED_BOROUGHS[0])
    # The venue table is this machine's, not the recording's.
    monkeypatch.setattr(app, "_known_venues", lambda names: {})
    replay.clear_caches()
    yield
    replay.clear_caches()


def run(monkeypatch, source):
    """Replay one source and hand back its events plus the replayer.

    The fetchers are coroutines since the async conversion, so this drives one
    to completion — the same `asyncio.run` per search that `search_events_free`
    does under WSGI. The numbers below are unchanged by that conversion, which is
    the point of asserting them: same recorded bytes in, same events out.
    """
    replayer = replay.install(monkeypatch, source)
    return replay.run(FETCHERS[source]()), replayer


# ── Every source still parses ────────────────────────────────────────────────


class TestMeetupIsDormant:
    """Meetup is registered but has no fetch path.

    Its find-page request matched three `Disallow` rules for `User-agent: *`
    (`location=`, `source=`, `dateRange=`), `/gql*` is disallowed too, and the
    allowed sitemaps carry no city or date to filter on. It was removed from
    EXPECTED above rather than re-recorded: there is no compliant request left
    to record.
    """

    def test_it_returns_nothing(self):
        assert replay.run(app._fetch_meetup(DATE, False)) == []

    def test_it_makes_no_http_request_at_all(self, monkeypatch):
        """The assertion that actually matters. A fetcher that returned [] while
        still calling the disallowed URL would pass every other test here."""
        def explode(*args, **kwargs):
            raise AssertionError("Meetup must not make any HTTP request")

        monkeypatch.setattr(app._http, "get", explode)
        monkeypatch.setattr(app._http, "post", explode, raising=False)
        assert replay.run(app._fetch_meetup(DATE, False)) == []

    def test_a_token_does_not_revive_the_scrape(self, monkeypatch):
        """Gating the old scrape on an env var would mean setting that var
        revives a disallowed request. The token means "a credential exists",
        not "resume scraping"."""
        monkeypatch.setattr(app, "MEETUP_API_TOKEN", "pretend-token")

        def explode(*args, **kwargs):
            raise AssertionError("a token must not re-arm the find-page scrape")

        monkeypatch.setattr(app._http, "get", explode)
        assert replay.run(app._fetch_meetup(DATE, False)) == []

    def test_a_token_alone_does_not_make_it_configured(self, monkeypatch):
        """Nov 15 review: with the token set, Meetup counted as configured,
        always answered [], and the 09:10 check reported it as never producing."""
        monkeypatch.setattr(app, "MEETUP_API_TOKEN", "pretend-token")
        assert app._meetup_configured() is False

    def test_it_is_reported_unconfigured_rather_than_silent(self):
        """source_health compares each source to its own history, so a run of
        zeros from a source nobody asked becomes its baseline and a genuine
        outage stops standing out."""
        assert app.MEETUP_API_TOKEN == "", (
            "this test assumes no token in the test environment"
        )


class TestSourcesParse:
    @pytest.mark.parametrize("source", sorted(EXPECTED))
    def test_returns_the_recorded_number_of_events(self, monkeypatch, source):
        events, replayer = run(monkeypatch, source)
        assert replayer.misses == [], "unrecorded requests: {}".format(replayer.misses)
        assert len(events) == EXPECTED[source]

    @pytest.mark.parametrize("source", sorted(EXPECTED))
    def test_every_event_has_a_title(self, monkeypatch, source):
        """A card with no title is not renderable. This is the floor."""
        events, _ = run(monkeypatch, source)
        untitled = [e for e in events if not (e.get("title") or "").strip()]
        assert untitled == []

    @pytest.mark.parametrize("source", sorted(set(EXPECTED) - {"reddit"}))
    def test_every_event_is_dated(self, monkeypatch, source):
        """`_event_date` drives grouping, dedupe and the whole date filter. An
        undated event silently disappears once a date filter is on."""
        events, _ = run(monkeypatch, source)
        undated = [e["title"] for e in events if not e.get("_event_date")]
        assert undated == []

    def test_reddit_events_are_deliberately_undated(self, monkeypatch):
        """Recorded, not endorsed. A reddit post is somebody mentioning an
        event, not a listing with a date field — all six carry no `_event_date`.

        That has consequences worth knowing before the rewrite: `_dedupe_events`
        keys on (title, date), so undated posts collide only with each other,
        and a date filter drops them entirely. Preserve it through the port and
        change it deliberately afterwards if reddit should be parsed for dates.
        """
        events, _ = run(monkeypatch, "reddit")
        assert events
        assert all(not e.get("_event_date") for e in events)

    @pytest.mark.parametrize("source", sorted(EXPECTED))
    def test_every_event_names_its_source(self, monkeypatch, source):
        """`source` keys the per-source popularity ladder. Without it, an
        event's attendance is ranked against a different platform's numbers."""
        events, _ = run(monkeypatch, source)
        assert all((e.get("source") or "").strip() for e in events)

    @pytest.mark.parametrize("source", sorted(set(EXPECTED) - {"reddit"}))
    def test_dates_are_iso_formatted(self, monkeypatch, source):
        import re

        events, _ = run(monkeypatch, source)
        bad = [e["_event_date"] for e in events
               if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", e["_event_date"] or "")]
        assert bad == []

    @pytest.mark.parametrize("source", sorted(EXPECTED))
    def test_categories_come_from_the_known_set(self, monkeypatch, source):
        """Every event is tagged from one closed vocabulary.

        Note this is NOT `app.CATEGORIES` — see the test below. What
        `_guess_category` actually emits is these ten short names, and a new one
        appearing means the categorizer changed.
        """
        events, _ = run(monkeypatch, source)
        unknown = {e.get("category") for e in events} - CATEGORY_VOCABULARY - {None, ""}
        assert unknown == set()

    @pytest.mark.parametrize("source", sorted(EXPECTED))
    def test_time_of_day_comes_from_the_known_set(self, monkeypatch, source):
        """`time_of_day` is a grouping key in the UI, not a display string.

        `Results.jsx` buckets events by exact match against four band names and
        sweeps everything else into "Time not listed". A fifth value here — or a
        source that forgets the field — does not raise anywhere: those events
        just quietly pile up under a heading that says nothing was known about
        them, which reads as bad data rather than a mismatch.
        """
        events, _ = run(monkeypatch, source)
        unknown = {e.get("time_of_day") for e in events} - TIME_OF_DAY_VOCABULARY
        assert unknown == set(), "{} emits {}".format(source, sorted(map(str, unknown)))

    def test_the_ui_groups_by_exactly_these_bands(self):
        """The other half of the contract, and the half no Python test can see.

        `_classify_time` and `TIME_BANDS` in `web/src/sections/city/lib.js` are
        the same closed vocabulary written twice in two languages, with nothing
        between them. Renaming a band on either side is a one-word edit that
        breaks the grouping silently and completely.
        """
        import pathlib
        import re

        lib = pathlib.Path(__file__).resolve().parents[3] / "web" / "src" / "sections" / "city" / "lib.js"
        assert lib.exists(), lib
        m = re.search(r"export const TIME_BANDS = \[(.*?)\]", lib.read_text(), re.S)
        assert m, "TIME_BANDS is not where this test expects it in lib.js"
        bands = set(re.findall(r"'([^']+)'", m.group(1)))
        assert bands == TIME_OF_DAY_VOCABULARY, (
            "the UI groups by {} but the server emits {}".format(
                sorted(bands), sorted(TIME_OF_DAY_VOCABULARY))
        )

    def test_the_vocabulary_is_what_classify_time_actually_returns(self):
        """Pinned against the function itself, not against a fixture — a source
        that happens to produce only evenings must not narrow this."""
        import ast
        import inspect

        tree = ast.parse(inspect.getsource(event_facts._classify_time))
        returned = {n.value.value for n in ast.walk(tree)
                    if isinstance(n, ast.Return)
                    and isinstance(n.value, ast.Constant)
                    and isinstance(n.value.value, str)}
        assert returned == TIME_OF_DAY_VOCABULARY

    def test_app_categories_is_a_different_and_unused_list(self):
        """A finding, recorded rather than fixed.

        `app.CATEGORIES` holds display labels — "Concerts & Music",
        "Food & Restaurants" — and is defined once and referenced nowhere else
        in app.py. Events are tagged with the short names in
        CATEGORY_VOCABULARY instead. The two lists do not overlap at all.

        Nothing is broken today: category filtering happens in the browser, and
        the server never compares the two. But a future change that starts
        filtering server-side against CATEGORIES would match zero events, so
        this is worth knowing before the rewrite rather than after.
        """
        assert set(app.CATEGORIES).isdisjoint(CATEGORY_VOCABULARY)
        source = open(app.__file__, encoding="utf-8").read()
        assert source.count("CATEGORIES") == 1, "CATEGORIES is used now — revisit this"


# ── The whole pipeline, end to end ───────────────────────────────────────────


class TestPipeline:
    """One source's events through dedupe, popularity and sort — the transforms
    that run on every search, over real scraped data rather than hand-built
    dictionaries."""

    def test_dedupe_does_not_lose_events_wholesale(self, monkeypatch):
        events, _ = run(monkeypatch, "songkick")
        deduped = ranking._dedupe_events(list(events))
        assert len(deduped) <= len(events)
        # Songkick lists co-headliners separately, so some collapsing is
        # expected — but losing most of a page is a bug, not a merge.
        assert len(deduped) >= len(events) * 0.5

    def test_dedupe_is_idempotent(self, monkeypatch):
        """Running it twice must not merge anything further. If it does, the
        merge depends on ordering and the result is not stable."""
        events, _ = run(monkeypatch, "songkick")
        once = ranking._dedupe_events(list(events))
        twice = ranking._dedupe_events(list(once))
        assert len(twice) == len(once)

    def test_popularity_scores_everything(self, monkeypatch):
        events, _ = run(monkeypatch, "resident_advisor")
        ranking._apply_popularity(events)
        assert all(0.0 <= e["_pop_score"] <= 1.0 for e in events)

    def test_sorting_is_total_and_stable(self, monkeypatch):
        events, _ = run(monkeypatch, "donyc")
        ranking._apply_popularity(events)
        first = [e["title"] for e in sorted(events, key=ranking._sort_key)]
        second = [e["title"] for e in sorted(events, key=ranking._sort_key)]
        assert first == second

    def test_events_survive_the_full_transform(self, monkeypatch):
        events, _ = run(monkeypatch, "eventbrite")
        ranking._apply_popularity(events)
        result = sorted(ranking._dedupe_events(events), key=ranking._sort_key)
        assert result
        assert all(e.get("title") for e in result)


class TestAPriceNobodyStatedIsNotFree:
    """Nov 15 review: an empty price was in the "free" list, so every Songkick
    listing (no `price` key in either recording) and about half of RA's
    ticketed nights showed Free and filled the Free filter."""

    def test_songkick_with_no_price_is_unknown(self, monkeypatch):
        events, _ = run(monkeypatch, "songkick")
        assert events
        assert not any(e["is_free"] for e in events)
        assert all(e["price"] == "Unknown" for e in events)

    def test_ra_with_an_empty_cost_is_unknown(self, monkeypatch):
        events, _ = run(monkeypatch, "resident_advisor")
        unknown = [e for e in events if e["price"] == "Unknown"]
        assert unknown, "the recording has RA events with no cost"
        assert not any(e["is_free"] for e in unknown)

    @pytest.mark.parametrize("raw, free", [
        ("0", True), ("0.00", True), ("$0", True), ("Free", True), ("free", True),
        ("", False), ("15", False), ("$20", False), ("TBA", False),
    ])
    def test_free_is_an_explicit_zero_or_the_word(self, raw, free):
        assert event_facts._explicitly_free(raw) is free


# ── Geography ────────────────────────────────────────────────────────────────


class TestPlacement:
    def test_most_events_can_be_placed_in_a_neighborhood(self, monkeypatch):
        """The README's claim: about three quarters of results get placed. The
        rest are genuinely unplaceable — "TBA", park programming with no
        address — and are excluded once a location filter is on."""
        events, _ = run(monkeypatch, "donyc")
        # Do NYC's listings with no area are kept unplaced (2026-11-15), so the
        # claim is about the ones that came with one.
        with_area = [e for e in events if e.get("address")]
        placed = [
            e for e in with_area
            if app._neighborhoods_of(e.get("address", ""), e.get("zip_code", ""), e.get("venue", ""))
        ]
        assert len(placed) >= len(with_area) * 0.5

    def test_nothing_outside_the_enabled_boroughs_survives(self, monkeypatch):
        """Resident Advisor's NY-metro query returns Amsterdam and Manchester.
        A placeable address outside Brooklyn must already have been dropped."""
        events, _ = run(monkeypatch, "resident_advisor")
        for event in events:
            address = event.get("address", "")
            if not address or app._is_bare_street(address):
                continue            # placed nowhere, rather than in the wrong place
            assert app._in_boroughs(address, event.get("zip_code", "")), address


class TestABoroughCanBeAddedWithoutRerecording:
    """Enabling a borough must make its events *survive*, and that direction was
    broken in three sources at once.

    Do NYC, Ticketmaster and Meetup each had a filter written when Brooklyn was
    the only borough to keep — `locality.lower() == "brooklyn"`, a Brooklyn-only
    zip set, a static list naming Manhattan as a place to drop — so enabling a
    second borough changed what was *searched* and not what was *accepted*. None
    of them failed loudly: the borough simply produced no events, which is
    indistinguishable from a quiet day.

    Do NYC is the source that can prove it from the recordings. Its whole fetch
    is two date-addressed pages, both captured, and the captured page happens to
    carry Manhattan venues — so the same bytes answer both configurations with no
    network and no missing fixtures.
    """

    def _donyc(self, monkeypatch, boroughs):
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", list(boroughs))
        monkeypatch.setattr(app, "DEFAULT_BOROUGH", boroughs[0])
        replay.clear_caches()
        return run(monkeypatch, "donyc")

    def test_brooklyn_alone_is_the_recorded_number(self, monkeypatch):
        events, replayer = self._donyc(monkeypatch, ["brooklyn"])
        assert replayer.misses == []
        assert len(events) == EXPECTED["donyc"]

    def test_adding_manhattan_more_than_doubles_it_from_the_same_bytes(self, monkeypatch):
        events, replayer = self._donyc(monkeypatch, ["brooklyn", "manhattan"])
        assert replayer.misses == [], "no new request — the page is already recorded"
        assert len(events) > EXPECTED["donyc"] * 1.9, len(events)

    def test_the_added_events_are_actually_in_manhattan(self, monkeypatch):
        """Not just "more events" — the extra ones must be Manhattan addresses,
        placed in Manhattan neighborhoods."""
        events, _ = self._donyc(monkeypatch, ["brooklyn", "manhattan"])
        manhattan = [e for e in events
                     if app._borough_of(e.get("address", ""), e.get("zip_code", ""))
                     == "manhattan"]
        assert len(manhattan) >= 15, len(manhattan)
        placed = [e for e in manhattan if app._neighborhoods_of(
            e.get("address", ""), e.get("zip_code", ""), e.get("venue", ""))]
        assert placed, "Manhattan events resolved to no neighborhood at all"

    def test_the_address_names_the_venues_own_borough(self, monkeypatch):
        """It used to append "Brooklyn, NY" to every address, including Madison
        Square Garden's — and the address is what neighborhood stamping reads.
        Do NYC's listing has no street or zip now, only the site's own area, so
        the address is that area and its borough."""
        events, _ = self._donyc(monkeypatch, ["brooklyn", "manhattan"])
        venues = {e["venue"]: e["address"] for e in events}
        assert venues["Terminal 5"] == "Hell's Kitchen, Manhattan, NY"
        assert venues["Littlefield"] == "Gowanus, Brooklyn, NY"

    def test_enabling_the_remaining_boroughs_loses_nothing(self, monkeypatch):
        """Widening must be monotonic. A filter that accidentally *narrows* as
        boroughs are added is the same class of bug from the other side."""
        two, _ = self._donyc(monkeypatch, ["brooklyn", "manhattan"])
        five, replayer = self._donyc(
            monkeypatch,
            ["brooklyn", "manhattan", "queens", "bronx", "staten-island"])
        assert replayer.misses == []
        assert len(five) >= len(two)


# ── The fixtures themselves ──────────────────────────────────────────────────


# the skint is recorded like the others but has no fixed event count: its yield
# comes from a model reading prose, so the same bytes legitimately produce a
# different number every run. Its determinism is tested in test_skint.py, over
# the parts that are deterministic — which posts get selected, and what an
# extracted object becomes. Listing it here with a made-up number would be
# asserting something nobody measured, which is the failure this class exists
# to prevent.
NON_DETERMINISTIC = {"skint"}

# Recorded, then retired. Meetup's fixtures are a recording of a request this
# app has since decided it must not make — robots.txt disallows `location=`,
# `source=` and `dateRange=` for every agent. They are kept as evidence of what
# the source used to yield and cannot be re-recorded, so they are exempt from
# the expectation guards below rather than deleted.
#
# They must not be used to revive the scrape; TestMeetupIsDormant holds that.
RETIRED = {"meetup"}


class TestFixtureIntegrity:
    def test_every_source_is_recorded(self):
        """A source quietly dropping out of the fixture set would make its tests
        skip rather than fail."""
        assert sorted(replay.available()) == sorted(set(EXPECTED) | NON_DETERMINISTIC | RETIRED)

    def test_the_manifest_records_what_was_captured(self):
        manifest = replay.manifest()
        assert manifest.get("date") == DATE
        for source in set(EXPECTED) | NON_DETERMINISTIC:
            assert manifest["recordings"][source]["ok"] is True
        for source, day in SOURCE_DATE.items():
            assert manifest["recordings"][source]["date"] == day

    def test_expectations_match_the_manifest(self):
        """EXPECTED is what the recording actually saw. Editing one without the
        other is how a test starts asserting a number nobody measured."""
        recorded = {
            k: v["events"] for k, v in replay.manifest()["recordings"].items()
            if k not in NON_DETERMINISTIC and k not in RETIRED
        }
        assert recorded == EXPECTED

    def test_a_non_deterministic_source_declares_no_event_count(self):
        """The exemption must stay honest: if skint ever gains an "events" key
        it is either deterministic now, or someone wrote down a number that
        cannot be reproduced."""
        for source in NON_DETERMINISTIC:
            entry = replay.manifest()["recordings"][source]
            assert "events" not in entry, (
                "%s claims a fixed event count but its yield comes from a model"
                % source)

    def test_content_type_headers_were_captured(self):
        """reddit rejects anything whose content-type is not XML — that is how it
        tells a feed from a login wall. Dropping headers made its fixture replay
        as zero events while looking like a quiet day."""
        ok = [p for p in replay.load("reddit").values() if p["status"] == 200]
        assert ok, "no successful reddit response was recorded"
        for payload in ok:
            assert "xml" in payload["headers"].get("content-type", "")

    def test_the_recording_captured_a_rate_limited_response(self):
        """Two of reddit's three subreddits returned 429 while recording, and
        that is worth keeping rather than re-recording until it looks clean.

        It is the only fixture proving the parser handles a rate limit the way
        it claims to — quietly, returning nothing for that subreddit while the
        others still contribute. All six reddit events come from one subreddit.
        """
        statuses = sorted(p["status"] for p in replay.load("reddit").values())
        assert 429 in statuses
        assert 200 in statuses

    def test_compressed_fixtures_are_replayed_decoded(self):
        """The recorded `content-encoding` describes the wire, not the fixture.

        `response.text` is stored, which is the body after decompression, while
        the header still says gzip. httpx honors that header and `requests`
        did not, so the conversion turned eight sources into zero events —
        silently, because each one wraps its request in `except: return []`.
        `replay._response` drops the header for that reason; this proves the
        situation it guards against is real and still present in the fixtures.
        """
        encoded = [
            source for source in replay.available()
            for payload in replay.load(source).values()
            if "content-encoding" in {k.lower() for k in payload.get("headers", {})}
        ]
        assert encoded, "no fixture declares content-encoding — the guard is now untested"
        served = replay._response("https://x.test/", 200, "<html>plain</html>",
                                  {"content-encoding": "gzip", "content-type": "text/html"})
        assert served.text == "<html>plain</html>"
        assert served.headers.get("content-type") == "text/html"

    def test_no_credentials_were_recorded(self):
        """The allow-list in the recorder exists so Set-Cookie and auth headers
        never reach the repository."""
        for source in replay.available():
            for payload in replay.load(source).values():
                keys = {k.lower() for k in payload.get("headers", {})}
                assert not (keys & {"set-cookie", "authorization", "cookie"})


class TestTheSuiteIsDeterministic:
    """Offline is only half of it — the clock counts too.

    These tests were green for one day and red the next, because
    `_fetch_songkick` derives its page window from `datetime.now()` and the
    fixtures were recorded when the target date was ten days out. Nine days
    later it asked for three pages instead of four and returned 49 events
    instead of 64; after the target date passed it would have returned none.
    Nothing about the code or the fixtures had changed.
    """

    def test_no_fetcher_reads_the_wall_clock_directly(self):
        """A new `datetime.now()` inside a fetcher reintroduces the fault.

        Checked against the source with the AST, because the failure is silent:
        the suite keeps passing until enough real days go by, and then blames
        whatever commit happens to be current. `_today` and `_now_utc` are the
        two sanctioned readers, and the replay harness pins both.
        """
        import ast

        tree = ast.parse(open(app.__file__, encoding="utf-8").read())
        offenders = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not (node.name.startswith("_fetch_") or node.name.startswith("_dice_")
                    or node.name == "_reddit_rss"):
                continue
            for inner in ast.walk(node):
                if (isinstance(inner, ast.Call)
                        and isinstance(inner.func, ast.Attribute)
                        and inner.func.attr == "now"):
                    offenders.append("{} (line {})".format(node.name, inner.lineno))
        assert offenders == [], (
            "these fetchers read the wall clock directly: {}. Use _today() or "
            "_now_utc() so the replay suite can pin them.".format(offenders)
        )

    def test_the_pinned_date_is_the_one_the_fixtures_were_recorded_on(self):
        assert replay.recorded_on() == replay.manifest()["recorded_on"]

    def test_songkick_asks_for_the_four_pages_that_were_recorded(self, monkeypatch):
        """The specific thing that broke.

        The page number rides in `params` rather than the URL, so this counts
        requests: four recorded, four asked for. Nine days after recording it
        asked for three and returned 49 of the 64 events.
        """
        events, replayer = run(monkeypatch, "songkick")
        assert len(replayer.requested) == 4
        assert all("songkick.com" in url for url in replayer.requested)
        assert len(events) == EXPECTED["songkick"]

    def test_reddit_still_finds_every_recorded_post(self, monkeypatch):
        """The quieter one. reddit drops posts older than 21 days, so its six
        become five and then four as the fixtures age — same requests, fewer
        results, and nothing in the code changed."""
        events, _ = run(monkeypatch, "reddit")
        assert len(events) == EXPECTED["reddit"]


class TestDoNycKeepsListingsWithNoArea:
    """About a quarter of Do NYC's listings carry `area_name: None`, and they
    were all dropped: Elsewhere, House of Yes, Nowadays and The Sultan Room
    among them. They are kept now, unplaced, unless the venue's name or the
    venue table says they are out of town or in a borough not searched."""

    def test_the_main_rooms_are_kept_unplaced(self, monkeypatch):
        events, _ = run(monkeypatch, "donyc")
        unplaced = {e["venue"] for e in events if not e["address"]}
        assert {"Elsewhere", "House of Yes", "Nowadays", "The Sultan Room", "Xanadu"} <= unplaced
        assert len([e for e in events if not e["address"]]) == 68

    def test_out_of_town_rooms_are_still_dropped(self, monkeypatch):
        events, _ = run(monkeypatch, "donyc")
        venues = {e["venue"] for e in events}
        for outside in ("Flagstar at Westbury Music Fair", "The Stone Pony", "Daryl's House",
                        "Tilles Center for the Performing Arts", "The Paramount", "Garcia's at The Cap"):
            assert outside not in venues

    def test_a_name_that_says_its_borough_is_placed_there(self, monkeypatch):
        events, _ = run(monkeypatch, "donyc")
        by_venue = {e["venue"]: e["address"] for e in events}
        assert by_venue["Greenpoint Comedy Club & Bar"] == "Brooklyn, NY"
        assert app._neighborhoods_of("Brooklyn, NY", "", "Greenpoint Comedy Club & Bar") == ["greenpoint"]

    def test_the_venue_table_places_one_or_drops_it(self, monkeypatch):
        import venue_geo
        known = {
            venue_geo.venue_key("Elsewhere"): {"origin": "listing", "address": "599 Johnson Ave, Brooklyn, NY 11237",
                                               "lat": 40.7096, "lon": -73.9232},
            venue_geo.venue_key("Nowadays"): {"origin": "listing", "address": "56-06 Cooper Ave, Queens, NY 11385",
                                              "lat": 40.7, "lon": -73.9},
            venue_geo.venue_key("Mood Ring"): {"origin": "osm", "address": "", "lat": 40.7, "lon": -73.92},
        }
        monkeypatch.setattr(app, "_known_venues", lambda names: known)
        events, _ = run(monkeypatch, "donyc")
        by_venue = {e["venue"]: e for e in events}
        assert by_venue["Elsewhere"]["address"] == "599 Johnson Ave, Brooklyn, NY 11237"
        assert app._borough_of(by_venue["Elsewhere"]["address"]) == "brooklyn"
        assert "Nowadays" not in by_venue                   # Queens is not being searched
        assert by_venue["Mood Ring"]["address"] == ""        # a searched pin is not proof of a borough
        assert not any("_area_unknown" in e for e in events)
