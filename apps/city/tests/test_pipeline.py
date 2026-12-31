"""Characterization tests for city's post-fetch pipeline.

**This is a Phase 3 entry requirement, and it is only half of it.** The other
half — recorded HTTP fixtures for the ten scrapers — still does not exist. What
is covered here is everything that happens *after* the fetch: scoring, sorting,
deduplication, the two merge passes, categorization and date handling. All pure
functions, no network, and collectively the part of the rewrite most likely to
break in a way nobody notices until a Saturday.

Characterization, not specification: these record what the code does today so
the rewrite can be checked against it. Where today's behavior looks like a bug
it is written down as-is and flagged, because the point is to preserve
behavior through the port and change it deliberately afterwards.

The numbers here are load-bearing and were tuned against real data — see
POPULARITY_WEIGHT's own comment, which reports measured top-20 composition at
four different weights.
"""

from __future__ import annotations

import pytest

import city as app
import event_facts
import ranking


def ev(**kw):
    """An event with the fields the pipeline actually reads."""
    base = {
        "title": "A Show",
        "venue": "",
        "address": "",
        "time": "",
        "description": "",
        "url": "",
        "image_url": "",
        "price": "Unknown",
        "source": "test",
        "_event_date": "2026-09-05",
    }
    base.update(kw)
    return base


# ── Completeness ─────────────────────────────────────────────────────────────


class TestCompletenessScore:
    def test_an_empty_event_scores_zero(self):
        assert ranking._completeness_score(ev()) == 0

    def test_an_image_is_worth_the_most(self):
        """A photo is the single biggest driver of whether a card reads well."""
        assert ranking._completeness_score(ev(image_url="x")) == 4
        assert ranking._completeness_score(ev(url="x")) == 3
        assert ranking._completeness_score(ev(venue="x")) == 2
        assert ranking._completeness_score(ev(time="8 PM")) == 1

    def test_a_long_description_beats_a_short_one(self):
        assert ranking._completeness_score(ev(description="short")) == 1
        assert ranking._completeness_score(ev(description="x" * 61)) == 2

    def test_a_sixty_character_description_is_still_short(self):
        """The boundary is > 60, not >= 60."""
        assert ranking._completeness_score(ev(description="x" * 60)) == 1

    def test_unknown_price_scores_nothing(self):
        assert ranking._completeness_score(ev(price="Unknown")) == 0
        assert ranking._completeness_score(ev(price="$20")) == 1

    def test_a_fully_populated_event_tops_out_at_fourteen(self):
        """POPULARITY_WEIGHT is documented as being in these units, so this
        ceiling is what the weight is calibrated against."""
        full = ev(
            image_url="x", url="x", venue="x", time="8 PM",
            description="x" * 61, price="$20", address="x",
        )
        assert ranking._completeness_score(full) == 14


# ── Time ─────────────────────────────────────────────────────────────────────


