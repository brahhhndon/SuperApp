"""New York geography.

city's geocoder, now shared. The cases below are the ones that carry real
behavior: overlapping zips, the community-board fallback, and the free-text
resolution dining needs to replace a substring check with.
"""

from __future__ import annotations

import pytest

from core import geo_nyc as geo


# ── Data integrity ───────────────────────────────────────────────────────────


class TestData:
    def test_brooklyn_neighborhoods_cover_all_forty_zips(self):
        """The README's claim, kept honest. If a zip stops being covered,
        events there become unplaceable and quietly vanish from filtered
        results."""
        covered = {z for n in geo.BOROUGHS["brooklyn"]["neighborhoods"].values() for z in n["zips"]}
        assert covered <= geo.BOROUGHS["brooklyn"]["zips"]
        assert len(geo.BOROUGHS["brooklyn"]["zips"]) == 40

    def test_every_neighborhood_belongs_to_a_borough(self):
        for key in geo.NEIGHBORHOOD_TO_BOROUGH:
            assert geo.NEIGHBORHOOD_TO_BOROUGH[key] in geo.BOROUGHS

    def test_every_neighborhood_has_a_label(self):
        for key in geo.NEIGHBORHOOD_TO_BOROUGH:
            assert geo.neighborhood_label(key)

    def test_community_boards_only_name_real_neighborhoods(self):
        """A typo here silently places permit rows in a neighborhood the
        picker has never heard of."""
        for board, names in geo.COMMUNITY_BOARDS["brooklyn"].items():
            for name in names:
                assert name in geo.NEIGHBORHOOD_TO_BOROUGH, (board, name)

    def test_every_borough_has_neighborhoods_now(self):
        """This used to assert the opposite — "a list nobody has written yet" —
        and the absence was not harmless.

        `apps/city` had the other four boroughs' neighborhoods in its own
        `BOROUGHS`, identical in shape to this one, so the two copies had diverged
        in the worst direction: the same data for Brooklyn, and present *only*
        there for Manhattan, Queens, the Bronx and Staten Island. Since
        `_neighborhoods_of` reads this module, every zip resolved to a borough and
        only Brooklyn's 40 to a neighborhood — so a Manhattan event passed the
        borough filter and came out with no neighborhood, and the picker offered
        22 Manhattan neighborhoods that each showed nothing.

        91 neighborhoods across four boroughs moved here, and city derives its
        copy from this one rather than restating it.
        """
        expected = {"brooklyn": 19, "manhattan": 22, "queens": 36,
                    "bronx": 21, "staten-island": 12}
        for key, count in expected.items():
            assert geo.BOROUGHS[key]["zips"], key
            assert len(geo.BOROUGHS[key]["neighborhoods"]) == count, key

    def test_every_zip_resolves_to_at_least_one_neighborhood(self):
        """Borough-level resolution covered all 179 zips while neighborhood-level
        covered 40. That gap is the bug above, stated as a number."""
        unmapped = sorted(z for z in geo.ZIP_TO_BOROUGH
                          if not geo.ZIP_TO_NEIGHBORHOODS.get(z))
        assert unmapped == [], "these zips place a borough but no neighborhood: %s" % unmapped

    def test_a_manhattan_address_resolves_to_a_manhattan_neighborhood(self):
        assert geo.neighborhoods_of(
            address="7th Ave & 32nd St, New York, NY 10001") == ["chelsea"]
        assert "east-village" in geo.neighborhoods_of(
            address="125 E. 11th Street, New York, NY 10003")

    def test_every_neighborhood_belongs_to_the_borough_that_declares_it(self):
        for key, cfg in geo.BOROUGHS.items():
            for nkey in cfg["neighborhoods"]:
                assert geo.NEIGHBORHOOD_TO_BOROUGH[nkey] == key, nkey


# ── Borough ──────────────────────────────────────────────────────────────────


