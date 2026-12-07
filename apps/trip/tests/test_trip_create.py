"""Making a trip in the app (2026-11-11): Travel Plans' row, the trip's databases from the template,
a Trip days row per date, resumable, never a second of anything, and never Mexico City's.

Run against `FakeNotion`, the real client over an in-memory Notion that behaves as the live spike
found it to.
"""

from __future__ import annotations

import ast
import json
import pathlib
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import creation, db as trip_db, discovery, guide, notion, routes, scope, stay, sync, template, trips
from apps.trip.tests.fake_notion import TRAVEL_PLANS, FakeNotion
from core import notion as cn

TODAY = date(2026, 11, 11)
REQUEST = {"name": "Paris", "start": "2026-12-01", "end": "2026-12-04", "where": "Paris, France", "timezone": "Europe/Paris",
           "currency": "EUR", "home": {"lat": 48.8566, "lon": 2.3522, "label": "The flat", "address": "12 Rue de Rivoli, Paris",
                                       "note": "booked on Airbnb"}}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("TRIP_NOTION_TRIPS", TRAVEL_PLANS)
    monkeypatch.setattr(creation, "BACKGROUND", False)
    monkeypatch.setattr(notion.time, "sleep", lambda s: None)
    return FakeNotion()


@pytest.fixture
def conn(fake):
    connection = trip_db.connect()
    yield connection
    connection.close()


def make(fake, **over):
    """Create a trip and answer its row in `trips`."""
    out = creation.create(fake, {**REQUEST, **over})
    connection = trip_db.connect()
    try:
        row = connection.execute("SELECT * FROM trips WHERE id = ?", (out["id"],)).fetchone()
        return out, row
    finally:
        connection.close()


# ── The request ──────────────────────────────────────────────────────────────

class TestTheRequest:
    def test_a_good_request_is_kept_as_the_app_holds_it(self):
        got = creation.validate({**REQUEST, "name": "  Paris   2026 ", "currency": "eur"})
        assert (got["name"], got["currency"], got["timezone"], got["start"], got["end"]) == \
            ("Paris 2026", "EUR", "Europe/Paris", "2026-12-01", "2026-12-04")
        assert (got["home"]["lat"], got["home"]["lon"], got["city"]) == (48.8566, 2.3522, "Paris, France")

    @pytest.mark.parametrize("field,word", [("timezone", "time zone"), ("currency", "currency"), ("home", "home base")])
    def test_a_missing_time_zone_currency_or_pin_is_refused_by_name(self, field, word):
        req = {k: v for k, v in REQUEST.items() if k != field}
        with pytest.raises(creation.Invalid) as err:
            creation.validate(req)
        assert word in str(err.value) and "Mexico City" in str(err.value) or "pesos" in str(err.value)

    @pytest.mark.parametrize("over,word", [
        ({"timezone": "Mars/Olympus"}, "not a time zone"), ({"timezone": "Paris"}, "not a time zone"),
        ({"currency": "euros"}, "three-letter"), ({"currency": "E1R"}, "three-letter"),
        ({"home": {"lat": 91, "lon": 2}}, "between"), ({"home": {"lat": 48, "lon": 181}}, "between"),
        ({"home": {"lat": "north", "lon": 2}}, "number"), ({"home": {"lat": True, "lon": 2}}, "number"),
        ({"home": {"lat": 48}}, "home base"), ({"name": ""}, "name"), ({"name": "x" * 121}, "120"),
        ({"start": "soon"}, "start date"), ({"end": "2026-11-30"}, "ends before it starts"),
        ({"start": "2026-01-01", "end": "2026-12-31"}, "days"),
        ({"meals": {"dinner": [1320, 1170]}}, "Meal times"), ({"meals": {"dinner": "late"}}, "Meal times"),
    ])
    def test_a_request_that_is_wrong_says_what_to_change(self, over, word):
        with pytest.raises(creation.Invalid) as err:
            creation.validate({**REQUEST, **over})
        assert word in str(err.value)

    def test_the_end_defaults_to_the_start_and_meals_are_kept(self):
        got = creation.validate({**{k: v for k, v in REQUEST.items() if k != "end"}, "meals": {"dinner": [1200, 1380]}})
        assert got["end"] == got["start"] and got["meals"] == {"dinner": [1200, 1380]}


# ── The template ─────────────────────────────────────────────────────────────

