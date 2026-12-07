"""The trip's friends come from TRIP_FRIENDS, so the public code carries no real names.

The first name is the lead, whose list breaks ties. Without the setting the
placeholders stand in, and the columns read for friends' notes follow it.
"""

from apps.trip import plan, rating


def test_without_the_setting_the_placeholders_stand_in(monkeypatch):
    monkeypatch.delenv("TRIP_FRIENDS", raising=False)
    assert rating.friends() == rating.DEFAULT_FRIENDS == ("Avery", "Blake", "Casey")


def test_the_setting_names_them_and_the_first_is_the_lead(monkeypatch):
    monkeypatch.setenv("TRIP_FRIENDS", " Ines , Ola,,Pim ")
    assert rating.friends() == ("Ines", "Ola", "Pim")
    labels = dict(rating.endorsements())
    assert labels["two_lead"] == "Ines + 1" and labels["lead"] == "Ines"
    assert rating.endorsement({"from": ["Ola", "Ines"]})["group"] == "two_lead"
    assert rating.endorsement({"from": ["Ola", "Pim"]})["group"] == "two"
    only = rating.endorsement({"friends": [{"who": "Ines", "said": "Go."}]})
    assert (only["group"], only["label"], only["lead"]) == ("lead", "Ines", True)
    assert rating.endorsement({"from": ["Pim"]})["label"] == "Pim"
    # A name that is not one of the friends counts for nothing.
    assert rating.endorsement({"from": ["Avery"]})["group"] == "research"


def test_a_blank_setting_is_the_placeholders(monkeypatch):
    monkeypatch.setenv("TRIP_FRIENDS", " , ")
    assert rating.friends() == rating.DEFAULT_FRIENDS


def test_the_group_ids_match_the_labels_in_order():
    assert tuple(g for g, _ in rating.endorsements()) == rating.GROUPS
    assert set(rating.ENDORSEMENT_CREDIT) == set(rating.GROUPS)


def test_a_friends_note_is_read_from_the_column_the_setting_names(monkeypatch):
    monkeypatch.setenv("TRIP_FRIENDS", "Ines,Ola,Pim")
    place = plan.place_view("p1", {"Name": "Tacos", "Ines": "The al pastor.", "Avery": "Not a friend here."}, None)
    assert place["friends"] == [{"who": "Ines", "said": "The al pastor."}]
