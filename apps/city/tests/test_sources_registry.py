"""Guards on the hyperlocal source repository.

None of these check that a feed is *live* — that is `scripts/probe_feeds.py`,
which makes network calls and belongs nowhere near a test suite. These check
the things that can rot without anyone noticing, and every one of them is a
mistake already made in this file or its neighbors:

  * a neighborhood key that city does not define, so the source covers nothing
  * two entries claiming one feed, so a search reads it twice and pays twice
  * a borough-wide source outranking the neighborhood's own paper
  * the per-search cap quietly growing when a borough is enabled
"""

import sys
import os

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


import sources_registry as reg

SOURCES_LIST = reg.SOURCES


class TestTheDataIsWellFormed:
    def test_every_source_has_the_fields_a_reader_needs(self):
        for source in reg.SOURCES:
            assert source.key and source.key == source.key.lower()
            assert source.name
            assert source.feed.startswith("http"), source.key
            assert source.tier in (1, 2, 3), source.key
            assert source.items > 0, source.key
            assert source.body_chars >= 0, source.key
            assert source.probed, source.key

    def test_no_two_sources_share_a_feed(self):
        """Two entries on one URL means one search fetches it twice and — for a
        prose source — spends the model call twice on the same words."""
        seen = {}
        for source in reg.SOURCES:
            assert source.feed not in seen, "%s and %s share %s" % (
                source.key, seen.get(source.feed), source.feed)
            seen[source.feed] = source.key

    def test_no_two_sources_share_a_hostname(self):
        """Catches a feed registered twice at different paths, and the alias shape.

        Comparing the `feed` strings is not enough: six Queens outlets have
        distinct URLs, all 302 to `qns.com/feed/`, and serve byte-identical items.
        A test cannot follow a redirect — that is `probe_feeds.py`, which reports
        aliases across a batch now — but one publisher serving several hostnames
        almost always means one feed, so a collision here needs justifying.
        """
        try:
            from urllib.parse import urlparse
        except ImportError:                                  # pragma: no cover
            import urlparse                                   # type: ignore

        seen = {}
        for source in SOURCES_LIST:
            host = urlparse(source.feed).netloc.lower()
            host = host[4:] if host.startswith("www.") else host
            assert host not in seen, "%s and %s both read %s" % (
                source.key, seen[host], host)
            seen[host] = source.key

    def test_the_queens_aliases_are_not_registered(self):
        """Each of them answers 200 with a live feed, which is exactly why they
        are a trap: nothing about probing one of them says it is a copy."""
        hosts = {s.feed for s in reg.SOURCES}
        for alias in reg.QUEENS_ALIASES:
            assert not any(alias in feed for feed in hosts), alias

    def test_no_two_sources_share_a_key(self):
        keys = [s.key for s in reg.SOURCES]
        assert len(keys) == len(set(keys))

    def test_every_neighborhood_named_is_one_city_actually_defines(self):
        """The quiet one. A typo here — "bed-stuy" for "bedford-stuyvesant" —
        does not raise: `covers()` simply never matches, so the source is in the
        registry, counted in every summary, and selected by nothing."""
        import city

        for source in reg.SOURCES:
            if not source.neighborhoods:
                continue
            assert source.borough, "%s names neighborhoods but no borough" % source.key
            defined = set(city.BOROUGHS[source.borough]["neighborhoods"])
            unknown = [n for n in source.neighborhoods if n not in defined]
            assert unknown == [], "%s names %s, which %s does not define" % (
                source.key, unknown, source.borough)

    def test_every_borough_named_is_one_city_knows(self):
        import city

        for source in reg.SOURCES:
            if source.borough is not None:
                assert source.borough in city.BOROUGHS, source.key

    def test_known_absent_records_a_reason_not_just_a_name(self):
        """The list is only useful if it says *why*. A bare name reads as an
        oversight and gets re-probed."""
        for name, reason in reg.KNOWN_ABSENT.items():
            assert len(reason) > 15, name

    def test_an_outlet_is_never_both_registered_and_absent(self):
        registered = {s.name.lower() for s in reg.SOURCES}
        for name in reg.KNOWN_ABSENT:
            assert name.lower() not in registered, name


class TestReadsFrom:
    def test_a_teaser_feed_reads_from_the_page(self):
        assert reg.by_key("greenpointers").reads_from == "page"
        assert reg.by_key("upper-east-site").reads_from == "page"

    def test_a_full_feed_reads_from_the_feed(self):
        assert reg.by_key("bushwick-daily").reads_from == "feed"
        assert reg.by_key("i-love-the-uws").reads_from == "feed"

    def test_the_boundary_is_the_documented_constant(self):
        for source in reg.SOURCES:
            expected = "page" if source.body_chars < reg.MIN_PROSE_CHARS else "feed"
            assert source.reads_from == expected, source.key


class TestSelection:
    def test_a_neighborhood_search_leads_with_its_own_outlet(self):
        """The ranking bug this test exists for: ordering by body length put
        Brooklyn Magazine (8269 chars, borough-wide) ahead of Bushwick Daily on
        a Bushwick search, and left Greenpoint with no Greenpoint source."""
        cases = {
            "greenpoint": "greenpointers",
            "bushwick": "bushwick-daily",
            "bay-ridge": "hey-ridge",
            "upper-west-side": "i-love-the-uws",
            "tribeca": "tribeca-citizen",
            "chelsea": "chelsea-community-news",
            "upper-east-side": "upper-east-site",
            "midtown-west": "w42st",
        }
        for neighborhood, expected in cases.items():
            borough = reg.by_key(expected).borough
            got = reg.select([borough], neighborhood)
            assert got[0].key == expected, "%s led with %s" % (neighborhood, got[0].key)

    def test_a_teaser_feed_still_wins_its_own_neighborhood(self):
        """Greenpointers is excerpt-only and is still the right first read for
        Greenpoint. Excluding page-read sources is what made this fail."""
        got = reg.select(["brooklyn"], "greenpoint")
        assert got[0].key == "greenpointers"
        assert got[0].reads_from == "page"

    def test_feed_only_drops_the_page_readers(self):
        got = reg.select(["brooklyn"], "greenpoint", feed_only=True)
        assert all(s.reads_from == "feed" for s in got)
        assert "greenpointers" not in [s.key for s in got]

    def test_enabling_a_second_borough_does_not_shrink_the_first(self):
        """`per_borough` caps each borough, not the total. The alternative
        halves Brooklyn's coverage the day Manhattan is switched on — the exact
        shape of failure this registry exists to prevent."""
        one = reg.select(["brooklyn"], None)
        two = reg.select(["brooklyn", "manhattan"], None)
        brooklyn_in_one = [s.key for s in one if s.borough == "brooklyn"]
        brooklyn_in_two = [s.key for s in two if s.borough == "brooklyn"]
        assert brooklyn_in_one == brooklyn_in_two

    def test_the_citywide_cap_is_separate_and_does_not_grow_with_boroughs(self):
        """Charging citywide outlets to a borough's allowance made the cost of
        enabling a second borough 9 model calls a search instead of 6."""
        for boroughs in (["brooklyn"], ["brooklyn", "manhattan"],
                         ["brooklyn", "manhattan", "queens"]):
            got = reg.select(boroughs, None)
            assert sum(1 for s in got if s.borough is None) <= reg.DEFAULT_CITYWIDE

    def test_the_per_search_cost_is_bounded_by_the_caps(self):
        boroughs = ["brooklyn", "manhattan", "queens"]
        got = reg.select(boroughs, None)
        assert len(got) <= reg.DEFAULT_PER_BOROUGH * len(boroughs) + reg.DEFAULT_CITYWIDE

    def test_selection_is_deterministic(self):
        """Two runs of one search must read the same sources — otherwise the
        same query costs different money on different days and `source_health`
        compares a count against a different set of sources each time."""
        first = [s.key for s in reg.select(["brooklyn", "manhattan"], "greenpoint")]
        for _ in range(5):
            assert [s.key for s in reg.select(["brooklyn", "manhattan"], "greenpoint")] == first

    def test_exclude_removes_a_source(self):
        assert "amny" not in [s.key for s in reg.select(["brooklyn"], None, exclude=("amny",))]

    def test_a_borough_with_nothing_registered_yields_only_citywide(self):
        """Every real borough has at least one source now — Staten Island was the
        example here until SILive was registered — so this uses a key that is
        deliberately not a borough. The behavior under test is the fallback, and
        it must not depend on which boroughs happen to be uncovered today."""
        got = reg.select(["yonkers"], None)
        assert got, "an unknown borough must still return the citywide sources"
        assert all(s.borough is None for s in got)

    def test_every_real_borough_has_at_least_one_source(self):
        import city

        for borough in city.BOROUGHS:
            assert [s for s in reg.SOURCES if s.borough == borough], borough

    def test_no_boroughs_still_yields_citywide(self):
        """An empty enabled-borough list must not mean an empty search."""
        assert reg.select([], None)

    def test_a_neighborhood_never_pulls_in_another_boroughs_outlet(self):
        got = reg.select(["manhattan"], "upper-west-side")
        assert all(s.borough in (None, "manhattan") for s in got), [s.key for s in got]

    def test_an_unknown_neighborhood_falls_back_to_borough_wide(self):
        """A free-text neighborhood that resolves to nothing must still search
        rather than returning an empty list."""
        got = reg.select(["brooklyn"], "not-a-real-place")
        assert got
        assert all(not s.neighborhoods for s in got), [s.key for s in got]


