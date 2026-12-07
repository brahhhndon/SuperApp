"""Which statement lines name which restaurant (server/nights.py)."""

import pytest

from server.nights import same_place


@pytest.mark.parametrize("restaurant, merchant", [
    ("Le Bernardin", "TST* LE BERNARDIN NEW YORK"),
    ("Le Bernardin", "LEBERNARDIN"),
    ("Via Carota", "SQ *VIA CAROTA"),
    ("Bar Pitti", "BAR PITTI"),
    ("L'Artusi", "LARTUSI NYC"),
    ("Don Angie", "Don Angie Don Angie Inc"),
])
def test_the_same_place(restaurant, merchant):
    assert same_place(restaurant, merchant)


@pytest.mark.parametrize("restaurant, merchant", [
    ("Lilia", "LILIA NAILS"),            # every word is there, but so is another business's
    ("Carbone", "CARBON FITNESS"),
    ("Via Carota", "VIA ROMA"),
    ("Le Bernardin", ""),
    ("The Restaurant", "SOME RESTAURANT"),
])
def test_not_the_same_place(restaurant, merchant):
    assert not same_place(restaurant, merchant)