class TestTheTemplate:
    def test_the_five_databases_in_the_order_a_relation_needs(self):
        assert template.ORDER == ("places", "itinerary", "days", "crawl_stops", "crawls")
        assert [template.TITLES[k] for k in template.ORDER] == ["Places", "Itinerary", "Trip days", "Crawl stops", "Crawls"]

    def test_mexico_specific_parts_are_left_out(self):
        places, itinerary, days = (template.names(k) for k in ("places", "itinerary", "days"))
        assert "Avery" not in places and "Blake" not in places and "Día de Muertos day" not in days
        kinds = {o[0] for p in template.DATABASES["itinerary"].properties if p.name == "Kind" for o in p.options}
        assert "Día de Muertos" not in kinds and "Event" in kinds and {"Eat", "Drink", "See", "Do", "Shop"} <= kinds
        tags = {o[0] for p in template.DATABASES["places"].properties if p.name == "Tags" for o in p.options}
        assert "Día de Muertos" not in tags
        zone = next(p for p in template.DATABASES["places"].properties if p.name == "Zone")
        assert zone.options == ()                                   # a city's own neighborhoods fill in as they are written

    def test_what_the_code_hard_codes_is_kept_exactly(self):
        types = {o[0] for p in template.DATABASES["places"].properties if p.name == "Type" for o in p.options}
        assert {"Tacos & street food", "Restaurants", "Cafés", "Bars & cantinas", "Sights & museums", "Parks & plazas",
                "Mercados", "Shops", "Day trips"} <= types
        assert len({p.name for db in template.DATABASES.values() for p in db.properties}) > 80
        for key, db in template.DATABASES.items():
            assert len({p.name for p in db.properties}) == len(db.properties), key        # no property twice

    def test_the_days_options_are_one_per_date_in_the_codes_own_spelling(self):
        from apps.trip import edits
        got = template.day_options(date(2026, 10, 30), date(2026, 11, 2))
        assert [n for n, _ in got] == ["Fri Oct 30", "Sat Oct 31", "Sun Nov 1", "Mon Nov 2"]
        assert [n for n, _ in got] == [edits.day_label(date(2026, 10, 30 + i) if i < 2 else date(2026, 11, i - 1)) for i in range(4)]

    def test_a_relation_to_a_database_not_made_yet_is_an_error_not_a_guess(self):
        with pytest.raises(ValueError):
            template.properties_body("itinerary", {})

    def test_a_trip_longer_than_the_app_plans_is_refused(self):
        with pytest.raises(ValueError):
            template.days_between(date(2026, 1, 1), date(2026, 12, 31))


def _read_names():
    """Every capitalized property name the trip code reads from a database row, by reading the code:
    `.get("Name")` and `["Name"]` in the modules that parse the rows (not the Día de Muertos reader, which
    is Mexico's, and not what a dict of the app's own is keyed by)."""
    root = pathlib.Path(__file__).resolve().parents[1]
    names = set()
    for module in ("plan.py", "edits.py", "guide.py", "research.py", "body.py", "gist.py", "nearby.py", "sync.py", "alerts.py",
                   "reminders.py", "checks.py"):
        tree = ast.parse((root / module).read_text())
        skip = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "muertos":
                skip |= {id(n) for n in ast.walk(node)}
        for node in ast.walk(tree):
            if id(node) in skip:
                continue
            literal = None
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
                literal = node.args[0]
            elif isinstance(node, ast.Subscript):
                literal = node.slice
            if isinstance(literal, ast.Constant) and isinstance(literal.value, str) and literal.value[:1].isupper() \
                    and not literal.value.isupper():
                names.add(literal.value)
    names |= {col for _, col in guide.DAY_NOTES}
    names |= {n for source in sync.EXPECTED.values() for n in source}
    return names


# Read by the code, but not a column a new trip has: the friends' own columns (a missing one is nobody having
# said anything: plan.py reads `props.get(who)`), Mexico's checkbox, plus words of the app's own that start with a capital.
NOT_A_COLUMN = {"Avery", "Blake", "Día de Muertos day", "GET", "POST"}


