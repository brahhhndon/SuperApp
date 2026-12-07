"""Bugs a review of Money found on 2026-11-05, each shown failing first."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import db, insights, privacy, recurring, safe, signals, sorting, store, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 5)
SHOPPING = dict(primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


def test_a_disconnected_banks_balance_stops_counting(conn):
    """Removed and linked again: Plaid gives new account ids, and the old
    checking's last balance kept counting in Safe to spend."""
    old = add_login(conn, name="Chase", item_id="item-old")
    add_account(conn, old, "chk-old", current=3000.0, available=3000.0, name="Checking")
    card = add_account(conn, old, "card-old", "credit", "credit card", current=500.0, name="Old card")
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES (?, '2026-10-20', 500, '2026-11-15')",
                 (card,))
    conn.execute("UPDATE logins SET status='removed', token=X'' WHERE id=?", (old,))
    new = add_login(conn, name="Chase", item_id="item-new")
    add_account(conn, new, "chk-new", current=3000.0, available=3000.0, name="Checking")
    conn.commit()
    assert safe.compute(conn, TODAY)["checking_total"] == 3000.0
    assert insights.forecast(conn, TODAY)["start"] == 3000.0
    assert views.cards(conn, TODAY) == []
    assert not [x for x in safe.leaving(conn, TODAY, date(2026, 12, 1)) if x.get("source") != "recurring"]
    assert not signals.card_due(conn, TODAY)
    store.snapshot_balances(conn, TODAY.isoformat())
    days = {r["account_id"] for r in conn.execute("SELECT account_id FROM balances WHERE day = ?", (TODAY.isoformat(),))}
    assert days == {"chk-new"}


def test_a_private_shops_refund_goes_private_with_it(conn, client):
    login = add_login(conn)
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex")
    ids = insert(conn, plaid_tx(card, 186.0, "2026-10-01", merchant="Catbird", **SHOPPING),
                 plaid_tx(card, -186.0, "2026-10-05", merchant="Catbird", **SHOPPING))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    assert client.post("/api/money/private-shops", json={"transaction_id": ids[0], "label": "Gift"}).status_code == 200
    items = client.get("/api/money/activity").json()["items"]
    assert "catbird" not in str(items).lower()


def test_a_private_rule_hides_what_is_already_there(conn, client):
    login = add_login(conn)
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex")
    ids = insert(conn, plaid_tx(card, 90.0, "2026-09-01", merchant="Catbird", **SHOPPING),
                 plaid_tx(card, 60.0, "2026-10-01", merchant="Catbird", **SHOPPING))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    r = client.post("/api/money/rules", json={"transaction_id": ids[0], "category": "gifts", "private": True,
                                               "private_label": "Gift"})
    assert r.status_code == 200, r.text
    assert "catbird" not in client.get("/api/money/activity").text.lower()


def test_a_private_purchase_does_not_move_the_pace_alert(conn):
    login = add_login(conn)
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex")
    ids = []
    for m in (8, 9, 10):
        ids += insert(conn, plaid_tx(card, 100.0, "2026-{:02d}-10".format(m), merchant="Uniqlo", **SHOPPING))
    ring = insert(conn, plaid_tx(card, 3000.0, "2026-10-12", merchant="Tiffany", **SHOPPING))
    ids += insert(conn, plaid_tx(card, 200.0, "2026-11-03", merchant="Uniqlo", **SHOPPING))
    sorting.sort_new(conn, ids + ring, claude=False)
    privacy.make_private(conn, ring[0], "Ring")
    conn.commit()
    # Uniqlo's $100 a month is the usual; the private ring must not lift it to
    # $1,100 and so silence "over a usual month" at $200 by the 8th.
    room = {r["id"]: r["room"] for r in signals._room(conn, date(2026, 11, 8))}
    assert room["shopping"] == 100.0


def test_home_never_shows_a_private_shops_charge(conn):
    from server import home

    login = add_login(conn)
    chk = add_account(conn, login, "chk", current=2000.0, available=2000.0, name="Checking")
    ids = insert(conn, *[plaid_tx(chk, 40.0, "2026-{:02d}-08".format(m), merchant="Equinox Spa",
                                  primary="PERSONAL_CARE", detailed="PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS")
                         for m in (7, 8, 9, 10)])
    sorting.sort_new(conn, ids, claude=False)
    privacy.make_private(conn, ids[0], "")
    recurring.detect(conn, TODAY)
    conn.commit()
    tile = home.money_tile(safe.compute(conn, TODAY))
    assert privacy.FALLBACK not in str(tile) and "Equinox" not in str(tile)


