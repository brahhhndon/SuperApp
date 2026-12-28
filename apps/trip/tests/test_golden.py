"""The trip's payloads, byte for byte, before and after trips got an id.

Multi-trip foundation (2026-11-11): `trip_id` now runs through the snapshot, the
sync, the plan, edits, research, the map and the calendar, defaulting to Mexico
City. Nothing a person sees may change, so this builds one representative
snapshot, asks every payload the change touches, and compares the answers with
`golden/payloads.json`, which was recorded on the code as it was before the
change (`GOLDEN_RECORD=1 pytest apps/trip/tests/test_golden.py` writes it; never
record it to make a failing run pass).

Rows are inserted by column name, so the same fixture ran against the schema
before the migration and after it.
"""

from __future__ import annotations

import json
import os
from datetime import date

import pytest

from apps.trip import calendar_sync, gist, nearby, plan, research, sync
from apps.trip import db as trip_db

TODAY = date(2026, 10, 28)
GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "payloads.json")

PLACES = [
    ("maguey", "Corazón de Maguey", "Restaurants", 19.35, -99.1625, {"Priority": "🥈 Worth it", "Hours": "Mon-Sun 13:00-23:00", "Notes": "x" * 400}),
    ("danzantes", "Los Danzantes", "Restaurants", 19.3499, -99.1628, {"Priority": "🥇 Must", "Score": 8, "Reserve": True, "Hours": "Tue-Sun 13:00-22:00 · Closed: Mon"}),
    ("avellaneda", "Café Avellaneda", "Cafés", 19.3497, -99.1617, {"Status": "Been"}),
    ("casa-azul", "Museo Frida Kahlo (Casa Azul)", "Sights & museums", 19.3551, -99.1625, {"How to book": "Tickets online."}),
    ("skipped", "Skipped place", "Bars & cantinas", 19.3498, -99.1619, {"Status": "Skip"}),
    ("far", "Pujol", "Restaurants", 19.4320, -99.1950, {"Priority": "🥇 Must", "Reserve": True}),
    ("nolocation", "Nowhere yet", "Cafés", None, None, {}),
]


def _place_props(name, kind, lat, lon, extra):
    props = {"Name": name, "Type": kind, **extra}
    if lat is not None:
        props["Location"] = {"lat": lat, "lon": lon, "address": name + ", CDMX", "google_place_id": "g-" + name[:3]}
    return props


STOPS = [
    ("s1", {"Stop": "Lunch at Corazón de Maguey", "Place": ["maguey"], "Date": {"start": "2026-10-28T19:00:00.000Z"},
            "Order": 1, "Booking": "No booking needed", "Kind": "Eat"}),
    ("s2", {"Stop": "Casa Azul", "Place": ["casa-azul"], "Date": {"start": "2026-10-28T21:00:00.000Z"}, "Order": 2,
            "Booking": "Booked", "Confirmation #": "ABC123", "Kind": "See"}),
    ("s3", {"Stop": "Dinner at Los Danzantes", "Place": ["danzantes"], "Date": {"start": "2026-10-29T01:30:00.000Z"},
            "Order": 3, "Booking": "To book", "Reservation status": "Not yet", "Kind": "Eat"}),
    ("s4", {"Stop": "Teotihuacán hot-air balloon", "Booking": "Booked", "Date": {"start": "2026-10-29T10:30:00.000Z"},
            "Order": 1, "Notes": "Pickup at the hotel."}),
    ("s5", {"Stop": "Free morning", "Date": {"start": "2026-10-30"}, "Optional": True, "Order": 1}),
]

GUIDE_ROWS = [
    ("days", "d1", {"Day": "Wed Oct 28", "Date": {"start": "2026-10-28"}, "Headline": "Coyoacán + Em's counter", "Warning": ""}),
    ("days", "d2", {"Day": "Thu Oct 29", "Date": {"start": "2026-10-29"}, "Headline": "Balloon morning", "Warning": ""}),
    ("muertos", "m1", {"Name": "Ofrenda tour", "Date": {"start": "2026-10-31"}, "Where": "Mixquic"}),
    ("crawls", "c1", {"Name": "Coyoacán", "Order": 1}),
    ("crawl_stops", "cs1", {"Stop": "1. Los Danzantes", "Crawl": ["c1"], "Place": ["danzantes"], "Step": 1}),
]


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    conn = trip_db.connect()
    rows = [("places", pid, _place_props(name, kind, lat, lon, extra)) for pid, name, kind, lat, lon, extra in PLACES]
    rows += [("itinerary", pid, props) for pid, props in STOPS] + GUIDE_ROWS
    for source, pid, props in rows:
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES (?, ?, ?, ?, ?)",
                     (source, pid, "https://notion.so/" + pid, "2026-10-20T10:00:00.000Z", json.dumps(props)))
    conn.execute("INSERT INTO syncs (started_at, finished_at, ok, trip_name, itinerary_rows, place_rows, missing_properties, "
                 "requests, changes, guide) VALUES ('2026-10-27T09:00:00Z', '2026-10-27T09:00:05Z', 1, 'Mexico City', 5, 7, "
                 "'[]', 12, '{\"first\": true}', '{\"days\": {\"rows\": 2}}')")
    conn.execute("INSERT INTO syncs (started_at, finished_at, ok, error, missing_properties) "
                 "VALUES ('2026-10-27T10:00:00Z', '2026-10-27T10:00:01Z', 0, 'Notion said no', '[]')")
    conn.execute("INSERT INTO research_runs (id, kind, state, started_at, finished_at, total, done, summary) "
                 "VALUES (1, 'hours', 'done', '2026-10-26T08:00:00Z', '2026-10-26T08:01:00Z', 2, 2, '2 ok')")
    conn.execute("INSERT INTO research_runs (id, kind, state, started_at, finished_at, total, done, summary) "
                 "VALUES (2, 'events', 'done', '2026-10-26T09:00:00Z', '2026-10-26T09:01:00Z', 1, 1, '1 event(s) found')")
    findings = [
        (1, "hours", "danzantes", "Los Danzantes", "confirmed", "Tue-Sun 13:00-22:00 · Closed: Mon", "Abierto", "https://e.x/1",
         "Source", "2026", "test", json.dumps({"why": "ok"})),
        (1, "hours", "maguey", "Corazón de Maguey", "differs", "Mon-Sat 13:00-23:00", "Cerrado domingos", "https://e.x/2",
         "Source", None, "test", json.dumps({"why": "sunday"})),
        (2, "event", "ofrenda|2026-10-31", "Ofrenda tour", "found", "2026-10-31", "quote", "https://e.x/3", "Source", None, "test",
         json.dumps({"event": {"date": "2026-10-31", "time": "18:00", "name": "Ofrenda tour"}})),
    ]
    for f in findings:
        conn.execute("INSERT INTO findings (run_id, kind, subject, name, status, found, quote, source_url, source_title, as_of, "
                     "provider, detail, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?, '2026-10-26T08:00:30Z')", f)
    conn.execute("INSERT INTO calendar_events (key, event_id, digest, summary, updated_at) "
                 "VALUES ('stop:s2', 'ev1', 'dg', 'Casa Azul', '2026-10-27T09:00:00Z')")
    conn.execute("INSERT INTO settings (key, value) VALUES ('created_stops', ?)", (json.dumps(["s5"]),))
    conn.execute("INSERT INTO settings (key, value) VALUES ('guide_sources', ?)", (json.dumps({"days": "ds-days"}),))
    conn.commit()
    conn.close()


