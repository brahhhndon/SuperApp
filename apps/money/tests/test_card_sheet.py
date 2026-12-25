"""A card's sheet (roadmap N12, Nov 7): every statement kept, the rate and
the interest paid this year, from what Liabilities already syncs."""

from __future__ import annotations

from datetime import date, timedelta

from apps.money import views

from .conftest import add_account, add_login


def test_a_card_carries_its_statements_rate_and_interest_this_year(conn):
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")
    conn.executemany("INSERT INTO statements (account_id, issued, balance, due, minimum, interest, apr) "
                     "VALUES (?,?,?,?,?,?,?)",
                     [(card, "2026-10-10", 420.0, "2026-11-03", 35.0, 3.10, 24.99),
                      (card, "2026-09-10", 380.0, "2026-10-03", 35.0, 2.50, 24.99),
                      (card, "2025-12-10", 100.0, "2026-01-03", 25.0, 9.00, 22.99)])
    conn.commit()
    [c] = views.cards(conn, date(2026, 11, 7))
    assert c["apr"] == 24.99
    assert c["usage"] == []                       # no limit shared: no share of it
    assert c["interest_ytd"] == 5.60          # 2026's statements only
    assert [s["issued"] for s in c["statements"]] == ["2026-10-10", "2026-09-10", "2025-12-10"]
    assert c["statements"][0] == {"issued": "2026-10-10", "balance": 420.0, "due": "2026-11-03", "minimum": 35.0,
                                  "interest": 3.10, "apr": 24.99, "last_payment_amount": None,
                                  "last_payment_date": None}


def test_last_years_interest_is_still_there_in_january_past_the_24_listed(conn):
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")
    # Weekly statements: far more than the 24 the sheet lists, so the cap would cut the year.
    days = [date(2026, 1, 5) + timedelta(weeks=i) for i in range(50)]
    conn.executemany("INSERT INTO statements (account_id, issued, interest) VALUES (?,?,?)",
                     [(card, d.isoformat(), 2.0) for d in days] + [(card, "2027-01-04", 1.5)])
    conn.commit()
    [c] = views.cards(conn, date(2027, 1, 7))
    assert (c["interest_ytd"], c["last_year"], c["interest_last_year"]) == (1.5, 2026, 100.0)
    assert len(c["statements"]) == 24


def test_a_card_without_statements_says_nothing_of_them(conn):
    add_account(conn, add_login(conn), "cap", "credit", "credit card", current=50, name="Capital One")
    [c] = views.cards(conn, date(2026, 11, 7))
    assert (c["apr"], c["interest_ytd"], c["statements"]) == (None, 0, [])
    assert c["interest_last_year"] is None


def test_an_account_has_its_daily_balances_oldest_first(conn):
    """An account's sheet draws its balance line (roadmap N13)."""
    import pytest

    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=5000)
    conn.executemany("INSERT INTO balances (account_id, day, current, available) VALUES (?,?,?,?)",
                     [(chk, "2026-11-06", 5100.0, 5000.0), (chk, "2025-01-01", 1.0, 1.0),
                      (chk, "2026-11-05", 4800.0, 4700.0)])
    conn.commit()
    got = views.account_balances(conn, chk, today=date(2026, 11, 7))
    assert [b["day"] for b in got["balances"]] == ["2026-11-05", "2026-11-06"]   # a year back, oldest first
    with pytest.raises(LookupError):
        views.account_balances(conn, "nope", today=date(2026, 11, 7))


def test_a_recurring_payment_has_its_charges_and_price_history(conn):
    """Recurring's rows open a sheet (roadmap N14): every charge it took,
    newest first, and each price it has had."""
    from apps.money import recurring, sorting
    from .conftest import insert, plaid_tx

    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")
    ids = insert(conn, *[plaid_tx(card, amt, day, merchant="Netflix", primary="ENTERTAINMENT",
                                  detailed="ENTERTAINMENT_TV_AND_MOVIES")
                         for day, amt in (("2026-08-01", 15.49), ("2026-09-01", 15.49), ("2026-10-01", 15.99))])
    sorting.sort_new(conn, ids, claude=False)
    from apps.money import store
    recurring.mark(conn, store.transaction(conn, ids[-1]), "monthly", "subscription", date(2026, 10, 2))
    conn.commit()
    sid = conn.execute("SELECT id FROM recurring WHERE source = 'you'").fetchone()[0]
    got = views.stream_detail(conn, sid)
    assert [c["date"] for c in got["charges"]] == ["2026-10-01", "2026-09-01", "2026-08-01"]
    assert got["prices"] == [{"date": "2026-08-01", "amount": 15.49}, {"date": "2026-10-01", "amount": 15.99}]
    assert got["total"] == 46.97 and got["stream"]["name"]