class TestTheContract:
    def test_every_column_the_code_reads_is_in_the_databases_a_new_trip_gets(self, fake, conn):
        out, _ = make(fake)
        made = set()
        for page_source in (fake.source_named(t, out["id"]) for t in template.TITLES.values()):
            assert page_source is not None
            made |= set(page_source["properties"])
        missing = sorted(_read_names() - made - NOT_A_COLUMN)
        assert missing == [], "the code reads columns the template does not make: {}".format(missing)

    def test_the_scan_finds_what_it_should(self):
        names = _read_names()
        assert {"Stop", "Day", "Place", "Reservation status", "Last check", "Location", "Headline", "Step", "Emoji"} <= names

    def test_dropping_a_column_the_code_reads_fails_the_contract(self, fake, conn, monkeypatch):
        dropped = template.DATABASES["itinerary"]._replace(
            properties=[p for p in template.DATABASES["itinerary"].properties if p.name != "Reservation status"])
        monkeypatch.setitem(template.DATABASES, "itinerary", dropped)
        out, _ = make(fake)
        made = set(fake.source_named("Itinerary", out["id"])["properties"])
        assert "Reservation status" in _read_names() and "Reservation status" not in made

    def test_a_trip_made_from_the_template_is_read_by_sync_and_plan(self, fake, conn):
        """The round trip: databases the app made, filled the way the owner fills them, read by the
        section's own sync and plan."""
        out, row = make(fake)
        trip_id = out["id"]
        places = fake.source_named("Places", trip_id)["id"]
        itinerary = fake.source_named("Itinerary", trip_id)["id"]
        cafe = fake.create_page(places, {"Name": cn.p_title("Café Spike"), "Type": cn.p_select("Cafés"),
                                         "Zone": cn.p_select("Le Marais"), "Priority": cn.p_select("🥇 Must"),
                                         "Status": cn.p_select("Want to go"), "Hours": cn.p_text("Mon-Sun 8:00-18:00"),
                                         "Location": cn.p_place(48.857, 2.355, "Café Spike", "1 Rue Spike, Paris")})
        fake.create_page(itinerary, {"Stop": cn.p_title("Breakfast at Café Spike"), "Day": cn.p_select("Tue Dec 1"),
                                     "Date": cn.p_date("2026-12-01T09:00:00+01:00"), "Order": cn.p_number(1),
                                     "Kind": cn.p_select("Eat"), "Place": cn.p_relation([cafe["id"]])})
        sync.run(fake, trip_id=trip_id)
        from apps.trip import plan
        built = plan.build(date(2026, 12, 1), conn, trip_id)
        day = next(d for d in built["days"] if d["date"] == "2026-12-01")
        assert [s["name"] for s in day["stops"]] == ["Breakfast at Café Spike"]
        trip = built["trip"]
        assert trip["name"] == "Paris" and trip["timezone"] == "Europe/Paris"
        assert (trip["stay"]["address"], trip["stay"]["lat"], trip["stay"]["lon"]) == ("12 Rue de Rivoli, Paris", 48.8566, 2.3522)
        place = day["stops"][0]["places"][0]
        assert place["name"] == "Café Spike" and (place.get("lat"), place.get("lon")) == (48.857, 2.355)


# ── Making a trip ────────────────────────────────────────────────────────────

