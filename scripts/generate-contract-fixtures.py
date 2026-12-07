#!/usr/bin/env python3
"""Generate checked-in frontend API contract fixtures from the real FastAPI app.

Usage:
    .venv-image/bin/python scripts/generate-contract-fixtures.py
    .venv-image/bin/python scripts/generate-contract-fixtures.py --check
"""
from __future__ import annotations

import argparse
import importlib.util
import itertools
import json
import os
import shutil
import sys
import tempfile
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = ROOT / "web" / "src" / "test" / "fixtures"
FIXED_TODAY = date(2026, 10, 22)
FIXED_NOW = datetime(2026, 10, 22, 8, 55, 0)


def _load_demo_seed():
    spec = importlib.util.spec_from_file_location(
        "demo_seed", ROOT / "scripts" / "demo-seed.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed_trip(demo_seed, today: date) -> None:
    """Seed trip tables with explicit columns compatible with trip schema migrations."""
    from apps.trip import db as trip_db

    trip_db.boot()
    start = today + timedelta(days=1)
    day = lambda n: (start + timedelta(days=n)).isoformat()
    places = [
        ("contramar", {"Name": "Contramar", "Type": "Restaurants", "Zone": "Roma Norte", "Priority": "🥇 Must",
                       "Hours": "Daily 12:30-18:30", "How to book": "OpenTable, 30 days out.", "Reserve": True,
                       "Score": 11, "Location": {"lat": 19.4192, "lon": -99.1650},
                       "Good for": ["Lunch"], "Michelin 2026": ["Recommended"],
                       "Price per person": "MX\\$500-800 (demo)", "Closed on trip days": "Open every trip day (regular hours)"}),
        ("almanegra", {"Name": "Almanegra Café", "Type": "Cafés", "Zone": "Roma Norte",
                       "Hours": "Daily 08:00-20:00", "Score": 7, "Location": {"lat": 19.4171, "lon": -99.1622}}),
    ]
    itinerary = [
        ("s1", {"Stop": "Coffee at Almanegra", "Place": ["almanegra"], "Date": {"start": day(0)}, "Order": 1,
                "Kind": "Eat", "Booking": "Booked"}),
        ("s2", {"Stop": "Lunch at Contramar", "Place": ["contramar"], "Date": {"start": day(1)}, "Order": 2,
                "Kind": "Eat", "Booking": "Booked", "Confirmation": "OT-DEMO-2210"}),
    ]
    days = [
        ("d1", {"Day": "Day 1", "Date": {"start": day(0)}, "Headline": "Arrive and walk Roma", "Warning": "",
                "High (°F)": 74, "Low (°F)": 54, "Rain chance (%)": 20, "Forecast": "Mostly sunny (demo)",
                "Sunrise / sunset": "06:33 / 18:09 (calc.)", "Bookings": "None", "Closures": "None announced"}),
    ]
    conn = trip_db.connect()
    with conn:
        for source, rows in (("places", places), ("itinerary", itinerary), ("days", days)):
            for pid, props in rows:
                conn.execute(
                    "INSERT INTO pages (source, id, url, edited, props) VALUES (?, ?, NULL, NULL, ?)",
                    (source, pid, json.dumps(props, ensure_ascii=False)),
                )
        conn.execute(
            "INSERT INTO syncs (finished_at, ok, trip_name, itinerary_rows, place_rows, missing_properties) "
            "VALUES ('2026-10-22T18:00:00Z', 1, 'Mexico City', ?, ?, '[]')",
            (len(itinerary), len(places)),
        )
    conn.close()


def collect_fixtures() -> Dict[str, Any]:
    """Boot the merged FastAPI app in a scratch temp dir and record real JSON payloads."""
    demo_seed = _load_demo_seed()
    tmp = tempfile.mkdtemp(prefix="superapp-contracts-")
    prev_env = os.environ.copy()
    try:
        demo_seed.clean_environment(tmp)
        demo_seed.block_network()
        for p in (str(ROOT), str(ROOT / "server")):
            if p not in sys.path:
                sys.path.insert(0, p)

        import main as server
        from app.routers import board as dining_board_router
        from app.services import board as dining_board_service
        from app.services import booking_window as dining_booking_window
        from app.services import drop_alarms as dining_drop_alarms
        from apps.money import db as money_db
        from apps.money import signals as money_signals
        from apps.money import store as money_store
        from apps.trip import when as trip_when
        from core import access as core_access
        from core.access import CSRF_HEADER, CSRF_VALUE
        from fastapi.testclient import TestClient

        orig_router_now = dining_board_router.now_local
        orig_board_now = dining_board_service.now_local
        orig_bw_now = dining_booking_window.now_local
        orig_alarm_now = dining_drop_alarms.now_local
        orig_money_now = money_store.now
        orig_money_signals_items = money_signals.items
        orig_trip_when_now = trip_when.now
        orig_uuid4 = uuid.uuid4
        orig_verify_jwt = core_access.verify_jwt
        orig_shadow = server._shadow
        uuid_seq = itertools.count(1)
        frozen_now = lambda: FIXED_NOW
        dining_board_router.now_local = frozen_now
        dining_board_service.now_local = frozen_now
        dining_booking_window.now_local = frozen_now
        dining_drop_alarms.now_local = frozen_now
        money_store.now = lambda: "2026-10-22T18:30:00Z"
        money_signals.items = lambda conn, today=None: orig_money_signals_items(conn, today or FIXED_TODAY)
        trip_when.now = lambda trip_id=None: FIXED_NOW
        uuid.uuid4 = lambda: uuid.UUID(int=next(uuid_seq))
        try:
            with TestClient(server.app, base_url="http://localhost", headers={CSRF_HEADER: CSRF_VALUE}) as c:
                ids = []
                for r in demo_seed.RESTAURANTS:
                    body = {k: v for k, v in r.items() if v is not None}
                    ids.append(demo_seed.ok(c.post("/api/dining/restaurants", json=body), "restaurant " + r["name"])["id"])
                nights = [
                    (FIXED_TODAY + timedelta(days=2), ids[2], "confirmed", "19:30"),
                    (FIXED_TODAY + timedelta(days=7), ids[2], "planned", None),
                    (FIXED_TODAY + timedelta(days=9), ids[4], "planned", None),
                    (FIXED_TODAY + timedelta(days=16), None, "planned", None),
                ]
                for when, rid, status, at in nights:
                    body = {"date": when.isoformat(), "status": status}
                    if rid:
                        body["restaurant_id"] = rid
                    else:
                        body["custom_name"] = "Anniversary: somewhere new"
                    night = demo_seed.ok(c.post("/api/dining/planned-nights", json=body), "planned night")
                    if at:
                        demo_seed.ok(c.patch(f"/api/dining/planned-nights/{night['id']}", json={"reservation_time": at}), "reservation time")
                demo_seed.seed_kitchen(c, FIXED_TODAY)
                demo_seed.seed_career(c)
                demo_seed.seed_city(c, FIXED_TODAY)
                _seed_trip(demo_seed, FIXED_TODAY)
                demo_seed.seed_money(FIXED_TODAY)
                mconn = money_db.connect()
                with mconn:
                    mconn.execute("UPDATE transactions SET first_seen = '2026-10-22T18:30:00Z', updated_at = '2026-10-22T18:30:00Z'")
                mconn.close()
                demo_seed.seed_outside(FIXED_TODAY)
                demo_seed.seed_vitals(c)
                demo_seed.pretend_trip_is_connected()

                month = FIXED_TODAY.strftime("%Y-%m")
                endpoints = {
                    "home.json": f"/api/home?at={FIXED_TODAY.isoformat()}T18:30:00",
                    "week-strip.json": f"/api/week-strip?around={FIXED_TODAY.isoformat()}",
                    "dining-board.json": "/api/dining/board",
                    "money-activity.json": "/api/money/activity?work=hide&kind=spend,refund&limit=15",
                    "money-category-purchases.json": (
                        f"/api/money/spending/category/purchases?category=eating_out&month={month}&limit=15"
                    ),
                }
                out: Dict[str, Any] = {}
                for filename, path in endpoints.items():
                    resp = c.get(path)
                    if resp.status_code >= 400:
                        raise RuntimeError(f"{path} -> {resp.status_code} {resp.text[:300]}")
                    out[filename] = resp.json()

                # Seed partner-specific privacy edge cases after recording owner fixtures:
                # a surprise night, a private Money purchase, and a hidden Money category.
                surprise_date = (FIXED_TODAY + timedelta(days=1)).isoformat()
                surprise_night = demo_seed.ok(
                    c.post(
                        "/api/dining/planned-nights",
                        json={"date": surprise_date, "restaurant_id": ids[1], "status": "confirmed", "surprise": True},
                    ),
                    "surprise night",
                )
                demo_seed.ok(
                    c.patch(
                        f"/api/dining/planned-nights/{surprise_night['id']}",
                        json={"reservation_time": "20:00"},
                    ),
                    "surprise night time",
                )
                mconn = money_db.connect()
                with mconn:
                    tx_rows = mconn.execute(
                        "SELECT id, category FROM transactions "
                        "WHERE private = 0 AND work = 0 AND kind = 'spend' AND category IS NOT NULL "
                        "ORDER BY date DESC, id DESC LIMIT 2"
                    ).fetchall()
                    if len(tx_rows) >= 1:
                        mconn.execute(
                            "UPDATE transactions SET private = 1, private_label = 'Secret gift' WHERE id = ?",
                            (tx_rows[0]["id"],),
                        )
                    if len(tx_rows) >= 2:
                        mconn.execute(
                            "UPDATE categories SET hidden = 1 WHERE id = ?",
                            (tx_rows[1]["category"],),
                        )
                mconn.close()

                os.environ.update({
                    "CF_TEAM_DOMAIN": "someteam",
                    "CF_ACCESS_AUD": "aud",
                    "CF_ACCESS_ALLOWED_EMAILS": "owner@example.invalid",
                    "CF_ACCESS_PARTNER_EMAILS": "partner@example.invalid",
                    "TRUSTED_NETWORKS": "100.64.0.0/10",
                })
                os.environ.pop("TRUST_LOOPBACK", None)
                server._shadow = None
                core_access.verify_jwt = lambda token, cfg: (
                    {"email": "partner@example.invalid"} if token == "partner" else {"email": "owner@example.invalid"}
                )
                pc = TestClient(
                    server.app,
                    base_url="http://localhost",
                    client=("203.0.113.9", 5000),
                    headers={CSRF_HEADER: CSRF_VALUE, "Cf-Access-Jwt-Assertion": "partner"},
                )
                partner_endpoints = {
                    "partner-home.json": f"/api/home?at={FIXED_TODAY.isoformat()}T18:30:00",
                    "partner-week-strip.json": f"/api/week-strip?around={FIXED_TODAY.isoformat()}",
                    "partner-day.json": f"/api/day/{surprise_date}",
                    "partner-money-activity.json": "/api/money/activity?limit=15",
                }
                for filename, path in partner_endpoints.items():
                    resp = pc.get(path)
                    if resp.status_code >= 400:
                        raise RuntimeError(f"partner {path} -> {resp.status_code} {resp.text[:300]}")
                    out[filename] = resp.json()
                return out
        finally:
            server._shadow = orig_shadow
            core_access.verify_jwt = orig_verify_jwt
            dining_board_router.now_local = orig_router_now
            dining_board_service.now_local = orig_board_now
            dining_booking_window.now_local = orig_bw_now
            dining_drop_alarms.now_local = orig_alarm_now
            money_store.now = orig_money_now
            money_signals.items = orig_money_signals_items
            trip_when.now = orig_trip_when_now
            uuid.uuid4 = orig_uuid4
    finally:
        os.environ.clear()
        os.environ.update(prev_env)
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify committed fixtures match server output.")
    args = parser.parse_args()

    fixtures = collect_fixtures()
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    if args.check:
        mismatches = []
        for name, data in fixtures.items():
            path = FIXTURES_DIR / name
            rendered = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
            if not path.exists() or path.read_text(encoding="utf-8") != rendered:
                mismatches.append(name)
        if mismatches:
            print("Contract fixtures out of date:", ", ".join(mismatches), file=sys.stderr)
            return 1
        print(f"Contract fixtures verified ({len(fixtures)} files).")
        return 0

    for name, data in fixtures.items():
        path = FIXTURES_DIR / name
        rendered = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        path.write_text(rendered, encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