def test_a_recurring_payment_is_changed_from_its_sheet_and_undone(conn):
    """Roadmap N14: How often, subscription or bill, its range and window,
    from its own sheet, with Undo; a private shop's refuses."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from apps.money import recurring, sorting, store
    from apps.money.routes import api_router
    from .conftest import insert, plaid_tx

    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")
    ids = insert(conn, *[plaid_tx(card, 15.49, day, merchant="Netflix", primary="ENTERTAINMENT",
                                  detailed="ENTERTAINMENT_TV_AND_MOVIES") for day in ("2026-09-01", "2026-10-01")])
    sorting.sort_new(conn, ids, claude=False)
    recurring.mark(conn, store.transaction(conn, ids[-1]), "monthly", "subscription", date(2026, 10, 2))
    conn.commit()
    sid = conn.execute("SELECT id FROM recurring WHERE source = 'you'").fetchone()[0]
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    client = TestClient(app)

    out = client.post("/api/money/recurring/{}/edit?today=2026-11-07".format(sid),
                      json={"cadence": "monthly", "kind": "bill", "amount_min": 10, "amount_max": 20, "day_window": 3})
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["detail"]["stream"]["kind"] == "bill"
    assert (body["detail"]["stream"]["amount_min"], body["detail"]["stream"]["amount_max"],
            body["detail"]["stream"]["day_window"]) == (10, 20, 3)
    assert body["undo"]["tx_id"] == ids[-1]
    back = client.post("/api/money/recurring/{}/edit/undo".format(sid), json=body["undo"])
    assert back.status_code == 200 and back.json()["detail"]["stream"]["kind"] == "subscription"
    assert back.json()["detail"]["stream"]["amount_min"] is None

    # A bad answer says why, and changes nothing.
    assert client.post("/api/money/recurring/{}/edit".format(sid), json={"cadence": "hourly"}).status_code == 400

    # A private shop's stream: not there to change.
    conn.execute("UPDATE transactions SET private = 1, private_label = 'A present' WHERE merchant_name = 'Netflix'")
    conn.commit()
    assert client.post("/api/money/recurring/{}/edit".format(sid),
                       json={"cadence": "monthly", "kind": "bill"}).status_code == 404


def test_a_shop_has_its_year_total_latest_purchases_and_rule(conn):
    """A shop's sheet (roadmap N15)."""
    from apps.money import sorting
    from .conftest import insert, plaid_tx

    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")
    ids = insert(conn, *[plaid_tx(card, amt, day, merchant="Blue Bottle")
                         for day, amt in (("2026-09-03", 6.0), ("2026-10-03", 7.5), ("2026-11-02", 5.5))])
    sorting.sort_new(conn, ids, claude=False)
    key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (ids[0],)).fetchone()[0]
    sorting.make_rule(conn, key, "eating_out", label="Blue Bottle")
    conn.commit()
    got = views.shop_detail(conn, key, "2026-11", date(2026, 11, 7))
    assert got["name"] == "Blue Bottle" and (got["total"], got["count"], got["first"]) == (19.0, 3, "2026-09-03")
    assert [h["spent"] for h in got["history"][-3:]] == [6.0, 7.5, 5.5] and len(got["history"]) == 12
    assert [p["date"] for p in got["purchases"]] == ["2026-11-02", "2026-10-03", "2026-09-03"]
    assert got["rule"]["category"] == "eating_out"


def test_a_cards_limit_used_over_time(conn):
    """The card's sheet draws the share of its limit used each day (N12)."""
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")
    conn.execute("UPDATE accounts SET credit_limit = 5000 WHERE id = ?", (card,))
    conn.executemany("INSERT INTO balances (account_id, day, current) VALUES (?,?,?)",
                     [(card, "2026-11-05", 500.0), (card, "2026-11-06", 1000.0), (card, "2025-01-01", 4000.0)])
    conn.commit()
    [c] = views.cards(conn, date(2026, 11, 7))
    assert c["usage"] == [{"day": "2026-11-05", "used": 0.1}, {"day": "2026-11-06", "used": 0.2}]