class TestCreate:
    def test_the_whole_page_is_made_and_the_trip_is_a_plan(self, fake, conn):
        out, row = make(fake)
        assert out["created"] is True and out["setup"]["state"] == "done"
        trip_id = out["id"]
        titles = [b["child_database"]["title"] for b in fake.children[trip_id] if b.get("type") == "child_database"]
        assert titles == ["Places", "Itinerary", "Trip days", "Crawl stops", "Crawls"]
        assert (row["kind"], row["name"], row["start_date"], row["end_date"]) == ("planned", "Paris", "2026-12-01", "2026-12-04")
        assert row["itinerary_ds"] == fake.source_named("Itinerary", trip_id)["id"]
        assert row["places_ds"] == fake.source_named("Places", trip_id)["id"]
        assert json.loads(row["modules"]) == ["Places", "Itinerary", "Trip days", "Crawl stops", "Crawls"]

    def test_the_settings_are_the_trips_own_and_never_mexico_citys(self, fake, conn):
        _, row = make(fake)
        assert (row["timezone"], row["currency"], row["where_"], row["city"]) == ("Europe/Paris", "EUR", "Paris, France", "Paris, France")
        assert (row["home_lat"], row["home_lon"], row["home_label"]) == (48.8566, 2.3522, "The flat")
        from apps.trip import config
        cfg = config.get(row["id"])
        assert cfg.timezone == "Europe/Paris" and cfg.currency == "EUR" and cfg.home[0] == 48.8566

    def test_travel_plans_gets_its_columns_once_and_the_row_carries_the_settings(self, fake, conn):
        out, _ = make(fake)
        props = fake.sources[TRAVEL_PLANS]["properties"]
        assert {"Where", "Time zone", "Home base", "Currency", "Status"} <= set(props)
        assert props["Home base"]["type"] == "place" and props["Status"]["type"] == "select"
        row = fake.pages[out["id"]]["properties"]
        assert fake._plain(row["Name"]) == "Paris" and fake._plain(row["Time zone"]) == "Europe/Paris"
        assert row["Home base"]["place"]["lat"] == 48.8566 and row["Status"]["select"]["name"] == "Planning"
        make(fake, name="Rome")
        assert fake.made(r"PATCH /data_sources/{}".format(TRAVEL_PLANS)) == 1          # the second trip adds nothing

    def test_an_existing_column_of_another_type_is_an_error_that_says_so(self, fake, conn):
        fake.sources[TRAVEL_PLANS]["properties"]["Where"] = fake._schema("Where", "select", {"options": []})
        with pytest.raises(notion.NotionError) as err:
            creation.create(fake, REQUEST)
        assert "already has a 'Where' column of type select" in str(err.value)
        assert [p for p in fake.pages.values() if p["parent"].get("data_source_id") == TRAVEL_PLANS] == []     # nothing half-made

    def test_the_databases_relate_to_each_other_and_the_days_are_the_trips(self, fake, conn):
        out, _ = make(fake)
        trip_id = out["id"]
        itinerary = fake.source_named("Itinerary", trip_id)["properties"]
        assert itinerary["Place"]["relation"]["data_source_id"] == fake.source_named("Places", trip_id)["id"]
        assert [o["name"] for o in itinerary["Day"]["select"]["options"]] == ["Tue Dec 1", "Wed Dec 2", "Thu Dec 3", "Fri Dec 4"]
        stops = fake.source_named("Crawl stops", trip_id)["properties"]
        crawls = fake.source_named("Crawls", trip_id)["properties"]
        assert stops["Crawl"]["relation"]["data_source_id"] == fake.source_named("Crawls", trip_id)["id"]      # the dual side
        assert crawls["Stops"]["relation"]["data_source_id"] == fake.source_named("Crawl stops", trip_id)["id"]
        assert stops["Place"]["relation"]["data_source_id"] == fake.source_named("Places", trip_id)["id"]

    def test_one_trip_days_row_per_date(self, fake, conn):
        out, row = make(fake)
        source = fake.source_named("Trip days", out["id"])["id"]
        assert sorted(fake.page_titles(source)) == ["Fri Dec 4", "Thu Dec 3", "Tue Dec 1", "Wed Dec 2"]
        rows = {fake._plain(p["properties"]["Day"]): p["properties"] for p in fake.pages.values()
                if p["parent"].get("data_source_id") == source}
        assert rows["Wed Dec 2"]["Date"]["date"]["start"] == "2026-12-02" and rows["Wed Dec 2"]["Order"]["number"] == 2

    def test_the_page_opens_with_the_stay_callout_the_app_reads_and_a_start_here_note(self, fake, conn):
        out, _ = make(fake)
        blocks = fake.block_children(out["id"])
        assert stay.from_blocks(blocks) == {"address": "12 Rue de Rivoli, Paris", "note": "booked on Airbnb"}
        assert any("Start here" in creation._plain(b) for b in blocks)

    def test_without_an_address_there_is_no_callout_only_the_note(self, fake, conn):
        out, _ = make(fake, home={"lat": 48.8, "lon": 2.3})
        blocks = fake.block_children(out["id"])
        assert stay.from_blocks(blocks) is None and any(b.get("type") == "paragraph" for b in blocks)

    def test_the_first_read_ran_and_the_trip_is_listed_as_a_plan(self, fake, conn):
        out, _ = make(fake)
        listed = trips.listing(TODAY, conn)
        item = next(t for t in listed["trips"] if t["id"] == out["id"])
        assert item["kind"] == "planned" and item["has_plan"] and item["synced"] and item["state"] == "soon"
        assert item["setup"]["state"] == "done" and item["setup"]["by_app"] is True
        assert conn.execute("SELECT ok FROM syncs WHERE trip_id = ?", (out["id"],)).fetchone()["ok"] == 1

    def test_a_request_id_makes_a_tapped_twice_create_the_same_trip(self, fake, conn):
        first = creation.create(fake, {**REQUEST, "request_id": "tap-1"})
        second = creation.create(fake, {**REQUEST, "request_id": "tap-1"})
        assert second["id"] == first["id"] and second["created"] is False
        assert len([p for p in fake.pages.values() if p["parent"].get("data_source_id") == TRAVEL_PLANS]) == 1

    def test_overlapping_trips_are_allowed(self, fake, conn):
        a, _ = make(fake)
        b, _ = make(fake, name="Lyon", start="2026-12-03", end="2026-12-06")
        names = sorted(t["name"] for t in trips.listing(TODAY, conn)["trips"])
        assert a["id"] != b["id"] and names == ["Lyon", "Mexico City", "Paris"]

    def test_mexico_citys_page_and_databases_are_never_touched(self, fake, conn):
        fake.pages["86ed4247-bf7f-4050-a691-ba494af2616c"] = {
            "object": "page", "id": scope.DEFAULT_TRIP_ID, "url": "u", "in_trash": False, "last_edited_time": "x",
            "parent": {"type": "data_source_id", "data_source_id": TRAVEL_PLANS}, "properties": {"Name": fake._prop("title", "Mexico City")}}
        make(fake)
        writes = [c for c in fake.calls if c[0] != "GET" and scope.DEFAULT_TRIP_ID in c[1]]
        assert writes == []


