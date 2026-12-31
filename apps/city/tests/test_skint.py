"""The skint: the one source that reads prose instead of structured data.

Everything here is deterministic. The feed is a recorded fixture and the
model's answer is injected, because a characterization test that calls a live
model is testing the model — and would give a different count every run, which
is precisely what these tests exist to detect.

What is pinned: which posts a search selects, how a title's date window is
read, and what an extracted object becomes. The model's job — reading English
— is the part not tested here, and cannot be.
"""

from __future__ import annotations

from datetime import datetime

import pytest

import city as app


PUBLISHED = datetime(2026, 9, 3, 12, 30)


class TestTitleDateRange:
    """The window a roundup covers, read from its own title.

    Worth its own tests because the year is never written down. Everything here
    is a real title shape from the feed, plus the two rollover cases that are
    not visible in any ten-item sample and would produce a window ending
    before it starts.
    """

    @pytest.mark.parametrize("title,first,last", [
        ("TUES-THURS, 9/1-3: MET OPERA HD FEST, UNICYCLE FEST",
         "2026-09-01", "2026-09-03"),
        ("FRI-MON, 8/28-31: SKINT WEEKEND",
         "2026-08-28", "2026-08-31"),
        ("TUES-THURS, 8/25-27: NEWS AND BREWS, WFMU LITERARY GUILD",
         "2026-08-25", "2026-08-27"),
        # Cross-month, which the same-month shorthand does not cover.
        ("FRI-MON, 8/30-9/2: SKINT WEEKEND", "2026-08-30", "2026-09-02"),
        # The site left the comma out once (Dec 4, 2026) and that weekend was empty.
        ("FRI-MON 8/28-31: SKINT WEEKEND", "2026-08-28", "2026-08-31"),
        # En dash rather than hyphen — publishers use both.
        ("TUES–THURS, 9/1–3: SOMETHING", "2026-09-01", "2026-09-03"),
    ])
    def test_reads_the_window(self, title, first, last):
        got = app._skint_title_range(title, PUBLISHED)
        assert got is not None, "did not parse: %r" % title
        assert got[0].isoformat() == first
        assert got[1].isoformat() == last

    def test_year_rolls_over_at_new_year(self):
        # Published 30 December, covering into January. Taking the publication
        # year for both ends would place the end 364 days before the start.
        published = datetime(2026, 12, 30, 12, 0)
        first, last = app._skint_title_range("FRI-MON, 12/30-1/2: SKINT WEEKEND", published)
        assert first.isoformat() == "2026-12-30"
        assert last.isoformat() == "2027-01-02"
        assert last > first

    @pytest.mark.parametrize("title,published,first,last", [
        # Posted the day before: January is next year's, not last January.
        ("FRI-SUN, 1/1-3: SKINT WEEKEND", "2026-12-31T17:00:00+00:00", "2027-01-01", "2027-01-03"),
        ("FRI-SUN, 1/1-3: SKINT WEEKEND", "2027-01-01T15:00:00+00:00", "2027-01-01", "2027-01-03"),
        ("THURS-SUN, 12/31-1/3: SKINT", "2026-12-30T17:00:00+00:00", "2026-12-31", "2027-01-03"),
        # 8pm on New Year's Eve here is already January in UTC.
        ("THURS-SUN, 12/31-1/3: SKINT", "2027-01-01T01:00:00+00:00", "2026-12-31", "2027-01-03"),
        ("MON-THURS, 12/28-31: SKINT", "2027-01-01T15:00:00+00:00", "2026-12-28", "2026-12-31"),
    ])
    def test_the_year_around_new_year(self, title, published, first, last):
        got = app._skint_title_range(title, datetime.fromisoformat(published))
        assert [d.isoformat() for d in got] == [first, last]

    @pytest.mark.parametrize("title", [
        "YOU'RE INVITED TO A SPECIAL LIVE TAPING",
        "ON SALE SUNDAY | FALL FOR DANCE FESTIVAL (SPONSORED)",
        "",
        "TUES-THURS, 13/1-3: IMPOSSIBLE MONTH",
        "TUES-THURS, 2/30-31: IMPOSSIBLE DAY",
    ])
    def test_returns_none_when_there_is_no_usable_window(self, title):
        assert app._skint_title_range(title, PUBLISHED) is None


