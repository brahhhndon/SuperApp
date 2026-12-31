"""Collapsing several listings of one event, by where and when it is.

Reported from the live app: one Labor Day party at MAMATACO had **eight**
cards on screen. All ten Eventbrite listings for it carried the same venue,
the same address, the same date and the same 8:00 PM start — the only thing
that differed was the title, which promoters vary on purpose.

Three separate faults let it through, and each is pinned below.

  1. `category` was part of the grouping key. It is a *guess* — `_guess_category`
     reads the title — so the ten listings came back as seven "Food" and three
     "Music" and formed two groups that could never see each other. Where and
     when are facts; what kind of thing it is, is an opinion.

  2. A group of more than six was passed through untouched, on the theory that
     it was a venue with several rooms rather than one event. The effect was
     exactly backwards: the worst duplication this app sees sailed past the
     guard *because* there was so much of it.

  3. The place was identified by venue *name*. Across sources the same building
     arrives as "Arlo Hotel Williamsburg" and "Rooftop at Arlo Williamsburg" —
     while the address is 96 Wythe both times.

Measured against the real feed for 2026-09-07: 60 cards before, 52 after, and
the MAMATACO group from 8 down to 1.
"""

from __future__ import annotations


import ranking


def ev(title, **over):
    base = {
        "title": title,
        "_event_date": "2026-09-07",
        "venue": "MAMATACO",
        "address": "880 Flushing Avenue, Brooklyn, NY 11206",
        "time": "8:00 PM – 4:00 AM",
        "category": "Food",
        "source": "Eventbrite",
        "url": "https://example.test/" + title.replace(" ", "-"),
    }
    base.update(over)
    return base


class TestWhereAnEventIs:
    def test_an_address_reduces_to_number_and_street(self):
        assert ranking._street_key("880 Flushing Avenue, Brooklyn, NY 11206") == "880 flushing"

    def test_the_same_street_written_two_ways_is_one_place(self):
        """The Azure Day Party case: Do NYC and Dice list the same rooftop."""
        assert (ranking._street_key("96 Wythe Ave, Brooklyn, NY")
                == ranking._street_key("96 Wythe Avenue, Brooklyn, NY 11249, United States"))

    def test_a_place_with_no_house_number_is_not_an_address(self):
        """"Prospect Park" identifies an area, not an address. Treating it as
        one would collapse every event in the park into a single card."""
        for vague in ("Prospect Park", "Eastern Parkway", "Brooklyn", ""):
            assert ranking._street_key(vague) == ""

    def test_it_falls_back_to_the_venue_name(self):
        assert ranking._place_key({"venue": "Elsewhere", "address": "Prospect Park"}) == "elsewhere"

    def test_a_hotel_is_not_part_of_a_venue_name(self):
        """"Arlo Hotel Williamsburg" and "Rooftop at Arlo Williamsburg" are the
        same building; "rooftop" was already noise and "hotel" was not."""
        assert (ranking._venue_key("Arlo Hotel Williamsburg")
                == ranking._venue_key("Rooftop at Arlo Williamsburg"))


class TestTheThreeFaults:
    def test_category_does_not_split_one_event(self):
        """Seven listings guessed as Food and three as Music are one party."""
        bill = [ev("Labor Day at Mama Taco %d" % i) for i in range(7)]
        bill += [ev("Last Lap Party %d" % i, category="Music") for i in range(3)]
        out = ranking._merge_same_bill(bill)
        assert len(out) == 1

    def test_a_group_larger_than_six_still_merges(self):
        """It used to be passed through whole, which is the one case that most
        needed collapsing."""
        out = ranking._merge_same_bill([ev("Listing %d" % i) for i in range(10)])
        assert len(out) == 1

    def test_two_sources_naming_one_venue_differently_merge(self):
        a = ev("Azure Day Party Labor Day", venue="Arlo Hotel Williamsburg",
               address="96 Wythe Ave, Brooklyn, NY", time="3:00 PM", source="Do NYC")
        b = ev("Azure Day Party September 7th", venue="Rooftop at Arlo Williamsburg",
               address="96 Wythe Avenue, Brooklyn, NY 11249, United States",
               time="3:00 PM - 10:00 PM", source="Dice.fm")
        assert len(ranking._merge_same_bill([a, b])) == 1