# ── Resuming ─────────────────────────────────────────────────────────────────

def state_of(conn, trip_id):
    return creation.record(conn, trip_id)


def new_trip_id(fake):
    return next(p["id"] for p in fake.pages.values() if p["parent"].get("data_source_id") == TRAVEL_PLANS)


class TestResume:
    def test_a_failed_database_stops_the_run_at_that_step_and_is_listed_as_setting_up(self, fake, conn):
        fake.fail(r"POST /databases", skip=1, status=403, message="no insert")           # Places is made, Itinerary is refused
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "failed" and out["setup"]["step"] == "itinerary" and "no insert" in out["setup"]["error"]
        item = next(t for t in trips.listing(TODAY, conn)["trips"] if t["id"] == out["id"])
        assert item["has_plan"] is False and item["kind"] == "idea" and item["setup"]["state"] == "failed"
        assert fake.source_named("Places", out["id"]) is not None                       # what was made is there and recorded

    def test_retry_continues_from_the_failed_step_and_makes_nothing_twice(self, fake, conn):
        fake.fail(r"POST /databases", skip=1)
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "failed"
        before = fake.made(r"POST /databases")
        done = creation.retry(fake, out["id"])
        assert done["setup"]["state"] == "done"
        assert fake.made(r"POST /databases") == before + 4                             # Itinerary, Days, Crawl stops, Crawls
        titles = [b["child_database"]["title"] for b in fake.children[out["id"]] if b.get("type") == "child_database"]
        assert titles == ["Places", "Itinerary", "Trip days", "Crawl stops", "Crawls"]
        assert conn.execute("SELECT kind FROM trips WHERE id = ?", (out["id"],)).fetchone()["kind"] == "planned"

    def test_a_database_whose_answer_was_lost_is_found_on_the_page_not_made_again(self, fake, conn):
        fake.fail(r"POST /databases", skip=1, after_write=True, status=502, message="lost")        # Itinerary made, answer lost
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "failed"
        assert fake.source_named("Itinerary", out["id"]) is not None
        creation.retry(fake, out["id"])
        titles = [b["child_database"]["title"] for b in fake.children[out["id"]] if b.get("type") == "child_database"]
        assert titles.count("Itinerary") == 1 and titles == ["Places", "Itinerary", "Trip days", "Crawl stops", "Crawls"]
        relation = fake.source_named("Itinerary", out["id"])["properties"]["Place"]["relation"]["data_source_id"]
        assert relation == fake.source_named("Places", out["id"])["id"]
        # and what was found is the app's own, so Trash will still take it
        assert len(state_of(conn, out["id"])["created"]["databases"]) == 5

    def test_a_stopped_run_of_days_resumes_with_only_the_dates_still_missing(self, fake, conn):
        fake.fail(r"POST /pages", skip=3, times=1, status=500)      # the row, then 2 day rows, then the 3rd refused
        # (the first POST /pages is Travel Plans' row; the rest are Trip days rows)
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "failed" and out["setup"]["step"] == "day_rows"
        days = fake.source_named("Trip days", out["id"])["id"]
        assert len(fake.page_titles(days)) == 2
        creation.retry(fake, out["id"])
        assert sorted(fake.page_titles(days)) == ["Fri Dec 4", "Thu Dec 3", "Tue Dec 1", "Wed Dec 2"]

    def test_a_day_row_whose_answer_was_lost_is_not_made_twice(self, fake, conn):
        fake.fail(r"POST /pages", skip=2, after_write=True, status=502)      # a day row is made, its answer lost
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "failed"
        creation.retry(fake, out["id"])
        days = fake.source_named("Trip days", out["id"])["id"]
        assert sorted(fake.page_titles(days)) == ["Fri Dec 4", "Thu Dec 3", "Tue Dec 1", "Wed Dec 2"]

    def test_the_start_here_note_is_not_written_twice_when_its_answer_was_lost(self, fake, conn):
        fake.fail(r"PATCH /blocks/.*/children", after_write=True, status=502)
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "failed" and out["setup"]["step"] == "callout"
        creation.retry(fake, out["id"])
        notes = [b for b in fake.children[out["id"]] if b.get("type") == "paragraph"]
        assert len(notes) == 1

    def test_a_run_that_died_with_the_process_is_shown_as_interrupted_and_retry_finishes_it(self, fake, conn):
        out = creation.create(fake, REQUEST)
        trip_id = out["id"]
        state = state_of(conn, trip_id)
        state.update({"state": "running", "step": "crawls"})
        state["steps"]["crawls"] = "started"
        state["steps"]["day_rows"] = state["steps"]["finish"] = "pending"
        conn.execute("UPDATE trips SET setup = ?, kind = 'idea', itinerary_ds = NULL, places_ds = NULL WHERE id = ?",
                     (json.dumps(state), trip_id))
        conn.commit()
        shown = creation.status(conn, trip_id)
        assert shown["state"] == "failed" and "interrupted" in shown["error"]
        creation.retry(fake, trip_id)
        titles = [b["child_database"]["title"] for b in fake.children[trip_id] if b.get("type") == "child_database"]
        assert titles.count("Crawls") == 1
        assert creation.status(conn, trip_id)["state"] == "done"

    def test_the_first_read_failing_does_not_undo_the_setup(self, fake, conn, monkeypatch):
        def refuse(client, trip_id=None):
            raise notion.NotionError("Notion is busy", 502)
        monkeypatch.setattr(sync, "run", refuse)
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "done"                       # the trip is made; the watcher reads it next
        row = conn.execute("SELECT kind, itinerary_ds, last_synced_at FROM trips WHERE id = ?", (out["id"],)).fetchone()
        assert row["kind"] == "planned" and row["itinerary_ds"] and row["last_synced_at"] is None
        assert "busy" in state_of(conn, out["id"])["first_sync_error"]