def _feed(*items: str) -> str:
    return "<rss><channel>%s</channel></rss>" % "".join(items)


def _item(title: str, body: str, pub: str = "Thu, 03 Sep 2026 12:30:59 +0000",
          link: str = "https://www.theskint.com/post") -> str:
    return (
        "<item><title>{t}</title><link>{l}</link><pubDate>{p}</pubDate>"
        "<content:encoded><![CDATA[{b}]]></content:encoded></item>"
    ).format(t=title, l=link, p=pub, b=body)


ROUNDUP = "a real roundup with plenty of listings. " * 40


class TestPostSelection:
    def test_picks_the_post_whose_window_covers_the_date(self):
        xml = _feed(
            _item("TUES-THURS, 9/1-3: THIS ONE", ROUNDUP),
            _item("FRI-MON, 8/21-24: NOT THIS ONE", ROUNDUP),
        )
        posts = app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED)
        assert [p["title"] for p in posts] == ["TUES-THURS, 9/1-3: THIS ONE"]

    def test_drops_sponsored_posts(self):
        # These are single promoted events, not roundups, and dropping them by
        # title costs nothing where extracting them costs a model call.
        xml = _feed(_item("TUES-THURS, 9/1-3: REAL (SPONSORED)", ROUNDUP))
        assert app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED) == []

    def test_drops_posts_too_short_to_be_roundups(self):
        xml = _feed(_item("TUES-THURS, 9/1-3: TEASER", "just a sentence"))
        assert app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED) == []

    def test_drops_posts_with_no_parseable_window(self):
        xml = _feed(_item("A SPECIAL LIVE TAPING", ROUNDUP))
        assert app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED) == []

    def test_caps_how_many_posts_one_search_extracts(self, monkeypatch):
        monkeypatch.setattr(app, "SKINT_MAX_POSTS", 1)
        xml = _feed(
            _item("TUES-THURS, 9/1-3: ONE", ROUNDUP),
            _item("FRI-MON, 9/1-3: TWO", ROUNDUP),
        )
        assert len(app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED)) == 1

    def test_a_weekend_search_matches_a_weekend_roundup(self):
        xml = _feed(_item("FRI-MON, 9/4-7: SKINT WEEKEND", ROUNDUP))
        posts = app._skint_posts(
            xml, {"2026-09-04", "2026-09-05", "2026-09-06", "2026-09-07"},
            now=PUBLISHED)
        assert len(posts) == 1