class TestBroughtForwardCoverage:
    """Brooklyn and Manhattan are the two the user asked to be ready first."""

    def test_both_priority_boroughs_have_a_tier_one_source(self):
        for borough in ("brooklyn", "manhattan"):
            tier_one = [s for s in reg.SOURCES if s.borough == borough and s.tier == 1]
            assert tier_one, borough

    def test_every_brooklyn_and_manhattan_neighborhood_gets_something(self):
        """Not every neighborhood has its own paper, and it must still return
        sources — the citywide and borough-wide entries are the floor."""
        import city

        for borough in ("brooklyn", "manhattan"):
            for neighborhood in city.BOROUGHS[borough]["neighborhoods"]:
                got = reg.select([borough], neighborhood)
                assert got, "%s/%s selected nothing" % (borough, neighborhood)

    def test_feed_urls_lists_every_source_for_the_prober(self):
        assert sorted(reg.feed_urls()) == sorted(s.feed for s in reg.SOURCES)


class TestDiceIsScopedToNewYork:
    """Dice's sitemap is global and the borough tokens are substrings.

    A neighborhood name is also a band name, a venue name and a place in
    England, so the token filter alone admitted events on three continents.
    Measured against the three sitemaps the app reads: of 1,830 URLs matching a
    borough token, 347 were not in New York — 19% — and Brooklyn contributed 106
    of them on its own, so this was live and not waiting on a second borough.

    Every URL below is real, taken from those sitemaps or the recorded fixtures.
    """

    NOT_NEW_YORK = [
        "https://dice.fm/event/q2lp8p-monday-night-comedy-28th-sep-soho-comedy-house-londra-tickets",
        "https://dice.fm/event/py68kk-goldie-lookin-chain-30th-oct-the-queens-hall-narberth-tickets",
        "https://dice.fm/event/536ob8-brooklyn-rider-chiaroscuro-30th-oct-the-local-saugerties-tickets",
        "https://dice.fm/event/6dk56b-know-your-enemy-queens-of-the-klone-age-18th-jun-the-1865-southampton-tickets",
        "https://dice.fm/event/ryogkr-back-to-the-music-missin-red-djset-12th-sep-ostello-bello-milano-duomo-milano-tickets",
        "https://dice.fm/event/53k9kl-hey-indie-pop-club-12th-sep-sala-taro-barcelona-tickets",
    ]

    NEW_YORK = [
        "https://dice.fm/event/6d2rb2-aboveten-1-hotel-rooftop-26th-sep-1-hotel-brooklyn-bridge-new-york-city-tickets",
        "https://dice.fm/event/92xrq7-adrian-sherwood-2nd-apr-the-roof-at-superior-ingredients-new-york-tickets",
        "https://dice.fm/event/bbgpkg-mamacita-a-latinhip-hop-party-12th-sep-deluxx-fluxx-new-york-city-tickets",
        "https://dice.fm/event/l8mvew-metwallys-bday-party-12th-sep-virgo-new-york-city-tickets",
    ]

    def test_it_drops_every_event_outside_new_york(self):
        import city

        for url in self.NOT_NEW_YORK:
            assert not city._DICE_NYC_MARKER.search(url), url

    def test_it_keeps_every_new_york_event(self):
        import city

        for url in self.NEW_YORK:
            assert city._DICE_NYC_MARKER.search(url), url

    def test_a_band_named_after_a_borough_is_not_an_event_in_it(self):
        """The string quartet Brooklyn Rider, playing Saugerties. The token
        filter cannot tell it from a show in Brooklyn; the marker can."""
        import city

        url = ("https://dice.fm/event/536ob8-brooklyn-rider-chiaroscuro-30th-oct-"
               "the-local-saugerties-tickets")
        assert "brooklyn" in url
        assert not city._DICE_NYC_MARKER.search(url)

    def test_the_marker_is_anchored_to_the_end_of_the_slug(self):
        """Unanchored, "new-york" appears in band and venue names too."""
        import city

        assert not city._DICE_NYC_MARKER.search(
            "https://dice.fm/event/abc-new-york-dolls-tribute-1st-oct-the-garage-london-tickets")

    def test_the_filter_requires_the_marker_as_well_as_a_token(self):
        import inspect

        import city

        source = inspect.getsource(city._fetch_dice)
        assert "_DICE_NYC_MARKER.search(u)" in source
        assert "for bk in _tokens" in source


