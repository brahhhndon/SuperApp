"""What of the mirror reaches the owner's partner (security review, 2026-11-14), before MIRROR_SYNC_ENABLED
is ever true: deny by default for sources, properties and rows; a private trip never; a surprise night as
"Busy"; and nothing re-delivered to her when only what she cannot see changed."""

import json

import pytest

from core import mirror, mirror_jobs, mirror_partner
from core.notion import normalize_id

RESTAURANTS = normalize_id("a1" * 16)
RECIPES = normalize_id("a2" * 16)
CAREER = normalize_id("a3" * 16)
SAVED = normalize_id("a4" * 16)
NIGHTS = normalize_id("a5" * 16)
ITINERARY = normalize_id("a6" * 16)        # Mexico City's, from .env
TOKYO = normalize_id("a7" * 16)            # another trip, shared
SECRET_TRIP = normalize_id("a8" * 16)      # another trip, private
UNKNOWN_TRIP = normalize_id("a9" * 16)     # a trip the Trip section has no row for
NOLABEL = normalize_id("b1" * 16)

SURPRISE_ID, PLAIN_ID = 41, 42


def pid(n):
    return normalize_id("{:032x}".format(n))


def text(value):
    return {"type": "rich_text", "rich_text": [{"plain_text": value}]}


def title(value):
    return {"type": "title", "title": [{"plain_text": value}]}


def page(n, source, props, edited="2026-11-14T10:00:00.000Z"):
    return {"object": "page", "id": pid(n), "last_edited_time": edited, "in_trash": False,
            "parent": {"type": "data_source_id", "data_source_id": source}, "properties": props}


class FakeNotion:
    def __init__(self):
        self.pages = {}

    def add(self, p):
        self.pages[p["id"]] = p

    def query(self, data_source_id, filter=None):
        return iter([p for p in self.pages.values() if p["parent"]["data_source_id"] == data_source_id])