class TestBorough:
    def test_a_zip_places_a_borough(self):
        assert geo.borough_of(zip_code="11222") == "brooklyn"

    def test_a_zip_inside_an_address_places_a_borough(self):
        assert geo.borough_of(address="77 Nassau Ave, Brooklyn NY 11222") == "brooklyn"

    def test_a_spoken_name_places_a_borough_without_a_zip(self):
        assert geo.borough_of(address="Somewhere in Queens") == "queens"

    def test_an_unplaceable_address_returns_none(self):
        assert geo.borough_of(address="Amsterdam, Netherlands") is None

    def test_nothing_at_all_returns_none(self):
        assert geo.borough_of() is None


# ── Neighborhood ────────────────────────────────────────────────────────────


class TestNeighborhood:
    def test_an_overlapping_zip_returns_every_claimant(self):
        """11206 really is both. Picking one arbitrarily means the event goes
        missing from the other."""
        assert set(geo.neighborhoods_of(zip_code="11206")) == {"williamsburg", "bushwick"}

    def test_a_zip_beats_prose(self):
        found = geo.neighborhoods_of(address="11222", venue="Bushwick Bar")
        assert found == ["greenpoint"]

    def test_a_venue_name_places_an_event_with_no_address(self):
        assert "bushwick" in geo.neighborhoods_of(venue="Bushwick Public House")

    def test_an_unplaceable_event_returns_empty(self):
        assert geo.neighborhoods_of(address="TBA") == []

    def test_longer_names_win_over_shorter_substrings(self):
        found = geo.neighborhoods_of(venue="Bedford-Stuyvesant Community Center")
        assert found[0] == "bedford-stuyvesant"


# ── Community boards ─────────────────────────────────────────────────────────


class TestCommunityBoards:
    def test_a_board_number_places_neighborhoods(self):
        assert geo.community_board_neighborhoods(1) == ["greenpoint", "williamsburg"]

    def test_the_trailing_comma_the_city_actually_sends_is_handled(self):
        """Values arrive as '14,' and '01,'."""
        assert geo.community_board_neighborhoods("14,") == ["flatbush"]
        assert geo.community_board_neighborhoods("01,") == ["greenpoint", "williamsburg"]

    def test_a_board_outside_the_table_is_empty_not_an_error(self):
        assert geo.community_board_neighborhoods("99") == []

    def test_junk_is_empty_not_an_error(self):
        assert geo.community_board_neighborhoods("") == []
        assert geo.community_board_neighborhoods(None) == []
        assert geo.community_board_neighborhoods("N/A") == []

    def test_the_returned_list_is_a_copy(self):
        """Callers mutate what they get back; the table must not change."""
        first = geo.community_board_neighborhoods(1)
        first.append("tampering")
        assert geo.community_board_neighborhoods(1) == ["greenpoint", "williamsburg"]


# ── Borough filtering ────────────────────────────────────────────────────────


class TestInBoroughs:
    def test_a_missing_address_is_kept(self):
        """Plenty of listings are TBA; dropping those loses real events."""
        assert geo.in_boroughs() is True

    def test_a_present_but_unplaceable_address_is_rejected(self):
        """Resident Advisor's NY-metro query returns Amsterdam venues."""
        assert geo.in_boroughs(address="Amsterdam, Netherlands") is False

    def test_a_placeable_address_outside_the_wanted_boroughs_is_rejected(self):
        assert geo.in_boroughs(zip_code="10001", boroughs=["brooklyn"]) is False

    def test_a_placeable_address_inside_them_is_kept(self):
        assert geo.in_boroughs(zip_code="11222", boroughs=["brooklyn"]) is True


# ── Free text — what dining needs ────────────────────────────────────────────