class TestNeighborhoodSubreddits:
    """Reddit is polled once per subreddit against a cap, so the order decides
    which sources are asked at all.

    Every name in `BOROUGHS` was probed individually — of fifteen candidates,
    r/ChinatownNYC is a 404 and four could not be reached past reddit's rate
    limit, so only the twelve that answered with a real feed are configured.
    """

    def test_a_neighborhood_leads_with_its_own_subreddit(self):
        import city

        cases = {
            "greenpoint": "greenpoint",
            "bay-ridge": "BayRidge",
            "crown-heights": "crownheights",
            "park-slope": "parkslope",
            "sunset-park": "sunsetpark",
        }
        for neighborhood, expected in cases.items():
            got = city._reddit_subs_for(
                city._boroughs_for_search(neighborhood), neighborhood)
            assert got[0] == expected, (neighborhood, got)

    def test_greenpoint_is_first_not_fourth(self):
        """It used to sit fourth, which is why REDDIT_MAX_SUBS had to be raised
        to six to reach it at all."""
        import city

        got = city._reddit_subs_for(["brooklyn"], "greenpoint")
        assert got[0] == "greenpoint"
        assert got.index("greenpoint") < got.index("brooklyn")

    def test_the_local_sub_survives_the_cap(self):
        import city

        for neighborhood in city.NEIGHBORHOOD_SUBREDDIT:
            got = city._reddit_subs_for(
                city._boroughs_for_search(neighborhood), neighborhood)
            polled = got[:city.REDDIT_MAX_SUBS]
            assert city.NEIGHBORHOOD_SUBREDDIT[neighborhood] in polled, neighborhood

    def test_a_neighborhood_without_its_own_sub_still_polls_its_borough(self):
        import city

        got = city._reddit_subs_for(["brooklyn"], "clinton-hill")
        assert got
        assert "brooklyn" in got[:city.REDDIT_MAX_SUBS]

    def test_an_unknown_neighborhood_changes_nothing(self):
        import city

        assert (city._reddit_subs_for(["brooklyn"], "not-a-real-place")
                == city._reddit_subs_for(["brooklyn"]))

    def test_the_first_configured_borough_leads_an_unscoped_search(self):
        """The list is appended in configuration order, not prepended. Prepending
        reversed it, so the *last* enabled borough took the cap and the first was
        truncated out — with three boroughs on, an unscoped search asked Queens
        and Manhattan and never reached Brooklyn."""
        import city

        got = city._reddit_subs_for(["brooklyn", "manhattan", "queens"])
        first = city.BOROUGHS["brooklyn"]["reddit_subs"][0]
        assert got[0] == first, got

    def test_no_subreddit_is_requested_twice(self):
        """The two levels legitimately overlap and must not cost two requests.

        r/greenpoint, r/williamsburg and r/bushwick are in Brooklyn's borough
        list *and* on their own neighborhoods, deliberately: the borough list is
        what an unscoped Brooklyn search polls, so dropping them there to avoid
        the overlap would lose that coverage entirely. What must not happen is
        the same subreddit being asked twice in one search, which is what the
        case-insensitive dedupe in `_reddit_subs_for` is for — r/BayRidge and
        r/bayridge are one subreddit.
        """
        import city

        for borough in city.BOROUGHS:
            for neighborhood in city.BOROUGHS[borough]["neighborhoods"]:
                got = city._reddit_subs_for([borough], neighborhood)
                lowered = [n.lower() for n in got]
                assert len(lowered) == len(set(lowered)), (neighborhood, got)

    def test_a_neighborhood_sub_that_is_also_borough_level_is_promoted_not_repeated(self):
        import city

        got = city._reddit_subs_for(["brooklyn"], "williamsburg")
        assert got[0] == "williamsburg"
        assert got.count("williamsburg") == 1

    def test_the_subreddit_is_declared_never_derived(self):
        """Deriving one from the neighborhood name invented subs that do not
        exist — "carrollgardens&redhook" — and duplicated ones already listed."""
        import city

        for neighborhood, name in city.NEIGHBORHOOD_SUBREDDIT.items():
            assert "&" not in name and " " not in name, (neighborhood, name)


class TestNoTestReadsAFixtureByRelativePath:
    """A relative fixture path is a test that skips instead of running.

    Two in `test_skint.py` globbed `"tests/fixtures/skint/*.json.gz"`, which only
    resolves when pytest is run from `apps/city`. `scripts/check-all.sh` runs it
    from the repo root, so five of the skint's extraction tests skipped silently
    in the one check that exists to stop a broken suite being committed — and the
    fixture was present the whole time. A skip is not a pass, and nothing was
    reading the skip count.

    Fixing the class rather than the instance: the two call sites are repaired,
    and this fails if a third appears.
    """

    def test_fixture_paths_are_anchored_to_the_module(self):
        import pathlib
        import re

        root = pathlib.Path(__file__).resolve().parent
        this_file = pathlib.Path(__file__).resolve().name
        offenders = []
        # Skipping its own module, which has to quote the bad pattern to explain
        # it — the first version of this guard failed on its own docstring.
        for path in sorted(p for p in root.glob("*.py") if p.name != this_file):
            for number, line in enumerate(
                    path.read_text(encoding="utf-8").splitlines(), start=1):
                if re.search(r'''["']tests/fixtures''', line):
                    offenders.append("%s:%d: %s" % (path.name, number, line.strip()))
        assert offenders == [], (
            "these read a fixture by a path relative to the working directory, so "
            "they skip or fail when pytest runs from the repo root — use "
            "replay.FIXTURES:\n  " + "\n  ".join(offenders))


