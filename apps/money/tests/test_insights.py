"""Insights (2026-11-05: "1, 3, 4, 7, 8, 9 all sound good"): yearly
bills put aside, rollover, cash flow, the forecast, trips, the month in review
and the two new alerts. Every number here is worked out by hand in the test,
so a change in the arithmetic shows up as a changed number, not a shrug.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import db, insights, safe, signals, sorting, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 20)
NOW = datetime(2026, 11, 20, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


def stream(conn, key, account, amount, cadence, next_date, kind="subscription", direction="out", name=None,
           previous=None, changed_on=None, status="established"):
    conn.execute(
        "INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, last_amount, "
        "previous_amount, price_changed_on, first_date, last_date, next_date, count, status, kind) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (key, account, direction, name or key.title(), cadence, amount, amount, previous, changed_on,
         "2025-01-01", "2026-10-01", next_date, 3, status, kind))
    conn.commit()


@pytest.fixture(autouse=True)
def fresh_trip_memory(monkeypatch):
    """remember_trip asks at most every 15 minutes; each test starts unasked."""
    monkeypatch.setattr(insights, "_remembered_at", 0.0)


def store_key(conn, tx_id):
    return conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


@pytest.fixture
def money(conn):
    login = add_login(conn, "Coastal")
    conn.execute("UPDATE logins SET status = 'ok', synced_at = ? WHERE id = ?", ("2026-11-20T12:00:00Z", login))
    chk = add_account(conn, login, "chk", "depository", "checking", current=5000, available=5000, name="Checking")
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", current=0, name="Amex")
    conn.execute("UPDATE logins SET status = 'ok', synced_at = ?", ("2026-11-20T12:00:00Z",))
    conn.commit()
    return {"chk": chk, "card": card, "login": login}


# ── Yearly bills, put aside ──────────────────────────────────────────────────

def test_yearly_bills_say_what_they_cost_a_month_and_to_be_ready(conn, money):
    stream(conn, "ent-costco", money["card"], 120.0, "yearly", "2027-05-20", name="Costco")
    stream(conn, "ent-netflix", money["card"], 17.99, "monthly", "2026-12-01", name="Netflix")
    found = insights.yearly(conn, TODAY)
    assert [i["name"] for i in found["items"]] == ["Costco"]
    costco = found["items"][0]
    assert (costco["monthly"], costco["to_be_ready"]) == (10.0, 20.0)     # six months to go
    assert (found["yearly_total"], found["monthly"]) == (120.0, 10.0)


def test_with_the_setting_on_safe_to_spend_keeps_back_the_days_to_payday(conn, money):
    stream(conn, "ent-costco", money["card"], 365.25, "yearly", "2027-05-20", name="Costco")
    db.set_setting(conn, "payday", "2026-11-30")
    db.set_setting(conn, "cushion", "0")
    before = safe.compute(conn, TODAY)
    assert before["set_aside"] is None and before["safe"] == 5000.0
    db.set_setting(conn, "set_aside_yearly", "on")
    after = safe.compute(conn, TODAY)
    # $365.25 a year is $1 a day; ten days to payday.
    assert after["set_aside"] == {"amount": 10.0, "days": 10, "monthly": 30.44, "count": 1}
    assert after["safe"] == 4990.0
    # Put aside, not spent: the day-by-day balance is unchanged.
    assert after["days"] == before["days"]


# ── Rollover ─────────────────────────────────────────────────────────────────

def test_a_rolling_target_carries_what_was_left_and_what_went_over(conn, money):
    insert(conn,
           plaid_tx(money["card"], 60.0, "2026-09-10", merchant="Bean There", tx_id="sep"),
           plaid_tx(money["card"], 130.0, "2026-10-10", merchant="Bean There", tx_id="oct"),
           plaid_tx(money["card"], 20.0, "2026-11-10", merchant="Bean There", tx_id="nov"))
    sorting.sort_new(conn, ["sep", "oct", "nov"], claude=False)
    conn.execute("UPDATE transactions SET category = 'eating_out'")
    conn.execute("UPDATE categories SET target = 100, rollover = 1, rollover_since = '2026-09' WHERE id = 'eating_out'")
    conn.commit()
    row = next(c for c in views.spending(conn, "2026-11", TODAY)["categories"] if c["id"] == "eating_out")
    # September left 40, October went 30 over: 10 carried into November.
    assert (row["carried"], row["available"], row["rollover"]) == (10.0, 110.0, True)
    conn.execute("UPDATE categories SET rollover = 0 WHERE id = 'eating_out'")
    row = next(c for c in views.spending(conn, "2026-11", TODAY)["categories"] if c["id"] == "eating_out")
    assert (row["carried"], row["available"]) == (None, 100.0)


def test_turning_rollover_on_starts_this_month(client, conn, money):
    body = client.patch("/api/money/categories/eating_out", json={"rollover": True, "target": 200}).json()
    assert body["rollover"] == 1 and body["rollover_since"] == date.today().strftime("%Y-%m")
    body = client.patch("/api/money/categories/eating_out", json={"rollover": False}).json()
    assert body["rollover"] == 0 and body["rollover_since"] is None


# ── Cash flow ────────────────────────────────────────────────────────────────

def test_cash_flow_counts_income_and_spending_never_moves_between_your_accounts(conn, money):
    ids = insert(conn,
                 plaid_tx(money["chk"], -4000.0, "2026-10-15", merchant="Acme Payroll", primary="INCOME",
                          detailed="INCOME_WAGES", tx_id="pay"),
                 plaid_tx(money["card"], 900.0, "2026-10-12", merchant="Greenleaf", primary="FOOD_AND_DRINK",
                          detailed="FOOD_AND_DRINK_GROCERIES", tx_id="food"),
                 plaid_tx(money["card"], -100.0, "2026-10-13", merchant="Greenleaf", primary="FOOD_AND_DRINK",
                          detailed="FOOD_AND_DRINK_GROCERIES", tx_id="refund"),
                 plaid_tx(money["chk"], 1500.0, "2026-10-20", merchant="Amex", primary="LOAN_PAYMENTS",
                          detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", tx_id="paycard"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET kind = 'refund' WHERE id = 'refund'")
    conn.execute("UPDATE transactions SET kind = 'card_payment' WHERE id = 'paycard'")
    conn.commit()
    flow = insights.cashflow(conn, "2026-10", TODAY)
    assert (flow["income"], flow["out"], flow["kept"], flow["rate"]) == (4000.0, 800.0, 3200.0, 0.8)
    assert flow["history"][-1] == {"month": "2026-10", "income": 4000.0, "out": 800.0, "kept": 3200.0}
    assert len(flow["history"]) == 12 and flow["rate_12"] == 0.8


def test_money_moved_to_saving_is_not_money_out(conn, money):
    insert(conn, plaid_tx(money["card"], 80.0, "2026-10-12", merchant="Greenleaf", tx_id="food"),
           plaid_tx(money["chk"], 600.0, "2026-10-14", merchant="Brokerage Co", tx_id="saved"))
    conn.execute("UPDATE transactions SET kind = CASE id WHEN 'saved' THEN 'saving' ELSE 'spend' END")
    conn.commit()
    flow = insights._flows(conn, date(2026, 10, 1), date(2026, 10, 31))
    assert (flow["out"], flow["moved_to_saving"]) == (80.0, 600.0)

def test_cash_flow_reads_this_month_against_the_same_days_of_the_last(conn, money):
    """Gameplan item 11 (roadmap N23): the dotted line is last month to the
    same day, money out added up day by day beside this month's; a private
    purchase counts in both and is named in neither."""
    ids = insert(conn,
                 plaid_tx(money["card"], 100.0, "2026-10-02", merchant="Greenleaf", tx_id="oct-early"),
                 plaid_tx(money["card"], 50.0, "2026-10-20", merchant="Greenleaf", tx_id="oct-20th"),
                 plaid_tx(money["card"], 999.0, "2026-10-25", merchant="Greenleaf", tx_id="oct-late"),
                 plaid_tx(money["card"], 186.0, "2026-10-05", merchant="Catbird", tx_id="secret",
                          primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
                 plaid_tx(money["card"], 40.0, "2026-11-03", merchant="Greenleaf", tx_id="nov"),
                 plaid_tx(money["chk"], -3000.0, "2026-10-15", merchant="Acme Payroll", primary="INCOME",
                          detailed="INCOME_WAGES", tx_id="pay"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Christmas present' WHERE id = 'secret'")
    conn.commit()
    flow = insights.cashflow(conn, "2026-11", TODAY)
    # The 20th against the 20th: October's 25th is past the same span.
    assert flow["prior"] == {"month": "2026-10", "days": 20, "through": "2026-10-20",
                             "income": 3000.0, "out": 336.0}
    daily = flow["daily"]
    assert daily["days"] == 30 and len(daily["this"]) == 20 and len(daily["last"]) == 20
    assert daily["this"][1] == 0.0 and daily["this"][2] == 40.0 and daily["this"][-1] == 40.0
    assert daily["last"][0] == 0.0 and daily["last"][1] == 100.0 and daily["last"][4] == 286.0
    assert daily["last"][-1] == flow["prior"]["out"]
    assert "catbird" not in str(flow).lower()

    # A month that's over is read against all of the one before.
    october = insights.cashflow(conn, "2026-10", TODAY)
    assert october["prior"]["days"] == 30 and october["prior"]["month"] == "2026-09"
    assert october["daily"]["days"] == 31 and len(october["daily"]["this"]) == 31
    assert october["daily"]["this"][-1] == october["out"]


# ── Forecast ─────────────────────────────────────────────────────────────────

def test_the_forecast_runs_the_rhythms_forward_and_finds_the_low_day(conn, money):
    stream(conn, "ent-rent", money["chk"], 2000.0, "monthly", "2026-12-01", kind="bill", name="Rent")
    stream(conn, "ent-acme", money["chk"], 3000.0, "biweekly", "2026-11-27", kind="income", direction="in",
           name="Acme Payroll")
    db.set_setting(conn, "cushion", "500")
    f = insights.forecast(conn, TODAY, days=30, now=NOW)
    by_day = {p["date"]: p["balance"] for p in f["series"]}
    assert by_day["2026-11-26"] == 5000.0
    assert by_day["2026-11-27"] == 8000.0        # paid
    assert by_day["2026-12-01"] == 6000.0        # rent
    assert by_day["2026-12-11"] == 9000.0        # paid again, two weeks on
    assert f["end"] == 9000.0 and f["low"] == {"date": "2026-11-20", "balance": 5000.0}
    assert f["stale"] == [] and f["below_cushion"] is None


def test_the_forecast_says_when_a_bank_has_gone_quiet(conn, money):
    conn.execute("UPDATE logins SET synced_at = '2026-11-15T12:00:00Z' WHERE id = ?", (money["login"],))
    conn.commit()
    assert insights.forecast(conn, TODAY, now=NOW)["stale"] == ["Coastal"]


def test_a_card_payment_waits_for_the_statement_already_counted(conn, money):
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES ('amex', '2026-11-05', 800, '2026-11-30')")
    stream(conn, "ent-amex-pay", money["chk"], 1000.0, "monthly", "2026-11-28", kind="card_payment", name="Amex")
    f = insights.forecast(conn, TODAY, days=45, now=NOW)
    cards = [(e["date"], e["amount"]) for e in f["events"] if e["kind"] == "card"]
    # The statement on its due date, then the usual payment a month on.
    assert cards == [("2026-11-30", -800.0), ("2026-12-28", -1000.0)]


def test_everyday_spending_from_checking_comes_off_each_day_but_not_twice(conn, money):
    # $900 of debit-card lunches in 90 days: $10 a day. Rent is on a rhythm and
    # counted on its day, so it isn't in the everyday average too.
    ids = insert(conn, *[plaid_tx(money["chk"], 300.0, "2026-{}".format(d), merchant="Corner Deli",
                                  tx_id="lunch-{}".format(d)) for d in ("09-01", "10-01", "11-01")],
                 plaid_tx(money["chk"], 2000.0, "2026-11-01", merchant="Harbor Properties",
                          primary="RENT_AND_UTILITIES", detailed="RENT_AND_UTILITIES_RENT", tx_id="rent"))
    sorting.sort_new(conn, ids, claude=False)
    stream(conn, store_key(conn, "rent"), money["chk"], 2000.0, "monthly", "2026-12-01", kind="bill", name="Rent")
    f = insights.forecast(conn, TODAY, days=12, now=NOW)
    assert f["everyday_per_day"] == 10.0
    by_day = {p["date"]: p["balance"] for p in f["series"]}
    assert by_day["2026-11-20"] == 5000.0           # today: nothing taken yet
    assert by_day["2026-11-30"] == 4900.0           # ten days of $10
    assert by_day["2026-12-01"] == 2890.0           # rent, and that day's $10


def test_a_card_with_no_payment_rhythm_pays_its_usual_month(conn, money):
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES ('amex', '2026-11-05', 800, '2026-11-30')")
    ids = insert(conn, *[plaid_tx(money["card"], 450.0, "2026-{}".format(d), merchant="Greenleaf",
                                  tx_id="food-{}".format(d)) for d in ("08-25", "09-25", "10-25")])
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    f = insights.forecast(conn, TODAY, days=45, now=NOW)
    cards = [(e["date"], e["amount"]) for e in f["events"] if e["kind"] == "card"]
    # $1,350 in 90 days is about $456.56 a month (90 days is 2.96 months).
    assert cards == [("2026-11-30", -800.0), ("2026-12-30", -456.56)]


# ── Trips ────────────────────────────────────────────────────────────────────

def test_a_trip_costs_what_was_spent_during_it_and_booked_ahead(client, conn, money, monkeypatch):
    monkeypatch.setattr(insights, "TRIP_SOURCE",
                        [lambda: {"name": "Mexico City", "start": "2026-10-29", "end": "2026-11-03"}])
    ids = insert(conn,
                 plaid_tx(money["card"], 640.0, "2026-08-01", merchant="Aeromexico", primary="TRAVEL",
                          detailed="TRAVEL_FLIGHTS", tx_id="flight"),
                 plaid_tx(money["card"], 85.0, "2026-10-30", merchant="Contramar", country="MX", tx_id="lunch"),
                 plaid_tx(money["card"], 15.0, "2026-10-29", merchant="Joe Coffee", tx_id="jfk"),
                 plaid_tx(money["card"], 40.0, "2026-11-10", merchant="Greenleaf", tx_id="after"))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    trips = client.get("/api/money/trips").json()["items"]
    assert len(trips) == 1
    trip = trips[0]
    assert (trip["name"], trip["source"], trip["days"]) == ("Mexico City", "trip", 6)
    assert (trip["during"], trip["abroad"], trip["booked_ahead"], trip["total"]) == (100.0, 85.0, 640.0, 740.0)
    # Seen once, kept: the Trip section moving on doesn't lose it.
    monkeypatch.setattr(insights, "TRIP_SOURCE", [lambda: None])
    assert [t["name"] for t in client.get("/api/money/trips").json()["items"]] == ["Mexico City"]


def test_a_trip_typed_in_and_taken_out(client, conn, money):
    made = client.post("/api/money/trips", json={"name": "Lisbon", "start": "2026-06-01", "end": "2026-06-08"})
    assert made.status_code == 200 and made.json()["source"] == "you"
    assert client.post("/api/money/trips", json={"name": "Back to front", "start": "2026-06-08",
                                                 "end": "2026-06-01"}).status_code == 400
    assert client.post("/api/money/trips", json={"name": "No dates"}).status_code == 400
    assert client.delete("/api/money/trips/{}".format(made.json()["id"])).json() == {"ok": True}
    assert client.get("/api/money/trips").json()["items"] == []


def test_a_broken_trip_source_never_breaks_money(client, conn, money, monkeypatch):
    def broken():
        raise RuntimeError("Notion is down")
    monkeypatch.setattr(insights, "TRIP_SOURCE", [broken])
    assert client.get("/api/money/trips").status_code == 200


# ── Month in review ──────────────────────────────────────────────────────────

def test_the_month_in_review_names_what_stood_out_and_never_a_private_purchase(client, conn, money):
    ids = insert(conn,
                 plaid_tx(money["card"], 300.0, "2026-10-05", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                          detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="ring"),
                 plaid_tx(money["card"], 120.0, "2026-10-06", merchant="Uniqlo", primary="GENERAL_MERCHANDISE",
                          detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="shirt"),
                 plaid_tx(money["chk"], -4000.0, "2026-10-15", merchant="Acme Payroll", primary="INCOME",
                          detailed="INCOME_WAGES", tx_id="pay"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Christmas present' WHERE id = 'ring'")
    rent = insert(conn, plaid_tx(money["chk"], 2400.0, "2026-10-01", merchant="Harbor Properties",
                                 primary="RENT_AND_UTILITIES", detailed="RENT_AND_UTILITIES_RENT", tx_id="rent"))
    sorting.sort_new(conn, rent, claude=False)
    stream(conn, "ent-netflix", money["card"], 17.99, "monthly", "2026-11-12", name="Netflix", previous=15.49,
           changed_on="2026-10-12")
    conn.execute("INSERT INTO balances (account_id, day, current) VALUES ('chk', '2026-10-01', 4000), "
                 "('chk', '2026-10-31', 6500)")
    conn.commit()
    body = client.get("/api/money/month-review", params={"today": "2026-11-02"})
    assert body.status_code == 200
    review = body.json()
    assert review["month"] == "2026-10" and review["complete"] is True
    assert review["spent"] == 420.0 and review["cashflow"]["income"] == 4000.0
    assert [b["name"] for b in review["biggest"]] == ["Uniqlo"]
    assert review["price_changes"] == [{"name": "Netflix", "from": 15.49, "to": 17.99}]
    assert review["net_worth"]["change"] == 2500.0
    assert "catbird" not in body.text.lower()


# ── Alerts ───────────────────────────────────────────────────────────────────

def test_pace_says_so_at_85_percent_and_again_when_over(conn, money):
    conn.execute("UPDATE categories SET target = 400 WHERE id = 'eating_out'")
    ids = insert(conn, plaid_tx(money["card"], 360.0, "2026-11-08", merchant="Corner Bistro", tx_id="a"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET category = 'eating_out'")
    conn.commit()
    near = signals.pace(conn, date(2026, 11, 10))
    assert [i["title"] for i in near] == ["Eating out: $360 of $400 spent, 20 days left"]
    assert near[0]["id"] == "money:pace:2026-11:eating_out:near"
    ids = insert(conn, plaid_tx(money["card"], 90.0, "2026-11-11", merchant="Corner Bistro", tx_id="b"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET category = 'eating_out'")
    conn.commit()
    assert [i["title"] for i in signals.pace(conn, date(2026, 11, 12))] == [
        "Eating out: $50 over your target, 18 days left"]
    # Late in the month, on pace, it says nothing.
    assert signals.pace(conn, date(2026, 11, 28)) == []


def test_pace_never_counts_a_private_purchase(conn, money):
    conn.execute("UPDATE categories SET target = 400 WHERE id = 'gifts'")
    ids = insert(conn, plaid_tx(money["card"], 380.0, "2026-11-08", merchant="Catbird", tx_id="ring"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET category = 'gifts', private = 1 WHERE id = 'ring'")
    conn.commit()
    assert signals.pace(conn, date(2026, 11, 10)) == []


def test_a_price_rise_is_said_once_and_not_for_a_private_shop(conn, money):
    stream(conn, "ent-netflix", money["card"], 17.99, "monthly", "2026-12-12", name="Netflix", previous=15.49,
           changed_on="2026-11-12")
    found = signals.price_rises(conn, TODAY)
    assert [i["title"] for i in found] == ["Netflix went up: $15.49 to $17.99 a month"]
    conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES ('ent-netflix', 'x')")
    conn.commit()
    assert signals.price_rises(conn, TODAY) == []
    assert signals.price_rises(conn, date(2026, 12, 20)) == []


# ── Found in review (2026-11-05) ─────────────────────────────────────────────

def test_a_trip_whose_first_day_moves_is_still_one_trip(client, conn, money, monkeypatch):
    found = {"name": "Mexico City", "start": "2026-10-29", "end": "2026-11-03"}
    monkeypatch.setattr(insights, "TRIP_SOURCE", [lambda: dict(found)])
    insights.remember_trip(conn, force=True)
    found["start"] = "2026-10-28"          # a stop added the day before
    insights.remember_trip(conn, force=True)
    rows = conn.execute("SELECT name, start, end FROM trips").fetchall()
    assert [tuple(r) for r in rows] == [("Mexico City", "2026-10-28", "2026-11-03")]
    # A trip with the same name a year on is a new trip.
    found.update(start="2027-10-28", end="2027-11-02")
    insights.remember_trip(conn, force=True)
    assert conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0] == 2


def test_the_trip_is_asked_for_at_most_every_15_minutes(conn, money, monkeypatch):
    asked = []
    monkeypatch.setattr(insights, "TRIP_SOURCE", [lambda: asked.append(1)])
    insights.remember_trip(conn)
    insights.remember_trip(conn)
    assert len(asked) == 1
    insights.remember_trip(conn, force=True)
    assert len(asked) == 2


def test_booked_ahead_leaves_out_another_trips_travel(client, conn, money):
    ids = insert(conn,
                 plaid_tx(money["card"], 300.0, "2026-06-03", merchant="Lisbon Hotel", primary="TRAVEL",
                          detailed="TRAVEL_LODGING", tx_id="lisbon-hotel"),
                 plaid_tx(money["card"], 450.0, "2026-05-20", merchant="TAP", primary="TRAVEL",
                          detailed="TRAVEL_FLIGHTS", tx_id="lisbon-flight"),
                 plaid_tx(money["card"], 640.0, "2026-08-01", merchant="Aeromexico", primary="TRAVEL",
                          detailed="TRAVEL_FLIGHTS", tx_id="mex-flight"))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    client.post("/api/money/trips", json={"name": "Lisbon", "start": "2026-06-01", "end": "2026-06-08"})
    client.post("/api/money/trips", json={"name": "Mexico City", "start": "2026-10-29", "end": "2026-11-03"})
    by_name = {t["name"]: t for t in client.get("/api/money/trips").json()["items"]}
    # Lisbon's flight (May) is before Lisbon ended and its hotel is during
    # Lisbon: neither was booked for Mexico City.
    assert by_name["Mexico City"]["booked_ahead"] == 640.0
    assert by_name["Mexico City"]["booked_ahead_from"] == "2026-06-09"
    assert (by_name["Lisbon"]["booked_ahead"], by_name["Lisbon"]["during"]) == (450.0, 300.0)


def test_a_private_purchase_never_moves_pace_through_the_carry(conn, money):
    conn.execute("UPDATE categories SET target = 400, rollover = 1, rollover_since = '2026-10' WHERE id = 'gifts'")
    ids = insert(conn, plaid_tx(money["card"], 380.0, "2026-10-08", merchant="Catbird", tx_id="ring"),
                 plaid_tx(money["card"], 360.0, "2026-11-08", merchant="Uniqlo", tx_id="sweater"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET category = 'gifts'")
    conn.execute("UPDATE transactions SET private = 1 WHERE id = 'ring'")
    conn.commit()
    # Counting the ring, October carried $20: $360 of $420 by the 10th would
    # raise pace. Without it, October carried $400: $360 of $800 doesn't.
    assert signals.pace(conn, date(2026, 11, 10)) == []
    # Spending, inside Money, does count it.
    row = next(c for c in views.spending(conn, "2026-11", TODAY)["categories"] if c["id"] == "gifts")
    assert row["carried"] == 20.0


def test_a_new_target_counts_from_now_and_never_rewrites_the_carry(client, conn, money):
    ids = insert(conn, plaid_tx(money["card"], 60.0, "2026-09-10", merchant="Bean There", tx_id="sep"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET category = 'eating_out'")
    this_month = date.today().strftime("%Y-%m")
    conn.execute("UPDATE categories SET target = 100, rollover = 1, rollover_since = '2026-09' WHERE id = 'eating_out'")
    conn.commit()
    before = insights.carried(conn.execute("SELECT * FROM categories WHERE id = 'eating_out'").fetchone(),
                              this_month, insights.MonthlySpend(conn))
    body = client.patch("/api/money/categories/eating_out", json={"target": 300}).json()
    assert (body["rollover_since"], body["rollover_carry"]) == (this_month, before)
    after = insights.carried(conn.execute("SELECT * FROM categories WHERE id = 'eating_out'").fetchone(),
                             this_month, insights.MonthlySpend(conn))
    assert after == before


def test_everyday_spending_keeps_a_charge_that_is_only_early_on_a_rhythm(conn, money):
    ids = insert(conn, *[plaid_tx(money["chk"], 450.0, "2026-{}".format(d), merchant="Gym",
                                  tx_id="gym-{}".format(d)) for d in ("10-01", "11-01")])
    sorting.sort_new(conn, ids, claude=False)
    stream(conn, store_key(conn, "gym-10-01"), money["chk"], 450.0, "monthly", "2026-12-01", name="Gym",
           status="early")
    f = insights.forecast(conn, TODAY, days=10, now=NOW)
    # Not run forward (only two charges), so it stays in the everyday average.
    assert f["everyday_per_day"] == 10.0
    assert [e for e in f["events"] if e["name"] == "Gym"] == []


def test_a_yearly_bill_leaving_before_payday_isnt_also_set_aside(conn, money):
    stream(conn, "ent-costco", money["chk"], 365.25, "yearly", "2026-11-25", name="Costco")
    db.set_setting(conn, "payday", "2026-11-30")
    db.set_setting(conn, "cushion", "0")
    db.set_setting(conn, "set_aside_yearly", "on")
    s = safe.compute(conn, TODAY)
    assert [x["name"] for x in s["leaving"]] == ["Costco"]
    assert s["set_aside"] is None and s["safe"] == _money_left(5000 - 365.25)


def _money_left(x):
    return round(x, 2)


class TestPastReviews:
    """Roadmap X17: the archive of month reviews, every month that's over."""

    def test_every_month_that_is_over_newest_first_with_what_was_spent(self, client, conn):
        card = add_account(conn, add_login(conn), "amex", "credit", "credit card", name="Amex")
        ids = insert(conn, plaid_tx(card, 20.0, "2026-08-03"), plaid_tx(card, 30.0, "2026-10-04"),
                     plaid_tx(card, 12.5, "2026-10-20"), plaid_tx(card, 99.0, "2026-11-02"),
                     plaid_tx(card, 2000.0, "2026-10-01", merchant="Landlord", primary="RENT_AND_UTILITIES",
                              detailed="RENT_AND_UTILITIES_RENT"))
        sorting.sort_new(conn, ids, claude=False)
        conn.commit()
        body = client.get("/api/money/month-review/months", params={"today": "2026-11-07"}).json()
        assert body["items"] == [{"month": "2026-10", "spent": 42.5, "purchases": 2},
                                 {"month": "2026-08", "spent": 20.0, "purchases": 1}]

    def test_none_yet(self, client):
        assert client.get("/api/money/month-review/months").json() == {"items": []}