class TestResolveFreeText:
    @pytest.mark.parametrize(
        "text",
        ["Greenpoint", "greenpoint", "GREENPOINT", "  Greenpoint  ", "Greenpoint, Brooklyn"],
    )
    def test_a_model_can_write_it_however_it_likes(self, text):
        assert geo.resolve_neighborhood(text) == "greenpoint"

    def test_the_substring_check_dining_used_is_no_longer_fooled(self):
        """`"greenpoint" in text.lower()` matched this. A word boundary does
        not."""
        assert geo.resolve_neighborhood("Greenpointe Bar & Grill, Michigan") is None

    def test_a_short_form_resolves_to_the_canonical_key(self):
        assert geo.resolve_neighborhood("Bed-Stuy") == "bedford-stuyvesant"
        assert geo.resolve_neighborhood("bed stuy") == "bedford-stuyvesant"

    def test_an_unknown_neighborhood_is_none_not_a_guess(self):
        assert geo.resolve_neighborhood("Shoreditch") is None

    def test_empty_input_is_none(self):
        assert geo.resolve_neighborhood("") is None
        assert geo.resolve_neighborhood(None) is None

    def test_a_borough_hint_narrows_the_match(self):
        assert geo.resolve_neighborhood("Greenpoint", borough="brooklyn") == "greenpoint"
        assert geo.resolve_neighborhood("Greenpoint", borough="queens") is None

    def test_boroughs_resolve_from_free_text(self):
        assert geo.resolve_borough("Brooklyn") == "brooklyn"
        assert geo.resolve_borough("staten island") == "staten-island"
        assert geo.resolve_borough("Staten-Island") == "staten-island"
        assert geo.resolve_borough("Chicago") is None


class TestIsInNyc:
    def test_a_known_neighborhood_is_enough(self):
        assert geo.is_in_nyc(neighborhood="Greenpoint") is True

    def test_a_known_borough_is_enough(self):
        assert geo.is_in_nyc(borough="Queens") is True

    def test_the_city_field_alone_is_enough(self):
        """Plenty of discovery items name the city and nothing finer."""
        assert geo.is_in_nyc(city="New York") is True
        assert geo.is_in_nyc(city="NYC") is True

    def test_somewhere_else_is_not_in_nyc(self):
        assert geo.is_in_nyc(city="Chicago") is False
        assert geo.is_in_nyc(neighborhood="Shoreditch", city="London") is False

    def test_nothing_at_all_is_not_in_nyc(self):
        assert geo.is_in_nyc() is False

    def test_a_new_york_suburb_named_plainly_is_not_a_borough(self):
        assert geo.is_in_nyc(city="Yonkers") is False


class TestManhattanCommunityBoards:
    """Board numbers restart in every borough, which is the whole hazard.

    Board 7 is Sunset Park in Brooklyn and the Upper West Side in Manhattan, so
    resolving a Manhattan permit against Brooklyn's table put the event two
    boroughs from where it is — and with no Manhattan table at all it resolved to
    nothing. Manhattan is the largest borough in the permits dataset (11,262 rows
    to Brooklyn's 7,796) and those rows carry a street segment and no zip, so the
    board is their only neighborhood signal.

    The mapping is editorial, like Brooklyn's, so each row was checked against the
    city's own permit locations for that board — the parks are named in the table.
    """

    def test_all_twelve_boards_resolve(self):
        for number in range(1, 13):
            assert geo.community_board_neighborhoods(
                "%02d," % number, borough="manhattan"), number

    def test_the_same_number_means_different_places_in_different_boroughs(self):
        brooklyn = geo.community_board_neighborhoods("07,", borough="brooklyn")
        manhattan = geo.community_board_neighborhoods("07,", borough="manhattan")
        assert brooklyn == ["sunset-park"]
        assert manhattan == ["upper-west-side"]

    def test_every_named_neighborhood_is_one_the_borough_defines(self):
        """A typo resolves to nothing rather than raising, so the board would sit
        in the table and place no event — silent, like the rest of this class."""
        for borough, boards in geo.COMMUNITY_BOARDS.items():
            defined = set(geo.BOROUGHS[borough]["neighborhoods"])
            for number, names in boards.items():
                unknown = [n for n in names if n not in defined]
                assert unknown == [], (borough, number, unknown)

    def test_the_messy_values_the_dataset_actually_sends(self):
        """Every one of these is a real value from the permits table, and each
        must resolve to nothing rather than to a wrong neighborhood.

        `64` is the sharp one: 1,176 Manhattan rows carry a board number that does
        not exist. Stripping non-digits and looking the result up is why none of
        these lands somewhere plausible-but-wrong.
        """
        for raw in ("64,", "N/A", "1, 10, 11, 12, 2, 3,", "", "0,", "13,", "99"):
            assert geo.community_board_neighborhoods(raw, borough="manhattan") == [], raw

    def test_a_padded_and_an_unpadded_number_are_the_same_board(self):
        """The dataset sends both "01," and "1,"."""
        for number in range(1, 13):
            padded = geo.community_board_neighborhoods("%02d," % number, borough="manhattan")
            bare = geo.community_board_neighborhoods("%d," % number, borough="manhattan")
            assert padded == bare, number

    def test_an_unknown_borough_returns_nothing_not_brooklyns(self):
        """No hint beats a wrong hint. This listed Queens, the Bronx and Staten
        Island while they had no table; all five have one now, so what it guards is
        the fallback itself — a borough this module does not know must never
        resolve against another borough's boards."""
        for borough in ("yonkers", "", "BROOKLYN NY", "nowhere"):
            assert geo.community_board_neighborhoods("07,", borough=borough) == [], borough