class TestStartMinutes:
    @pytest.mark.parametrize(
        "time_str,expected",
        [("12:00 AM", 0), ("9:30 AM", 570), ("12:00 PM", 720), ("8 PM", 1200), ("11:45 PM", 1425)],
    )
    def test_parses_a_clock_time(self, time_str, expected):
        assert ranking._start_minutes(ev(time=time_str)) == expected

    def test_an_undated_event_sorts_to_the_end_of_its_tier(self):
        assert ranking._start_minutes(ev(time="")) == 24 * 60 + 1
        assert ranking._start_minutes(ev(time="All Day")) == 24 * 60 + 1

    @pytest.mark.parametrize(
        "time_str,expected",
        [("08:00", 480), ("20:00", 1200), ("00:30", 30), ("23:59", 1439),
         ("20:00 \u2013 22:00", 1200)],
    )
    def test_parses_a_24_hour_clock_too(self, time_str, expected):
        # NYC Parks writes its feed this way. Without this every Parks event
        # returned the undated sentinel, so they all tied and any chronological
        # sort over them silently did nothing — which is exactly what happened
        # to the first version of the per-borough cap.
        assert ranking._start_minutes(ev(time=time_str)) == expected

    @pytest.mark.parametrize(
        "time_str,expected",
        [("Dec 12 - 8pm", (1200, None)), ("December 12 \u2013 8:00 PM", (1200, None)),
         ("Fri, Dec. 12 to 8pm", (1200, None)), ("Sept 7 - 8pm", (1200, None)), ("12/12 - 8pm", (1200, None)),
         ("2026-12-12 - 8pm", (1200, None)), ("2026-12-12 8-10pm", (1200, 1320)), ("8 - 10pm", (1200, 1320)),
         ("Dec 12 - 8-10pm", (1200, 1320)), ("Dec 12 - 8pm-10pm", (1200, 1320)), ("Dec 12, 7-9pm", (1140, 1260))],
    )
    def test_the_day_of_a_date_is_not_the_start_of_a_span(self, time_str, expected):
        # "Dec 12 - 8pm" read as noon to 8pm (review, Dec 28 2026).
        assert event_facts._clock_span(time_str) == expected

    @pytest.mark.parametrize("time_str", ["September 11", "1 of 24", "99:99", "24:00"])
    def test_does_not_read_a_time_out_of_arbitrary_digits(self, time_str):
        # The 24-hour branch is anchored at the start and range-checked, so a
        # date or a count cannot be mistaken for a clock.
        assert ranking._start_minutes(ev(time=time_str)) == 24 * 60 + 1


class TestClassifyTime:
    @pytest.mark.parametrize(
        "time_str,bucket",
        [
            ("9:00 AM", "Morning"),
            ("12:00 PM", "Morning"),
            ("1:59 PM", "Morning"),
            ("2:00 PM", "Afternoon"),
            ("4:59 PM", "Afternoon"),
            ("5:00 PM", "Evening"),
            ("11:00 PM", "Evening"),
            ("12:00 AM", "Morning"),
            ("", "All Day"),
            ("doors at dusk", "All Day"),
        ],
    )
    def test_buckets(self, time_str, bucket):
        assert event_facts._classify_time(time_str) == bucket

    def test_noon_to_two_reads_as_morning(self):
        """Recorded, not endorsed: the Morning cutoff is 14:00, so a 1 PM event
        is filed under Morning. Preserve through the port; change deliberately
        afterwards if it bothers you."""
        assert event_facts._classify_time("1:00 PM") == "Morning"


class TestExtractDate:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("2026-09-05T20:00:00", "2026-09-05"),
            ("2026-09-05T20:00:00Z", "2026-09-05"),
            ("2026-09-05", "2026-09-05"),
            ("", ""),
            (None, ""),
            ("next Saturday", ""),
            ("not a date at all", ""),
        ],
    )
    def test_parses_or_gives_up_quietly(self, raw, expected):
        """An unparseable date must return "" rather than raising — one bad row
        from one source cannot be allowed to take down a whole search."""
        assert app._extract_date(raw) == expected


# ── Popularity ───────────────────────────────────────────────────────────────


class TestPopularity:
    def test_no_signal_sits_in_the_middle(self):
        """Zero would collapse ranking into "which platform reports RSVPs" —
        only three of twelve sources publish attendance at all."""
        events = [ev(), ev()]
        ranking._apply_popularity(events)
        assert [e["_pop_score"] for e in events] == [0.5, 0.5]

    def test_a_lone_datapoint_is_mildly_favored(self):
        events = [ev(_popularity=100, source="ra")]
        ranking._apply_popularity(events)
        assert events[0]["_pop_score"] == 0.75

    def test_events_are_ranked_within_their_own_source(self):
        """Raw counts are not comparable across sources: RA reports thousands,
        Luma reports tens, and Do NYC's counts reflect its userbase rather than
        the event — J. Cole at Barclays shows 67 while a jazz brunch shows 676."""
        events = [
            ev(source="ra", _popularity=5000),
            ev(source="ra", _popularity=100),
            ev(source="luma", _popularity=40),
            ev(source="luma", _popularity=5),
        ]
        ranking._apply_popularity(events)
        assert events[0]["_pop_score"] == 1.0   # top of RA
        assert events[1]["_pop_score"] == 0.0   # bottom of RA
        assert events[2]["_pop_score"] == 1.0   # top of Luma, despite 40 < 100
        assert events[3]["_pop_score"] == 0.0

    def test_zero_and_negative_counts_are_treated_as_no_signal(self):
        events = [ev(source="ra", _popularity=0), ev(source="ra", _popularity=-1)]
        ranking._apply_popularity(events)
        assert [e["_pop_score"] for e in events] == [0.5, 0.5]

    def test_a_non_integer_count_is_no_signal(self):
        events = [ev(source="ra", _popularity="lots")]
        ranking._apply_popularity(events)
        assert events[0]["_pop_score"] == 0.5


