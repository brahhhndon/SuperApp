"""Tax lots and the tax-year view (roadmap N21, L3; taxes.py). Plaid's shapes
from its Investments reference: `tax_lots` with `original_purchase_datetime`,
`quantity`, `purchase_price`, `cost_basis` (the lot's total), `current_value`,
`position_type`; a sale has a negative quantity and a negative amount."""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import routes, store, taxes

from .conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 14)


# ── Term, table-driven ───────────────────────────────────────────────────────

@pytest.mark.parametrize("acquired, sold, want", [
    ("2025-03-10", "2026-03-10", "short"),     # exactly a year: not more than one
    ("2025-03-10", "2026-03-11", "long"),      # the day after the anniversary
    ("2025-03-10", "2025-03-10", "short"),
    ("2024-02-29", "2025-02-28", "short"),     # leap day: a year on is Feb 28
    ("2024-02-29", "2025-03-01", "long"),
    ("2025-12-31", "2026-12-31", "short"),
    ("2025-12-31", "2027-01-01", "long"),
    (None, "2026-01-01", None),                # undated: no term
])
def test_term(acquired, sold, want):
    got = taxes.term(date.fromisoformat(acquired) if acquired else None, date.fromisoformat(sold))
    assert got == want


@pytest.mark.parametrize("acquired, today, want", [
    ("2026-01-15", "2026-11-14", 63),          # long-term from 2027-01-16
    ("2025-11-13", "2026-11-14", 0),
    ("2025-11-14", "2026-11-14", 1),           # tomorrow
    (None, "2026-11-14", None),
])
def test_days_to_long(acquired, today, want):
    got = taxes.days_to_long(date.fromisoformat(acquired) if acquired else None, date.fromisoformat(today))
    assert got == want


# ── First in, first out, table-driven ────────────────────────────────────────

def _row(id_, day, type_, quantity, amount=None, price=None, subtype=None):
    return {"id": id_, "date": day, "type": type_, "subtype": subtype or type_, "quantity": quantity,
            "amount": amount, "price": price}


B1 = _row("b1", "2025-01-02", "buy", 10, amount=1000)          # $100 each
B2 = _row("b2", "2025-06-02", "buy", 10, amount=1500)          # $150 each
B3 = _row("b3", "2026-02-02", "buy", 5, amount=1000)           # $200 each


@pytest.mark.parametrize("name, rows, opening, left, pieces", [
    ("one lot, partly sold", [B1, _row("s", "2025-03-01", "sell", -4, amount=-600)], 0,
     [("2025-01-02", 6, 100)], [[("2025-01-02", 4, 100)]]),
    ("a sale across two lots", [B1, B2, _row("s", "2026-01-05", "sell", -15, amount=-3000)], 0,
     [("2025-06-02", 5, 150)], [[("2025-01-02", 10, 100), ("2025-06-02", 5, 150)]]),
    ("units from before the activity go first", [B1, _row("s", "2025-02-01", "sell", -3, amount=-300)], 2,
     [("2025-01-02", 9, 100)], [[(None, 2, None), ("2025-01-02", 1, 100)]]),
    ("two sales in order", [B1, B2, B3, _row("s1", "2025-07-01", "sell", -12, amount=-2400),
                            _row("s2", "2026-03-01", "sell", -10, amount=-2000)], 0,
     [("2026-02-02", 3, 200)], [[("2025-01-02", 10, 100), ("2025-06-02", 2, 150)],
                                [("2025-06-02", 8, 150), ("2026-02-02", 2, 200)]]),
    ("sold more than the activity shows", [B1, _row("s", "2025-03-01", "sell", -12, amount=-1200)], 0,
     [], [[("2025-01-02", 10, 100), (None, 2, None)]]),
    ("a 2-for-1 split halves the cost a share", [B1, _row("x", "2025-05-01", "transfer", 10, subtype="split"),
                                                 _row("s", "2025-06-01", "sell", -5, amount=-300)], 0,
     [("2025-01-02", 15, 50)], [[("2025-01-02", 5, 50)]]),
    ("a transfer out takes units but is no sale", [B1, B2, _row("t", "2025-07-01", "transfer", -10),
                                                   _row("s", "2025-08-01", "sell", -2, amount=-400)], 0,
     [("2025-06-02", 8, 150)], [[("2025-06-02", 2, 150)]]),
])
def test_replay(name, rows, opening, left, pieces):
    lots, sales = taxes.replay(rows, opening)
    assert [(l["acquired"], round(l["units"], 6), l["each"] and round(l["each"], 6)) for l in lots] == left, name
    assert [[(p["acquired"], round(p["units"], 6), p["each"] and round(p["each"], 6)) for p in s["pieces"]]
            for s in sales] == pieces, name