class TestNoSourceClaimsTheWrongBorough:
    """Six fetchers printed "N Brooklyn events" from an f-string.

    True while Brooklyn was the only borough switched on, and a lie the moment a
    second was. Run live with `ENABLED_BOROUGHS=brooklyn,manhattan`, the output
    was "[luma] 33 Brooklyn events" whose first venue was 224 W 4th St — the West
    Village. That is the worst kind of wrong message: most misleading during
    exactly the borough migration a reader runs it to watch.
    """

    @pytest.mark.parametrize("name", ["city.py", "boroughs.py", "event_facts.py", "ranking.py"])
    def test_no_string_literal_names_a_borough(self, name):
        """Every string in city.py and the files split from it, via the AST — not just the fetchers.

        The first version of this guard walked `_fetch_*` functions and only
        looked at lines containing `print(` or an f-string. It found three data
        bugs and **missed six**, because the class is not "logging": a plain
        concatenation (`", ".join([street, "Brooklyn, NY"])`), a dict default
        (`or "Brooklyn park"`), a filter (`locality.lower() == "brooklyn"`) and a
        normalizer outside any `_fetch_` function all carried the same mistake.
        Two of the six dropped every event in a second borough outright.

        So: every string literal in the module, with the places a borough name is
        genuinely correct named individually below. A new one has to be argued for
        here rather than slipping in.
        """
        import ast
        import pathlib
        import re

        import city

        # Where a borough name is the right answer, and why. Exact values, not
        # fragments: allowing the substring "brooklyn" would readmit
        # `locality.lower() == "brooklyn"`, which is the bug this guard is for.
        ALLOWED_EXACT = {
            # A tip naming real venues Ticketmaster covers.
            "Add a free Ticketmaster API key (developer.ticketmaster.com) "
            "to include major venue events from Barclays Center, Brooklyn Steel, and more.",
            # Venue-name stopwords: a vocabulary for stripping words, not a claim.
            r"\b(the|at|bar|club|lounge|rooftop|hotel|nyc|brooklyn|ny|usa|venue|hall|room)\b",
        }
        labels = [b["label"] for b in city.BOROUGHS.values()]
        source_path = pathlib.Path(city.__file__).parent / name
        tree = ast.parse(source_path.read_text(encoding="utf-8"))

        # Docstrings are string literals too, and comments explaining these bugs
        # live in them. Collect them so they can be skipped by identity.
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef,
                                 ast.FunctionDef, ast.AsyncFunctionDef)):
                body = getattr(node, "body", None)
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    docstrings.add(id(body[0].value))

        # The BOROUGHS literal itself is the registry — it is *supposed* to name
        # every borough, in labels, open-data values and vendor slugs.
        # Two module-level assignments are *supposed* to name every borough:
        # BOROUGHS is the registry, and _BOROUGH_NAME_HINTS is the vocabulary that
        # recognizes a borough in a free-text address ("kings county",
        # "the bronx"). Naming one there is the opposite of asserting one.
        # _DONYC_AREA_BOROUGH is the same kind of thing for one vendor: Do NYC's
        # own area names ("Brooklyn", "The Bronx") mapped to borough keys.
        # _STREETS_ELSEWHERE is a street's name (Manhattan Ave, in Brooklyn).
        VOCABULARIES = {"BOROUGHS", "_BOROUGH_NAME_HINTS", "_DONYC_AREA_BOROUGH",
                        "_STREETS_ELSEWHERE"}
        registry = set()
        for node in tree.body:
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target] if isinstance(node, ast.AnnAssign) else [])
            if any(isinstance(t, ast.Name) and t.id in VOCABULARIES for t in targets):
                for inner in ast.walk(node):
                    registry.add(id(inner))

        offenders = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) in docstrings or id(node) in registry:
                continue
            text = node.value
            if text in ALLOWED_EXACT:
                continue
            # Vendor identifiers — Eventbrite and Meetup slugs — are opaque
            # strings a provider defined, not prose about a place. They live in
            # BOROUGHS and are already skipped; this covers any built elsewhere.
            if text.startswith(("us--", "ny--")):
                continue
            for label in labels:
                # Case-insensitive, and that was a gap first: the guard matched
                # "Brooklyn" only, so `locality.lower() == "brooklyn"` — the exact
                # comparison that dropped every Do NYC event outside Brooklyn —
                # passed it.
                if re.search(r"\b%s\b" % re.escape(label), text, re.I):
                    offenders.append("line %s: %r" % (getattr(node, "lineno", "?"), text))
                    break

        assert offenders == [], (
            "these name a borough in a string rather than asking what is actually "
            "enabled — use _scope_label(), _scope_labels(), _enabled_zips() or "
            "_enabled_localities():\n  " + "\n  ".join(offenders))

    def test_the_scope_label_names_every_active_borough(self):
        import city

        assert city._scope_label(["brooklyn"]) == "brooklyn"
        assert city._scope_label(["brooklyn", "manhattan"]) == "brooklyn+manhattan"

    def test_the_prose_form_reads_as_a_sentence(self):
        import city

        assert city._scope_labels(["brooklyn"]) == "Brooklyn"
        assert city._scope_labels(["brooklyn", "manhattan"]) == "Brooklyn & Manhattan"
        assert city._scope_labels(
            ["brooklyn", "manhattan", "queens"]) == "Brooklyn, Manhattan & Queens"

    def test_an_unknown_borough_key_does_not_break_the_label(self):
        import city

        assert city._scope_labels(["not-a-borough"]) == "New York"

    def test_a_permit_row_falls_back_to_its_own_borough(self):
        """The permits query filters on `event_borough`, so every row has one.
        Defaulting a Manhattan permit with no location string to "Brooklyn"
        mislabeled it outright."""
        import inspect

        import city

        source = inspect.getsource(city._fetch_nyc_parks)
        assert 'ev.get("event_borough")' in source


class TestTicketmasterAsksAboutEveryBorough:
    """It asked about one borough and then refused what came back from the others.

    `"city": _borough_cfg(_bk_keys[0])["label"]` requested only the first active
    borough, so enabling Manhattan changed nothing about what Ticketmaster was
    asked for — and the venue filter hardcoded `("brooklyn", "")`, so a Manhattan
    venue that did arrive was refused as well. Two independent reasons for the
    same symptom: Ticketmaster returns nothing for a second borough.
    """

    def test_the_request_repeats_the_city_parameter_for_each_borough(self):
        import httpx

        request = httpx.Request(
            "GET", "https://app.ticketmaster.com/discovery/v2/events.json",
            params={"apikey": "k", "city": ["Brooklyn", "Manhattan"], "stateCode": "NY"})
        assert "city=Brooklyn&city=Manhattan" in str(request.url)

    def test_one_borough_still_sends_a_single_value(self):
        """The list form must not change the request while only Brooklyn is on."""
        import httpx

        request = httpx.Request("GET", "https://x.test/e", params={"city": ["Brooklyn"]})
        assert str(request.url).endswith("?city=Brooklyn")

    def test_the_venue_filter_is_built_from_the_active_boroughs(self):
        import inspect

        import city

        source = inspect.getsource(city._fetch_ticketmaster)
        assert 'cities = [_borough_cfg(k)["label"] for k in _bk_keys]' in source
        assert '_tm_cities = {c.lower() for c in cities}' in source
        assert 'not in ("brooklyn", "")' not in source

    def test_the_address_uses_the_venues_own_city(self):
        """It wrote "…, Brooklyn, NY 10001" for a Manhattan venue, and the address
        is what neighborhood stamping reads — so the error was not cosmetic."""
        import inspect

        import city

        source = inspect.getsource(city._fetch_ticketmaster)
        assert '{city_name or _scope_labels()}' in source
        assert 'Brooklyn, NY {zip_code}' not in source