def test_a_stream_broken_by_an_odd_charge_still_ends(conn):
    login = add_login(conn)
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex")
    netflix = dict(merchant="Netflix", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
    ids = insert(conn, *[plaid_tx(card, 15.49, d, **netflix)
                         for d in ("2026-05-07", "2026-06-07", "2026-07-07", "2026-08-07")])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, date(2026, 8, 10))
    assert conn.execute("SELECT status FROM recurring").fetchone()[0] == "established"
    sorting.sort_new(conn, insert(conn, plaid_tx(card, 15.49, "2026-08-27", **netflix)), claude=False)
    recurring.detect(conn, TODAY)                 # cancelled after that: nothing since Aug 27
    assert conn.execute("SELECT status FROM recurring").fetchone()[0] == "ended"
    assert views.recurring_list(conn)["subscriptions_monthly"] == 0


@pytest.mark.parametrize("last,expected", [
    ("2026-10-15", "2026-10-31"), ("2026-02-15", "2026-02-28"), ("2026-10-31", "2026-11-15"),
    ("2026-11-13", "2026-11-30"),                 # the 15th paid early for a weekend
    ("2026-01-30", "2026-02-15"), ("2026-12-31", "2027-01-15"), ("2026-03-01", "2026-03-15"),
])
def test_twice_a_month_lands_on_paydays(last, expected):
    assert recurring._next(date.fromisoformat(last), "semimonthly").isoformat() == expected


def test_claude_is_asked_without_holding_the_write_lock(conn):
    login = add_login(conn)
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex")
    ids = insert(conn, plaid_tx(card, 12.0, "2026-11-01", merchant="Shop A", confidence="LOW"),
                 plaid_tx(card, 13.0, "2026-11-01", merchant="Shop B", confidence="LOW"))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    result = {}

    def asked(prompt):
        other = db.connect()
        other.execute("PRAGMA busy_timeout = 0")
        try:
            other.execute("UPDATE transactions SET note = 'x' WHERE id = ?", (ids[1],))
            other.commit()
            result["write"] = "ok"
        except sqlite3.OperationalError as exc:
            result["write"] = str(exc)
        finally:
            other.close()
        return "m", []

    # Something already cached, so the pass writes before it asks.
    conn.execute("INSERT INTO ai_answers (merchant_key, category, model, answered_at) VALUES (?,?,?,?)",
                 (conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (ids[0],)).fetchone()[0],
                  "shopping", "m", "x"))
    sorting.ask_claude(conn, sorting.unsure(conn, ids), call=asked)
    assert result.get("write") == "ok", result


def test_charged_after_cancelling_late_in_the_evening(conn):
    login = add_login(conn)
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex")
    hulu = dict(merchant="Hulu", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
    ids = insert(conn, *[plaid_tx(card, 9.99, d, **hulu) for d in ("2026-08-05", "2026-09-05", "2026-10-05")])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, date(2026, 10, 10))
    # Cancelled at 9pm on Nov 4 in New York: Nov 5 in UTC.
    conn.execute("UPDATE recurring SET answer = 'cancelled', answered_at = '2026-11-05T02:00:00Z'")
    sorting.sort_new(conn, insert(conn, plaid_tx(card, 9.99, "2026-11-05", **hulu)), claude=False)
    conn.commit()
    titles = [i["title"] for i in signals.cancelled_charging(conn, date(2026, 11, 6))]
    assert titles == ["Hulu charged after you cancelled"]


def test_local_day_is_new_york(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    assert store.local_day("2026-11-05T02:00:00Z") == "2026-11-04"
    assert store.local_day("") == ""


def test_charged_after_cancelling_never_names_a_private_shop(conn):
    """Needs you is seen by others: cancelling a stream at a shop that also
    has a private purchase must not name it there (review, Nov 6)."""
    login = add_login(conn)
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex")
    hulu = dict(merchant="Hulu", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
    ids = insert(conn, *[plaid_tx(card, 9.99, d, **hulu) for d in ("2026-08-05", "2026-09-05", "2026-10-05")])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, date(2026, 10, 10))
    conn.execute("UPDATE recurring SET answer = 'cancelled', answered_at = '2026-11-01T15:00:00Z'")
    later = insert(conn, plaid_tx(card, 9.99, "2026-11-05", **hulu), plaid_tx(card, 30, "2026-11-02", **hulu))
    sorting.sort_new(conn, later, claude=False)
    conn.execute("UPDATE transactions SET private = 1, private_label = 'A present' WHERE id = ?", (later[1],))
    conn.commit()
    assert signals.cancelled_charging(conn, date(2026, 11, 6)) == []


def test_boot_migrates_each_database_it_is_pointed_at(tmp_path, monkeypatch):
    """boot() kept one flag for the process, so a second database (the next app start in one test
    process, pointed at its own file) was never migrated and had no tables (Nov 19)."""
    import sqlite3

    first, second = tmp_path / "first.db", tmp_path / "second.db"
    monkeypatch.setattr(db, "DB_PATH", str(first))
    db.reset_for_tests()
    db.boot()
    monkeypatch.setattr(db, "DB_PATH", str(second))
    db.boot()
    tables = {r[0] for r in sqlite3.connect(str(second)).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"accounts", "logins", "recurring"} <= tables
