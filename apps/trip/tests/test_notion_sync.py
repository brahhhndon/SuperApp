"""The Notion client, the sync, and the plan, end to end against a fake Notion.

The fake answers in the shapes developers.notion.com documents for version
2026-03-11 — data source objects with `database_parent`, paged query results
with `next_cursor`, property values keyed by type. Real sockets are never
opened: `httpx.MockTransport` is the whole server.
"""

import json
from datetime import date

import httpx
import pytest

from apps.trip import db as trip_db
from apps.trip import notion, plan, sync

ITIN = "6e2f0b22-0123-4567-89ab-cdef01234567"
PLACES = "7e3f0c33-0123-4567-89ab-cdef01234567"
TRIP_PAGE = "11111111-2222-3333-4444-555555555555"


def rt(text):
    return [{"type": "text", "text": {"content": text, "link": None}, "plain_text": text, "href": None}]


def page(pid, props, trashed=False):
    return {"object": "page", "id": pid, "url": "https://www.notion.so/" + pid.replace("-", ""),
            "last_edited_time": "2026-10-12T20:00:00.000Z", "in_trash": trashed, "properties": props}


def place(pid, name, hours="", how="", priority="🥇 Must"):
    return page(pid, {
        "Name": {"id": "title", "type": "title", "title": rt(name)},
        "Hours": {"id": "h", "type": "rich_text", "rich_text": rt(hours)},
        "How to book": {"id": "b", "type": "rich_text", "rich_text": rt(how)},
        "Priority": {"id": "p", "type": "select", "select": {"id": "x", "name": priority, "color": "red"}},
        "Reserve": {"id": "r", "type": "checkbox", "checkbox": True},
        "Zone": {"id": "z", "type": "select", "select": {"id": "y", "name": "Roma Norte", "color": "blue"}},
    })


def stop(pid, name, day, iso, time, booking, places=(), order=1):
    return page(pid, {
        "Stop": {"id": "title", "type": "title", "title": rt(name)},
        "Day": {"id": "d", "type": "select", "select": {"id": "q", "name": day, "color": "gray"}},
        "Date": {"id": "dt", "type": "date", "date": {"start": iso, "end": None, "time_zone": None}},
        "Time": {"id": "t", "type": "rich_text", "rich_text": rt(time)},
        "Order": {"id": "o", "type": "number", "number": order},
        "Kind": {"id": "k", "type": "select", "select": {"id": "e", "name": "Eat", "color": "red"}},
        "Booking": {"id": "bk", "type": "select", "select": {"id": "s", "name": booking, "color": "red"}},
        "Place": {"id": "pl", "type": "relation", "relation": [{"id": p} for p in places], "has_more": False},
        "Optional": {"id": "op", "type": "checkbox", "checkbox": False},
    })


def schema(names, parent_page=None):
    out = {"object": "data_source", "properties": {n: {"id": n, "name": n, "type": "rich_text"} for n in names},
           "parent": {"type": "database_id", "database_id": "db"}, "title": rt("x")}
    if parent_page:
        out["database_parent"] = {"type": "page_id", "page_id": parent_page}
    return out


ROSETTA_ID = "aaaaaaaa-0000-0000-0000-000000000001"
CONTRAMAR_ID = "aaaaaaaa-0000-0000-0000-000000000002"
PLACE_ROWS = [
    place(ROSETTA_ID, "Restaurante Rosetta", "Mon-Sat 13:00-17:30 & 18:30-23:00 · Closed: Sun",
          "OpenTable. Weekend dinners fill 4–6 weeks out."),
    place(CONTRAMAR_ID, "Contramar", "Mon-Fri 12:00-20:00; Sat-Sun 11:00-20:00",
          "OpenTable; 30-day window, so every trip date is open now."),
] + [place("bbbbbbbb-0000-0000-0000-{:012d}".format(i), "Filler {}".format(i)) for i in range(150)]

STOP_ROWS = [
    stop("cccccccc-0000-0000-0000-000000000001", "Contramar", "Tue Oct 27", "2026-10-27", "~2pm",
         "To book", [CONTRAMAR_ID]),
    stop("cccccccc-0000-0000-0000-000000000002", "Restaurante Rosetta", "Thu Oct 29", "2026-10-29",
         "Dinner", "To book", [ROSETTA_ID]),
    # The mistake the hours check exists for: Rosetta is shut on Sundays.
    stop("cccccccc-0000-0000-0000-000000000003", "Rosetta again", "Sun Oct 25", "2026-10-25",
         "Dinner", "Booked", [ROSETTA_ID]),
    stop("cccccccc-0000-0000-0000-000000000004", "Walk", "Sat Oct 24", "2026-10-24", "Morning",
         "No booking needed"),
    page("cccccccc-0000-0000-0000-000000000009", {}, trashed=True),
]


