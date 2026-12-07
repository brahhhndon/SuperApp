"""Spending's new charts (2026-11-06: "very limited ways to
visualize any of the data"): a category's year, the month's top shops, and
the month day by day. None may name a private shop."""

from __future__ import annotations

from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 6)


def _card(conn):
    return add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Sapphire")


def _coffee(card, amount, day, merchant="Blue Bottle"):
    return plaid_tx(card, amount, day, merchant=merchant)


def test_a_categorys_year_and_its_average_of_full_months(conn):
    card = _card(conn)
    ids = insert(conn, _coffee(card, 30, "2026-09-03"), _coffee(card, 50, "2026-10-04"),
                 _coffee(card, 7, "2026-11-02"))
    sorting.sort_new(conn, ids, claude=False)
    cat = conn.execute("SELECT category FROM transactions LIMIT 1").fetchone()[0]
    y = views.category_year(conn, cat, "2026-11", TODAY)
    assert len(y["history"]) == 12 and y["history"][-1] == {"month": "2026-11", "spent": 7}
    assert y["average"] == 40                     # Sep and Oct; Nov is still running, earlier months predate Money
    assert y["shops"] == [{"name": "Blue Bottle", "spent": 7, "count": 1, "private": False, "key": "e:ent-blue-bottle"}]


def test_top_shops_fold_every_purchase_from_a_private_shop(conn):
    card = _card(conn)
    ids = insert(conn, _coffee(card, 186, "2026-10-28", merchant="Catbird"),
                 _coffee(card, 40, "2026-10-29", merchant="Catbird"),
                 _coffee(card, 12, "2026-10-29"), _coffee(card, 9, "2026-10-30"))
    sorting.sort_new(conn, ids, claude=False)
    # Only one Catbird purchase is private; the other must not name the shop either.
    conn.execute("UPDATE transactions SET private = 1, private_label = 'A present' WHERE id = ?", (ids[0],))
    top = views.shops(conn, "2026-10", "all")
    # The private row has no key to open by: a tap shows the month's private
    # purchases, by label (roadmap N11).
    assert top[0] == {"name": "Private purchases", "spent": 226, "count": 2, "private": True, "key": None}
    assert top[1] == {"name": "Blue Bottle", "spent": 21, "count": 2, "private": False,
                      "key": conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (ids[2],)).fetchone()[0]}
    assert top[1]["key"]


def test_the_month_day_by_day(conn):
    card = _card(conn)
    ids = insert(conn, _coffee(card, 12, "2026-11-02"), _coffee(card, 8, "2026-11-02"))
    sorting.sort_new(conn, ids, claude=False)
    d = views.days(conn, "2026-11", TODAY)
    assert (d["first_weekday"], d["length"], len(d["days"])) == (6, 30, 6)   # Nov 1 2026 is a Sunday
    assert d["days"][1] == {"date": "2026-11-02", "spent": 20, "income": False}