class TestSortKey:
    def test_richer_listings_lead(self):
        rich = ev(image_url="x", url="x", venue="v", time="8 PM", _pop_score=0.5)
        thin = ev(_pop_score=0.5)
        assert sorted([thin, rich], key=ranking._sort_key)[0] is rich

    def test_events_scoring_alike_stay_chronological(self):
        """Scores are bucketed to one decimal so near-identical ranks don't
        shuffle the running order."""
        late = ev(time="10 PM", _pop_score=0.5)
        early = ev(time="6 PM", _pop_score=0.5)
        assert sorted([late, early], key=ranking._sort_key)[0] is early

    def test_popularity_can_outrank_completeness(self):
        """That is what POPULARITY_WEIGHT is for; at the default of 4 a
        top-percentile event gains the equivalent of two points of detail."""
        popular_thin = ev(_pop_score=1.0)
        unpopular_rich = ev(time="8 PM", _pop_score=0.0)
        order = sorted([unpopular_rich, popular_thin], key=ranking._sort_key)
        assert order[0] is popular_thin


# ── Title normalization and dedupe ───────────────────────────────────────────


class TestTitleKey:
    def test_venue_suffixes_are_dropped(self):
        assert ranking._title_key("Metric @ Brooklyn Paramount") == "metric"
        assert ranking._title_key("Metric | Brooklyn Paramount") == "metric"

    def test_ticketing_noise_is_stripped(self):
        assert ranking._title_key("Tickets: Metric Live") == "metric"
        assert ranking._title_key("Sold Out: Metric") == "metric"

    def test_an_age_restriction_leaves_its_digits_behind(self):
        """Recorded, and it is a real quirk. `_TITLE_NOISE` lists `21\+` inside a
        `\b(...)\b` wrapper, and `\b` cannot match after a `+` at the end of a
        string — so the `+` is stripped by the later punctuation pass and the
        bare "21" survives into the key.

        The consequence: "Metric 21+" and "Metric" do not dedupe against each
        other. Preserve this through the Phase 3 rewrite so the port is provably
        faithful, then fix it deliberately as its own change.
        """
        assert ranking._title_key("Metric 21+") == "metric 21"
        assert ranking._title_key("Metric (18+)") == "metric 18"
        assert ranking._title_key("Metric 21+") != ranking._title_key("Metric")

    def test_html_entities_are_decoded(self):
        assert ranking._title_key("Rock &amp; Roll") == "rock roll"

    def test_case_and_punctuation_do_not_matter(self):
        assert ranking._title_key("THE METRIC!!!") == ranking._title_key("metric")