class FakeNotion:
    def __init__(self, rate_limit_once=False, hide=None, stop_rows=None, home=True):
        self.calls = []
        self.home = home
        self.rate_limit_once = rate_limit_once
        self.hide = hide
        self.stop_rows = STOP_ROWS if stop_rows is None else stop_rows

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path, request.headers.get("Notion-Version")))
        assert request.headers["Authorization"] == "Bearer secret_test"
        if self.rate_limit_once:
            self.rate_limit_once = False
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"code": "rate_limited"})
        path = request.url.path
        if self.hide and self.hide in path:
            return httpx.Response(404, json={"object": "error", "code": "object_not_found",
                                             "message": "Could not find data_source"})
        if path == "/v1/data_sources/" + ITIN:
            return httpx.Response(200, json=schema(sync.EXPECTED["itinerary"], TRIP_PAGE))
        if path == "/v1/data_sources/" + PLACES:
            # "Reserve" deliberately renamed, to see it reported.
            names = [n for n in sync.EXPECTED["places"] if n != "Reserve"] + ["Reserve?"]
            return httpx.Response(200, json=schema(names))
        if path == "/v1/pages/" + TRIP_PAGE:
            return httpx.Response(200, json=page(TRIP_PAGE, {
                "Trip": {"id": "title", "type": "title", "title": rt("Mexico City")}}))
        if path.startswith("/v1/blocks/") and path.endswith("/children") \
                and TRIP_PAGE.replace("-", "") in path.replace("-", ""):
            if not self.home:
                return httpx.Response(404, json={"code": "object_not_found", "message": path})
            text = "Staying at Calle Ejemplo 123, Depto 3, Roma Norte, 06700 CDMX · Home swap"
            return httpx.Response(200, json={"object": "list", "has_more": False, "next_cursor": None, "results": [
                {"object": "block", "id": "c1", "type": "callout", "has_children": False, "callout": {
                    "icon": {"type": "emoji", "emoji": "🏠"}, "rich_text": rt(text)}}]})
        if path.endswith("/query"):
            rows = self.stop_rows if ITIN in path else PLACE_ROWS
            body = json.loads(request.content or b"{}")
            start = int(body.get("start_cursor") or 0)
            size = body.get("page_size", 100)
            chunk = rows[start:start + size]
            more = start + size < len(rows)
            return httpx.Response(200, json={"object": "list", "results": chunk, "has_more": more,
                                             "next_cursor": str(start + size) if more else None,
                                             "type": "page_or_data_source"})
        return httpx.Response(404, json={"code": "object_not_found", "message": path})


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("TRIP_NOTION_ITINERARY", "collection://" + ITIN)
    monkeypatch.setenv("TRIP_NOTION_PLACES", PLACES.replace("-", ""))
    monkeypatch.setattr(notion.time, "sleep", lambda s: None)


def client_for(fake):
    return notion.Client("secret_test", http=httpx.Client(transport=httpx.MockTransport(fake)))


class TestTheClient:
    @pytest.mark.parametrize("given", [
        "collection://7e3f0c33-0123-4567-89ab-cdef01234567",
        "7e3f0c330123456789abcdef01234567",
        "https://www.notion.so/Places-7e3f0c330123456789abcdef01234567?pvs=4",
        "  7E3F0C33-0123-4567-89AB-CDEF01234567 ",
    ])
    def test_ids_are_accepted_however_they_are_pasted(self, given):
        assert notion.normalize_id(given) == PLACES

    def test_nothing_that_looks_like_an_id(self):
        assert notion.normalize_id("Mexico City") == ""
        assert notion.normalize_id(None) == ""

    def test_it_pages_to_the_end_and_skips_trashed_rows(self):
        fake = FakeNotion()
        rows = list(client_for(fake).query(PLACES))
        assert len(rows) == len(PLACE_ROWS)
        assert [c[1] for c in fake.calls].count("/v1/data_sources/{}/query".format(PLACES)) == 2
        assert {c[2] for c in fake.calls} == {notion.VERSION}

    def test_a_rate_limit_is_waited_out(self):
        fake = FakeNotion(rate_limit_once=True)
        assert list(client_for(fake).query(ITIN))
        assert len(fake.calls) == 2

    def test_a_page_not_shared_with_the_integration_says_how_to_fix_it(self):
        with pytest.raises(notion.NotionError, match="Connections") as caught:
            client_for(FakeNotion(hide=PLACES)).data_source(PLACES)
        assert caught.value.status == 404

    def test_a_bad_token_says_which_setting(self):
        def deny(request):
            return httpx.Response(401, json={"code": "unauthorized", "message": "API token is invalid."})
        c = notion.Client("secret_test", http=httpx.Client(transport=httpx.MockTransport(deny)))
        with pytest.raises(notion.NotionError, match="NOTION_TOKEN"):
            c.data_source(PLACES)

    def test_no_token_is_refused_before_any_request(self, monkeypatch):
        monkeypatch.delenv("NOTION_TOKEN", raising=False)
        with pytest.raises(notion.NotionError, match="NOTION_TOKEN"):
            notion.Client()


