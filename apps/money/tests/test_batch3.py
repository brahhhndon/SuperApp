"""Batch 3 of the roadmap (Nov 7): net worth over time, income, the bills
calendar and the partner ledger."""

from __future__ import annotations

from datetime import date

from apps.money import views

from .conftest import add_account, add_login


def test_net_worth_each_day_carries_a_missed_reading_forward(conn):
    login = add_login(conn)
    chk = add_account(conn, login, "chk", "depository", "checking", current=1000)
    card = add_account(conn, login, "amex", "credit", "credit card", current=200)
    joint = add_account(conn, login, "house", "depository", "checking", current=500, owner="both", joint=1)
    conn.executemany("INSERT INTO balances (account_id, day, current) VALUES (?,?,?)", [
        (chk, "2026-11-01", 1000.0), (card, "2026-11-01", 200.0), (joint, "2026-11-01", 500.0),
        (chk, "2026-11-02", 1100.0),                       # the card and the joint account weren't read
        (card, "2026-11-03", 300.0)])
    conn.commit()
    got = views.net_worth_history(conn, today=date(2026, 11, 7))["days"]
    assert [d["day"] for d in got] == ["2026-11-01", "2026-11-02", "2026-11-03"]
    assert got[1] == {"day": "2026-11-02", "cash": 1600.0, "invested": 0.0, "owed": 200.0, "total": 1400.0,
                      "me": 900.0, "partner": 0.0, "both": 500.0, "added": 0,
                      "new": {"total": 0.0, "me": 0.0, "partner": 0.0, "both": 0.0}}
    assert got[2]["total"] == 1300.0 and got[2]["owed"] == 300.0
    assert [d["day"] for d in views.net_worth_history(conn, days=5, today=date(2026, 11, 7))["days"]] == \
        ["2026-11-02", "2026-11-03"]


def test_income_streams_are_listed_soonest_first_with_a_monthly_share(conn):
    """Roadmap N17: paychecks were never listed."""
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=5000)
    for name, cadence, amount, nxt in (("Acme Payroll", "biweekly", -3450.0, "2026-11-13"),
                                       ("Side gig", "monthly", -400.0, "2026-11-10")):
        conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, last_amount, "
                     "first_date, last_date, next_date, count, status, kind, answer) "
                     "VALUES (?,?, 'in', ?,?,?,?, '2026-09-01', '2026-10-30', ?, 4, 'established', 'income', '')",
                     ("m:" + name, chk, name, cadence, amount, amount, nxt))
    conn.commit()
    got = views.income_streams(conn)
    assert [g["name"] for g in got] == ["Side gig", "Acme Payroll"]
    assert got[1]["amount"] == 3450.0 and got[1]["monthly"] == round(3450 * 26 / 12, 2)


def test_the_bills_calendar_says_what_happened_on_each_day(conn):
    """Roadmap N18: paid, a different amount, late, due and upcoming."""
    from apps.money import recurring, sorting, store
    from .conftest import insert, plaid_tx

    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900, name="Amex")
    ids = insert(conn, *[plaid_tx(card, amt, day, merchant=shop, primary="ENTERTAINMENT",
                                  detailed="ENTERTAINMENT_TV_AND_MOVIES")
                         for shop, day, amt in (("Netflix", "2026-09-01", 15.49), ("Netflix", "2026-10-01", 15.49),
                                                ("Netflix", "2026-11-01", 15.99),
                                                ("Spotify", "2026-09-03", 11.99), ("Spotify", "2026-10-03", 11.99),
                                                ("Hulu", "2026-09-20", 9.99), ("Hulu", "2026-10-20", 9.99))])
    sorting.sort_new(conn, ids, claude=False)
    for i in (2, 4, 6):
        recurring.mark(conn, store.transaction(conn, ids[i]), "monthly", "subscription", date(2026, 10, 25))
    conn.commit()
    def states(day):
        return {(x["name"], x["date"]): x["state"] for x in views.bills_calendar(conn, "2026-11", day)["items"]}

    got = states(date(2026, 11, 7))
    assert got[("Netflix", "2026-11-01")] == "paid"            # 15.99 is within the usual band of 15.49
    assert got[("Spotify", "2026-11-03")] == "waiting"         # past its day, still within its window
    assert got[("Hulu", "2026-11-20")] == "upcoming"
    assert states(date(2026, 11, 20))[("Spotify", "2026-11-03")] == "late"
    assert states(date(2026, 11, 20))[("Hulu", "2026-11-20")] == "due"