@pytest.mark.parametrize("now, rows, want", [
    (10, [B1], 0.0),
    (12, [B1], 2.0),
    (5, [B1], None),                           # more arrived than is held, nothing left: doesn't add up
    (0, [B1, _row("s", "2025-03-01", "sell", -10)], 0.0),
    (None, [B1], None),
])
def test_opening(now, rows, want):
    assert taxes._opening(now, rows) == want


# ── On a real database ───────────────────────────────────────────────────────

def _security(conn, sid, ticker, type_="equity"):
    store.upsert_securities(conn, [{"security_id": sid, "name": ticker, "ticker_symbol": ticker, "type": type_}])


def _hold(conn, account, sid, quantity, value, cost=None, lots=None, day="2026-11-14"):
    store.upsert_holdings(conn, day, [{"account_id": account, "security_id": sid, "quantity": quantity,
                                       "institution_price": value / quantity if quantity else None,
                                       "institution_value": value, "cost_basis": cost, "tax_lots": lots}])


def _act(conn, account, id_, day, type_, subtype, security=None, quantity=None, amount=None, price=None):
    store.upsert_activity(conn, [{"investment_transaction_id": id_, "account_id": account, "security_id": security,
                                  "date": day, "name": "", "type": type_, "subtype": subtype,
                                  "quantity": quantity, "price": price, "amount": amount}])


@pytest.fixture
def world(conn):
    rh = add_login(conn, "Robinhood", kind="investments")
    add_account(conn, rh, "rh-1", "investment", "brokerage", current=0, name="Individual")
    sw = add_login(conn, "Schwab", kind="investments")
    add_account(conn, sw, "sw-1", "investment", "brokerage", current=0, name="Brokerage")
    her = add_login(conn, "Fidelity", kind="investments")
    add_account(conn, her, "her-1", "investment", "brokerage", current=0, name="Hers", owner="partner")
    cb = add_login(conn, "Coinbase", kind="investments")
    conn.execute("UPDATE logins SET source = 'coinbase' WHERE id = ?", (cb,))
    add_account(conn, cb, "cb-1", "investment", "crypto exchange", current=0, name="Coinbase")
    for sid, t, ty in (("s-aapl", "AAPL", "equity"), ("s-vt", "VT", "etf"), ("s-msft", "MSFT", "equity"),
                       ("coinbase:ETH", "ETH", "cryptocurrency"), ("coinbase:USDC", "USDC", "cryptocurrency")):
        _security(conn, sid, t, ty)
    # AAPL at Robinhood: all in the activity; one sale at a loss and a buy back.
    _act(conn, "rh-1", "a1", "2025-01-02", "buy", "buy", "s-aapl", 10, 1000)
    _act(conn, "rh-1", "a2", "2026-01-15", "buy", "buy", "s-aapl", 10, 2000)
    _act(conn, "rh-1", "a3", "2026-03-01", "sell", "sell", "s-aapl", -15, -2250)   # $150 each
    _act(conn, "rh-1", "a4", "2026-03-20", "buy", "buy", "s-aapl", 5, 800)
    _hold(conn, "rh-1", "s-aapl", 10, 1700, cost=1800)
    # VT at Schwab: the brokerage's lots.
    _hold(conn, "sw-1", "s-vt", 30, 3600, cost=3000, lots=[
        {"original_purchase_datetime": "2024-05-01T00:00:00Z", "quantity": 20, "cost_basis": 1800,
         "current_value": 2400, "position_type": "LONG", "institution_lot_id": "L1"},
        {"original_purchase_datetime": "2026-06-01T00:00:00Z", "quantity": 10, "purchase_price": 120,
         "current_value": None, "position_type": "LONG"}])
    # MSFT at Schwab: a total only, no activity.
    _hold(conn, "sw-1", "s-msft", 4, 2000, cost=1200)
    # Hers.
    _hold(conn, "her-1", "s-aapl", 2, 340, cost=300)
    _act(conn, "her-1", "h1", "2026-02-01", "sell", "sell", "s-msft", -1, -400)
    # Income.
    _act(conn, "rh-1", "d1", "2026-02-10", "cash", "dividend", None, 0, -12.5)
    _act(conn, "rh-1", "d2", "2026-05-10", "cash", "qualified dividend", "s-aapl", 0, -3)
    _act(conn, "rh-1", "d3", "2026-05-11", "buy", "dividend reinvestment", "s-vt", 0.01, 3)
    _act(conn, "rh-1", "i1", "2026-06-30", "cash", "interest", None, 0, -4.25)
    _act(conn, "rh-1", "f1", "2026-07-01", "fee", "interest", None, 0, 5)       # interest charged: not income
    _act(conn, "rh-1", "g1", "2026-12-15", "cash", "long-term capital gain", "s-vt", 0, -20)
    _act(conn, "cb-1", "c1", "2026-04-01", "receive", "staking_reward", "coinbase:ETH", 0.01, 30)
    _act(conn, "cb-1", "c2", "2026-04-02", "receive", "interest", "coinbase:USDC", 1.5, 1.5)
    _act(conn, "cb-1", "c3", "2026-04-03", "receive", "earn_payout", "coinbase:ETH", 0.001, 3)
    _act(conn, "her-1", "hd", "2026-02-11", "cash", "dividend", None, 0, -99)
    conn.commit()
    return conn