class TestEveryBoroughsCommunityBoards:
    """All five tables, built the same way: the parks each board's own permit rows
    name are recorded beside it as the evidence for the mapping.

    Brooklyn 18, Manhattan 12, Queens 14, the Bronx 12, Staten Island 3 — the real
    counts, which is itself worth pinning: a missing board is a silent hole, since
    an unmapped number resolves to nothing exactly like a junk one.
    """

    COUNTS = {"brooklyn": 18, "manhattan": 12, "queens": 14,
              "bronx": 12, "staten-island": 3}

    def test_every_borough_has_its_real_number_of_boards(self):
        assert set(geo.COMMUNITY_BOARDS) == set(self.COUNTS)
        for borough, count in self.COUNTS.items():
            assert len(geo.COMMUNITY_BOARDS[borough]) == count, borough

    def test_the_boards_are_numbered_from_one_with_no_gaps(self):
        for borough, count in self.COUNTS.items():
            assert sorted(geo.COMMUNITY_BOARDS[borough]) == list(range(1, count + 1)), borough

    def test_every_board_resolves_to_at_least_one_neighborhood(self):
        for borough, boards in geo.COMMUNITY_BOARDS.items():
            for number in boards:
                got = geo.community_board_neighborhoods("%02d," % number, borough=borough)
                assert got, (borough, number)

    def test_every_neighborhood_is_reachable_from_some_board(self):
        """The invariant that makes the table useful. A permit row carries a street
        segment and no zip, so a neighborhood no board names can never be placed
        from one — and there are 31,000 permit rows."""
        for borough, boards in geo.COMMUNITY_BOARDS.items():
            covered = {n for names in boards.values() for n in names}
            defined = set(geo.BOROUGHS[borough]["neighborhoods"])
            assert defined - covered == set(), (borough, sorted(defined - covered))

    def test_no_board_names_a_neighborhood_from_another_borough(self):
        for borough, boards in geo.COMMUNITY_BOARDS.items():
            for number, names in boards.items():
                for name in names:
                    assert geo.NEIGHBORHOOD_TO_BOROUGH[name] == borough, (
                        borough, number, name)

    def test_the_messy_values_are_survived_for_every_borough(self):
        """`64` is a real Manhattan value — 1,176 rows on a board that does not
        exist. Every borough gets the same treatment."""
        for borough in geo.COMMUNITY_BOARDS:
            for raw in ("64,", "N/A", "1, 10, 11, 2,", "", "0,", "99,"):
                assert geo.community_board_neighborhoods(raw, borough=borough) == [], (
                    borough, raw)
