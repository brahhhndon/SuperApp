"""What every consumer of the trip says during Mexico City's trip, byte for byte, before and after they follow the current trip.

Trips in Notion, step 5 (2026-11-11): Today, Home, the brief, the review's facts, Needs-you,
search, the MCP tools, meaning, Money's trip source and the digest and alert jobs used to ask
for "the" trip, which was Mexico City. They now ask for the current one. While Mexico City IS
the current trip (as it is in this fixture, on 2026-10-28) nothing any of them says may change,
so this builds one snapshot, asks each of them, and compares the answers with
`golden/trip_consumers.json`, recorded on the code as it was before the change
(`GOLDEN_RECORD=1 pytest server/tests/test_trip_consumers_golden.py` writes it; never record it
to make a failing run pass).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "server") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "server"))

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "trip_consumers.json")
TODAY = date(2026, 10, 28)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """The merged app with a Mexico City snapshot in its trip database."""
    root = tmp_path_factory.mktemp("consumers")
    values = {
        "DINING_DB_PATH": str(root / "dining.db"), "KITCHEN_DB_PATH": str(root / "kitchen.db"),
        "PUSH_DB_PATH": str(root / "push.db"), "DIGEST_DIR": str(root / "digests"),
        "SCHEDULES_DB_PATH": str(root / "schedules.db"), "TRIP_DB_PATH": str(root / "trip.db"),
        "MONEY_DB_PATH": str(root / "money.db"), "MONEY_SYNC_ENABLED": "false",
        "MIRROR_DB_PATH": str(root / "mirror.db"), "SEED_ON_STARTUP": "false", "BACKUP_ENABLED": "false",
        "BRIEF_PUSH_ENABLED": "false", "TRIP_DIGEST_ENABLED": "false", "MODEL_CHECK_ENABLED": "false",
        "TRIP_PUSH_ALERTS_ENABLED": "false", "TRIP_WATCH_ENABLED": "false", "TRIP_FLIGHTS_ENABLED": "false",
    }
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    import main
    from apps.trip import config as trip_config
    from apps.trip import db as trip_db
    from apps.trip.tests.test_golden import GUIDE_ROWS, PLACES, STOPS, _place_props

    # The trip database's path is bound when its module is first imported, which another test
    # file may have done already: point it at this fixture's own, as test_golden's fixture does.
    patch = pytest.MonkeyPatch()
    patch.setattr(trip_db, "DB_PATH", str(root / "trip.db"))
    patch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    trip_config.clear_cache()

    with TestClient(main.app, headers={"X-Requested-With": "XMLHttpRequest"}) as client:
        conn = trip_db.connect()
        rows = [("places", pid, _place_props(name, kind, lat, lon, extra)) for pid, name, kind, lat, lon, extra in PLACES]
        rows += [("itinerary", pid, props) for pid, props in STOPS] + GUIDE_ROWS
        for source, pid, props in rows:
            conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES (?, ?, ?, ?, ?)",
                         (source, pid, "https://notion.so/" + pid, "2026-10-20T10:00:00.000Z", json.dumps(props)))
        conn.execute("INSERT INTO syncs (started_at, finished_at, ok, trip_name, itinerary_rows, place_rows, "
                     "missing_properties, requests, changes, guide) VALUES ('2026-10-27T09:00:00Z', "
                     "'2026-10-27T09:00:05Z', 1, 'Mexico City', 5, 7, '[]', 12, '{\"first\": true}', '{}')")
        conn.commit()
        conn.close()
        yield main, client
    patch.undo()
    trip_config.clear_cache()
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _payloads(world) -> dict:
    main, client = world
    from apps.trip import alerts, digest, when
    from core import notify, push
    from server import attention, meaning, money_trips
    from server import mcp as mcp_server

    out: dict = {}
    out["day"] = client.get("/api/day/" + TODAY.isoformat()).json()["trip"]
    home = client.get("/api/home", params={"at": "2026-10-28T12:00:00"}).json()
    out["home"] = {"tile": home["tiles"]["trip"], "hero": home.get("hero"), "trip": home.get("trip")}
    out["brief"] = client.get("/api/brief", params={"today": TODAY.isoformat()}).json()
    facts = main._review_facts(TODAY, date(2026, 10, 26), date(2026, 11, 3))
    out["review_facts"] = {"trip": facts["trips"][0]}
    tz = when.now().tzinfo
    out["attention"] = attention.trip_deadlines(datetime(2026, 10, 28, 12, 0, tzinfo=tz))
    out["search"] = {q: client.post("/api/search", json={"q": q}).json()["results"].get("trip")
                     for q in ("danzantes", "casa azul", "balloon", "nowhere")}
    reach = main._mcp_reach()
    # The trip part of each day, for the days around the trip: the other sections' parts of a day
    # hold whatever other tests left in their databases, which is not what this is about.
    days = mcp_server.whats_on(reach, {"from": "2026-10-26", "days": 5})["days"]
    out["mcp"] = {
        "whats_on_trip": [{"date": d["date"], "trip": d["trip"]} for d in days],
        "get_place": mcp_server.get_place(reach, {"name": "Los Danzantes"}),
        "search": mcp_server.search(reach, {"query": "danzantes"}),
    }
    out["meaning"] = meaning._trip()
    out["money_trip"] = money_trips.current_trip()

    # The two scheduled jobs on a day inside the trip, with nothing leaving the box.
    saved = (notify.listening, push.subscriptions)
    notify.listening = lambda kind=None: False
    push.subscriptions = lambda *a, **k: []
    try:
        out["digest_job"] = digest.run_digest_job(TODAY)
        tz_now = datetime(2026, 10, 28, 12, 0, tzinfo=tz)
        out["alerts_job"] = alerts.run_alerts_job(tz_now)
    finally:
        notify.listening, push.subscriptions = saved
    return json.loads(json.dumps(out, sort_keys=True, default=str))


def test_during_mexico_citys_trip_every_consumer_says_what_it_said(world):
    got = _payloads(world)
    if os.environ.get("GOLDEN_RECORD"):
        os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
        with open(GOLDEN, "w") as handle:
            json.dump(got, handle, indent=1, sort_keys=True)
        pytest.skip("recorded")
    with open(GOLDEN) as handle:
        want = json.load(handle)
    # "Free morning" is no longer something to book (2026-12-28: apps/trip/plan.wants_booking).
    tile = want["home"]["tile"]
    assert tile["more"] == "3 stops left today · 2 to book"
    tile["more"] = "3 stops left today · 1 to book"
    # The sentence's pieces, sent beside it since 2027-01-01 (server/brief.py `answer`); its words are as they were.
    assert (got["brief"].pop("titles"), got["brief"].pop("ending")) == ([""], "nothing else planned here")
    assert sorted(got) == sorted(want)
    for key in want:
        assert got[key] == want[key], key