# ── Set up planning (a row made in Notion) ───────────────────────────────────

class TestSetUpPlanning:
    def idea(self, fake, conn, **columns):
        fake.sources[TRAVEL_PLANS]["properties"].update({
            "Where": fake._schema("Where", "rich_text", {}), "Time zone": fake._schema("Time zone", "rich_text", {}),
            "Currency": fake._schema("Currency", "rich_text", {}), "Home base": fake._schema("Home base", "place", {}),
            "Status": fake._schema("Status", "select", {"options": []})})
        page_id = fake.add_trip_row("Lisbon", "2027-03-01", "2027-03-05", **columns)
        discovery.watch(fake, TODAY)
        return page_id

    def test_an_idea_with_its_columns_set_becomes_a_plan_from_what_the_row_says(self, fake, conn):
        page_id = self.idea(fake, conn, Time_zone=("rich_text", "Europe/Lisbon"), Currency=("rich_text", "EUR"),
                            Where=("rich_text", "Lisbon, Portugal"), Home_base=("place", {"lat": 38.72, "lon": -9.14, "name": "Flat"}))
        assert conn.execute("SELECT kind FROM trips WHERE id = ?", (page_id,)).fetchone()["kind"] == "idea"
        out = creation.set_up_planning(fake, page_id)
        assert out["setup"]["state"] == "done" and out["created"] is False
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (page_id,)).fetchone()
        assert row["kind"] == "planned" and row["timezone"] == "Europe/Lisbon" and row["home_lat"] == 38.72
        assert fake.source_named("Itinerary", page_id) is not None
        assert fake.made(r"POST /pages") == 5                            # Lisbon's own row was not made again: just its five Trip days rows
        assert fake._plain(fake.pages[page_id]["properties"]["Name"]) == "Lisbon"

    def test_what_the_row_does_not_say_is_refused_by_name_and_nothing_is_made(self, fake, conn):
        page_id = self.idea(fake, conn, Currency=("rich_text", "EUR"))
        with pytest.raises(creation.Invalid) as err:
            creation.set_up_planning(fake, page_id)
        assert "time zone" in str(err.value)
        assert fake.made(r"POST /databases") == 0
        out = creation.set_up_planning(fake, page_id, {"timezone": "Europe/Lisbon", "home": {"lat": 38.7, "lon": -9.1}})
        assert out["setup"]["state"] == "done"

    def test_a_database_the_owner_already_made_is_adopted_and_left_to_him_on_trash(self, fake, conn):
        page_id = self.idea(fake, conn, Time_zone=("rich_text", "Europe/Lisbon"), Currency=("rich_text", "EUR"),
                            Home_base=("place", {"lat": 38.72, "lon": -9.14}))
        mine = fake.create_database(page_id, "Places", template.properties_body("places"))
        creation.set_up_planning(fake, page_id)
        titles = [b["child_database"]["title"] for b in fake.children[page_id] if b.get("type") == "child_database"]
        assert titles.count("Places") == 1
        state = state_of(conn, page_id)
        assert state["steps"]["places"] == "adopted" and mine["id"] not in state["created"]["databases"]
        creation.trash(fake, page_id)
        assert fake.databases[mine["id"]]["in_trash"] is False                   # his
        assert fake.source_named("Itinerary", page_id) is None                   # the app's, trashed
        assert fake.pages[page_id]["in_trash"] is False                          # his row
        row = conn.execute("SELECT kind, hidden_at FROM trips WHERE id = ?", (page_id,)).fetchone()
        assert row["kind"] == "idea" and row["hidden_at"] is None

    def test_a_trip_that_already_has_a_plan_or_is_mexico_city_is_refused(self, fake, conn):
        out, _ = make(fake)
        with pytest.raises(creation.Invalid):
            creation.set_up_planning(fake, out["id"])
        with pytest.raises(creation.Invalid):
            creation.set_up_planning(fake, scope.DEFAULT_TRIP_ID)
        with pytest.raises(LookupError):
            creation.set_up_planning(fake, "no-such-trip")