class TestNormalization:
    POST = {"title": "TUES-THURS, 9/1-3: X", "url": "https://www.theskint.com/p",
            "first": datetime(2026, 9, 1).date(), "last": datetime(2026, 9, 3).date(),
            "links": ["https://barbesbrooklyn.com/event"]}

    def test_january_in_a_roundup_of_december_is_next_year(self):
        post = {**self.POST, "title": "THURS-SUN, 12/31-1/3: X", "text": "saturday 1/2: a show",
                "first": datetime(2026, 12, 31).date(), "last": datetime(2027, 1, 3).date()}
        ev = app._norm_skint_event({"title": "A show", "date": "2026-01-02"}, post)
        assert ev["_event_date"] == "2027-01-02"

    def test_builds_an_event_in_city_shape(self):
        ev = app._norm_skint_event({
            "title": "Free Jazz at Barbes",
            "date": "2026-09-03", "time": "7pm",
            "venue": "Barbes", "neighborhood": "Park Slope",
            "price": "free", "description": "A weekly jazz set.",
            "url": "https://barbesbrooklyn.com/event",
        }, self.POST)
        assert ev["title"] == "Free Jazz at Barbes"
        assert ev["_event_date"] == "2026-09-03"
        assert ev["is_free"] is True and ev["price"] == "Free"
        assert ev["venue"] == "Barbes"
        assert ev["source"] == "the skint"
        assert ev["url"] == "https://barbesbrooklyn.com/event"
        # Same keys as every other source, or the merge and sort break.
        #
        # `_nb_hint` is excluded because it is transient: the stamping step in
        # search_events_free pops it before anything downstream sees an event.
        # nyc-events carries one too, for community board numbers.
        reference = set(app._norm_eb_event({
            "name": "x", "start_date": {"local": "2026-09-03T19:00:00"},
        }))
        assert set(ev) - {"_nb_hint"} == reference

    def test_drops_an_event_with_no_date(self):
        # The whole reason the prompt allows a null date: a model that always
        # produces one is a model that sometimes invents one.
        assert app._norm_skint_event(
            {"title": "Something", "date": None}, self.POST) is None

    def test_drops_junk(self):
        for raw in [None, "a string", {}, {"title": ""}, {"title": "ab"}]:
            assert app._norm_skint_event(raw, self.POST) is None

    def test_falls_back_to_the_roundup_url(self):
        ev = app._norm_skint_event(
            {"title": "No Link Event", "date": "2026-09-03", "url": None}, self.POST)
        assert ev["url"] == "https://www.theskint.com/p"

    def test_a_priced_event_is_not_marked_free(self):
        ev = app._norm_skint_event(
            {"title": "Paid Show", "date": "2026-09-03", "price": "$15"}, self.POST)
        assert ev["is_free"] is False and ev["price"] == "$15"


class TestAgainstTheRealFeed:
    """The recorded feed, not hand-written XML.

    The invented titles above are the shapes I expected. These are the shapes
    the site actually publishes, which is the only version that counts — the
    same distinction that made the fixture suite worth building for the other
    ten sources.
    """

    @pytest.fixture
    def feed(self):
        import glob
        import gzip
        import json
        import os
        from tests import replay

        # `replay.FIXTURES`, not a relative path. A relative glob only resolves
        # when pytest is run from apps/city, and `scripts/check-all.sh` runs it
        # from the repo root — so these skipped silently in the one check that
        # exists to stop a broken suite being committed. The fixture was there
        # the whole time.
        paths = glob.glob(os.path.join(replay.FIXTURES, "skint", "*.json.gz"))
        if not paths:
            pytest.skip("no recorded skint fixture")
        with gzip.open(paths[0], "rt", encoding="utf-8") as fh:
            return json.load(fh)["body"]

    def test_every_roundup_in_the_feed_parses(self, feed):
        import re
        titles = re.findall(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>",
                            feed, re.DOTALL)
        roundups = [t for t in titles if re.match(r"^[A-Z]{3,4}S?\s*[-–]", t)]
        assert len(roundups) == 5, "recorded feed shape changed: %d roundups" % len(roundups)
        for title in roundups:
            assert app._skint_title_range(title, PUBLISHED) is not None, (
                "a real roundup title stopped parsing: %r" % title)

    def test_selects_only_the_post_covering_the_searched_day(self, feed):
        posts = app._skint_posts(feed, {"2026-09-03"}, now=PUBLISHED)
        assert len(posts) == 1
        assert posts[0]["title"].startswith("TUES-THURS, 9/1-3: MET OPERA HD FEST")

    def test_every_sponsored_post_is_dropped(self, feed):
        # Five of the ten items are sponsored one-offs. Extracting them would
        # cost a model call each to produce a single promoted event.
        posts = app._skint_posts(feed, {"2026-08-18", "2026-08-21", "2026-08-25",
                                        "2026-08-28", "2026-09-01", "2026-09-03"},
                                 now=PUBLISHED)
        assert all(not app._SKINT_SPONSORED.search(p["title"]) for p in posts)

    def test_the_selected_post_is_dense_enough_to_be_worth_a_call(self, feed):
        posts = app._skint_posts(feed, {"2026-09-03"}, now=PUBLISHED)
        assert len(posts[0]["text"]) > 8000, (
            "the roundup body shrank — check the feed still ships content:encoded")


