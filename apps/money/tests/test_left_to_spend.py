"""Left to spend this month (roadmap X9), against a hand count."""

from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import left, recurring, sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 8)


def _monthly(account, merchant, amount, day, months, **kw):
    return [plaid_tx(account, amount, "2026-{:02d}-{:02d}".format(m, day), merchant=merchant, **kw) for m in months]


@pytest.fixture
def home(conn):
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=6000,
                      available=6000, name="Coastal checking")
    card = add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Sapphire")
    hers = add_account(conn, add_login(conn, "Her bank"), "hers", "depository", "checking", current=900,
                       name="Her checking", owner="partner")
    pays = [plaid_tx(chk, -3450, d, merchant="Acme Payroll", primary="INCOME", detailed="INCOME_SALARY")
            for d in ("2026-08-28", "2026-09-11", "2026-09-25", "2026-10-09", "2026-10-23", "2026-11-06")]
    rent = _monthly(chk, "Rent Co", 2400, 9, (7, 8, 9, 10), primary="RENT_AND_UTILITIES",
                    detailed="RENT_AND_UTILITIES_RENT")
    netflix = _monthly(card, "Netflix", 15.49, 3, (7, 8, 9, 10, 11), primary="ENTERTAINMENT",
                       detailed="ENTERTAINMENT_TV_AND_MOVIES")
    spotify = _monthly(card, "Spotify", 11.99, 20, (7, 8, 9, 10), primary="ENTERTAINMENT",
                       detailed="ENTERTAINMENT_MUSIC_AND_AUDIO")
    secret = _monthly(card, "Lumen Studio", 30, 25, (7, 8, 9, 10), primary="ENTERTAINMENT",
                      detailed="ENTERTAINMENT_OTHER_ENTERTAINMENT")
    now = [plaid_tx(card, 250, "2026-11-04", merchant="Whole Foods", primary="FOOD_AND_DRINK",
                    detailed="FOOD_AND_DRINK_GROCERIES"),
           plaid_tx(card, 5.5, "2026-11-05", merchant="Blue Bottle"),
           plaid_tx(card, 186, "2026-11-07", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                    detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
           # Hers: her pay and her purchase are not his to spend.
           plaid_tx(hers, -2000, "2026-11-02", merchant="Her Payroll", primary="INCOME", detailed="INCOME_SALARY"),
           plaid_tx(hers, 999, "2026-11-03", merchant="Her Shop", primary="GENERAL_MERCHANDISE",
                    detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE")]
    ids = insert(conn, *(pays + rent + netflix + spotify + secret + now))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET category = 'groceries' WHERE merchant_name = 'Whole Foods'")
    conn.execute("UPDATE categories SET target = 400 WHERE id = 'groceries'")
    recurring.detect(conn, TODAY)
    # Two private shops: a purchase this month, and a subscription still to
    # come. Both count; neither is named.
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Gift', private_source = 'you' "
                 "WHERE merchant_name = 'Catbird'")
    conn.execute("INSERT INTO private_shops (merchant_key) SELECT DISTINCT merchant_key FROM transactions "
                 "WHERE merchant_name = 'Lumen Studio'")
    conn.commit()
    return {"chk": chk, "card": card}


def _client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


def test_the_sum_matches_a_hand_count(conn, home):
    out = left.compute(conn, TODAY)
    # In: the Nov 6 paycheck, and the Nov 20 one still to come. Her pay is hers.
    assert out["income"]["received"] == 3450.0
    assert [(x["name"], x["date"], x["amount"]) for x in out["income"]["expected"]] == [
        ("Acme Payroll", "2026-11-20", 3450.0)]
    assert out["income"]["total"] == 6900.0
    # Still to come: rent, Spotify, and the private shop's subscription,
    # unnamed and undated. Netflix came on the 3rd, so it is in spent, not here.
    assert [(x["name"], x["date"], x["amount"]) for x in out["bills"]] == [
        ("Rent Co", "2026-11-09", 2400.0), ("Spotify", "2026-11-20", 11.99), ("Private", None, 30.0)]
    assert out["bills_total"] == 2441.99
    # Spent: Netflix 15.49, groceries 250, coffee 5.50, the private 186. Not her 999.
    assert out["spent"] == 456.99
    assert (out["spent_budgeted"], out["spent_flexible"]) == (250.0, 206.99)
    # Groceries' $400 budget keeps its unspent $150.
    assert out["budgets"] == [{"id": "groceries", "name": "Groceries", "available": 400.0, "spent": 250.0,
                               "coming": 0.0, "kept": 150.0}]
    assert out["kept"] == 150.0
    assert out["left"] == round(6900 - 2441.99 - 456.99 - 150, 2) == 3851.02
    # Nov 8 to Nov 30 is 23 days, today included.
    assert out["days_left"] == 23
    # Only Safe to spend says an amount per day (the owner's choice, Dec 29 2026).
    assert "per_day" not in out
    assert out["ready"] is True and out["partner_left_out"] is True


def test_no_private_shop_is_named(conn, home):
    for day in (TODAY, date(2026, 11, 1), date(2026, 11, 30)):
        text = json.dumps(left.compute(conn, day)).lower()
        assert "catbird" not in text and "lumen" not in text


def test_a_private_shops_dates_are_one_undated_line(conn, home):
    """A private shop's bill or paycheck still to come counts, as one line
    with how many and their sum, never its dates: a monthly $30 on the 25th
    points at the shop (review, Nov 8)."""
    out = left.compute(conn, TODAY)
    private = [x for x in out["bills"] if x["private"]]
    assert private == [{"date": None, "name": "Private", "amount": 30.0, "count": 1, "variable": False,
                        "private": True, "kind": None}]
    assert "2026-11-25" not in json.dumps(out)
    # A paycheck from a shop kept private: counted the same way.
    conn.execute("INSERT INTO private_shops (merchant_key) SELECT DISTINCT merchant_key FROM transactions "
                 "WHERE merchant_name = 'Acme Payroll'")
    out = left.compute(conn, TODAY)
    assert out["income"]["expected"] == [{"date": None, "name": "Private", "amount": 3450.0, "count": 1,
                                          "variable": False, "private": True}]
    assert out["income"]["total"] == 6900.0
    assert "acme" not in json.dumps(out).lower()


def test_a_bill_in_a_budgeted_category_comes_out_of_its_room_once(conn, home):
    """Entertainment's $30: Netflix took 15.49, Spotify's 11.99 is still to
    come, so the budget keeps 2.52 and Spotify isn't counted twice."""
    conn.execute("UPDATE categories SET target = 30 WHERE id = 'entertainment'")
    out = left.compute(conn, TODAY)
    ent = next(b for b in out["budgets"] if b["id"] == "entertainment")
    assert ent["coming"] == round(11.99 + 30, 2)       # the private subscription is filed there too
    assert ent["kept"] == 0.0
    conn.execute("UPDATE categories SET target = 60 WHERE id = 'entertainment'")
    ent = next(b for b in left.compute(conn, TODAY)["budgets"] if b["id"] == "entertainment")
    assert ent["kept"] == round(60 - 15.49 - 11.99 - 30, 2)


def test_a_budget_gone_over_keeps_nothing_and_the_rest_comes_from_the_pool(conn, home):
    conn.execute("UPDATE categories SET target = 200 WHERE id = 'groceries'")
    out = left.compute(conn, TODAY)
    assert out["budgets"][0]["kept"] == 0.0 and out["kept"] == 0.0
    assert out["left"] == round(6900 - 2441.99 - 456.99, 2)


def test_a_budget_has_used_what_both_people_spent_in_it(conn, home):
    """A target is the household's (Dec 24): her $100 of groceries leaves $50 of the $400 to keep, comes off
    nothing else, and what Spending shows for the category is what the budget shows."""
    from apps.money import views
    before = left.compute(conn, TODAY)
    ids = insert(conn, plaid_tx("hers", 100, "2026-11-06", merchant="Her Grocer", primary="FOOD_AND_DRINK",
                                detailed="FOOD_AND_DRINK_GROCERIES"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET category = 'groceries' WHERE merchant_name = 'Her Grocer'")
    conn.commit()
    out = left.compute(conn, TODAY)
    [groceries] = out["budgets"]
    assert (groceries["spent"], groceries["kept"]) == (350.0, 50.0)
    assert groceries["spent"] == views.spend_by_category(conn, date(2026, 11, 1), TODAY)["groceries"]
    assert (out["spent"], out["spent_budgeted"]) == (before["spent"], 250.0)     # still his and joint only
    assert out["left"] == round(before["left"] + 100, 2)                         # kept back less, once
    # What is sent to Claude leaves her purchases out.
    from apps.money import agent
    told = agent.t_left(conn, {}, TODAY)
    assert [b["spent"] for b in told["budgets"]] == [250.0]


def test_a_date_already_paid_is_not_still_to_come(conn, home):
    ids = insert(conn, plaid_tx(home["chk"], 2400, "2026-11-09", merchant="Rent Co", primary="RENT_AND_UTILITIES",
                                detailed="RENT_AND_UTILITIES_RENT"))
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, date(2026, 11, 10))
    conn.commit()
    out = left.compute(conn, date(2026, 11, 10))
    assert "Rent Co" not in [x["name"] for x in out["bills"]]
    assert out["spent"] == round(456.99 + 2400, 2)


def test_card_statements_are_not_bills_the_purchases_already_count(conn, home):
    from apps.money import store
    store.upsert_statements(conn, [{"account_id": home["card"], "last_statement_issue_date": "2026-10-28",
                                    "last_statement_balance": 900, "next_payment_due_date": "2026-11-22",
                                    "minimum_payment_amount": 40, "aprs": []}])
    assert left.compute(conn, TODAY)["bills_total"] == 2441.99


def test_without_income_it_is_not_ready(conn):
    card = add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card")
    insert(conn, plaid_tx(card, 20, "2026-11-02"))
    out = left.compute(conn, TODAY)
    assert out["ready"] is False and out["income"]["total"] == 0 and out["partner_left_out"] is False


def test_the_route_answers_as_of_a_day(conn, home):
    response = _client().get("/api/money/left-to-spend?today=2026-11-08")
    assert response.status_code == 200
    assert response.json()["left"] == 3851.02
    assert _client().get("/api/money/left-to-spend?today=nope").status_code == 400


def test_a_date_long_past_with_no_payment_is_late_not_still_to_come(conn, home):
    names = lambda day: [x["name"] for x in left.compute(conn, day)["bills"]]  # noqa: E731
    assert "Rent Co" in names(date(2026, 11, 14))         # due the 9th, and a monthly bill may be 5 days late
    assert "Rent Co" not in names(date(2026, 11, 15))


def test_money_moved_between_accounts_on_a_rhythm_is_neither_income_nor_a_bill(conn, home):
    before = left.compute(conn, TODAY)
    ids = insert(conn, *(
        _monthly(home["chk"], "Rainy Day In", -500, 15, (7, 8, 9, 10), primary="TRANSFER_IN",
                 detailed="TRANSFER_IN_ACCOUNT_TRANSFER")
        + _monthly(home["chk"], "Rainy Day Out", 300, 16, (7, 8, 9, 10), primary="TRANSFER_OUT",
                   detailed="TRANSFER_OUT_ACCOUNT_TRANSFER")))
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    conn.commit()
    moves = conn.execute("SELECT direction, kind, status, next_date FROM recurring WHERE name LIKE 'Rainy Day%' "
                         "ORDER BY direction").fetchall()
    assert [tuple(m) for m in moves] == [("in", "transfer", "established", "2026-11-15"),
                                         ("out", "transfer", "established", "2026-11-16")]
    out = left.compute(conn, TODAY)
    assert out["income"] == before["income"] and out["bills"] == before["bills"] and out["left"] == before["left"]


def test_a_purchase_filed_under_saving_is_not_spent(conn, home):
    conn.execute("INSERT INTO categories (id, name, kind) VALUES ('nest_egg', 'Nest egg', 'saving')")
    [i] = insert(conn, plaid_tx(home["chk"], 400, "2026-11-06", merchant="Brokerage Co"))
    sorting.sort_new(conn, [i], claude=False)
    spent = left.compute(conn, TODAY)["spent"]
    conn.execute("UPDATE transactions SET category = 'nest_egg' WHERE id = ?", (i,))
    assert left.compute(conn, TODAY)["spent"] == round(spent - 400, 2)