class TestPropertyValues:
    """Shapes from developers.notion.com/reference/page-property-values."""

    @pytest.mark.parametrize("prop,expected", [
        ({"type": "title", "title": rt("Pujol")}, "Pujol"),
        ({"type": "rich_text", "rich_text": rt("a") + rt("b")}, "ab"),
        ({"type": "rich_text", "rich_text": []}, ""),
        ({"type": "select", "select": None}, None),
        ({"type": "status", "status": {"name": "Booked"}}, "Booked"),
        ({"type": "multi_select", "multi_select": [{"name": "x"}, {"name": "y"}]}, ["x", "y"]),
        ({"type": "date", "date": {"start": "2026-10-23", "end": None, "time_zone": None}},
         {"start": "2026-10-23", "end": None, "time_zone": None}),
        ({"type": "date", "date": None}, None),
        ({"type": "checkbox", "checkbox": False}, False),
        ({"type": "number", "number": 3}, 3),
        ({"type": "url", "url": None}, None),
        ({"type": "relation", "relation": [{"id": "a"}], "has_more": False}, ["a"]),
        ({"type": "files", "files": [{"name": "t.pdf", "type": "file",
                                      "file": {"url": "https://s3/x", "expiry_time": "z"}}]},
         [{"name": "t.pdf", "url": "https://s3/x"}]),
        ({"type": "formula", "formula": {"type": "number", "number": 2.5}}, 2.5),
        ({"type": "rollup", "rollup": {}}, None),
        (None, None),
    ])
    def test_values(self, prop, expected):
        assert notion.value(prop) == expected


class TestSyncAndPlan:
    def test_a_sync_stores_the_trip_and_names_it(self, configured):
        result = sync.run(client_for(FakeNotion()))
        good = result["last_success"]
        assert good["trip_name"] == "Mexico City"
        assert good["itinerary_rows"] == 4            # the trashed row is not a stop
        assert good["place_rows"] == len(PLACE_ROWS)

    def test_a_home_callout_that_cannot_be_read_costs_the_card_not_the_sync(self, configured):
        result = sync.run(client_for(FakeNotion(home=False)))
        assert result["last_success"]["trip_name"] == "Mexico City"
        assert result["last_success"]["stay"] is None
        assert plan.build(date(2026, 10, 13))["trip"]["stay"] is None

    def test_a_renamed_column_is_reported_not_silently_blank(self, configured):
        result = sync.run(client_for(FakeNotion()))
        assert result["last_success"]["missing_properties"] == ["Places.Reserve"]

    def test_a_failed_sync_is_recorded_and_keeps_the_last_good_one(self, configured):
        sync.run(client_for(FakeNotion()))
        with pytest.raises(notion.NotionError):
            sync.run(client_for(FakeNotion(hide=ITIN)))
        state = sync.last()
        assert state["last_attempt"]["ok"] is False
        assert "Connections" in state["last_attempt"]["error"]
        assert state["last_success"]["trip_name"] == "Mexico City"
        assert plan.build(date(2026, 10, 13))["counts"]["stops"] == 4

    def test_unconfigured_is_refused_without_a_request(self, configured, monkeypatch):
        monkeypatch.delenv("TRIP_NOTION_PLACES")
        with pytest.raises(notion.NotionError, match="TRIP_NOTION_PLACES"):
            sync.run(client_for(FakeNotion()))

    def test_the_plan(self, configured):
        sync.run(client_for(FakeNotion()))
        result = plan.build(date(2026, 10, 13))

        from apps.trip import outside
        assert result["trip"] == {"name": "Mexico City", "start": "2026-10-24",
                                  "end": "2026-10-29", "days_until": 11,
                                  "timezone": "America/Mexico_City",
                                  "stay": {"address": "Calle Ejemplo 123, Depto 3, Roma Norte, 06700 CDMX",
                                           "note": "Home swap",
                                           "lat": outside.HOME[0], "lon": outside.HOME[1]}}
        assert [d["label"] for d in result["days"]] == ["Sat Oct 24", "Sun Oct 25",
                                                        "Tue Oct 27", "Thu Oct 29"]

        # Rosetta is past its lead time; Contramar's window is open. Late first.
        order = [(s["name"], s["booking"]["status"]) for s in result["to_book"]]
        assert order == [("Restaurante Rosetta", "late"), ("Contramar", "open")]

        # The booked Sunday dinner at a place closed on Sundays is the catch.
        assert [(i["stop"], i["status"]) for i in result["issues"]] == [("Rosetta again", "closed")]
        assert result["counts"] == {"stops": 4, "places": len(PLACE_ROWS), "booked": 1,
                                    "to_book": 2, "issues": 1}

    def test_before_any_sync_the_plan_says_so(self, configured):
        assert plan.build(date(2026, 10, 13))["synced"] is False