class TestAFilterWidensWithTheBoroughSet:
    """Three sources dropped a second borough's events outright.

    Ticketmaster, Do NYC and Meetup each had a filter written when Brooklyn was
    the only borough to keep, so enabling Manhattan changed what was searched and
    not what was accepted. None of them failed loudly: a borough simply produced
    no events, which is indistinguishable from a quiet day.

    Measured live: Do NYC returns 19 events for Brooklyn and 37 for
    brooklyn,manhattan, 18 of them on Manhattan zips — Madison Square Garden
    among them, whose address read "7th Ave & 32nd St, Brooklyn, NY" before.
    """

    def test_the_zip_set_follows_the_enabled_boroughs(self, monkeypatch):
        import city

        monkeypatch.setattr(city, "ENABLED_BOROUGHS", ["brooklyn"])
        brooklyn_only = city._enabled_zips()
        assert "11222" in brooklyn_only          # Greenpoint
        assert "10003" not in brooklyn_only      # East Village

        monkeypatch.setattr(city, "ENABLED_BOROUGHS", ["brooklyn", "manhattan"])
        both = city._enabled_zips()
        assert "11222" in both and "10003" in both
        assert brooklyn_only < both

    def test_the_locality_set_follows_them_too(self, monkeypatch):
        import city

        monkeypatch.setattr(city, "ENABLED_BOROUGHS", ["brooklyn"])
        assert city._enabled_localities() == {"brooklyn"}
        monkeypatch.setattr(city, "ENABLED_BOROUGHS", ["brooklyn", "manhattan"])
        assert city._enabled_localities() == {"brooklyn", "manhattan"}

    def test_do_nyc_accepts_any_enabled_borough(self):
        import inspect

        import city

        source = inspect.getsource(city._donyc_event)
        assert "_active_boroughs()" in source

    def test_community_boards_are_resolved_per_borough(self):
        """Board numbers restart in each borough. Board 7 is Sunset Park in
        Brooklyn and the Upper West Side in Manhattan, so resolving a Manhattan
        permit against Brooklyn's table put the event two boroughs away.

        This asserted that Manhattan resolved to `[]` — correct while geo_nyc had
        only a Brooklyn table, and a weaker claim than the one that matters now
        that it has twelve Manhattan boards.
        """
        import city

        brooklyn = city._community_board_neighborhoods("07,", "Brooklyn")
        manhattan = city._community_board_neighborhoods("07,", "Manhattan")
        assert brooklyn == ["sunset-park"]
        assert manhattan == ["upper-west-side"]
        assert brooklyn != manhattan

    def test_the_open_data_borough_name_is_what_maps_it(self):
        """The permits table says "Manhattan" and `BOROUGHS` keys on "manhattan" —
        the `open_data` value is the bridge, and it is the caller's own row that
        supplies it."""
        import city

        assert (city._community_board_neighborhoods("12,", "Manhattan")
                == city._community_board_neighborhoods("12,", "manhattan"))
        # An unrecognized borough must not fall back to another borough's table.
        assert city._community_board_neighborhoods("12,", "Nowhere") == []

    def test_an_address_is_composed_without_repeating_itself(self):
        """Do NYC's streetAddress is sometimes just the street and sometimes the
        whole thing, so appending unconditionally produced
        "262 Starr St, Brooklyn, NY 11237, Brooklyn, NY, 11237"."""
        import city

        assert (city._compose_address("125 E. 11th Street", "New York", "10003")
                == "125 E. 11th Street, New York, NY 10003")
        assert (city._compose_address("262 Starr St, Brooklyn, NY 11237", "Brooklyn", "11237")
                == "262 Starr St, Brooklyn, NY 11237")
        assert (city._compose_address("66 North 6th Street", "Brooklyn", "11211")
                == "66 North 6th Street, Brooklyn, NY 11211")
        assert city._compose_address("", "Brooklyn", "11222") == "Brooklyn, NY 11222"

    def test_every_source_sends_one_user_agent_name(self):
        """One fetcher still called itself brooklyn-today, the repo's old name."""
        import pathlib
        import re

        import city

        text = pathlib.Path(city.__file__).read_text(encoding="utf-8")
        assert "brooklyn-today" not in text
        assert re.search(r"nyc-today/1\.0", text)


class TestGeographyHasOneOwner:
    """`core/geo_nyc.py` owns neighborhoods and zips; `city.BOROUGHS` owns how
    each *source* names a place.

    They both held the geography until this split, and the copies had diverged in
    the worst possible direction: identical for Brooklyn, and present *only* in
    city for the other four boroughs. Since `_neighborhoods_of` reads geo_nyc,
    every zip resolved to a borough and only Brooklyn's 40 resolved to a
    neighborhood — so a Manhattan event passed the borough filter and came out
    with no neighborhood at all, and the picker offered 22 Manhattan
    neighborhoods that each showed nothing. 91 neighborhoods, four boroughs, and
    no error anywhere.
    """

    def test_city_does_not_restate_the_geography(self):
        """The guard against it coming back. A literal `"neighborhoods": {...}`
        or `"zips": {...}` inside city's BOROUGHS is a second copy by definition."""
        import ast
        import pathlib

        import city

        tree = ast.parse(pathlib.Path(city.__file__).read_text(encoding="utf-8"))
        literals = []
        for node in tree.body:
            if not (isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "BOROUGHS" for t in node.targets)):
                continue
            for bkey, bval in zip(node.value.keys, node.value.values):
                for k, v in zip(bval.keys, bval.values):
                    if k.value in ("neighborhoods", "zips") and isinstance(
                            v, (ast.Dict, ast.Set, ast.List)) and (
                            getattr(v, "keys", None) or getattr(v, "elts", None)):
                        literals.append("%s.%s" % (bkey.value, k.value))
        assert literals == [], (
            "city.BOROUGHS restates geography that core/geo_nyc.py owns: %s" % literals)

    def test_city_and_geo_nyc_agree_on_every_borough(self):
        import city
        from core import geo_nyc

        for key, cfg in city.BOROUGHS.items():
            geo = geo_nyc.BOROUGHS[key]
            assert cfg["neighborhoods"] == geo["neighborhoods"], key
            assert set(cfg["zips"]) == set(geo["zips"]), key

    def test_every_borough_can_place_an_event_in_a_neighborhood(self, monkeypatch):
        """The symptom, stated directly: with a borough enabled, one of its zips
        must resolve to one of its neighborhoods."""
        import city

        for borough, cfg in city.BOROUGHS.items():
            monkeypatch.setattr(city, "ENABLED_BOROUGHS", [borough])
            zips = sorted(cfg["zips"])
            placed = [z for z in zips if city._neighborhoods_of(zip_code=z)]
            assert len(placed) == len(zips), (
                "%s: %d of %d zips place no neighborhood"
                % (borough, len(zips) - len(placed), len(zips)))

    def test_a_manhattan_venue_lands_in_a_manhattan_neighborhood(self):
        import city

        assert city._neighborhoods_of(
            address="7th Ave & 32nd St, New York, NY 10001") == ["chelsea"]
        assert "east-village" in city._neighborhoods_of(
            address="125 E. 11th Street, New York, NY 10003")

    def test_the_subreddit_map_is_not_geography(self):
        """`NEIGHBORHOOD_SUBS` stayed in city when the geography left. A subreddit
        is how reddit names a place — source naming, like a Dice token — and
        core/geo_nyc.py has no business knowing reddit exists."""
        import pathlib

        from core import geo_nyc

        text = pathlib.Path(geo_nyc.__file__).read_text(encoding="utf-8")
        assert "reddit" not in text.lower()
        assert "subreddit" not in text.lower()

    def test_every_subreddit_names_a_neighborhood_that_exists(self):
        import city

        known = set()
        for cfg in city.BOROUGHS.values():
            known |= set(cfg["neighborhoods"])
        unknown = sorted(set(city.NEIGHBORHOOD_SUBS) - known)
        assert unknown == [], (
            "these name a subreddit for a neighborhood no borough defines, so "
            "nothing ever selects them: %s" % unknown)


class TestEventbriteIsCitywide:
    """Its five borough slugs were one page.

    `BOROUGHS` carried ny--brooklyn, ny--new-york, ny--queens, ny--bronx and
    ny--staten-island. Four are a hard **301** to the fifth — checked without
    following redirects — and all five serve the same forty event ids in the same
    order. Eventbrite consolidated its borough pages and nothing here noticed,
    because the fetcher read `_active_boroughs()[0]` and the redirect quietly
    corrected it: it worked by accident while reading like a bug.

    The zip narrowing downstream does the borough work, as it does for Songkick
    and Resident Advisor.
    """

    def test_there_is_one_place_and_it_is_named_once(self):
        import city

        assert city._EVENTBRITE_PLACE == "ny--new-york"

    def test_no_borough_claims_an_eventbrite_slug_of_its_own(self):
        import city

        offenders = [k for k, cfg in city.BOROUGHS.items() if cfg.get("eventbrite")]
        assert offenders == [], (
            "Eventbrite has no per-borough pages — these four 301 to ny--new-york "
            "and serve identical events: %s" % offenders)

    def test_the_fetcher_does_not_read_a_borough_for_its_url(self):
        import inspect

        import city

        source = inspect.getsource(city._fetch_eventbrite)
        assert "_EVENTBRITE_PLACE" in source
        assert "['eventbrite']" not in source and '["eventbrite"]' not in source

    def test_the_recorded_fixture_replays_the_url_actually_requested(self):
        """The fixtures were recorded from the ny--brooklyn URL and re-keyed to
        the one the fetcher now asks for. The bodies are the 2026-09-12 bytes,
        unchanged — only the URL they answer for moved."""
        from tests import replay

        urls = [payload["url"] for payload in replay.load("eventbrite").values()]
        assert urls
        assert all("ny--new-york" in url for url in urls), urls
        assert not any("ny--brooklyn" in url for url in urls)