def payloads():
    """Every payload the foundation touches, as JSON-safe data."""
    conn = trip_db.connect()
    try:
        built = plan.build(TODAY)
        out = {
            "plan": built,
            "plan_with_conn": plan.build(TODAY, conn=conn),
            "sync_last": sync.last(conn),
            "map": nearby.map_places(TODAY, 19 * 60, conn=conn),
            "search": nearby.search(19.35, -99.1625, TODAY, 20 * 60, "all", conn=conn),
            "latest_findings": research.latest_findings(conn),
            "visits": [research._visits(conn)[0], research._visits(conn)[1]],
            "hours_candidates": [[p, v] for p, v in research.hours_candidates(conn, TODAY, True)],
            "calendar_desired": calendar_sync.desired(built, TODAY),
            "note_for": [gist.note_for("maguey"), gist.note_for("s4"), gist.note_for("nope")],
            "created_stops": json.loads(conn.execute("SELECT value FROM settings WHERE key = 'created_stops'").fetchone()[0]),
            "page_counts": {r["source"]: r["n"] for r in conn.execute("SELECT source, COUNT(*) AS n FROM pages GROUP BY source")},
        }
    finally:
        conn.close()
    return json.loads(json.dumps(out, sort_keys=True, default=str))


# Mexico City's own settings as the plan now reports them in `config` (a key the plan gained in the
# new-trip change, 2026-11-11, so the web stops carrying them). The recorded golden is from before it
# existed: everything else in the plan must still be exactly as recorded, and `config` is checked here.
MEXICO_CITY_CONFIG = {"city": "Mexico City", "timezone": "America/Mexico_City", "currency": "MXN",
                      "currency_word": "pesos", "currency_symbol": "$", "fx_quote": "USD",
                      "home": {"lat": 19.43260, "lon": -99.13320, "label": None}, "is_default": True}


def test_the_plan_reports_mexico_citys_own_settings_in_config(snapshot):
    got = payloads()
    for key in ("plan", "plan_with_conn"):
        config = got[key]["config"]
        for name, value in MEXICO_CITY_CONFIG.items():
            if name == "currency_word":
                assert config[name].lower() == value
            elif name == "home":
                assert (config["home"]["lat"], config["home"]["lon"]) == (value["lat"], value["lon"])
            elif name != "currency_symbol":
                assert config[name] == value, name


def test_the_payloads_are_what_they_were_before_trips_had_an_id(snapshot):
    got = payloads()
    # The plan's new `config` key is the only change; take it out and the rest is byte for byte what was recorded.
    for key in ("plan", "plan_with_conn"):
        got[key].pop("config", None)
    # And every calendar event's `visibility` (2026-11-14: "private" for a private trip, test_calendar.py); this
    # snapshot's trip is not private, so each says "default", and the rest of each body is as recorded.
    for body in got["calendar_desired"].values():
        assert body.pop("visibility") == "default"
        assert body.pop("status") == "confirmed"                # 2026-12-24: one removed by hand can come back
    if os.environ.get("GOLDEN_RECORD") == "1":
        os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
        with open(GOLDEN, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, sort_keys=True, indent=1)
            f.write("\n")
        pytest.skip("recorded " + GOLDEN)
    with open(GOLDEN, encoding="utf-8") as f:
        want = json.load(f)
    # A stop with no Booking at no place was "to book" (2026-12-28: plan.wants_booking). It was one here.
    for key in ("plan", "plan_with_conn"):
        assert [s["name"] for s in want[key]["to_book"]] == ["Dinner at Los Danzantes", "Free morning"]
        want[key]["to_book"].pop()
        want[key]["counts"]["to_book"] -= 1
    assert sorted(got) == sorted(want)
    for key in want:
        assert got[key] == want[key], key
    # And as bytes, the way a phone would receive it.
    assert json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True)