# ── Trash ────────────────────────────────────────────────────────────────────

class TestTrash:
    def test_it_trashes_what_the_app_made_and_hides_the_trip(self, fake, conn):
        out, _ = make(fake)
        made = state_of(conn, out["id"])["created"]["databases"]
        got = creation.trash(fake, out["id"])
        assert got == {"id": out["id"], "trashed": True, "row_kept": False,
                       "what": ["Places", "Itinerary", "Trip days", "Crawl stops", "Crawls", "the trip's page, and everything on it"]}
        assert all(fake.databases[d]["in_trash"] for d in made) and fake.pages[out["id"]]["in_trash"] is True
        assert all(t["id"] != out["id"] for t in trips.listing(TODAY, conn)["trips"])
        assert creation.status(conn, out["id"]) is None

    def test_mexico_city_and_a_trip_the_app_did_not_set_up_are_refused(self, fake, conn):
        with pytest.raises(creation.Invalid):
            creation.trash(fake, scope.DEFAULT_TRIP_ID)
        other = fake.add_trip_row("Maui", "2027-01-01", "2027-01-05")
        discovery.watch(fake, TODAY)
        with pytest.raises(creation.Invalid):
            creation.trash(fake, other)
        assert fake.made(r"^(PATCH|DELETE) ") == 0

    def test_a_trip_still_being_set_up_is_refused(self, fake, conn, monkeypatch):
        out, _ = make(fake)
        monkeypatch.setitem(creation._running, out["id"], object())
        with pytest.raises(creation.Invalid):
            creation.trash(fake, out["id"])

    def test_a_failed_setup_can_be_trashed_and_takes_only_what_was_made(self, fake, conn):
        fake.fail(r"POST /databases", skip=2)
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "failed"
        creation.trash(fake, out["id"])
        assert fake.source_named("Places", out["id"]) is None and fake.source_named("Itinerary", out["id"]) is None
        assert fake.pages[out["id"]]["in_trash"] is True


# ── The watcher and the list ─────────────────────────────────────────────────