class TestDedupe:
    def test_the_same_show_from_two_sources_collapses(self):
        events = [
            ev(title="Metric @ Brooklyn Paramount", source="songkick"),
            ev(title="Metric", source="donyc", image_url="x"),
        ]
        assert len(ranking._dedupe_events(events)) == 1

    def test_the_richer_record_survives(self):
        thin = ev(title="Metric", source="a")
        rich = ev(title="Metric", source="b", image_url="x", url="u", venue="v")
        assert ranking._dedupe_events([thin, rich])[0]["source"] == "b"

    def test_the_survivor_is_topped_up_from_the_one_it_displaced(self):
        """Keeping the richer record but discarding the other's unique fields
        would lose real detail."""
        rich = ev(title="Metric", image_url="x", url="u", venue="v")
        thin = ev(title="Metric", time="8 PM", address="123 Main St")
        merged = ranking._dedupe_events([rich, thin])[0]
        assert merged["time"] == "8 PM"
        assert merged["address"] == "123 Main St"

    def test_a_longer_description_wins_even_from_the_loser(self):
        rich = ev(title="Metric", image_url="x", url="u", description="short")
        thin = ev(title="Metric", description="a much longer description " * 3)
        assert "much longer" in ranking._dedupe_events([rich, thin])[0]["description"]

    def test_a_known_price_beats_unknown(self):
        rich = ev(title="Metric", image_url="x", url="u", price="Unknown")
        thin = ev(title="Metric", price="$25", is_free=False)
        assert ranking._dedupe_events([rich, thin])[0]["price"] == "$25"

    def test_sold_out_is_sticky(self):
        """If either source says sold out, it is sold out — a stale "available"
        is the more harmful error."""
        rich = ev(title="Metric", image_url="x", url="u")
        thin = ev(title="Metric", tickets_sold_out=True)
        assert ranking._dedupe_events([rich, thin])[0]["tickets_sold_out"] is True

    def test_the_same_title_on_different_dates_is_two_events(self):
        """A weekend residency is not a duplicate."""
        events = [
            ev(title="Metric", _event_date="2026-09-05"),
            ev(title="Metric", _event_date="2026-09-06"),
        ]
        assert len(ranking._dedupe_events(events)) == 2

    def test_input_order_is_preserved(self):
        events = [ev(title="First"), ev(title="Second"), ev(title="Third")]
        assert [e["title"] for e in ranking._dedupe_events(events)] == ["First", "Second", "Third"]

    def test_a_title_that_normalizes_to_nothing_falls_back_to_the_raw_title(self):
        """"The Live Tour" is entirely noise words. Without the fallback every
        such event would collide into one."""
        events = [ev(title="The Live Tour"), ev(title="Free Tickets")]
        assert len(ranking._dedupe_events(events)) == 2


class TestTitlePrefixMerge:
    def test_a_longer_worded_title_absorbs_the_terse_one(self):
        events = [
            ev(title="Sammy Virji", venue="Brooklyn Mirage", image_url="x"),
            ev(title="Sammy Virji North America Tour 2026", venue="Brooklyn Mirage"),
        ]
        assert len(ranking._dedupe_events(events)) == 1

    def test_venues_must_corroborate_before_collapsing(self):
        """Deliberately conservative — two different shows can share a prefix."""
        events = [
            ev(title="Sammy Virji", venue="Brooklyn Mirage"),
            ev(title="Sammy Virji North America Tour 2026", venue="Elsewhere Rooftop"),
        ]
        assert len(ranking._dedupe_events(events)) == 2

    def test_a_missing_venue_does_not_block_the_merge(self):
        """`if ta and tb` — corroboration is required only when both sides have
        a venue to corroborate with."""
        events = [
            ev(title="Sammy Virji", venue=""),
            ev(title="Sammy Virji North America Tour 2026", venue="Brooklyn Mirage"),
        ]
        assert len(ranking._dedupe_events(events)) == 1

    def test_short_titles_are_left_alone(self):
        """Under ten characters the prefix rule is too eager to be safe."""
        events = [ev(title="Jazz", venue="X"), ev(title="Jazz Night At The Club", venue="X")]
        assert len(ranking._dedupe_events(events)) == 2

    def test_different_dates_are_never_prefix_merged(self):
        events = [
            ev(title="Sammy Virji", venue="Mirage", _event_date="2026-09-05"),
            ev(title="Sammy Virji North America Tour", venue="Mirage", _event_date="2026-09-06"),
        ]
        assert len(ranking._dedupe_events(events)) == 2


class TestVenueTokens:
    def test_short_words_are_ignored(self):
        """"The" and "at" corroborate nothing."""
        assert ranking._venue_tokens("The Bar at Elsewhere") == {"elsewhere"}

    def test_empty_venue_is_an_empty_set(self):
        assert ranking._venue_tokens("") == set()
        assert ranking._venue_tokens(None) == set()