class TestFetcherEndToEnd:
    """The whole fetcher, with the feed replayed and the model injected."""

    @pytest.fixture(autouse=True)
    def _providers(self, monkeypatch):
        monkeypatch.setenv("GROQ_API_KEY", "test-key")

    @pytest.fixture
    def replayed(self, monkeypatch):
        from tests import replay
        if "skint" not in replay.available():
            pytest.skip("no recorded skint fixture")
        return replay.install(monkeypatch, "skint")

    def test_extracts_and_normalizes(self, replayed, monkeypatch):
        from tests import replay
        captured = {}

        def fake_extract(prompt, _deadline=None):
            captured["prompt"] = prompt
            return [
                {"title": "Unicycle Festival", "date": "2026-09-03",
                 "time": "6pm", "venue": "Rockaway Beach", "price": "free",
                 "description": "Riders take the boardwalk."},
                {"title": "Met Opera HD", "date": "2026-09-03",
                 "price": "$15", "venue": "Lincoln Center"},
                {"title": "Undated Thing", "date": None},
            ]

        events = replay.run(app._fetch_skint("2026-09-03", False, extract=fake_extract))
        assert [e["title"] for e in events] == ["Unicycle Festival", "Met Opera HD"]
        assert events[0]["is_free"] is True
        assert events[1]["price"] == "$15"
        assert all(e["source"] == "the skint" for e in events)
        # The prompt must carry the post's real window, or the model has no
        # basis for resolving "saturday" and will invent one.
        assert "2026-09-01" in captured["prompt"] and "2026-09-03" in captured["prompt"]

    def test_a_malformed_model_answer_yields_no_events_not_an_error(self, replayed):
        from tests import replay
        for answer in ["not a list", {"nope": 1}, None]:
            events = replay.run(
                app._fetch_skint("2026-09-03", False, extract=lambda _p, _d=None: answer))  # noqa: B023 — called in this turn of the loop
            assert events == []

    def test_an_extraction_failure_is_contained(self, replayed):
        from tests import replay

        def boom(_prompt, _deadline=None):
            raise RuntimeError("every provider failed")

        assert replay.run(app._fetch_skint("2026-09-03", False, extract=boom)) == []

    def test_skips_entirely_when_no_provider_is_configured(self, monkeypatch):
        from tests import replay
        for name in ("GROQ_API_KEY", "GEMINI_API_KEY", "CEREBRAS_API_KEY",
                     "MISTRAL_API_KEY", "CLOUDFLARE_ACCOUNT_ID",
                     "CLOUDFLARE_AI_API_TOKEN", "OPENROUTER_API_KEY"):
            monkeypatch.delenv(name, raising=False)

        def fail(_prompt):
            raise AssertionError("must not reach the model")

        # No network either: the check comes before the request.
        assert replay.run(app._fetch_skint("2026-09-03", False, extract=fail)) == []


