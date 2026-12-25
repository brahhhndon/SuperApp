"""Several recurring streams per shop (gameplan item 15, 2026-11-06).

Monarch allows one recurring per merchant, and its users' most-cited
complaint is Amazon Prime ($14.99 a month) beside ordinary Amazon orders.
Copilot lets a recurring have an amount range ($9 to $10) and a window around
its date, so a bill that posts a few days early, or varies, still matches
(help.copilot.money "Create recurrings", "Multiple recurrings for the same
merchant"). Here: Prime among random orders, a bill four days early, a
utility with a range, the detector beside your streams, the migration that
lets a shop have several, and the privacy walk over them.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from apps.money import db, recurring, signals, sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_holding, add_login, insert, plaid_tx
from core import migrate

AMAZON = dict(merchant="Amazon", entity="ent-amazon", primary="GENERAL_MERCHANDISE",
              detailed="GENERAL_MERCHANDISE_ONLINE_MARKETPLACES")
VERIZON = dict(merchant="Verizon", primary="RENT_AND_UTILITIES", detailed="RENT_AND_UTILITIES_TELEPHONE")
CONED = dict(merchant="Con Edison", primary="RENT_AND_UTILITIES",
             detailed="RENT_AND_UTILITIES_GAS_AND_ELECTRICITY")
SPOTIFY = dict(merchant="Spotify", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_MUSIC_AND_AUDIO")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def checking(conn):
    return add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=5000,
                       available=5000, name="Checking")


def _add(conn, account, *charges, **shop):
    """(day, amount[, bank name]) charges at one shop, sorted as a sync would."""
    ids = insert(conn, *[plaid_tx(account, c[1], c[0], name=c[2] if len(c) > 2 else None, **shop) for c in charges])
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    return ids


def _mark(client, tx, today, **body):
    body.setdefault("cadence", "monthly")
    body.setdefault("kind", "subscription")
    r = client.post("/api/money/transactions/{}/repeats".format(tx), params={"today": today}, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _detect(conn, day):
    recurring.detect(conn, day)
    conn.commit()


def _row(conn, stream_id):
    return conn.execute("SELECT * FROM recurring WHERE id = ?", (stream_id,)).fetchone()


# ── Amazon Prime among ordinary Amazon orders ────────────────────────────────

PRIME = [("2026-07-23", 14.99), ("2026-08-23", 14.99), ("2026-09-23", 14.99), ("2026-10-23", 14.99)]
ORDERS = [("2026-07-02", 42.10), ("2026-08-11", 87.35), ("2026-08-23", 23.99),   # same day as Prime
          ("2026-09-05", 14.50),                                                 # Prime's price, off its day
          ("2026-10-09", 31.20), ("2026-10-30", 15.25)]


@pytest.fixture
def amazon(conn, checking):
    prime = _add(conn, checking, *[(d, a, "AMAZON PRIME*PR1M3") for d, a in PRIME], **AMAZON)
    orders = _add(conn, checking, *[(d, a, "AMZN MKTP US*7Y1") for d, a in ORDERS], **AMAZON)
    music = _add(conn, checking, ("2026-09-15", 10.99, "AMAZON MUSIC*M5"), ("2026-10-15", 10.99, "AMAZON MUSIC*M5"),
                 **AMAZON)
    _detect(conn, date(2026, 10, 31))
    return {"prime": prime, "orders": orders, "music": music}


class TestAmazonPrimeBesideOrdinaryOrders:
    def test_prime_takes_only_its_own_charges(self, conn, client, amazon):
        assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 0    # orders hide its rhythm
        said = _mark(client, amazon["prime"][-1], "2026-10-31")
        stream = said["stream"]
        assert (stream["source"], stream["last_amount"], stream["average"], stream["variable"]) == (
            "you", 14.99, 14.99, 0)
        row = _row(conn, stream["id"])
        # Four Prime charges; not the $23.99 order the same day, not the $14.50
        # one mid-month, not the $15.25 a week later.
        assert (row["first_date"], row["last_date"], row["next_date"], row["count"]) == (
            "2026-07-23", "2026-10-23", "2026-11-23", 4)

        # An ordinary order is nobody's, and its sheet offers another stream.
        order = client.get("/api/money/transactions/{}/repeats".format(amazon["orders"][1])).json()
        assert order["stream"] is None and [o["id"] for o in order["others"]] == [stream["id"]]
        assert client.get("/api/money/transactions/{}/repeats".format(amazon["prime"][0])).json()["stream"]["id"] \
            == stream["id"]

    def test_two_streams_one_shop_move_on_by_their_own_charges(self, conn, client, amazon):
        prime = _mark(client, amazon["prime"][-1], "2026-10-31")["stream"]["id"]
        music = _mark(client, amazon["music"][-1], "2026-10-31")["stream"]["id"]   # Another one from this shop
        assert prime != music
        assert conn.execute("SELECT COUNT(*) FROM recurring WHERE merchant_key = "
                            "(SELECT merchant_key FROM transactions WHERE id = ?)", (amazon["prime"][0],)).fetchone()[0] == 2

        _add(conn, "chk", ("2026-11-02", 56.40, "AMZN MKTP US*8Q2"), ("2026-11-15", 10.99, "AMAZON MUSIC*M5"),
             ("2026-11-23", 14.99, "AMAZON PRIME*PR1M3"), **AMAZON)
        _detect(conn, date(2026, 11, 25))
        assert tuple(_row(conn, prime)[k] for k in ("last_date", "next_date", "count", "status")) == (
            "2026-11-23", "2026-12-23", 5, "established")
        assert tuple(_row(conn, music)[k] for k in ("last_date", "next_date", "count", "last_amount")) == (
            "2026-11-15", "2026-12-15", 3, 10.99)
        # The orders found no stream of their own.
        assert conn.execute("SELECT COUNT(*) FROM recurring WHERE source = 'found'").fetchone()[0] == 0

        listed = client.get("/api/money/recurring").json()
        assert sorted((s["name"], s["last_amount"]) for s in listed["items"]) == [("Amazon", 10.99), ("Amazon", 14.99)]
        assert (listed["subscriptions_count"], listed["subscriptions_monthly"]) == (2, 25.98)

        coming = client.get("/api/money/overview", params={"today": "2026-12-14"}).json()["coming"]
        assert [(c["name"], c["date"], c["amount"]) for c in coming if c["source"] == "recurring"] == [
            ("Amazon", "2026-12-15", 10.99), ("Amazon", "2026-12-23", 14.99)]
        leaving = client.get("/api/money/safe", params={"today": "2026-12-14"}).json()["leaving"]
        assert sorted(x["id"] for x in leaving if x["source"] == "recurring") == sorted([prime, music])

        # The forecast runs both forward, and only their charges leave
        # everyday spending: the orders since Aug 27 ($14.50, $31.20,
        # $15.25, $56.40) are still everyday, $117.35 over 90 days.
        cast = client.get("/api/money/forecast", params={"today": "2026-11-25"}).json()
        assert [(e["date"], e["amount"]) for e in cast["events"] if e["date"] <= "2026-12-31"] == [
            ("2026-12-15", -10.99), ("2026-12-23", -14.99)]
        assert cast["everyday_per_day"] == 1.3

    def test_cancelling_prime_is_not_raised_by_the_next_order(self, conn, client, amazon):
        prime = _mark(client, amazon["prime"][-1], "2026-10-31")["stream"]["id"]
        client.patch("/api/money/recurring/{}".format(prime), json={"answer": "cancelled"})
        conn.execute("UPDATE recurring SET answered_at = '2026-11-01T12:00:00Z' WHERE id = ?", (prime,))
        conn.commit()
        _add(conn, "chk", ("2026-11-04", 64.00, "AMZN MKTP US*9Z"), **AMAZON)
        assert signals.cancelled_charging(conn, date(2026, 11, 5)) == []
        _add(conn, "chk", ("2026-11-23", 14.99, "AMAZON PRIME*PR1M3"), **AMAZON)
        [item] = signals.cancelled_charging(conn, date(2026, 11, 24))
        assert item["title"] == "Amazon charged after you cancelled" and "14.99" in item["detail"]


# ── A bill that posts early, and a utility that varies ───────────────────────

class TestTheWindowAndTheRange:
    def test_a_bill_four_days_early_still_counts(self, conn, client, checking):
        ids = _add(conn, checking, ("2026-08-10", 85.0), ("2026-09-10", 85.0), ("2026-10-10", 85.0), **VERIZON)
        stream = _mark(client, ids[-1], "2026-10-12", kind="bill")["stream"]
        early = _add(conn, checking, ("2026-11-06", 85.0), **VERIZON)[0]
        _detect(conn, date(2026, 11, 8))
        row = _row(conn, stream["id"])
        assert (row["last_date"], row["next_date"], row["count"], row["status"]) == (
            "2026-11-06", "2026-12-06", 4, "established")
        assert client.get("/api/money/transactions/{}/repeats".format(early)).json()["stream"]["id"] == stream["id"]

    def test_a_window_you_narrowed_leaves_an_early_charge_out(self, conn, client, checking):
        ids = _add(conn, checking, ("2026-08-10", 85.0), ("2026-09-10", 85.0), ("2026-10-10", 85.0), **VERIZON)
        stream = _mark(client, ids[-1], "2026-10-12", kind="bill", day_window=2)["stream"]
        assert stream["day_window"] == 2
        early = _add(conn, checking, ("2026-11-06", 85.0), **VERIZON)[0]
        _detect(conn, date(2026, 11, 8))
        row = _row(conn, stream["id"])
        assert (row["last_date"], row["next_date"], row["count"]) == ("2026-10-10", "2026-11-10", 3)
        seen = client.get("/api/money/transactions/{}/repeats".format(early)).json()
        assert seen["stream"] is None and [o["id"] for o in seen["others"]] == [stream["id"]]
        # The next one on its day moves it on.
        _add(conn, checking, ("2026-12-10", 85.0), **VERIZON)
        _detect(conn, date(2026, 12, 11))
        assert (_row(conn, stream["id"])["last_date"], _row(conn, stream["id"])["count"]) == ("2026-12-10", 4)

    def test_a_utility_with_a_range_takes_its_swings_and_nothing_outside(self, conn, client, checking):
        ids = _add(conn, checking, ("2026-08-14", 96.12), ("2026-09-14", 131.40), ("2026-10-14", 84.75), **CONED)
        _detect(conn, date(2026, 10, 15))
        found = conn.execute("SELECT * FROM recurring").fetchone()
        assert (found["source"], found["variable"]) == ("found", 1)
        said = _mark(client, ids[-1], "2026-10-15", kind="bill", amount_min=80, amount_max=140)["stream"]
        assert said["id"] == found["id"]                       # the one found, now yours, with your range
        row = _row(conn, said["id"])
        assert (row["source"], row["amount_min"], row["amount_max"], row["variable"], row["count"], row["average"]) == (
            "you", 80, 140, 1, 3, 104.09)

        # A $210 charge there (outside the range) neither moves it nor
        # breaks it; $138.20 a day early does, with no "price change".
        _add(conn, checking, ("2026-11-03", 210.0), ("2026-11-13", 138.20), **CONED)
        _detect(conn, date(2026, 11, 15))
        row = _row(conn, said["id"])
        assert (row["last_date"], row["next_date"], row["count"], row["last_amount"], row["average"]) == (
            "2026-11-13", "2026-12-13", 4, 138.20, 118.12)
        assert (row["previous_amount"], row["price_changed_on"]) == (None, None)
        assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 1
        cast = client.get("/api/money/forecast", params={"today": "2026-11-15"}).json()
        assert [e["amount"] for e in cast["events"] if e["date"] == "2026-12-13"] == [-118.12]

    @pytest.mark.parametrize("body, words", [
        ({"amount_min": 90, "amount_max": 140}, "outside that range"),
        ({"amount_min": 80}, "both ends"),
        ({"amount_min": 140, "amount_max": 80}, "smaller amount to the larger"),
        ({"amount_min": 0, "amount_max": 90}, "above $0"),
        ({"amount_min": "lots", "amount_max": 90}, "dollar amounts"),
        ({"day_window": 16}, "from 0 to 15"),
        ({"day_window": 2.5}, "whole number"),
        ({"cadence": "weekly", "day_window": 4}, "from 0 to 3"),
    ])
    def test_what_it_refuses(self, conn, client, checking, body, words):
        tx = _add(conn, checking, ("2026-10-14", 84.75), **CONED)[0]
        r = client.post("/api/money/transactions/{}/repeats".format(tx),
                        json=dict({"cadence": "monthly", "kind": "bill"}, **body))
        assert r.status_code == 400 and words in r.json()["detail"], r.text
        assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 0


# ── Undo of "This repeats" puts back exactly what was there ──────────────────

def _undo(client, tx, said):
    r = client.post("/api/money/transactions/{}/repeats/undo".format(tx), json=said["undo"])
    assert r.status_code == 200, r.text
    return r.json()


class TestUndo:
    def test_a_stream_the_tap_made_goes(self, conn, client, amazon):
        prime = _mark(client, amazon["prime"][-1], "2026-10-31")
        assert (prime["undo"]["created"], prime["undo"]["before"]) == (True, None)
        music = _mark(client, amazon["music"][-1], "2026-10-31")
        back = _undo(client, amazon["music"][-1], music)
        assert back["stream"] is None and [o["id"] for o in back["others"]] == [prime["stream"]["id"]]
        assert [r["id"] for r in conn.execute("SELECT id FROM recurring")] == [prime["stream"]["id"]]

    def test_a_found_stream_you_called_not_recurring_comes_back_as_it_was(self, conn, client, checking):
        ids = _add(conn, checking, *[("2026-{:02d}-03".format(m), 15.49) for m in (8, 9, 10)],
                   merchant="Netflix", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
        _detect(conn, date(2026, 10, 10))
        found = conn.execute("SELECT * FROM recurring").fetchone()
        client.patch("/api/money/recurring/{}".format(found["id"]), json={"answer": "not_one"})
        before = tuple(_row(conn, found["id"]))
        assert (_row(conn, found["id"])["source"], _row(conn, found["id"])["answer"]) == ("found", "not_one")

        said = _mark(client, ids[-1], "2026-10-10", cadence="yearly", kind="bill", amount_min=15, amount_max=16,
                     day_window=20)
        changed = _row(conn, found["id"])
        assert (changed["source"], changed["answer"], changed["cadence"], changed["kind"], changed["day_window"]) == (
            "you", "yes", "yearly", "bill", 20)
        assert (said["undo"]["created"], said["undo"]["stream_id"]) == (False, found["id"])
        assert "name" not in said["undo"]["before"] and "merchant_key" not in said["undo"]["before"]

        back = _undo(client, ids[-1], said)
        assert tuple(_row(conn, found["id"])) == before                 # every column, its id too
        assert back["stream"]["answer"] == "not_one"
        assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 1

    def test_one_of_yours_gets_back_its_range_and_window(self, conn, client, checking):
        ids = _add(conn, checking, ("2026-08-14", 96.12), ("2026-09-14", 131.40), ("2026-10-14", 84.75), **CONED)
        first = _mark(client, ids[-1], "2026-10-15", kind="bill", amount_min=80, amount_max=140, day_window=3)
        before = tuple(_row(conn, first["stream"]["id"]))
        again = _mark(client, ids[-1], "2026-10-15", kind="subscription")         # range and window dropped
        assert _row(conn, first["stream"]["id"])["amount_min"] is None
        _undo(client, ids[-1], again)
        assert tuple(_row(conn, first["stream"]["id"])) == before

    def test_it_touches_only_this_purchases_shop_and_refuses_a_made_up_undo(self, conn, client, amazon, checking):
        prime = _mark(client, amazon["prime"][-1], "2026-10-31")
        other = _add(conn, checking, ("2026-10-14", 84.75), **CONED)[0]
        r = client.post("/api/money/transactions/{}/repeats/undo".format(other), json=prime["undo"])
        assert r.status_code == 404
        r = client.post("/api/money/transactions/{}/repeats/undo".format(amazon["prime"][-1]),
                        json={"stream_id": prime["stream"]["id"], "created": False, "before": {"answer": "yes"}})
        assert r.status_code == 400 and "missing" in r.json()["detail"]
        assert _row(conn, prime["stream"]["id"]) is not None


# ── The detector beside your streams ─────────────────────────────────────────

class TestDetectorCoexistence:
    def test_marking_one_stream_lets_the_detector_find_the_other(self, conn, client, checking):
        plan = _add(conn, checking, *[("2026-{:02d}-20".format(m), 11.99) for m in (7, 8, 9, 10)], **SPOTIFY)
        extra = _add(conn, checking, *[("2026-{:02d}-05".format(m), 4.99) for m in (7, 8, 9, 10)], **SPOTIFY)
        _detect(conn, date(2026, 10, 25))
        # Together they look like one stream twice a month at a swinging
        # price: not a subscription, so nothing is found.
        assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 0

        mine = _mark(client, extra[-1], "2026-10-25")["stream"]
        _detect(conn, date(2026, 10, 25))
        rows = {r["source"]: r for r in conn.execute("SELECT * FROM recurring")}
        assert rows["you"]["id"] == mine["id"] and (rows["you"]["count"], rows["you"]["last_amount"]) == (4, 4.99)
        assert (rows["found"]["cadence"], rows["found"]["status"], rows["found"]["count"],
                rows["found"]["last_amount"]) == ("monthly", "established", 4, 11.99)

        # Each purchase knows its own; the sheet of one lists the other.
        sheet = client.get("/api/money/transactions/{}/repeats".format(plan[-1])).json()
        assert (sheet["stream"]["source"], [o["id"] for o in sheet["others"]]) == ("found", [mine["id"]])

        # Marking the found one makes it yours: two of yours, none found, and
        # the detector does not find a third from charges they took.
        _mark(client, plan[-1], "2026-10-25", kind="bill")
        _detect(conn, date(2026, 10, 25))
        assert sorted((r["source"], r["kind"], r["last_amount"]) for r in conn.execute("SELECT * FROM recurring")) == [
            ("you", "bill", 11.99), ("you", "subscription", 4.99)]

    def test_the_detector_still_finds_one_stream_a_shop(self, conn, checking):
        _add(conn, checking, *[("2026-{:02d}-20".format(m), 11.99) for m in (7, 8, 9, 10)], **SPOTIFY)
        _detect(conn, date(2026, 10, 25))
        _detect(conn, date(2026, 10, 26))
        assert conn.execute("SELECT COUNT(*) FROM recurring").fetchone()[0] == 1
        row = conn.execute("SELECT * FROM recurring").fetchone()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, cadence, average, last_amount, "
                         "first_date, last_date, count, status) VALUES (?, ?, 'out', 'monthly', 1, 1, '2026-01-01', "
                         "'2026-01-01', 1, 'early')", (row["merchant_key"], row["account_id"]))


# ── The migration ────────────────────────────────────────────────────────────

def test_migration_keeps_every_stream_its_id_and_your_answers(tmp_path):
    before = tmp_path / "to-008"
    before.mkdir()
    for name in sorted(os.listdir(db.MIGRATIONS_DIR)):
        if name.endswith(".sql") and name < "009":
            shutil.copy(os.path.join(db.MIGRATIONS_DIR, name), str(before / name))
    conn = sqlite3.connect(str(tmp_path / "old.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    migrate.run(conn, str(before))
    conn.execute("INSERT INTO logins (id, item_id, institution_name, kind, token) VALUES (1, 'i', 'Bank', 'bank', 'x')")
    store.upsert_accounts(conn, 1, [{"account_id": "chk", "name": "Checking", "official_name": None, "mask": "1",
                                     "type": "depository", "subtype": "checking",
                                     "balances": {"current": 1, "available": 1, "limit": None}}])
    old = [
        (5, "ent-netflix", "out", "monthly", 15.49, "established", "subscription", "not_one", "found"),
        (9, "ent-gym", "out", "monthly", 185.0, "established", "bill", "yes", "you"),
        (12, "ent-hulu", "out", "monthly", 9.99, "ended", "subscription", "cancelled", "found"),
        (14, "ent-payroll", "in", "biweekly", 3100.0, "established", "income", "", "found"),
    ]
    for sid, key, direction, cadence, amount, status, kind, answer, source in old:
        conn.execute("INSERT INTO recurring (id, merchant_key, account_id, direction, name, cadence, average, "
                     "last_amount, previous_amount, price_changed_on, variable, first_date, last_date, next_date, "
                     "count, status, kind, answer, answered_at, source) VALUES (?,?,'chk',?,?,?,?,?,13.99,"
                     "'2026-09-01',0,'2026-01-01','2026-10-01','2026-11-01',10,?,?,?,'2026-10-02T00:00:00Z',?)",
                     (sid, key, direction, key, cadence, amount, amount, status, kind, answer, source))
    conn.commit()
    snapshot = [tuple(r) for r in conn.execute("SELECT * FROM recurring ORDER BY id")]

    assert migrate.run(conn, db.MIGRATIONS_DIR)[0] == "009_recurring_streams.sql"
    after = conn.execute("SELECT * FROM recurring ORDER BY id").fetchall()
    assert [tuple(r)[:len(snapshot[0])] for r in after] == snapshot
    assert all((r["amount_min"], r["amount_max"], r["day_window"]) == (None, None, None) for r in after)
    assert [(r["id"], r["answer"]) for r in after] == [(5, "not_one"), (9, "yes"), (12, "cancelled"), (14, "")]

    # Now a shop can have several of yours, beside the one found.
    for _ in range(2):
        conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, cadence, average, last_amount, "
                     "first_date, last_date, count, status, source, amount_min, amount_max, day_window) VALUES "
                     "('ent-netflix', 'chk', 'out', 'monthly', 6.99, 6.99, '2026-10-01', '2026-10-01', 1, "
                     "'established', 'you', 6.5, 7.5, 3)")
    assert conn.execute("SELECT COUNT(*) FROM recurring WHERE merchant_key = 'ent-netflix'").fetchone()[0] == 3
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, cadence, average, last_amount, "
                     "first_date, last_date, count, status) VALUES ('ent-netflix', 'chk', 'out', 'monthly', 1, 1, "
                     "'2026-10-01', '2026-10-01', 1, 'early')")
    with pytest.raises(sqlite3.IntegrityError):         # a range runs low to high
        conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, cadence, average, last_amount, "
                     "first_date, last_date, count, status, source, amount_min, amount_max) VALUES "
                     "('ent-gym', 'chk', 'out', 'monthly', 1, 1, '2026-10-01', '2026-10-01', 1, 'early', 'you', 9, 5)")
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.close()


# ── Privacy: a private shop with several streams is never named ──────────────

def test_a_private_shop_with_two_streams_is_named_nowhere(conn, client, checking):
    from apps.money.tests.test_privacy_and_routes import SECRETS

    gifts = dict(merchant="Catbird", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
    ring = _add(conn, checking, *[("2026-{:02d}-28".format(m), 186.0) for m in (8, 9, 10)], **gifts)
    club = _add(conn, checking, *[("2026-{:02d}-03".format(m), 24.0) for m in (9, 10, 11)], **gifts)
    conn.execute("UPDATE transactions SET private=1, private_label='Christmas present', private_source='you', "
                 "note='her ring size is 6' WHERE merchant_name = 'Catbird'")
    conn.commit()
    _mark(client, ring[-1], "2026-11-05")
    _mark(client, club[-1], "2026-11-05")
    _detect(conn, date(2026, 11, 5))
    assert conn.execute("SELECT COUNT(*) FROM recurring WHERE source = 'you'").fetchone()[0] == 2

    held = add_holding(conn)
    paths = []
    for route in api_router.routes:
        if isinstance(route, APIRoute) and "GET" in route.methods and "{job_id}" not in route.path \
                and not route.path.endswith("/unlocked"):
            if "{stream_id}" in route.path or "{shop_key}" in route.path:
                continue                  # its own check below: a private stream's sheet refuses
            if "{trip_id}" in route.path:
                continue                  # a work trip's suggestions: test_privacy_and_routes walks it with a private shop
            paths.append(route.path.replace("{tx_id}", ring[-1]).replace("{security_id}", held)
                         .replace("{account_id}", "chk").replace("{login_id}", "1"))
    paths += ["/overview?today=2026-11-20", "/safe?today=2026-11-20", "/forecast?today=2026-11-20",
              "/yearly?today=2026-11-20", "/month-review?month=2026-11&today=2026-12-02",
              "/transactions/{}/repeats".format(club[-1])]
    for path in paths:
        response = client.get("/api/money" + path)
        assert response.status_code == 200, (path, response.text)
        text = response.text.lower()
        for secret in SECRETS:
            assert secret not in text, (path, secret)
    for (sid,) in conn.execute("SELECT id FROM recurring WHERE source = 'you'").fetchall():
        response = client.get("/api/money/recurring/{}".format(sid))
        assert response.status_code == 404 and not any(x in response.text.lower() for x in SECRETS)
    # Safe to spend still counts both, by the plain phrase.
    leaving = client.get("/api/money/safe", params={"today": "2026-11-20"}).json()["leaving"]
    assert sorted((x["name"], x["amount"]) for x in leaving if x["source"] == "recurring") == [
        ("A private purchase", 186.0)]
    sheet = client.get("/api/money/transactions/{}/repeats".format(club[-1])).json()
    assert sheet["stream"] and len(sheet["others"]) == 1 and "name" not in sheet["others"][0]