class TestWithTheWatcher:
    def test_the_watcher_leaves_a_trip_being_made_alone(self, fake, conn):
        fake.fail(r"POST /databases", skip=2)                       # Places and Itinerary exist; the setup stops
        out = creation.create(fake, REQUEST)
        assert out["setup"]["state"] == "failed"
        discovery.watch(fake, TODAY)
        row = conn.execute("SELECT kind, itinerary_ds, places_ds FROM trips WHERE id = ?", (out["id"],)).fetchone()
        assert (row["kind"], row["itinerary_ds"], row["places_ds"]) == ("idea", None, None)     # not a plan on half its databases

    def test_after_the_setup_the_watcher_agrees_with_it(self, fake, conn):
        out, row = make(fake)
        seen = discovery.watch(fake, TODAY)
        assert seen["failed"] == [] and seen["new"] == 0
        after = conn.execute("SELECT * FROM trips WHERE id = ?", (out["id"],)).fetchone()
        assert (after["kind"], after["itinerary_ds"], after["places_ds"]) == ("planned", row["itinerary_ds"], row["places_ds"])
        assert (after["timezone"], after["currency"]) == ("Europe/Paris", "EUR")            # read back from the row's columns

    def test_the_watcher_reads_a_trip_started_in_notions_columns_into_its_settings(self, fake, conn):
        fake.sources[TRAVEL_PLANS]["properties"].update({"Time zone": fake._schema("Time zone", "rich_text", {}),
                                                         "Home base": fake._schema("Home base", "place", {})})
        page_id = fake.add_trip_row("Oslo", "2027-05-01", "2027-05-04", Time_zone=("rich_text", "Europe/Oslo"),
                                    Home_base=("place", {"lat": 59.91, "lon": 10.75, "name": "Hotel"}))
        discovery.watch(fake, TODAY)
        row = conn.execute("SELECT timezone, home_lat, home_label FROM trips WHERE id = ?", (page_id,)).fetchone()
        assert (row["timezone"], row["home_lat"], row["home_label"]) == ("Europe/Oslo", 59.91, "Hotel")

    def test_mexico_citys_settings_are_never_written_by_a_read(self, fake, conn):
        mexico = scope.DEFAULT_TRIP_ID
        fake.pages[mexico] = {"object": "page", "id": mexico, "url": "u", "in_trash": False, "last_edited_time": "x",
                              "parent": {"type": "data_source_id", "data_source_id": TRAVEL_PLANS},
                              "properties": {"Name": fake._prop("title", "Mexico City"), "Time zone": fake._prop("rich_text", "Europe/Paris")}}
        fake.children[mexico] = []
        discovery._read_config(conn, {"id": mexico, "props": {"Time zone": "Europe/Paris"}})
        assert conn.execute("SELECT timezone FROM trips WHERE id = ?", (mexico,)).fetchone()["timezone"] is None


# ── The routes ───────────────────────────────────────────────────────────────

@pytest.fixture
def client(fake, monkeypatch):
    monkeypatch.setattr(routes, "Client", lambda: fake)
    app = FastAPI()
    app.include_router(routes.api_router, prefix="/api/trip")
    return TestClient(app)


class TestTheRoutes:
    def test_post_trips_makes_the_trip_and_the_list_shows_it(self, client, fake):
        r = client.post("/api/trip/trips", json=REQUEST)
        assert r.status_code == 200 and r.json()["created"] is True and r.json()["setup"]["state"] == "done"
        listed = client.get("/api/trip/trips", params={"today": "2026-11-11"}).json()
        assert [t["name"] for t in listed["trips"]] == ["Paris", "Mexico City"] or "Paris" in [t["name"] for t in listed["trips"]]
        assert next(t for t in listed["trips"] if t["name"] == "Paris")["setup"]["state"] == "done"

    def test_a_request_that_is_wrong_is_a_400_with_the_reason(self, client):
        r = client.post("/api/trip/trips", json={**REQUEST, "timezone": ""})
        assert r.status_code == 400 and "time zone" in r.json()["detail"]
        assert client.post("/api/trip/trips", json={**REQUEST, "currency": "pesos"}).status_code == 400

    def test_notion_refusing_is_a_502_carrying_notions_reason(self, client, fake):
        fake.fail(r"POST /pages", status=403, message="insert content is off")
        r = client.post("/api/trip/trips", json=REQUEST)
        assert r.status_code == 502 and "insert content is off" in r.json()["detail"]

    def test_setup_retries_a_failed_trip_and_trash_removes_what_was_made(self, client, fake, conn):
        fake.fail(r"POST /databases", skip=1)
        made = client.post("/api/trip/trips", json=REQUEST).json()
        assert made["setup"]["state"] == "failed"
        again = client.post("/api/trip/trips/{}/setup".format(made["id"]))
        assert again.status_code == 200 and again.json()["setup"]["state"] == "done"
        gone = client.post("/api/trip/trips/{}/trash".format(made["id"]))
        assert gone.status_code == 200 and gone.json()["trashed"] is True

    def test_unknown_and_refused_trips_are_404_and_400(self, client):
        assert client.post("/api/trip/trips/nope/setup").status_code == 404
        assert client.post("/api/trip/trips/nope/trash").status_code == 404
        assert client.post("/api/trip/trips/{}/trash".format(scope.DEFAULT_TRIP_ID)).status_code in (400, 404)