class TestNeighborhoodHint:
    """These events carry no address and no zip, so the hint is all they have.

    Every other source is placed downstream from an address or a postcode. The
    skint's are prose, and the only location they carry is whatever the model
    read out of the sentence — so without passing it along they would sit
    outside every neighborhood filter, which is one of the two filters the
    interface is built around.
    """

    POST = {"title": "TUES-THURS, 9/1-3: X", "url": "https://www.theskint.com/p",
            "first": datetime(2026, 9, 1).date(), "last": datetime(2026, 9, 3).date()}

    def test_a_named_neighborhood_becomes_a_key(self):
        ev = app._norm_skint_event({
            "title": "Jazz at Barbes", "date": "2026-09-03",
            "neighborhood": "Park Slope",
        }, self.POST)
        assert ev["_nb_hint"] == ["park-slope"]

    def test_case_and_spacing_do_not_matter(self):
        ev = app._norm_skint_event({
            "title": "A show", "date": "2026-09-03", "neighborhood": "greenpoint",
        }, self.POST)
        assert ev["_nb_hint"] == ["greenpoint"]

    def test_an_unrecognized_place_yields_no_hint_rather_than_a_guess(self):
        # A wrong neighborhood is worse than none: it puts the event under a
        # chip where someone looking for things nearby will find it and go.
        ev = app._norm_skint_event({
            "title": "A show", "date": "2026-09-03", "neighborhood": "Narnia",
        }, self.POST)
        assert ev["_nb_hint"] == []

    def test_no_neighborhood_at_all_is_fine(self):
        ev = app._norm_skint_event({"title": "A show", "date": "2026-09-03"}, self.POST)
        assert ev["_nb_hint"] == []

    def test_the_hint_does_not_survive_into_a_response(self):
        # _publish_events and the client both see the stamped event, and
        # `_nb_hint` is popped during stamping. This asserts the contract the
        # normalizer is holding up its end of.
        ev = app._norm_skint_event({
            "title": "A show", "date": "2026-09-03", "neighborhood": "Park Slope",
        }, self.POST)
        assert "_nb_hint" in ev, "the stamping step is what removes it"


class TestTheBodyIsText:
    """What reaches the model, and what does not.

    The first version of this source handed over `content:encoded` untouched,
    on the assumption that `_clean_description` stripped markup. It does not —
    it reformats ISO datetimes and nothing else. So the prompt was 22,000
    characters of which about half were tags, ending in the newsletter's
    donation link.
    """

    def test_tags_do_not_reach_the_prompt(self):
        xml = _feed(_item(
            "TUES-THURS, 9/1-3: X",
            "<p><b>Jazz</b> at <a href='http://x'>Barbes</a>, 7pm, free.</p>" + ROUNDUP))
        posts = app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED)
        assert posts and "<" not in posts[0]["text"]
        assert "Jazz at Barbes" in posts[0]["text"]

    def test_block_boundaries_become_breaks_not_nothing(self):
        # Without this two listings run together into one sentence and the
        # model reads them as a single event.
        xml = _feed(_item("TUES-THURS, 9/1-3: X",
                          "<p>First thing at seven.</p><p>Second thing at nine.</p>" + ROUNDUP))
        text = app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED)[0]["text"]
        assert "seven. Second" not in text
        assert "seven." in text and "Second thing" in text

    def test_entities_are_decoded(self):
        xml = _feed(_item("TUES-THURS, 9/1-3: X",
                          "<p>Cheese &amp; wine, 7&ndash;9pm</p>" + ROUNDUP))
        text = app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED)[0]["text"]
        assert "Cheese & wine" in text
        assert "&amp;" not in text

    def test_the_donation_footer_is_cut(self):
        # It reads to a model like one more listing, and an extracted "support
        # us" is a wasted row someone has to dismiss.
        xml = _feed(_item(
            "TUES-THURS, 9/1-3: X",
            ROUNDUP + "<p><b>support us</b></p><p>please consider supporting us "
                      "<a href='https://buymeacoffee.com/theskint'>here</a></p>"))
        text = app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED)[0]["text"]
        assert "buymeacoffee" not in text.lower()
        assert "support us" not in text.lower()

    def test_script_and_style_contents_go_entirely(self):
        xml = _feed(_item("TUES-THURS, 9/1-3: X",
                          "<style>.a{color:red}</style><script>var x=1;</script>" + ROUNDUP))
        text = app._skint_posts(xml, {"2026-09-03"}, now=PUBLISHED)[0]["text"]
        assert "color:red" not in text and "var x" not in text

    def test_the_real_feed_halves(self):
        # Measured: 22,225 characters of prompt became 11,758.
        import glob
        import gzip
        import json
        import os
        from tests import replay

        # `replay.FIXTURES`, not a relative path. A relative glob only resolves
        # when pytest is run from apps/city, and `scripts/check-all.sh` runs it
        # from the repo root — so these skipped silently in the one check that
        # exists to stop a broken suite being committed. The fixture was there
        # the whole time.
        paths = glob.glob(os.path.join(replay.FIXTURES, "skint", "*.json.gz"))
        if not paths:
            pytest.skip("no recorded skint fixture")
        with gzip.open(paths[0], "rt", encoding="utf-8") as fh:
            feed = json.load(fh)["body"]
        posts = app._skint_posts(feed, {"2026-09-03"}, now=PUBLISHED)
        prompt = app._skint_prompt(posts[0], {"2026-09-03"})
        assert "<" not in posts[0]["text"]
        assert len(prompt) < 14000, "prompt grew back: %d chars" % len(prompt)