class TestWhatItStillKeepsApart:
    def test_a_different_start_time_is_a_different_event(self):
        early = ev("Matinee", time="3:00 PM")
        late = ev("Evening show", time="8:00 PM")
        assert len(ranking._merge_same_bill([early, late])) == 2

    def test_a_different_address_is_a_different_event(self):
        here = ev("One")
        there = ev("Two", address="599 Johnson Ave, Brooklyn, NY 11237", venue="Elsewhere")
        assert len(ranking._merge_same_bill([here, there])) == 2

    def test_a_different_date_is_a_different_event(self):
        assert len(ranking._merge_same_bill([ev("A"), ev("B", _event_date="2026-09-08")])) == 2

    def test_an_undated_reddit_post_is_never_grouped(self):
        """A subreddit is not a venue and "all day" is not a start time."""
        post = ev("Someone mentions a show", venue="r/brooklyn", time="", address="")
        out = ranking._merge_same_bill([post, ev("A real event")])
        assert len(out) == 2

    def test_an_event_with_no_place_at_all_passes_through(self):
        out = ranking._merge_same_bill([ev("Nowhere", venue="", address=""), ev("Somewhere")])
        assert len(out) == 2


class TestWhatTheMergedCardSays:
    def test_it_lists_the_other_titles(self):
        out = ranking._merge_same_bill([ev("Headline"), ev("Second"), ev("Third")])
        assert len(out) == 1
        assert set(out[0]["lineup"]) == {"Headline", "Second", "Third"} - {out[0]["title"]}

    def test_a_long_list_becomes_a_count(self):
        """Eleven near-identical promoter titles is a wall, not information."""
        out = ranking._merge_same_bill([ev("Listing %d" % i) for i in range(10)])
        lineup = out[0]["lineup"]
        assert len(lineup) == ranking._LINEUP_SHOWN + 1
        assert lineup[-1] == "and 5 more listings"

    def test_the_count_is_singular_when_it_should_be(self):
        out = ranking._merge_same_bill([ev("Listing %d" % i) for i in range(ranking._LINEUP_SHOWN + 2)])
        assert out[0]["lineup"][-1] == "and 1 more listing"

    def test_a_short_list_is_left_alone(self):
        out = ranking._merge_same_bill([ev("A"), ev("B")])
        assert out[0]["lineup"] == [t for t in ("A", "B") if t != out[0]["title"]]
        assert not any("more listing" in x for x in out[0]["lineup"])

    def test_the_surviving_card_keeps_the_richest_detail(self):
        thin = ev("Thin")
        rich = ev("Rich", description="A long description of the night", image_url="http://x/i.jpg")
        out = ranking._merge_same_bill([thin, rich])
        assert out[0]["description"] == "A long description of the night"
        assert out[0]["image_url"] == "http://x/i.jpg"


class TestItIsIdempotent:
    def test_merging_twice_changes_nothing(self):
        """`_dedupe_events` runs the whole chain, and a second pass over its
        output must be a no-op — otherwise a cached result and a fresh one
        disagree."""
        once = ranking._merge_same_bill([ev("Listing %d" % i) for i in range(10)])
        twice = ranking._merge_same_bill(list(once))
        assert len(twice) == 1
        assert twice[0]["title"] == once[0]["title"]
        assert twice[0].get("lineup") == once[0].get("lineup")


class TestOneTitleAtTwoPlaces:
    """Nov 15 review: the title pass keyed on title and date only, so "Open Mic
    Night" at two bars became one card with one bar's name and the other's
    address, time and pin."""

    def test_the_same_title_at_two_venues_stays_two_events(self):
        petes = ev("Open Mic Night", venue="Pete's Candy Store", address="", time="",
                   source="Do NYC", description="A long description of the night " * 5)
        freddys = ev("Open Mic Night", venue="Freddy's Bar",
                     address="627 5th Ave, Brooklyn, NY 11215", time="8:00 PM")
        got = ranking._dedupe_events([petes, freddys])
        assert len(got) == 2
        by_venue = {e["venue"]: e for e in got}
        assert by_venue["Pete's Candy Store"]["address"] == ""
        assert by_venue["Pete's Candy Store"]["time"] == ""

    def test_two_addresses_are_two_events(self):
        a = ev("Storytime", venue="Library", address="10 Grand Army Plaza, Brooklyn")
        b = ev("Storytime", venue="Library", address="280 Cadman Plaza W, Brooklyn")
        assert len(ranking._dedupe_events([a, b])) == 2

    def test_the_same_show_from_two_sources_still_merges(self):
        a = ev("Sammy Virji", venue="Elsewhere", address="", source="Dice.fm")
        b = ev("Sammy Virji", venue="Elsewhere Rooftop", address="599 Johnson Ave", source="RA")
        got = ranking._dedupe_events([a, b])
        assert len(got) == 1
        assert got[0]["address"] == "599 Johnson Ave"

    def test_a_listing_with_no_place_still_joins_the_one_with_a_place(self):
        a = ev("Sammy Virji", venue="", address="")
        b = ev("Sammy Virji", venue="Elsewhere", address="599 Johnson Ave")
        assert len(ranking._dedupe_events([a, b])) == 1