def test_lots_from_the_activity_are_assumed_and_dated(world):
    got = taxes.holding_lots(world, "s-aapl", TODAY)
    [p] = got["positions"]                      # hers isn't in his view
    assert p["source"] == "assumed" and p["account_name"] == "Individual"
    assert [(l["acquired"], l["quantity"], l["cost_basis"], l["term"]) for l in p["lots"]] == [
        ("2026-01-15", 5, 1000, "short"), ("2026-03-20", 5, 800, "short")]
    first = p["lots"][0]
    assert first["long_term_on"] == "2027-01-16" and first["days_to_long"] == 63 and first["assumed"]
    assert first["value"] == 850 and first["gain"] == -150


def test_lots_from_the_brokerage_come_as_sent(world):
    [p] = taxes.holding_lots(world, "s-vt", TODAY)["positions"]
    assert p["source"] == "broker"
    old, new = p["lots"]
    assert (old["acquired"], old["cost_basis"], old["value"], old["gain"], old["term"]) == (
        "2024-05-01", 1800, 2400, 600, "long")
    # No cost_basis: purchase_price times units. No current_value: the price now.
    assert (new["cost_basis"], new["value"], new["term"], new["days_to_long"]) == (1200, 1200, "short", 200)


def test_a_total_only_is_said_so(world):
    [p] = taxes.holding_lots(world, "s-msft", TODAY)["positions"]
    assert p["source"] == "aggregate" and p["lots"][0]["acquired"] is None and p["lots"][0]["term"] is None
    assert p["lots"][0]["cost_basis"] == 1200 and "no term" in p["gap"]


