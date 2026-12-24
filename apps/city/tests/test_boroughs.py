"""The borough registry, and whether it can actually place an address.

`ENABLED_BOROUGHS` was always meant to be a one-line change — the registry and
every fetcher are borough-generic, and the four boroughs besides Brooklyn were
fully configured for parks, Eventbrite, Dice, Meetup and Reddit. What they had
was `"neighborhoods": {}`.

That is not a cosmetic gap. `NEIGHBORHOODS` and `ZIP_NEIGHBORHOODS` are built
by flattening the enabled boroughs, and they are what the picker offers, what
the zip narrower reads and what the extraction prompt is told to choose from.
So turning Queens on gave you Queens events with nowhere to file them, and the
measured reason to turn it on is large: of 107 events starting on 2026-09-03,
Brooklyn had 7 and all five boroughs had 95.

These tests are about coverage rather than correctness of any one assignment.
Zips deliberately overlap — 11206 really is both Williamsburg and Bushwick —
and a zip belonging to two neighborhoods is right, while a zip belonging to
none means an event with a real address that cannot be placed.
"""

import asyncio
import os

import pytest

import city as app


ALL_FIVE = ["brooklyn", "manhattan", "queens", "bronx", "staten-island"]


def covered_zips(key):
    hoods = (app.BOROUGHS[key].get("neighborhoods") or {}).values()
    return {z for hood in hoods for z in (hood.get("zips") or [])}


class TestEveryBoroughCanPlaceAnAddress:
    @pytest.mark.parametrize("key", ALL_FIVE)
    def test_every_zip_belongs_to_a_neighborhood(self, key):
        """A zip in the borough's list but in no neighborhood is an address
        the app can read and still not file."""
        missing = sorted(set(app.BOROUGHS[key]["zips"]) - covered_zips(key))
        assert not missing, "{} has {} zip(s) no neighborhood claims: {}".format(
            key, len(missing), ", ".join(missing))

    @pytest.mark.parametrize("key", ALL_FIVE)
    def test_no_neighborhood_claims_a_zip_from_another_borough(self, key):
        """The likelier direction of a typo, and the one that mislabels an
        event rather than failing to label it."""
        stray = sorted(covered_zips(key) - set(app.BOROUGHS[key]["zips"]))
        assert not stray, "{} claims zip(s) that are not in it: {}".format(
            key, ", ".join(stray))

    @pytest.mark.parametrize("key", ALL_FIVE)
    def test_it_has_enough_neighborhoods_to_be_worth_enabling(self, key):
        """A borough with two neighborhoods files everything under one of
        them, which reads as a bug rather than as coarse data."""
        assert len(app.BOROUGHS[key].get("neighborhoods") or {}) >= 10

    @pytest.mark.parametrize("key", ALL_FIVE)
    def test_every_neighborhood_is_labeled_for_a_person_and_for_a_chip(self, key):
        for name, hood in (app.BOROUGHS[key].get("neighborhoods") or {}).items():
            assert hood.get("label"), "{}/{} has no label".format(key, name)
            assert hood.get("short"), "{}/{} has no short label".format(key, name)
            assert hood.get("zips"), "{}/{} has no zips".format(key, name)
            # The chip has to fit a phone.
            assert len(hood["short"]) <= 16, "{}/{} short label is too long".format(key, name)


class TestTurningThemOnIsStillOneLine:
    def test_the_flattened_views_grow_with_the_enabled_set(self):
        """`NEIGHBORHOODS` and `ZIP_NEIGHBORHOODS` are rebuilt from whatever is
        enabled, so nothing else has to be touched. Asserted against the
        registry rather than a number, which would only be a second place to
        keep in step."""
        expected = {
            key
            for borough in app.ENABLED_BOROUGHS
            for key in (app.BOROUGHS[borough].get("neighborhoods") or {})
        }
        assert set(app.NEIGHBORHOODS) == expected

    def test_a_neighborhood_key_is_never_claimed_by_two_boroughs(self):
        """The flattening is a plain dict, so a duplicate key would silently
        drop one borough's entry — and the one it drops depends on the order
        boroughs happen to be listed in."""
        seen = {}
        clashes = []
        for borough in ALL_FIVE:
            for key in (app.BOROUGHS[borough].get("neighborhoods") or {}):
                if key in seen:
                    clashes.append("{} in both {} and {}".format(key, seen[key], borough))
                seen[key] = borough
        assert not clashes, "; ".join(clashes)

    def test_an_unknown_name_in_the_variable_is_ignored_rather_than_fatal(self):
        assert "atlantis" not in app.BOROUGHS
        # The parse keeps only known keys and falls back to the enabled set,
        # so a typo costs that borough rather than the whole app.
        assert app.ENABLED_BOROUGHS
        assert all(b in app.BOROUGHS for b in app.ENABLED_BOROUGHS)

    def test_the_default_borough_is_one_that_is_enabled(self):
        assert app.DEFAULT_BOROUGH in app.ENABLED_BOROUGHS