class TestTheSourcesEndpoint:
    """`GET /api/sources` — which outlets a search would read, and why.

    The registry was otherwise invisible: `select()` decides which few of 32
    outlets get a model call and nothing said which, or why one neighborhood
    reads its own paper and another does not.
    """

    def test_it_names_the_outlets_a_search_would_read(self):
        import city

        got = city.get_sources("greenpoint")
        assert got["success"] is True
        assert [s["key"] for s in got["reads"]][0] == "greenpointers"
        assert len(got["reads"]) <= city.LOCAL_BLOGS_MAX_SOURCES

    def test_it_says_which_outlet_covers_the_searched_neighborhood(self):
        """The field that answers "why did Bay Ridge read a borough paper"."""
        import city

        got = city.get_sources("bay-ridge")
        local = [s for s in got["reads"] if s["covers_this_neighborhood"]]
        assert [s["key"] for s in local] == ["hey-ridge"]

    def test_a_neighborhood_with_no_local_outlet_says_so(self):
        import city

        got = city.get_sources("clinton-hill")
        assert got["reads"], "it must still read the borough-wide outlets"
        assert not any(s["covers_this_neighborhood"] for s in got["reads"])

    def test_it_reports_the_whole_registry_and_the_absences(self):
        """Half the repository's value is the outlets that are not in it, with the
        reason — so the next person to think of one spends a read, not a probe."""
        import city
        import sources_registry as reg

        got = city.get_sources("")
        assert len(got["registered"]) == len(reg.SOURCES)
        assert len(got["absent"]) == len(reg.KNOWN_ABSENT)
        assert all(a["reason"] for a in got["absent"])

    def test_it_reports_the_caps_so_the_count_is_explicable(self):
        import city

        caps = city.get_sources("")["caps"]
        assert caps["sources_per_search"] == city.LOCAL_BLOGS_MAX_SOURCES
        assert caps["min_listing_score"] == city.LOCAL_BLOGS_MIN_LISTING_SCORE

    def test_the_skint_is_never_listed_as_something_the_reader_would_read(self):
        """It has its own fetcher, which parses the coverage window out of each
        roundup's title. Listing it here would imply it is read twice."""
        import city

        for neighborhood in ("", "greenpoint", "chelsea"):
            keys = [s["key"] for s in city.get_sources(neighborhood)["reads"]]
            assert city.SKINT_REGISTRY_KEY not in keys, neighborhood

    def test_the_skint_key_is_named_once_in_the_module(self):
        """Two literals of it is one rename away from extracting the same roundup
        twice and paying twice."""
        import pathlib

        import city

        text = pathlib.Path(city.__file__).read_text(encoding="utf-8")
        assert text.count('"the-skint"') == 1

    def test_adversarial_input_is_answered_not_crashed(self):
        import city

        for value in ("", "   ", "NOT-A-PLACE", "../../etc/passwd", "a" * 5000,
                      "'; DROP TABLE events; --", "<script>alert(1)</script>",
                      "greenpoint\x00", "%2e%2e%2f", "ГРИНПОЙНТ"):
            got = city.get_sources(value)
            assert got["success"] is True, value
            assert isinstance(got["reads"], list)
            # An unrecognized neighborhood falls back to borough-wide, never to
            # a source scoped to somewhere else.
            for source in got["reads"]:
                assert source["borough"] in (None, *got["boroughs"]), (value, source)

    def test_a_neighborhood_is_matched_case_insensitively(self):
        import city

        assert ([s["key"] for s in city.get_sources("GREENPOINT")["reads"]]
                == [s["key"] for s in city.get_sources("greenpoint")["reads"]])


class TestTheRedditLogLineSaysWhatHappened:
    """"asked 6 of 6 subreddits, rest from cache" names a rest that is empty.

    Cosmetic, and this is the source whose log you read when it is being rate
    limited — on the real deployment every one of its six subs returned 429 while
    the summary line claimed some came from cache.
    """

    def test_the_source_no_longer_claims_an_empty_rest(self):
        """Comments stripped first.

        The comment above the fix quotes the old wording to explain it, so a
        plain substring search over the function's source flags the explanation
        as the defect. That is the third instrument today to match its own
        docstring; stripping comments is the general answer.
        """
        import inspect

        import city

        source = inspect.getsource(city._fetch_reddit)
        code = "\n".join(line for line in source.splitlines()
                         if not line.lstrip().startswith("#"))
        assert "rest from cache" not in code
        assert "from cache" in code
        assert "left for the next search" in code, (
            "the line has to say what was not asked, or a budget of one looks "
            "like five dead subreddits")



class TestTheLadderFitsInsideTheSourceDeadline:
    """Two timeouts that had never been reconciled.

    city kills any event source at `SOURCE_TIMEOUT_SECONDS` — 45 by default.
    `core/llm.py` gives its provider ladder 75 seconds, sized for Cloudflare
    abandoning a request at 100. A 75-second ladder inside a 45-second cage
    cannot finish, so a prose source whose first provider was slow was killed
    mid-failover with eight providers untried, and the only evidence was
    `[the skint] gave up after 45s`.

    The deadline is **derived** from the source timeout now, so raising one
    raises the other and they cannot drift apart again.
    """

    def test_the_ladder_always_gets_less_time_than_the_source_has(self, monkeypatch):
        import city

        for timeout in (20.0, 30.0, 45.0, 60.0, 90.0, 120.0):
            monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", timeout)
            assert city._llm_deadline() < timeout, timeout

    def test_it_leaves_room_for_the_fetches_the_source_also_makes(self, monkeypatch):
        """The model call is not the only thing: a feed, and for a page-read
        outlet an article too, each with its own timeout."""
        import city

        monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", 90.0)
        assert city._llm_deadline() == 90.0 - city.LLM_LADDER_HEADROOM_SECONDS

    def test_it_never_goes_to_zero_on_a_tiny_timeout(self, monkeypatch):
        import city

        monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", 5.0)
        assert city._llm_deadline() > 0

    def test_at_the_default_timeout_a_reasoning_rung_does_not_fit(self, monkeypatch):
        """The case that was failing. 45 seconds of source life cannot hold a
        75-second reasoning call, so the ladder must skip it and try a fast
        provider rather than spend the whole budget and be killed."""
        import city
        from core import llm

        monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", 45.0)
        assert city._llm_deadline() < llm.REASONING_TIMEOUT
        assert city._llm_deadline() >= llm.REQUEST_TIMEOUT, (
            "a 45s source must still be able to try a normal provider")

    def test_a_raised_timeout_lets_a_reasoning_provider_back_in(self, monkeypatch):
        """The owner's deployment runs SOURCE_TIMEOUT_SECONDS=90, where a reasoning
        model is affordable — and it is the one that returned 27 skint events."""
        import city
        from core import llm

        monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", 90.0)
        assert city._llm_deadline() >= llm.REASONING_TIMEOUT

    def test_both_prose_sources_pass_it(self):
        import inspect

        import city

        for extractor in (city._skint_extract, city._blog_extract):
            source = inspect.getsource(extractor)
            assert "deadline=_llm_deadline()" in source, extractor.__name__

    def test_the_deadline_is_derived_not_configured(self):
        """A second env var would be a second thing to set wrong. There is one
        number, and this one follows it."""
        import pathlib

        import city

        text = pathlib.Path(city.__file__).read_text(encoding="utf-8")
        assert 'os.environ.get("LLM_LADDER' not in text
        assert "_env_float(\"LLM_LADDER" not in text