def test_units_from_before_the_activity_take_what_the_total_leaves(world):
    _hold(world, "rh-1", "s-aapl", 12, 2040, cost=2100)    # 2 more than the activity explains
    world.commit()
    [p] = taxes.holding_lots(world, "s-aapl", TODAY)["positions"]
    # Opening 2 went first in the March sale, so what's left is still dated.
    assert [l["acquired"] for l in p["lots"]] == ["2026-01-15", "2026-03-20"]
    # 17 from before: 15 go in the March sale, 2 are left, undated; their cost is what the total leaves.
    _hold(world, "rh-1", "s-aapl", 27, 4590, cost=4000)
    world.commit()
    [p] = taxes.holding_lots(world, "s-aapl", TODAY)["positions"]
    assert [(l["acquired"], l["quantity"], l["cost_basis"]) for l in p["lots"]] == [
        ("2025-01-02", 10, 1000), ("2026-01-15", 10, 2000), ("2026-03-20", 5, 800), (None, 2, 200)]
    assert p["lots"][-1]["before_activity"] and p["lots"][-1]["term"] is None and "no term" in p["gap"]


def test_the_partner_sees_lots_only_in_her_own_accounts(world):
    got = taxes.holding_lots(world, "s-aapl", TODAY, partner=True)
    assert [p["account_name"] for p in got["positions"]] == ["Hers"]


def test_a_tax_year_splits_a_sale_by_term_and_flags_a_wash_sale(world):
    got = taxes.tax_year(world, 2026, TODAY)
    rows = {r["term"]: r for r in got["sales"]}
    # 15 sold on 2026-03-01: 10 bought 2025-01-02 (long), 5 bought 2026-01-15 (short), $150 each.
    assert (rows["long"]["quantity"], rows["long"]["proceeds"], rows["long"]["cost_basis"], rows["long"]["gain"]) == (
        10, 1500, 1000, 500)
    assert (rows["short"]["quantity"], rows["short"]["proceeds"], rows["short"]["cost_basis"],
            rows["short"]["gain"]) == (5, 750, 1000, -250)
    assert rows["short"]["date_acquired"] == "2026-01-15" and rows["short"]["method"] == "fifo"
    # The loss part: bought back 2026-03-20, 19 days on. The lots sold aren't replacements.
    assert rows["short"]["wash_sale"] == [{"date": "2026-03-20", "quantity": 5, "account_name": "Individual"}]
    assert rows["long"]["wash_sale"] == []
    assert got["short"]["gain"] == -250 and got["long"]["gain"] == 500 and got["wash_sales"] == 1
    # Her sale of MSFT is hers, not in his year.
    assert all(r["account_name"] != "Hers" for r in got["sales"])
    assert 2026 in got["years"] and got["year"] == 2026


def test_income_by_kind(world):
    inc = taxes.tax_year(world, 2026, TODAY)["income"]
    assert (inc["dividends"], inc["qualified"], inc["interest"], inc["cap_gain_long"]) == (12.5, 3, 4.25, 20)
    assert (inc["staking"], inc["crypto_interest"], inc["rewards"]) == (30, 1.5, 3)
    assert inc["total"] == round(12.5 + 3 + 4.25 + 20 + 30 + 1.5 + 3, 2)   # her $99 and the reinvestment aren't


def test_her_year_is_hers(world):
    got = taxes.tax_year(world, 2026, TODAY, partner=True)
    assert [r["account_name"] for r in got["sales"]] == ["Hers"]
    assert got["sales"][0]["term"] is None and got["sales"][0]["cost_basis"] is None   # no activity, no holding
    assert got["income"]["dividends"] == 99 and got["income"]["staking"] == 0


def test_a_sale_the_activity_cant_explain_uses_the_average_cost(world):
    _act(world, "sw-1", "m1", "2026-08-01", "sell", "sell", "s-msft", -1, -500)
    _hold(world, "sw-1", "s-msft", 5, 2000, cost=1500, day="2026-07-01")    # $300 a share before the sale
    world.commit()
    [row] = [r for r in taxes.tax_year(world, 2026, TODAY)["sales"] if r["ticker"] == "MSFT"]
    assert row["term"] is None and row["method"] == "average" and row["cost_basis"] == 300 and row["gain"] == 200