# ── Counts and medians ───────────────────────────────────────────────────────


class TestNumbers:
    @pytest.mark.parametrize(
        "value,expected",
        [(5, 5), ("5", 5), ("1,234", 1234), ("5.9", 5), ("", 0), (None, 0), ("many", 0)],
    )
    def test_as_count_never_raises(self, value, expected):
        """Sources hand over attendance as ints, comma-formatted strings, and
        occasionally prose. None of it may raise."""
        assert ranking._as_count(value) == expected

    def test_a_negative_count_clamps_to_zero(self):
        """"Non-negative integer from whatever a source hands over" — a negative
        attendance is a source bug, and zero reads downstream as "no signal"
        rather than as the worst-ranked event."""
        assert ranking._as_count(-3) == 0

    def test_median_of_an_odd_list(self):
        assert app._median([3, 1, 2]) == 2

    def test_median_of_an_even_list_averages_the_middle(self):
        assert app._median([1, 2, 3, 4]) == 2.5

    def test_median_of_nothing_is_zero(self):
        assert app._median([]) == 0


class TestDescriptionsAreShowable:
    """No markup reaches a card.

    Measured against a live Brooklyn day before the fix: 15 of 116 events
    carried tags into their description — 13 from Resident Advisor, whose feed
    uses custom `<artist id="…">` elements, and 2 from NYC Parks. They rendered
    on screen as a literal "<p>Volunteer with NYC Parks for Trees Count!".

    `_clean_description` humanised timestamps and nothing else, and every
    caller passed it source HTML believing otherwise. I made the same
    assumption again writing the skint fetcher, which is what makes it worth a
    test rather than a fix.
    """

    @pytest.mark.parametrize("raw,expected_absent", [
        ("<p>Volunteer with NYC Parks for Trees Count!</p>", "<p>"),
        ('OFFICE HOURS at Qncc. <artist id="114785">Mayon</artist>', "<artist"),
        ("<div><span>Nested</span> markup</div>", "<div"),
        ("Trailing <br/>", "<br"),
    ])
    def test_tags_are_removed(self, raw, expected_absent):
        assert expected_absent not in app._clean_description(raw)

    def test_the_words_survive(self):
        out = app._clean_description('<p>Volunteer with <b>NYC Parks</b> for Trees Count!</p>')
        assert "Volunteer with" in out and "NYC Parks" in out and "Trees Count" in out

    def test_entities_are_decoded(self):
        assert "&amp;" not in app._clean_description("<p>Cheese &amp; wine</p>")

    def test_timestamps_are_still_humanised(self):
        # The half it always did. Both halves now, which is the point.
        out = app._clean_description("Doors 2026-09-03T19:30:00")
        assert "2026-09-03T19:30:00" not in out

    def test_empty_stays_empty(self):
        assert app._clean_description("") == ""
        assert app._clean_description(None) is None


class TestEveryFetcherGetsCleanedCentrally:
    """The stamping pass cleans descriptions, so a fetcher cannot forget.

    Seven sources build a description and only some passed it through the
    cleaner, which is why a live day carried markup into 15 of 116 cards. The
    per-fetcher fix would have needed every future source to remember; this one
    does not.
    """

    def test_showable_removes_markup(self):
        assert app._showable("<p>Hello <b>there</b></p>") == "Hello there"

    def test_showable_removes_a_tag_cut_in_half_by_truncation(self):
        # Sources truncate to 200 characters before this runs, so a tag can
        # arrive with no closing bracket — which the tag pattern cannot match
        # and would leave on screen as a fragment.
        assert app._showable("Doors at <sp") == "Doors at"

    def test_showable_handles_resident_advisors_own_elements(self):
        assert app._showable('<artist id="1">Mayon</artist> plays') == "Mayon plays"

    def test_showable_is_total(self):
        assert app._showable(None) == ""
        assert app._showable("") == ""
        assert app._showable(123) == "123"

    def test_showable_caps_the_length(self):
        assert len(app._showable("x" * 500)) == 200
