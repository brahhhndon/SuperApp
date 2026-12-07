"""Cuisine families and occasion, read from the restaurant's own fields."""

import pytest

from app.services import taste


@pytest.mark.parametrize("cuisine, expected", [
    # The 21 values in the live list on 2026-11-01.
    ("Italian-American", ["Italian", "American"]),
    ("Emilia-Romagna Pasta", ["Italian"]),
    ("Live-Fire Italian", ["Italian"]),
    ("French Bistro", ["French"]),
    ("French-Italian", ["Italian", "French"]),
    ("Italian-American Seafood", ["Italian", "American", "Seafood"]),
    ("French Seafood", ["French", "Seafood"]),
    ("Nordic Tasting", ["Nordic"]),
    ("Caribbean Prix Fixe", ["Caribbean"]),
    ("Cantonese-American", ["American", "Chinese"]),
    ("Farm-to-Table", ["American"]),
    ("European Bistro", ["French"]),
    ("Mediterranean", ["Mediterranean"]),
    # And the kind of place the owner asked about.
    ("Thai", ["Thai"]),
    ("Isan Thai", ["Thai"]),
    ("Omakase", ["Japanese"]),
    ("Something New", ["Other"]),
    ("", []),
    (None, []),
])
def test_families(cuisine, expected):
    assert taste.families(cuisine) == expected


def test_a_word_inside_another_does_not_match():
    assert taste.families("Fishtown Brewpub") == ["Other"], "'fish' inside 'Fishtown' is not seafood"


@pytest.mark.parametrize("price, difficulty, michelin, expected", [
    ("$$", "easy", None, "casual"),
    ("$", None, "Bib Gourmand", "casual"),
    ("$$", "hard", None, "date"),
    ("$$$", "medium", "Recommended", "date"),
    ("$$$$", "medium", None, "special"),
    ("$$$", "medium", "*", "special"),
    ("$$$", "very_hard", None, "special"),
    (None, None, None, "date"),
])
def test_occasion(price, difficulty, michelin, expected):
    assert taste.occasion(price, difficulty, michelin) == expected


def test_the_api_carries_both(client):
    row = client.get("/api/restaurants").json()[0]
    assert isinstance(row["cuisine_families"], list) and row["occasion"] in taste.OCCASIONS