def test_crypto_is_not_checked_for_wash_sales(world):
    _act(world, "cb-1", "e1", "2026-01-01", "buy", "buy", "coinbase:ETH", 1, 4000)
    _act(world, "cb-1", "e2", "2026-02-01", "sell", "sell", "coinbase:ETH", -1, -3000)
    _act(world, "cb-1", "e3", "2026-02-05", "buy", "buy", "coinbase:ETH", 1, 3100)
    _hold(world, "cb-1", "coinbase:ETH", 1.011, 3500)
    world.commit()
    [row] = [r for r in taxes.tax_year(world, 2026, TODAY)["sales"] if r["ticker"] == "ETH"]
    assert row["gain"] == -1000 and row["wash_sale"] == [] and row["crypto"] and row["description"] == "1 ETH"


def test_the_8949_csv(world):
    answer = taxes.tax_year(world, 2026, TODAY)
    lines = list(csv.reader(io.StringIO(taxes.csv_8949(answer))))
    assert lines[0][:9] == list(taxes.CSV_COLUMNS[:9])
    short, long_ = lines[1], lines[2]
    assert short[:6] == ["I (short-term)", "5 sh. AAPL", "01/15/2026", "03/01/2026", "750.00", "1000.00"]
    assert short[6] == "" and short[7] == "" and short[8] == "-250.00"
    assert "Possible wash sale: bought 5 on 03/20/2026. Not adjusted." in short[11]
    assert long_[0] == "II (long-term)" and long_[8] == "500.00"
    assert "check" in lines[-1][0].lower() and "1099-B" in lines[-1][0]


def test_the_routes(world):
    app = FastAPI()
    app.include_router(routes.api_router, prefix="/api/money")
    client = TestClient(app)
    got = client.get("/api/money/taxes", params={"year": 2026, "today": "2026-11-14"}).json()
    assert got["year"] == 2026 and got["note"].startswith("Estimates")
    out = client.get("/api/money/taxes/8949", params={"year": 2026, "today": "2026-11-14"}).json()
    assert out["filename"] == "money-8949-estimate-2026.csv" and out["count"] == 2 and out["csv"].startswith("Part,")
    detail = client.get("/api/money/holdings/s-vt").json()
    assert "lots" not in detail and detail["tax_lots"]["positions"][0]["source"] == "broker"
    assert client.get("/api/money/taxes", params={"year": 1900}).status_code == 422


# ── Shares moved in from another brokerage (review, Nov 15) ──────────────────
# Plaid's investment transactions carry no acquisition date; only a holding's broker lots do
# (`original_purchase_datetime`). A transfer in is dated the day it arrived, which is not the day the
# shares were bought: a long-held position moved in in June and sold in October is not short-term.

def test_shares_moved_in_are_a_lot_of_unknown_date_not_the_day_they_arrived():
    rows = [_row("t", "2026-06-01", "transfer", 10, subtype="transfer"),
            _row("s", "2026-10-01", "sell", -10, amount=-2000)]
    lots, sales = taxes.replay(rows, 0)
    [piece] = sales[0]["pieces"]
    assert piece["acquired"] is None and piece["moved_in"] == "2026-06-01"
    # A coin sent in from elsewhere is the same; a reward is acquired the day it arrives.
    lots, _ = taxes.replay([_row("c", "2026-06-01", "transfer", 1, subtype="send")], 0)
    assert lots[0]["acquired"] is None and lots[0]["moved_in"] == "2026-06-01"
    lots, _ = taxes.replay([_row("r", "2026-06-01", "transfer", 1, subtype="staking_reward")], 0)
    assert lots[0]["acquired"] == "2026-06-01" and "moved_in" not in lots[0]


def test_a_sale_of_shares_moved_in_has_no_term_and_says_why(world):
    # Moved in to Schwab in June, all sold in October: nothing left held.
    _security(world, "s-ibm", "IBM")
    _act(world, "sw-1", "v1", "2026-06-01", "transfer", "transfer", "s-ibm", 4, None)
    _act(world, "sw-1", "v2", "2026-10-01", "sell", "sell", "s-ibm", -4, -2000)
    world.commit()
    answer = taxes.tax_year(world, 2026, TODAY)
    [row] = [r for r in answer["sales"] if r["ticker"] == "IBM"]
    assert row["term"] is None and row["date_acquired"] is None and row["moved_in"] == ["2026-06-01"]
    assert answer["unknown_term"]["count"] >= 1
    lines = list(csv.reader(io.StringIO(taxes.csv_8949(answer))))
    [line] = [l for l in lines if len(l) > 1 and "IBM" in l[1]]
    assert line[0] == "Term unknown" and line[2] == ""
    assert "Moved in from another account on 06/01/2026: the date first bought is unknown" in line[11]