def test_with_partner_the_rent_share_against_what_went_and_the_shared_half(conn):
    """Roadmap N19: $2,500 a month to the partner, sent in parts; shared purchases
    halved only with the switch on."""
    from apps.money import db
    from .conftest import insert, plaid_tx

    venmo = add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", "depository", "checking", current=50)
    card = add_account(conn, add_login(conn), "amex", "credit", "credit card", current=900)
    conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, last_amount, "
                 "first_date, last_date, next_date, count, status, kind, answer, together, parts) VALUES "
                 "('n:jordan lee', ?, 'out', 'Jordan Lee', 'monthly', 2500, 2500, '2026-09-01', "
                 "'2026-11-01', '2026-12-01', 3, 'established', 'bill', 'yes', 1, 2)", (venmo,))
    ids = insert(conn, plaid_tx(venmo, 1400.0, "2026-11-01", merchant=None, name="Jordan Lee", tx_id="r1"),
                 plaid_tx(venmo, 1100.0, "2026-11-01", merchant=None, name="Jordan Lee", tx_id="r2"),
                 plaid_tx(card, 80.0, "2026-11-04", merchant="Trader Joe's", tx_id="g1"))
    # Venmo's own lines name only the person, so the key is the name as
    # Plaid gives it (review, Nov 7: a "p:" key set by hand hid that the
    # real rent was never found).
    assert {r[0] for r in conn.execute("SELECT merchant_key FROM transactions WHERE id IN ('r1', 'r2')")} == \
        {"n:jordan lee"}
    conn.execute("UPDATE transactions SET shared = 1 WHERE id = 'g1'")
    conn.commit()
    got = views.with_partner(conn, "2026-11", date(2026, 11, 7))
    [rent] = got["owed"]
    assert (rent["amount"], rent["paid"], rent["payments"], rent["settled"], rent["left"]) == (2500.0, 2500.0, 2, True, 0)
    assert got["shared"] == {"total": 80.0, "count": 1, "split": False, "half": None}
    db.set_setting(conn, "split_shared", "on")
    conn.commit()
    assert views.with_partner(conn, "2026-11", date(2026, 11, 7))["shared"]["half"] == 40.0
    assert views.with_partner(conn, "2026-12", date(2026, 12, 2))["owed"][0]["left"] == 2500.0


def test_a_connections_health_says_what_it_brings_and_what_it_skipped(conn):
    """Roadmap N20: Schwab joined as a bank and shared nothing for days."""
    from apps.money import sync

    schwab = add_login(conn, "Charles Schwab")
    conn.execute("UPDATE logins SET synced_at = '2026-11-06T10:00:00Z' WHERE id = ?", (schwab,))
    amex = add_login(conn, "American Express")
    add_account(conn, amex, "amex", "credit", "credit card", current=900)
    run = sync._start(conn, amex, "daily")
    sync._finish(conn, run, True, "statements: skipped: PRODUCTS_NOT_SUPPORTED")
    conn.commit()
    login = lambda i: conn.execute("SELECT * FROM logins WHERE id = ?", (i,)).fetchone()  # noqa: E731
    bad = views.login_health(conn, login(schwab))
    assert bad["count"] == 0 and bad["warning"].startswith("Shares no accounts: a brokerage")
    good = views.login_health(conn, login(amex))
    assert good["accounts"] == {"card": 1} and good["shares"] == ["purchases", "card statements"]
    assert good["skipped"] == [{"part": "statements", "code": "PRODUCTS_NOT_SUPPORTED", "why": "the bank doesn't share it"}]
    assert good["warning"] == ""


def test_tax_lots_are_kept_as_sent_and_counted_on_the_holding(conn):
    """Roadmap N21: Plaid's tax lots, stored whole until a real answer shows their shape."""
    from apps.money import store
    from .conftest import add_holding

    sid = add_holding(conn)
    acct = conn.execute("SELECT account_id FROM holdings WHERE security_id = ?", (sid,)).fetchone()[0]
    store.upsert_holdings(conn, "2026-11-07", [{"account_id": acct, "security_id": sid, "quantity": 10,
                                                "institution_price": 150, "institution_value": 1500, "cost_basis": 1000,
                                                "tax_lots": [{"quantity": 4}, {"quantity": 6}]}])
    conn.commit()
    got = views.holding(conn, sid, date(2026, 11, 7))
    assert [lot["quantity"] for lot in got["lots"]] == [4, 6]
    assert views._lots("not json") == [] and views._lots('{"a": 1}') == []


def test_a_new_top_level_category(conn):
    """Roadmap N23: POST /categories without a parent made nothing before."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from apps.money.routes import api_router

    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    client = TestClient(app)
    made = client.post("/api/money/categories", json={"name": "Hobbies"})
    assert made.status_code == 200, made.text
    assert (made.json()["kind"], made.json()["parent"], made.json()["name"]) == ("spend", None, "Hobbies")
    assert client.post("/api/money/categories", json={"name": "hobbies"}).status_code == 400