class TestTwoBoroughs:
    """What went missing with Brooklyn and Manhattan both on (review, Dec 24, 2026)."""

    @pytest.fixture(autouse=True)
    def both(self, monkeypatch):
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", ["brooklyn", "manhattan"])

    @pytest.mark.parametrize("address,borough", [
        ("Times Square Tower, 7 Times Sq, New York", "manhattan"),
        ("New York, NY", "manhattan"),
        ("1 Grand Concourse, Bronx, New York", "bronx"),
        ("31-01 Broadway, Astoria, New York", "queens"),
        ("East New York", "brooklyn"),
        ("Hackney Wick, London", None),
    ])
    def test_new_york_is_manhattan_only_when_nothing_else_is_named(self, address, borough):
        assert app._borough_of(address) == borough

    def test_the_blog_cap_reads_an_outlet_from_each_borough(self):
        read = app._blog_outlets(["brooklyn", "manhattan"])[:3]
        assert [s.borough for s in read] == ["brooklyn", "manhattan", "brooklyn"]
        assert [s.key for s in app._blog_outlets(["brooklyn"], "greenpoint")] == [
            s.key for s in app.sources_registry.select(["brooklyn"], "greenpoint", exclude=(app.SKINT_REGISTRY_KEY,))]

    @staticmethod
    def _answer(monkeypatch, payload):
        class Response:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return payload

        async def get(*args, **kwargs):
            return Response()

        monkeypatch.setattr(app._http, "get", get)

    def test_luma_events_are_placed_by_their_address(self, monkeypatch):
        def entry(name, **geo):
            return {"event": {"name": name, "start_at": "2026-12-27T01:00:00Z", "geo_address_info": geo, "url": "x"}}

        self._answer(monkeypatch, {"entries": [
            entry("Zip", city="New York", full_address="7 Times Sq, New York, NY 10036, USA"),
            entry("City only", city="New York"),
            entry("Queens", city="New York", sublocality="Queens", full_address="1 Main St, New York, NY 11101"),
            entry("Elsewhere", city="Jersey City", full_address="1 Main St, Jersey City, NJ 07302"),
        ]})
        got = [e["title"] for e in asyncio.run(app._fetch_luma("2026-12-26"))]
        assert got == ["Zip", "City only"]

    def test_city_permits_drop_closures_and_share_the_list(self, monkeypatch):
        def row(name, borough, hour=10):
            return {"event_name": name, "event_type": "Special Event", "event_borough": borough,
                    "start_date_time": "2026-12-26T{:02d}:00:00.000".format(hour)}

        self._answer(monkeypatch, [row(n, "Brooklyn") for n in (
            "closed", "Construction", "Cherry Lawn Closure", "2026 No Amplified Sound")]
            + [row("A walk {}".format(i), "Brooklyn") for i in range(20)]
            + [row("Zoo late", "Manhattan", 18), row("Zoo early", "Manhattan", 9)])
        got = [e["title"] for e in asyncio.run(app._fetch_nyc_parks("2026-12-26"))]
        assert len(got) == app.NYC_EVENTS_CAP_SHARED + 2
        assert got.index("Zoo early") < got.index("Zoo late")
        assert not [t for t in got if "losure" in t or t in ("closed", "Construction")]

    def test_new_years_eve_fits_under_dices_cap(self, monkeypatch):
        urls = ["https://dice.fm/event/x{}-31st-dec-venue-brooklyn-new-york-tickets".format(i) for i in range(69)]
        asked = []

        async def sitemap(headers):
            return urls

        async def page(url, headers, valid):
            asked.append(url)

        monkeypatch.setattr(app, "_dice_event_urls", sitemap)
        monkeypatch.setattr(app, "_dice_parse_event", page)
        asyncio.run(app._fetch_dice("2026-12-31"))
        assert asked == urls