def test_a_holding_with_shares_moved_in_shows_them_undated(world):
    _act(world, "rh-1", "a5", "2026-06-01", "transfer", "transfer", "s-aapl", 5, None)
    _hold(world, "rh-1", "s-aapl", 15, 2550, cost=None)
    world.commit()
    [p] = taxes.holding_lots(world, "s-aapl", TODAY)["positions"]
    assert p["source"] == "assumed"
    moved = [l for l in p["lots"] if l.get("moved_in")]
    assert [(l["acquired"], l["quantity"], l["term"], l["moved_in"]) for l in moved] == [(None, 5, None, "2026-06-01")]
    assert "moved in from another account" in p["gap"] and "unknown" in p["gap"]


# ── The year's figures (review, Dec 24, 2026) ────────────────────────────────

def _year(world, year, sid, today=TODAY):
    return [r for r in taxes.tax_year(world, year, today)["sales"] if r["security_id"] == sid]


def test_a_retirement_account_is_left_out_but_its_buy_still_counts(world):
    from apps.money import portfolio
    _security(world, "s-kos", "KO")
    rh = world.execute("SELECT login_id FROM accounts WHERE id = 'rh-1'").fetchone()[0]
    add_account(world, rh, "roth-1", "investment", "roth", current=0, name="Roth IRA")
    before = taxes.tax_year(world, 2026, TODAY)
    _act(world, "roth-1", "r1", "2026-02-01", "buy", "buy", "s-kos", 10, 1000)
    _act(world, "roth-1", "r2", "2026-03-01", "sell", "sell", "s-kos", -10, -3000)
    _act(world, "roth-1", "r3", "2026-03-02", "cash", "dividend", "s-kos", 0, -50)
    _hold(world, "roth-1", "s-kos", 0, 0)
    after = taxes.tax_year(world, 2026, TODAY)
    assert (after["all"], after["income"]) == (before["all"], before["income"])
    assert before["left_out"] == {"sales": 0, "income": 0} and after["left_out"] == {"sales": 1, "income": 1}
    assert "KO" not in taxes.csv_8949(after) and "1 sale in retirement" in taxes.csv_8949(after)
    assert portfolio.realized(world, portfolio._latest(world), TODAY)["all"]["sheltered"] == 1
    # Sold at a loss in the brokerage, bought back in the Roth.
    _act(world, "sw-1", "k1", "2025-01-02", "buy", "buy", "s-kos", 5, 1000)
    _act(world, "sw-1", "k2", "2026-08-01", "sell", "sell", "s-kos", -5, -500)
    _act(world, "roth-1", "r4", "2026-08-10", "buy", "buy", "s-kos", 5, 500)
    [row] = _year(world, 2026, "s-kos")
    assert row["wash_sale"] == [{"date": "2026-08-10", "quantity": 5, "account_name": "Roth IRA"}]


@pytest.mark.parametrize("sold, bought, want", [
    (150, "2026-12-10", 50),        # 50 of the fresh hundred are still held
    (100, "2026-12-10", 100),
    (200, "2026-12-10", None),      # every share sold
    (150, "2026-11-20", 50),        # 30 days before
    (150, "2026-11-19", None),      # 31
])
def test_a_wash_sale_when_the_sale_used_part_of_the_fresh_buy(world, sold, bought, want):
    _security(world, "s-xyz", "XYZ")
    _act(world, "sw-1", "x1", "2026-10-01", "buy", "buy", "s-xyz", 100, 5000)
    _act(world, "sw-1", "x2", bought, "buy", "buy", "s-xyz", 100, 4000)
    _act(world, "sw-1", "x3", "2026-12-20", "sell", "sell", "s-xyz", -sold, -30 * sold)
    _hold(world, "sw-1", "s-xyz", 200 - sold, 30 * (200 - sold), day="2026-12-21")
    [row] = _year(world, 2026, "s-xyz", date(2026, 12, 21))
    assert [w["quantity"] for w in row["wash_sale"]] == ([want] if want else [])