class TestRedditIsPacedToItsRateLimit:
    """Three numbers had to agree and none of them knew about the others.

    Reddit's anonymous RSS throttles at roughly ten requests a minute. That
    figure was written down twice — in `.env.example` and in the note on
    `REDDIT_MAX_SUBS` — and used nowhere. The gap's own comment reasoned about
    latency, so six subreddits spaced 1.5 seconds apart went out at **48 requests
    a minute**. On the deployment five of six returned 429 on every run and the
    source lived on cache alone.

    `_reddit_plan` derives the count and the gap together, because they constrain
    each other: N requests spaced by `gap` span `(N-1) x gap`, so the rate is
    `60N / ((N-1) x gap)`, and requiring both the rate limit and the source
    deadline reduces to `N <= budget x rate / 60`.
    """

    TIMEOUTS = (10.0, 20.0, 30.0, 45.0, 60.0, 90.0, 120.0, 300.0)
    FLOORS = (0.0, 1.5, 5.0, 20.0, 30.0, 60.0)

    def _measure(self, city, count, gap):
        span = (count - 1) * gap
        rate = count / (span / 60.0) if span > 0 else float(count)
        budget = max(1.0, city.SOURCE_TIMEOUT_SECONDS - city.REDDIT_HEADROOM_SECONDS)
        return span, rate, budget

    def test_the_rate_never_exceeds_the_limit(self, monkeypatch):
        import city

        for timeout in self.TIMEOUTS:
            for floor in self.FLOORS:
                monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", timeout)
                monkeypatch.setattr(city, "REDDIT_REQUEST_GAP_SECONDS", floor)
                count, gap = city._reddit_plan()
                if floor <= 0:
                    # Pacing explicitly off — the seam the suite uses so a test
                    # does not sleep through a real search.
                    assert gap == 0.0
                    continue
                _span, rate, _budget = self._measure(city, count, gap)
                if count > 1:
                    assert rate <= city.REDDIT_RATE_PER_MINUTE + 0.01, (
                        timeout, floor, count, gap, rate)

    def test_the_whole_poll_fits_inside_the_source_deadline(self, monkeypatch):
        """The other half. A gap set explicitly higher than the rate limit needs
        does not fit automatically, so the count comes down instead of the source
        being killed by a deadline someone else enforces."""
        import city

        for timeout in self.TIMEOUTS:
            for floor in self.FLOORS:
                monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", timeout)
                monkeypatch.setattr(city, "REDDIT_REQUEST_GAP_SECONDS", floor)
                count, gap = city._reddit_plan()
                if floor <= 0:
                    assert gap == 0.0
                    continue
                span, _rate, budget = self._measure(city, count, gap)
                assert span <= budget, (timeout, floor, count, gap, span, budget)

    def test_it_never_polls_more_than_the_configured_cap_or_fewer_than_one(
            self, monkeypatch):
        import city

        monkeypatch.setattr(city, "REDDIT_REQUEST_GAP_SECONDS", 1.5)
        for timeout in self.TIMEOUTS:
            monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", timeout)
            count, _gap = city._reddit_plan()
            assert 1 <= count <= city.REDDIT_MAX_SUBS, (timeout, count)

    def test_the_old_pacing_would_have_broken_the_limit(self, monkeypatch):
        """The bug, as arithmetic. Six subs at 1.5s is 48 requests a minute
        against a limit of ten — kept as a number so "it was only a bit fast"
        cannot creep back."""
        import city

        count, gap = 6, 1.5
        rate = count / (((count - 1) * gap) / 60.0)
        assert rate > city.REDDIT_RATE_PER_MINUTE * 4

        # A timeout generous enough to afford more than one request, so there
        # is a gap to compare at all.
        monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", 600.0)
        monkeypatch.setattr(city, "REDDIT_REQUEST_GAP_SECONDS", 1.5)
        planned_count, planned = city._reddit_plan()
        assert planned_count > 1
        assert planned > gap * 4, planned

    def test_a_tighter_budget_drops_the_citywide_subs_not_the_local_one(
            self, monkeypatch):
        """Reducing the count is only safe because `_reddit_subs_for` puts the
        neighborhood's own subreddit first. A 20-second source budget affords
        two polls, and r/greenpoint has to be one of them."""
        import city

        monkeypatch.setattr(city, "SOURCE_TIMEOUT_SECONDS", 20.0)
        count, _gap = city._reddit_plan()
        assert count < city.REDDIT_MAX_SUBS, "pick a budget that actually reduces it"

        polled = city._reddit_subs_for(["brooklyn"], "greenpoint")[:count]
        assert "greenpoint" in polled, polled

    def test_the_fetcher_uses_the_plan_and_not_the_raw_constants(self):
        import inspect

        import city

        source = inspect.getsource(city._fetch_reddit)
        code = "\n".join(line for line in source.splitlines()
                         if not line.lstrip().startswith("#"))
        assert "_reddit_plan()" in code
        assert "asyncio.sleep(gap)" in code
        # Every candidate is still considered; the budget limits *requests*.
        # Slicing the candidates by the budget discarded cached answers to
        # protect a limit a cache hit does not touch.
        assert "seen_subs[:REDDIT_MAX_SUBS]" in code
        assert "asked >= request_budget" in code


    def test_zero_turns_pacing_off_for_the_suite(self, monkeypatch):
        """The seam that already existed. `replay.install` and
        test_cache_staleness set the gap to 0 so a test does not sleep through a
        real search; making the gap derived without honoring that took city's
        suite from three seconds to over two minutes."""
        import city

        monkeypatch.setattr(city, "REDDIT_REQUEST_GAP_SECONDS", 0)
        count, gap = city._reddit_plan()
        assert gap == 0.0
        assert count == city.REDDIT_MAX_SUBS


class TestAnEmptyExtractionIsAFailureNotAnAnswer:
    """`[]` parsed, so it was a success, so the ladder stopped.

    Measured on the live feed: the skint's "FRI-MON, 10/2-5: SKINT WEEKEND" is
    23,938 characters carrying 103 showtimes and 82 prices, and city reported
    `[skint] 0 events from 1 post(s)`. A roundup that dense cannot legitimately
    hold no events — one provider shrugged and eight went untried, because "found
    nothing" and "did not do the job" are the same value.

    The ladder's half of this is tested in `tests/test_llm.py`.
    """

    def test_both_prose_sources_refuse_an_empty_extraction(self):
        import inspect

        import city

        for extractor in (city._skint_extract, city._blog_extract):
            source = inspect.getsource(extractor)
            assert "accept=bool" in source, extractor.__name__