class TestTheExtractorItself:
    """`_skint_extract` — the seam every other test in this file steps over.

    They all inject `extract`, which is right for pinning the parsing and the
    normalizing deterministically. But it meant nothing ever ran the one
    function that reaches the budget and the provider ladder, and that function
    called `corebudget.allow` — a method on the Budget class, not the module's
    entry point, which is `within_budget`.

    So every search since this source shipped raised AttributeError, the except
    in `_fetch_skint` turned it into "0 events", and the health endpoint dutifully
    reported a source that had never returned anything. Three days of it.

    The provider call is stubbed here; the budget is real, because the budget is
    the half that was wrong.
    """

    @pytest.fixture(autouse=True)
    def _a_provider_exists(self, monkeypatch):
        monkeypatch.setenv("GROQ_API_KEY", "test-key")

    def test_it_reaches_the_provider_and_returns_what_it_says(self, monkeypatch):
        seen = {}

        def fake_call(prompt, max_tokens, config, within_budget=None, feature="",
                      exclude=(), **kwargs):
            seen["max_tokens"] = max_tokens
            seen["budget_ok"] = within_budget("groq") if within_budget else None
            return "groq", [{"title": "Jazz at Barbes", "date": "2026-09-03"}]

        monkeypatch.setattr(app.corellm, "call_free_provider", fake_call)
        out = app._skint_extract("a prompt")

        assert out == [{"title": "Jazz at Barbes", "date": "2026-09-03"}]
        assert seen["max_tokens"] == app.SKINT_MAX_TOKENS
        # The budget callable has to actually work, not merely be passed.
        assert seen["budget_ok"] is True

    def test_the_budget_callable_is_the_module_entry_point(self, monkeypatch):
        # Named directly: `allow` is the method, `within_budget` is the
        # function, and reaching for the wrong one is what broke this.
        captured = {}

        def fake_call(prompt, max_tokens, config, within_budget=None, feature="",
                      exclude=(), **kwargs):
            captured["fn"] = within_budget
            return "groq", []

        monkeypatch.setattr(app.corellm, "call_free_provider", fake_call)
        app._skint_extract("a prompt")
        # Calling it must not raise, whatever it returns.
        assert isinstance(captured["fn"]("groq"), bool)

    def test_spending_is_charged_to_city(self, monkeypatch):
        # The floors in core/budget.py exist so a long roundup cannot starve
        # dining's Discoveries or kitchen's Make Something.
        charged = {}

        def fake_allow(key, feature=None, limit=None, shared=True):
            charged["feature"] = feature
            return True

        monkeypatch.setattr(app.corebudget, "within_budget", fake_allow)
        monkeypatch.setattr(
            app.corellm, "call_free_provider",
            lambda p, m, c, within_budget=None, feature="", exclude=(), **kw: (
                within_budget("groq"), []))
        app._skint_extract("a prompt")
        assert charged["feature"] == "city"

    def test_no_provider_configured_raises_rather_than_returning_nothing(
            self, monkeypatch):
        for name in ("GROQ_API_KEY", "GEMINI_API_KEY", "CEREBRAS_API_KEY",
                     "MISTRAL_API_KEY", "CLOUDFLARE_ACCOUNT_ID",
                     "CLOUDFLARE_AI_API_TOKEN", "OPENROUTER_API_KEY"):
            monkeypatch.delenv(name, raising=False)
        with pytest.raises(app.corellm.ProviderError):
            app._skint_extract("a prompt")