def test_part_of_one_fresh_buy_sold_is_not_a_wash_sale(world):
    _security(world, "s-xyz", "XYZ")
    _act(world, "sw-1", "x2", "2026-10-10", "buy", "buy", "s-xyz", 100, 4000)
    _act(world, "sw-1", "x3", "2026-10-20", "sell", "sell", "s-xyz", -40, -1200)
    _hold(world, "sw-1", "s-xyz", 60, 1800)
    [row] = _year(world, 2026, "s-xyz")
    assert row["gain"] == -400 and row["wash_sale"] == []


def test_shares_from_before_the_activity_cost_what_the_dated_lots_leave(world):
    """Ten at $50 long ago, ten at $200 this year, all sold at $210 in two
    sales: $1,700 made. The plain average said $950."""
    from apps.money import portfolio
    _security(world, "s-old", "OLD")
    _act(world, "sw-1", "o1", "2026-02-01", "buy", "buy", "s-old", 10, 2000)
    _hold(world, "sw-1", "s-old", 20, 4200, cost=2500, day="2026-05-01")
    _act(world, "sw-1", "o2", "2026-06-01", "sell", "sell", "s-old", -10, -2100)
    _hold(world, "sw-1", "s-old", 10, 2100, cost=2000, day="2026-06-02")
    _act(world, "sw-1", "o3", "2026-07-01", "sell", "sell", "s-old", -10, -2100)
    _hold(world, "sw-1", "s-old", 0, 0, day="2026-11-14")
    assert sorted(r["gain"] for r in _year(world, 2026, "s-old")) == [100, 1600]
    sales = portfolio.realized(world, portfolio._latest(world), TODAY)["sales"]
    assert sorted(s["gain"] for s in sales if s["security_id"] == "s-old") == [100, 1600]


@pytest.mark.parametrize("traded, year, flagged", [
    ("2026-12-31T20:30:00Z", 2026, False),
    ("2026-12-31T00:00:00Z", 2026, False),      # a day with no time, not the evening before
    ("2027-01-01T01:00:00Z", 2026, False),      # 8pm in New York
    (None, 2027, True),
    ("2026-06-01T15:00:00Z", 2027, True),       # not this trade's date
])
def test_a_sale_belongs_to_the_year_it_was_traded(world, traded, year, flagged):
    _security(world, "s-xyz", "XYZ")
    _act(world, "sw-1", "x1", "2025-12-31", "buy", "buy", "s-xyz", 1, 100)
    sale = {"investment_transaction_id": "x2", "account_id": "sw-1", "security_id": "s-xyz", "date": "2027-01-04",
            "name": "", "type": "sell", "subtype": "sell", "quantity": -1, "amount": -90, "transaction_datetime": traded}
    store.upsert_activity(world, [sale])
    store.upsert_activity(world, [dict(sale, transaction_datetime=None)])     # a later answer without it
    _hold(world, "sw-1", "s-xyz", 0, 0, day="2027-01-05")
    today = date(2027, 1, 5)
    [row] = _year(world, year, "s-xyz", today)
    assert row["maybe_year_before"] is flagged
    assert row["term"] == ("long" if flagged else "short")
    assert taxes.tax_year(world, 2026, today)["next_january"] == (1 if flagged else 0)
    assert ("Dated the day it posted" in taxes.csv_8949(taxes.tax_year(world, year, today))) is flagged


@pytest.mark.parametrize("today, year", [("2027-01-01", 2026), ("2027-04-15", 2026), ("2027-04-16", 2027)])
def test_it_opens_on_the_year_being_filed(conn, today, year):
    got = taxes.tax_year(conn, None, date.fromisoformat(today))
    assert got["year"] == year and got["years"] == [2027, 2026]


# ── Bank interest (Dec 24) ───────────────────────────────────────────────────