def test_the_routes_answer_and_name_no_private_shop(conn):
    card = _card(conn)
    ids = insert(conn, _coffee(card, 186, "2026-10-28", merchant="Catbird"), _coffee(card, 12, "2026-10-29"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET private = 1, private_label = 'A present' WHERE id = ?", (ids[0],))
    conn.commit()
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    client = TestClient(app)
    cat = conn.execute("SELECT category FROM transactions WHERE id = ?", (ids[0],)).fetchone()[0]
    for path in ("/spending/category?category={}&month=2026-10".format(cat), "/spending/shops?month=2026-10",
                 "/spending/days?month=2026-10", "/spending/category?category=none&month=2026-10",
                 "/spending/flow?month=2026-10"):
        r = client.get("/api/money" + path + "&today=2026-11-06")
        assert r.status_code == 200, (path, r.text)
        assert "catbird" not in r.text.lower(), path
    assert client.get("/api/money/spending/days?month=October").status_code == 422


def test_where_the_money_went_adds_up(conn):
    login = add_login(conn, "Chase")
    chk = add_account(conn, login, "chk", "depository", "checking", current=5000, name="Checking")
    ids = insert(conn,
                 plaid_tx(chk, -3000, "2026-10-01", merchant="Acme Payroll", primary="INCOME", detailed="INCOME_WAGES"),
                 plaid_tx(chk, 1200, "2026-10-02", merchant="ClickPay", primary="RENT_AND_UTILITIES",
                          detailed="RENT_AND_UTILITIES_RENT"),
                 _coffee(chk, 300, "2026-10-03"), _coffee(chk, 100, "2026-10-04", merchant="Catbird"))
    sorting.sort_new(conn, ids, claude=False)
    f = views.flow(conn, "2026-10", TODAY)
    assert f["income"] == 3000
    assert f["spending"] == 400 and f["bills"] == 1200 and f["refunds"] == 0
    _adds_up(f)
    _agrees_with_cash_flow(conn, f, "2026-10")
    assert "catbird" not in str(f).lower()


def _adds_up(f):
    """Both columns of the Sankey come to the same total, and the categories
    fill Spending exactly."""
    came = f["income"] + f["refunds"] + f["from_before"]
    went = f["bills"] + f["bought"] + f["saving"] + f["left"]
    assert abs(came - went) < 0.02, f
    assert abs(sum(c["spent"] for c in f["categories"]) - f["bought"]) < 0.02, f
    assert all(v >= 0 for k, v in f.items() if k in ("bills", "bought", "refunds", "saving", "left", "from_before"))
    assert all(c["spent"] > 0 for c in f["categories"])


def _agrees_with_cash_flow(conn, f, month):
    from apps.money import insights
    cf = insights.cashflow(conn, month, TODAY)
    assert abs(f["bills"] + f["spending"] - cf["out"]) < 0.02, (f, cf)
    assert abs(f["saving"] + f["left"] - f["from_before"] - cf["kept"]) < 0.02, (f, cf)


def _month_with(conn, *txs):
    login = add_login(conn, "Chase")
    chk = add_account(conn, login, "chk", "depository", "checking", current=5000, name="Checking")
    sorting.sort_new(conn, insert(conn, *[tx(chk) for tx in txs]), claude=False)
    return chk


def _pay(amount, day="2026-10-01"):
    return lambda a: plaid_tx(a, -amount, day, merchant="Acme Payroll", primary="INCOME", detailed="INCOME_WAGES")


def _rent(amount, day="2026-10-02"):
    return lambda a: plaid_tx(a, amount, day, merchant="ClickPay", primary="RENT_AND_UTILITIES",
                              detailed="RENT_AND_UTILITIES_RENT")


def _shop(amount, day="2026-10-03", merchant="Blue Bottle"):
    return lambda a: _coffee(a, amount, day, merchant=merchant)


def test_a_refund_bigger_than_the_months_purchases_in_its_category(conn):
    """A return of last month's shopping (-250) with only 40 of shopping this
    month: the category nets to -210 and can't be a band, so it comes back
    as refunds and the sums still meet cash flow's."""
    _month_with(conn, _pay(3000), _rent(1200), _shop(300))
    card = _card(conn)
    clothes = dict(merchant="Uniqlo", primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
    # Money arriving on a card is a refund (sorting.py).
    sorting.sort_new(conn, insert(conn, plaid_tx(card, 40, "2026-10-05", **clothes),
                                  plaid_tx(card, -250, "2026-10-06", **clothes)), claude=False)
    assert conn.execute("SELECT kind, category FROM transactions WHERE amount = -250").fetchone()[:] == ("refund", "shopping")
    f = views.flow(conn, "2026-10", TODAY)
    assert f["refunds"] == 210 and f["bought"] == 300 and f["spending"] == 90
    _adds_up(f)
    _agrees_with_cash_flow(conn, f, "2026-10")


def test_more_out_than_in_and_money_moved_to_saving(conn):
    chk = _month_with(conn, _pay(1000), _rent(1200), _shop(300))
    sav = add_account(conn, add_login(conn, "Ally"), "sav", "depository", "savings", current=100, name="Savings")
    ids = insert(conn, plaid_tx(chk, 500, "2026-10-07", merchant="Transfer to savings", primary="TRANSFER_OUT",
                                detailed="TRANSFER_OUT_SAVINGS"),
                 plaid_tx(sav, -500, "2026-10-07", merchant="Transfer from checking", primary="TRANSFER_IN",
                          detailed="TRANSFER_IN_SAVINGS"))
    sorting.sort_new(conn, ids, claude=False)
    f = views.flow(conn, "2026-10", TODAY)
    assert f["saving"] == 500 and f["income"] == 1000
    assert f["left"] == 0 and f["from_before"] == 1000 > 0
    _adds_up(f)
    _agrees_with_cash_flow(conn, f, "2026-10")


def test_a_month_with_nothing_in_it(conn):
    _card(conn)
    f = views.flow(conn, "2026-10", TODAY)
    assert f["categories"] == [] and f["income"] == 0 and f["bought"] == 0
    _adds_up(f)


def test_seven_categories_fold_the_smallest_into_everything_else(conn):
    shops = [("Blue Bottle", "FOOD_AND_DRINK", "FOOD_AND_DRINK_COFFEE"),
             ("Whole Foods", "FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES"),
             ("Uniqlo", "GENERAL_MERCHANDISE", "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
             ("AMC", "ENTERTAINMENT", "ENTERTAINMENT_TV_AND_MOVIES"),
             ("Uber", "TRANSPORTATION", "TRANSPORTATION_TAXIS_AND_RIDE_SHARES"),
             ("Home Depot", "HOME_IMPROVEMENT", "HOME_IMPROVEMENT_HARDWARE"),
             ("CVS", "MEDICAL", "MEDICAL_PHARMACIES_AND_SUPPLEMENTS"),
             ("Petco", "GENERAL_SERVICES", "GENERAL_SERVICES_OTHER_GENERAL_SERVICES")]
    _month_with(conn, _pay(5000), *[(lambda a, m=m, p=p, d=d, n=n: plaid_tx(a, 10 * (n + 1), "2026-10-09",
                                                                            merchant=m, primary=p, detailed=d))
                                    for n, (m, p, d) in enumerate(shops)])
    f = views.flow(conn, "2026-10", TODAY, top=3)
    assert [c["name"] for c in f["categories"]][-1] == "Everything else"
    assert len(f["categories"]) == 4
    _adds_up(f)