class TestTheModelCallDoesNotFreezeEverythingElse:
    """`call_free_provider` is synchronous, and this is a coroutine.

    Called directly it blocks the *event loop*, so every other source in the
    fan-out stops while this one works through its provider failover — six
    providers, two posts, a timeout apiece. It surfaced as a Cloudflare 524:
    the whole search ran past the 100-second origin timeout and the reader got
    an error page instead of a page of events.

    Latent from the day this source was written and invisible until it started
    succeeding. While it returned early for want of a configured provider there
    was nothing to block on — which is why the fix arrived only once the source
    began doing real work.
    """

    @pytest.fixture(autouse=True)
    def _providers(self, monkeypatch):
        monkeypatch.setenv("GROQ_API_KEY", "test-key")

    def test_other_work_continues_while_the_model_is_thinking(self, monkeypatch):
        import asyncio
        import time

        from tests import replay

        if "skint" not in replay.available():
            pytest.skip("no recorded skint fixture")
        replay.install(monkeypatch, "skint")

        def slow_blocking_extract(prompt, _deadline=None):
            time.sleep(0.30)           # stands in for a synchronous provider call
            return []

        ticks = []
        during = {}

        async def heartbeat():
            while not during:
                ticks.append(1)
                await asyncio.sleep(0.01)

        async def drive():
            beat = asyncio.ensure_future(heartbeat())
            await app._fetch_skint("2026-09-03", False, extract=slow_blocking_extract)
            # Counted here, not after awaiting the heartbeat.
            #
            # The first version of this test asserted on the total once
            # everything had finished, which is 30 either way — the heartbeat
            # simply catches up after the block clears. It passed against the
            # blocking call it was written to catch. What matters is how much
            # progress the loop made *while* the model call was in flight.
            during["ticks"] = len(ticks)
            await beat

        asyncio.run(drive())

        # 0.30s of model call against a 0.01s heartbeat: roughly 30 ticks if the
        # loop stayed free, and 1 if it did not.
        assert during["ticks"] >= 10, (
            "the event loop was blocked for the model call — only %d ticks got "
            "through while it ran" % during["ticks"])


class TestTheRoundupPrefersProvidersItCannotExhaust:
    """A roundup calls once per source. A provider capped at fifty *requests*
    a day is spent by lunchtime; a token cap of the same nominal generosity is
    not. Nothing a roundup sends is personal, so the request-capped ones are
    deferred rather than refused — last is not never."""

    def test_it_names_its_profile(self, monkeypatch):
        seen = {}

        def fake_call(prompt, max_tokens, config, within_budget=None, feature="",
                      exclude=(), **kwargs):
            seen["feature"] = feature
            return "groq", []

        monkeypatch.setattr(app.corellm, "call_free_provider", fake_call)
        # The guard above the call needs a key to get past; the other tests in
        # this file inherit one from the environment.
        monkeypatch.setenv("GROQ_API_KEY", "k")
        app._skint_extract("a prompt")

        assert seen["feature"] == "city"
        assert app.corellm.PROFILES["city"].last == app.corellm.REQUEST_CAPPED

    def test_the_profile_refuses_nothing(self):
        """Unlike career's. A listing roundup has nothing to be discreet
        about, and dropping a working provider to be tidy costs capacity for
        no benefit."""
        assert app.corellm.PROFILES["city"].exclude == frozenset()