def _paid_in(account, amount, day, **kw):
    return plaid_tx(account, -amount, day, merchant=None, name="INTEREST PAYMENT", primary="INCOME",
                    detailed="INCOME_INTEREST_EARNED", **kw)


def test_bank_interest_counts_by_bank_and_only_once(world):
    coastal, other = add_login(world, "Coastal"), add_login(world, "Harbor")
    add_account(world, coastal, "sav", "depository", "savings")
    add_account(world, coastal, "joint", "depository", "checking", owner="both")
    add_account(world, other, "cd", "depository", "cd")
    add_account(world, other, "gone", "depository", "savings", hidden=1)
    add_account(world, other, "hsa", "depository", "hsa")
    add_account(world, other, "hers", "depository", "savings", owner="partner")
    # The brokerage's cash account says the same $4.25 its activity does, two days on, and $1 of its own.
    brokerage = world.execute("SELECT v.account_id, a.login_id, v.date FROM investment_activity v JOIN accounts a "
                              "ON a.id = v.account_id WHERE v.subtype = 'interest' AND v.amount = -4.25").fetchone()
    add_account(world, brokerage["login_id"], "sweep", "depository", "cash management")
    later = (date.fromisoformat(brokerage["date"]) + timedelta(days=2)).isoformat()
    insert(world, _paid_in("sav", 200, "2026-03-31"), _paid_in("sav", 212, "2026-06-30"),
           _paid_in("joint", 3, "2026-06-30"), _paid_in("cd", 50, "2026-12-31"), _paid_in("cd", 60, "2025-12-31"),
           _paid_in("cd", 9, "2026-12-31", pending=True), _paid_in("cd", 8, "2026-02-01", tx_id="dropped"),
           _paid_in("gone", 7, "2026-02-01"), _paid_in("hsa", 6, "2026-02-01"), _paid_in("hers", 5, "2026-02-01"),
           _paid_in("sweep", 4.25, later), _paid_in("sweep", 1, "2026-11-01"),
           plaid_tx("sav", 40, "2026-05-01", primary="BANK_FEES", detailed="BANK_FEES_INTEREST_CHARGE"))
    store.mark_removed(world, [{"transaction_id": "dropped"}])
    # Sorted as something else since: still interest to the bank, and to the IRS.
    world.execute("UPDATE transactions SET kind = 'transfer' WHERE account_id = 'joint'")
    world.commit()
    before = 4.25
    got = taxes.tax_year(world, 2026, TODAY)
    named = {b["name"]: b["interest"] for b in got["income"]["banks"]}
    institution = world.execute("SELECT institution_name FROM logins WHERE id = ?", (brokerage["login_id"],)).fetchone()[0]
    assert named == {"Coastal": 415.0, "Harbor": 50.0, institution: 1.0}
    assert got["income"]["interest"] == before + 466
    assert got["income"]["total"] == round(12.5 + 3 + 4.25 + 20 + 30 + 1.5 + 3 + 466, 2)
    assert got["left_out"]["income"] >= 1                                    # the HSA's
    assert taxes.tax_year(world, 2025, TODAY)["income"]["banks"] == [{"name": "Harbor", "interest": 60.0}]


def test_interest_an_account_lists_as_activity_and_as_a_deposit_counts_once(conn):
    cash = add_account(conn, add_login(conn, "Schwab"), "cash", "depository", "cash management")
    _act(conn, cash, "i1", "2026-04-30", "cash", "interest", amount=-10)
    insert(conn, _paid_in(cash, 6, "2026-04-30"), _paid_in(cash, 4, "2026-04-30"))      # the same $10, in two
    assert taxes.tax_year(conn, 2026, TODAY)["income"]["interest"] == 10


def test_a_year_with_only_bank_interest_is_the_one_opened_in_january(conn):
    add_account(conn, add_login(conn, "Coastal"), "sav", "depository", "savings")
    insert(conn, _paid_in("sav", 412, "2026-06-30"))
    got = taxes.tax_year(conn, None, date(2027, 1, 2))
    assert (got["year"], got["income"]["interest"], got["income"]["total"]) == (2026, 412.0, 412.0)
