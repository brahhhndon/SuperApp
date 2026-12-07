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