class TestABlogPostWithNothingInIt:
    """What happens when the listing gate is wrong.

    A post reaches the model because it scored as a listing — times and prices
    per thousand characters. That is a heuristic, so it is sometimes wrong, and
    what it costs when it is wrong is the point of these tests.

    Measured on the deployment on 2026-10-12: `accept=bool` made two eventless
    posts burn six or seven providers each, and in the same run the skint — which
    did have events — was skipped on eight of nine rungs for want of time and
    returned zero. The budget is shared, so a wrong guess about a dull blog post
    cost the one source that had something to say.
    """

    def test_the_first_empty_answer_is_not_believed(self):
        # One model returning nothing really can be that model shrugging, and
        # the ladder has eight more to ask. This is the case `accept=bool` got
        # right and is worth keeping.
        import city
        accept = city._accept_blog_answer()
        assert accept([]) is False

    def test_the_second_empty_answer_is_believed(self):
        # Two providers are drawn in a random order from a nine-provider ladder,
        # so agreement between them is evidence about the *post* rather than
        # about either model.
        import city
        accept = city._accept_blog_answer()
        assert accept([]) is False
        assert accept([]) is True

    def test_events_are_always_accepted(self):
        import city
        accept = city._accept_blog_answer()
        assert accept([{"title": "A thing"}]) is True

    def test_an_empty_before_a_real_answer_does_not_poison_it(self):
        import city
        accept = city._accept_blog_answer()
        assert accept([]) is False
        assert accept([{"title": "A thing"}]) is True

    def test_each_post_counts_its_own_attempts(self):
        # The counter is per call, not per module. A module-level one would
        # carry one post's shrugs into the next post's decision, so the second
        # post of a search would accept the *first* empty it saw.
        import city
        first = city._accept_blog_answer()
        assert first([]) is False
        assert first([]) is True

        second = city._accept_blog_answer()
        assert second([]) is False, (
            "a fresh post must not inherit the previous post's empty answers"
        )

    def test_the_skint_still_refuses_every_empty(self):
        # The distinction this whole change rests on. The skint publishes
        # roundups and a roundup always contains events, so `[]` from it is a
        # provider failing and the ladder should keep going. Only the blogs
        # relaxed.
        import city
        import inspect
        source = inspect.getsource(city._skint_extract)
        assert "accept=bool" in source, (
            "the skint's empty-is-a-failure rule was relaxed along with the "
            "blogs' — they are different sources with different guarantees"
        )


class TestAnOutletThatHasStartedRefusing:
    """The solver fallback.

    Brooklyn Eagle was admitted to the registry by a probe answering yes, and
    on 2026-10-12 began returning 403 to every user agent including this app's
    browser one. A blocked feed reports zero events, `source_health` records a
    zero, and a run of zeros becomes the baseline it compares against — so the
    source goes quiet and nothing ever says it stopped. More outlets will do
    this, not fewer.
    """

    def test_a_refusal_is_worth_a_second_attempt(self):
        import city
        import httpx
        request = httpx.Request("GET", "https://example.test/feed/")
        for code in (403, 503):
            response = httpx.Response(code, request=request)
            exc = httpx.HTTPStatusError(str(code), request=request, response=response)
            assert city._is_refusal(exc) is True, "%d should be retried" % code

    def test_nothing_else_is(self):
        # The solver drives a headless browser: seconds, where the ordinary
        # fetch is milliseconds. Spending that on a 404 or a timeout buys the
        # same failure more slowly.
        import city
        import httpx
        request = httpx.Request("GET", "https://example.test/feed/")
        for code in (404, 500, 502, 200):
            response = httpx.Response(code, request=request)
            exc = httpx.HTTPStatusError(str(code), request=request, response=response)
            assert city._is_refusal(exc) is False, "%d should not be retried" % code
        assert city._is_refusal(httpx.ReadTimeout("slow")) is False
        assert city._is_refusal(RuntimeError("something else")) is False

    def test_the_status_is_read_from_the_exception_not_its_message(self):
        # The same reason `ProviderError` carries `status` in core/llm.py: a
        # vendor's own sentence is what reaches the message, and one of them
        # carried no digits at all. An exception whose *text* says 403 but whose
        # response says otherwise is not a refusal.
        import city
        import httpx
        request = httpx.Request("GET", "https://example.test/feed/")
        response = httpx.Response(404, request=request)
        exc = httpx.HTTPStatusError("403 Forbidden", request=request, response=response)
        assert city._is_refusal(exc) is False

    def test_it_is_off_unless_configured(self):
        # Blank means every fetch behaves exactly as it did before. This is the
        # default, and a deployment that never sets it must not change.
        import city
        assert city.SOLVER_URL == "", (
            "the test environment has a solver configured — these tests assert "
            "the disabled default"
        )

    def test_a_solve_returns_the_page(self):
        import asyncio
        import city

        class FakeResponse:
            def raise_for_status(self): pass
            def json(self): return {"status": "ok",
                                    "solution": {"status": 200, "response": "<rss/>"}}

        async def fake_post(url, **kwargs):
            assert url.endswith("/v1"), "FlareSolverr's endpoint is /v1"
            assert kwargs["json"]["cmd"] == "request.get"
            # milliseconds, which is what the solver's own budget is counted in
            assert kwargs["json"]["maxTimeout"] == 1000
            return FakeResponse()

        original_url, original_post = city.SOLVER_URL, city._http.post
        city.SOLVER_URL = "http://solver.test"
        city._http.post = fake_post
        try:
            html = asyncio.run(
                city._solver_get("https://example.test/feed/", timeout=1.0))
            assert html == "<rss/>"
        finally:
            city.SOLVER_URL, city._http.post = original_url, original_post

    def test_a_solver_that_did_not_solve_it_raises(self):
        # It answers 200 with a failure inside. Returning its empty body would
        # be read as a feed with no items — a quiet day — which is the exact
        # confusion this whole fallback exists to end.
        import asyncio
        import city

        class FakeResponse:
            def raise_for_status(self): pass
            def json(self): return {"status": "error", "message": "challenge failed"}

        async def fake_post(url, **kwargs):
            return FakeResponse()

        original_url, original_post = city.SOLVER_URL, city._http.post
        city.SOLVER_URL = "http://solver.test"
        city._http.post = fake_post
        try:
            try:
                asyncio.run(
                    city._solver_get("https://example.test/feed/", timeout=1.0))
            except Exception as exc:
                assert "challenge failed" in str(exc)
            else:
                raise AssertionError("a failed solve must raise, not return empty")
        finally:
            city.SOLVER_URL, city._http.post = original_url, original_post

    def test_asking_without_a_solver_raises_rather_than_returning_nothing(self):
        import asyncio
        import city
        try:
            asyncio.run(
                city._solver_get("https://example.test/feed/"))
        except RuntimeError as exc:
            assert "no solver" in str(exc)
        else:
            raise AssertionError("with no solver configured this must raise")