# Words that must never reach her, each planted in a property or a source that is not hers.
SECRETS = {
    "Fri Nov 7 for 2": "a live check names the surprise's evening",
    "ask about the cake": "his flag note",
    "Next booking Nov 7": "a property the app never wrote (a rollup of the nights)",
    "ring with dessert": "a surprise night's notes",
    "Zyntrax": "Career",
    "His saved show": "his saved events",
    "Honeymoon Kyoto": "a private trip",
    "Unknown trip stop": "a trip the Trip section does not know",
    "Unlabeled row": "a source with no label",
    "audit: thin on salt": "a recipe's audit",
}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Every kind of source, with a row each that holds something she may see and something she may not."""
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    state = {"trips": {"trip_sources": frozenset({TOKYO}), "private_sources": frozenset({SECRET_TRIP}),
                       "default_private": False},
             "surprises": frozenset({SURPRISE_ID})}
    monkeypatch.setitem(mirror_partner.READERS, "trips", lambda: state["trips"])
    monkeypatch.setitem(mirror_partner.READERS, "surprises", lambda: state["surprises"])
    mirror_partner.forget()
    notion = FakeNotion()
    notion.add(page(1, RESTAURANTS, {
        "Name": title("Le Bernardin Zeta"), "Cuisine": text("Seafood"), "App id": {"type": "number", "number": 7},
        "Last live check": text("Fri Nov 7 for 2: 7:30pm · checked 14:02"), "Link status": text("ok (live check)"),
        "Flag note": text("ask about the cake"), "Starred": {"type": "checkbox", "checkbox": True},
        "Next booking": text("Next booking Nov 7"), "Prime speed tier": {"type": "number", "number": 2}}))
    notion.add(page(2, RECIPES, {
        "Title": title("Pozole"), "Rating": {"type": "number", "number": 5},
        "Favorite": {"type": "checkbox", "checkbox": True}, "Audit notes": text("audit: thin on salt"),
        "Ingredients": text("hominy")}))
    notion.add(page(3, CAREER, {"Name": title("Zyntrax role")}))
    notion.add(page(4, SAVED, {"Name": title("His saved show")}))
    notion.add(page(5, NIGHTS, {
        "Name": title("Le Bernardin Zeta"), "Date": {"type": "date", "date": {"start": "2031-11-07"}},
        "Status": {"type": "select", "select": {"name": "Planned"}}, "Notes": text("corner table, ring with dessert"),
        "App id": {"type": "number", "number": SURPRISE_ID}}))
    notion.add(page(6, NIGHTS, {
        "Name": title("Via Carota"), "Date": {"type": "date", "date": {"start": "2031-11-14"}},
        "Status": {"type": "select", "select": {"name": "Planned"}}, "App id": {"type": "number", "number": PLAIN_ID}}))
    notion.add(page(7, NIGHTS, {"Name": title("Le Bernardin Zeta"), "Notes": text("ring with dessert")}))   # no App id
    notion.add(page(8, ITINERARY, {"Stop": title("Pujol"), "Created by": text("owner@example.invalid")}))
    notion.add(page(9, TOKYO, {"Name": title("Sukiyabashi"), "Type": {"type": "select", "select": {"name": "Food"}}}))
    notion.add(page(10, SECRET_TRIP, {"Name": title("Honeymoon Kyoto")}))
    notion.add(page(11, UNKNOWN_TRIP, {"Name": title("Unknown trip stop")}))
    notion.add(page(12, NOLABEL, {"Name": title("Unlabeled row")}))
    for ds, label in ((RESTAURANTS, "dining / Restaurants"), (RECIPES, "kitchen / Recipes"), (CAREER, "career / Roles"),
                      (SAVED, "city / Saved events"), (NIGHTS, "dining / Planned nights"), (ITINERARY, "trip / Itinerary"),
                      (TOKYO, "trip: Tokyo / Places"), (SECRET_TRIP, "trip: Kyoto / Places"),
                      (UNKNOWN_TRIP, "trip: Lisbon / Places"), (NOLABEL, "")):
        mirror.sweep(notion, ds, label)
    yield {"notion": notion, "state": state}
    mirror_partner.forget()


def hers():
    mirror_partner.forget()
    return mirror.since(0, partner=True)


def by_page(got):
    return {r["page_id"]: r for r in got["rows"]}


class TestTheSweep:
    def test_nothing_revealing_reaches_her(self, world):
        sent = json.dumps(hers(), ensure_ascii=False)
        leaks = {word: why for word, why in SECRETS.items() if word in sent}
        assert not leaks, leaks

    def test_the_surprise_restaurant_is_only_a_restaurant_to_her(self, world):
        """Its name is in her list of restaurants, as /api/dining/restaurants has it; nowhere else."""
        rows = hers()["rows"]
        where = {r["data_source"] for r in rows if "Le Bernardin Zeta" in json.dumps(r, ensure_ascii=False)}
        assert where == {RESTAURANTS}

    def test_the_sweep_is_not_vacuous_the_owner_reads_every_word(self, world):
        sent = json.dumps(mirror.since(0), ensure_ascii=False)
        assert [word for word in SECRETS if word not in sent] == []

    def test_what_is_hers_arrives(self, world):
        rows = by_page(hers())
        assert rows[pid(1)]["props"] == {"Name": "Le Bernardin Zeta", "Cuisine": "Seafood", "App id": 7}
        assert rows[pid(2)]["props"] == {"Title": "Pozole", "Ingredients": "hominy"}
        assert rows[pid(6)]["props"]["Name"] == "Via Carota"
        assert rows[pid(8)]["props"] == {"Stop": "Pujol"}
        assert rows[pid(9)]["props"] == {"Name": "Sukiyabashi", "Type": "Food"}

    def test_only_her_sources_and_never_a_row_of_the_others(self, world):
        sources = {r["data_source"] for r in hers()["rows"]}
        assert sources == {RESTAURANTS, RECIPES, NIGHTS, ITINERARY, TOKYO}


class TestASurpriseNightIsBusy:
    def test_as_viewer_night_does_it_a_date_a_status_and_busy(self, world):
        row = by_page(hers())[pid(5)]
        his = by_page(mirror.since(0))[pid(5)]["props"]
        assert row["props"] == {"Name": "Busy", "Date": his["Date"], "Status": "Planned", "App id": SURPRISE_ID,
                                "locked": True}

    def test_a_night_the_app_does_not_know_goes_as_a_tombstone(self, world):
        row = by_page(hers())[pid(7)]
        assert row["deleted"] is True and row["props"] is None

    def test_with_the_surprises_unreadable_no_night_is_sent(self, world, monkeypatch):
        def broken():
            raise RuntimeError("dining is down")
        monkeypatch.setitem(mirror_partner.READERS, "surprises", broken)
        nights = [r for r in hers()["rows"] if r["data_source"] == NIGHTS]
        assert nights and all(r["deleted"] and r["props"] is None for r in nights)

    def test_a_night_made_a_surprise_moves_her_scope_so_her_device_reads_again(self, world):
        before = hers()["scope"]
        world["state"]["surprises"] = frozenset({SURPRISE_ID, PLAIN_ID})
        after = hers()
        assert after["scope"] != before
        assert by_page(after)[pid(6)]["props"]["Name"] == "Busy"


class TestPrivateTrips:
    def test_a_trip_made_private_leaves_her_read_and_moves_her_scope(self, world):
        before = hers()
        assert TOKYO in {r["data_source"] for r in before["rows"]}
        world["state"]["trips"] = {"trip_sources": frozenset(), "private_sources": frozenset({SECRET_TRIP, TOKYO}),
                                   "default_private": False}
        after = hers()
        assert TOKYO not in {r["data_source"] for r in after["rows"]} and after["scope"] != before["scope"]

    def test_mexico_city_made_private_takes_its_databases_too(self, world):
        world["state"]["trips"] = {**world["state"]["trips"], "default_private": True}
        assert ITINERARY not in {r["data_source"] for r in hers()["rows"]}

    def test_with_the_trips_unreadable_no_trip_row_is_sent(self, world, monkeypatch):
        def broken():
            raise RuntimeError("trip.db is locked")
        monkeypatch.setitem(mirror_partner.READERS, "trips", broken)
        assert {r["data_source"] for r in hers()["rows"]} == {RESTAURANTS, RECIPES, NIGHTS}


class TestWhenSheIsTold:
    def test_a_live_check_on_the_surprise_restaurant_does_not_re_deliver_it_to_her(self, world):
        first = hers()
        his_before = mirror.latest()
        notion = world["notion"]
        changed = page(1, RESTAURANTS, {**notion.pages[pid(1)]["properties"],
                                        "Last live check": text("Sat Nov 8 for 2: 8:00pm · checked 15:10")},
                       edited="2026-11-14T15:10:00.000Z")
        notion.add(changed)
        mirror.sweep(notion, RESTAURANTS, "dining / Restaurants")
        assert mirror.latest() > his_before                       # his feed moved
        assert mirror.since(first["next"], partner=True)["rows"] == []
        assert mirror.latest(partner=True) == first["latest"]     # and her event stream did not

    def test_a_change_she_may_see_reaches_her(self, world):
        first = hers()
        notion = world["notion"]
        notion.add(page(1, RESTAURANTS, {**notion.pages[pid(1)]["properties"], "Cuisine": text("French seafood")},
                        edited="2026-11-14T16:00:00.000Z"))
        mirror.sweep(notion, RESTAURANTS, "dining / Restaurants")
        got = mirror.since(first["next"], partner=True)
        assert [r["props"]["Cuisine"] for r in got["rows"]] == ["French seafood"]
        assert got["next"] == got["latest"] == mirror.latest(partner=True) > first["latest"]

    def test_a_row_trashed_in_notion_reaches_her_as_a_tombstone(self, world):
        first = hers()
        del world["notion"].pages[pid(9)]
        mirror.sweep(world["notion"], TOKYO, "trip: Tokyo / Places")
        got = mirror.since(first["next"], partner=True)
        assert [(r["page_id"], r["deleted"]) for r in got["rows"]] == [(pid(9), True)]

    def test_his_career_edit_says_nothing_to_her(self, world):
        first = hers()
        world["notion"].add(page(3, CAREER, {"Name": title("Zyntrax role, promoted")}, edited="2026-11-14T17:00:00.000Z"))
        mirror.sweep(world["notion"], CAREER, "career / Roles")
        assert mirror.since(first["next"], partner=True)["rows"] == []
        assert mirror.latest(partner=True) == first["latest"]


class TestTheRules:
    def test_every_named_source_lists_its_properties_and_none_of_his_tooling(self):
        never = {"Starred", "Last live check", "Link status", "Link checked", "Flag note", "Platform venue id",
                 "Days out measured", "Prime speed tier", "Rating", "Favorite", "Audited", "Audit OK", "Audit notes",
                 "Check", "Updated", "Restaurant", "Calendar hold"}
        for label, names in mirror_partner.SOURCES.items():
            assert names and not (set(names) & never), (label, set(names) & never)

    def test_career_saved_events_and_unknown_labels_are_not_hers(self):
        ctx = mirror_partner.Context(trip_sources=frozenset(), private_sources=frozenset(), default_private=False,
                                     surprise_nights=frozenset())
        for label in ("career / Roles", "career / Talks", "city / Saved events", "", "dining / Settings",
                      "money / Anything", "trip: Kyoto / Itinerary", "trips / Places"):
            assert mirror_partner.allowed(label, "x" * 32, ctx) is None, label

    def test_the_sources_she_may_read_are_ones_the_mirror_keeps_or_planned_nights(self):
        from core import mirror_sources
        kept = {"{} / {}".format(section, name) for section, name in mirror_sources.HUB}
        kept |= {"trip / {}".format(t) for t, _env in mirror_sources.TRIP_ENV}
        kept |= {"trip / {}".format(t) for t in mirror_sources.TRIP_GUIDE.values()}
        assert set(mirror_partner.SOURCES) - kept == {"dining / Planned nights"}


class TestTheSwitch:
    @pytest.mark.parametrize("raw,on", [(None, False), ("", False), ("false", False), ("0", False), ("nope", False),
                                        ("true", True), ("1", True), ("yes", True), ("ON", True)])
    def test_off_unless_switched_on(self, monkeypatch, raw, on):
        if raw is None:
            monkeypatch.delenv("MIRROR_SYNC_ENABLED", raising=False)
        else:
            monkeypatch.setenv("MIRROR_SYNC_ENABLED", raw)
        assert mirror_jobs.enabled() is on

    def test_compose_does_not_switch_it_on(self):
        import pathlib
        compose = (pathlib.Path(__file__).resolve().parents[1] / "docker-compose.yml").read_text(encoding="utf-8")
        assert 'MIRROR_SYNC_ENABLED: "${MIRROR_SYNC_ENABLED:-false}"' in compose

    def test_the_state_line_has_counts_and_times_only(self, world, monkeypatch):
        monkeypatch.setenv("MIRROR_SYNC_ENABLED", "true")
        got = mirror_jobs.state()
        assert got["enabled"] is True and got["running"] is False
        assert got["sources"] == 10 and got["rows"] == 12 and got["failing"] == 0 and got["polled_at"]
        assert got["webhook"] == "off"
        assert not [w for w in SECRETS if w in json.dumps(got)]
