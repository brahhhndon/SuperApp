"""Who paid, by category (2026-11-11: "look at Groceries or Eating Out or another
category and see a split of paid by me vs paid by [the partner] vs paid from
joint"): every category's spending in a period by whose money paid it."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import access
from apps.money import sorting, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 10)
OWNERS = ("me", "partner", "both")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def accounts(conn):
    mine = add_account(conn, add_login(conn, "Chase"), "mine", "credit", "credit card", name="Mine")
    hers = add_account(conn, add_login(conn, "Amex"), "hers", "credit", "credit card", name="Hers", owner="partner")
    ours = add_account(conn, add_login(conn, "Coastal"), "ours", "depository", "checking", name="Joint", owner="both")
    return mine, hers, ours


def buy(conn, account, amount, day, category, private=False, kind=None):
    """One purchase (a refund when `amount` is negative) in `category`."""
    [tx] = insert(conn, plaid_tx(account, amount, day, merchant="Shop {}".format(day)))
    sorting.sort_new(conn, [tx], claude=False)
    conn.execute("UPDATE transactions SET category = ?, category_source = 'you', private = ?, kind = COALESCE(?, kind) "
                 "WHERE id = ?", (category, 1 if private else 0, kind, tx))
    conn.commit()
    return tx


def row(rows, category_id):
    return next(r for r in rows if r["id"] == category_id)


def shares(owners):
    return {o: (owners[o]["spent"], owners[o]["count"]) for o in OWNERS}


def as_partner():
    return access.set_viewer(access.PARTNER)


class TestEachCategoryByWhoPaid:
    def test_a_category_splits_among_mine_the_partners_and_joint(self, conn, accounts):
        mine, hers, ours = accounts
        buy(conn, mine, 60, "2026-10-03", "groceries")
        buy(conn, mine, 40, "2026-10-04", "groceries")
        buy(conn, hers, 30, "2026-10-05", "groceries")
        buy(conn, ours, 10, "2026-10-06", "groceries")
        out = views.spending(conn, "2026-10", TODAY)
        assert shares(row(out["categories"], "groceries")["owners"]) == {
            "me": (100.0, 2), "partner": (30.0, 1), "both": (10.0, 1)}

    def test_a_type_counts_in_its_parent(self, conn, accounts):
        mine, hers, _ = accounts
        buy(conn, mine, 20, "2026-10-03", "coffee")           # Eating out > Coffee
        buy(conn, hers, 50, "2026-10-04", "eating_out")
        eating = row(views.spending(conn, "2026-10", TODAY)["categories"], "eating_out")
        assert shares(eating["owners"]) == {"me": (20.0, 1), "partner": (50.0, 1), "both": (0.0, 0)}
        assert eating["spent"] == 70.0

    def test_what_is_not_sorted_yet_is_split_too(self, conn, accounts):
        mine, _, ours = accounts
        [a, b] = insert(conn, plaid_tx(mine, 15, "2026-10-03"), plaid_tx(ours, 5, "2026-10-04"))
        conn.execute("UPDATE transactions SET category = NULL, kind = 'spend' WHERE id IN (?, ?)", (a, b))
        conn.commit()
        unsorted = next(r for r in views.spending(conn, "2026-10", TODAY)["categories"] if r["id"] is None)
        assert shares(unsorted["owners"]) == {"me": (15.0, 1), "partner": (0.0, 0), "both": (5.0, 1)}

    def test_a_refund_takes_from_the_owner_it_went_back_to(self, conn, accounts):
        mine, hers, _ = accounts
        buy(conn, mine, 100, "2026-10-03", "shopping")
        buy(conn, mine, -30, "2026-10-09", "shopping")
        buy(conn, hers, 20, "2026-10-04", "shopping")
        shopping = row(views.spending(conn, "2026-10", TODAY)["categories"], "shopping")
        assert shares(shopping["owners"])["me"] == (70.0, 2)
        assert shopping["spent"] == 90.0

    def test_every_row_names_all_three_even_when_only_one_paid(self, conn, accounts):
        mine, _, _ = accounts
        buy(conn, mine, 12, "2026-10-03", "gifts")
        gifts = row(views.spending(conn, "2026-10", TODAY)["categories"], "gifts")
        assert set(gifts["owners"]) == set(OWNERS)
        assert shares(gifts["owners"]) == {"me": (12.0, 1), "partner": (0.0, 0), "both": (0.0, 0)}

    def test_a_split_purchase_counts_once_in_each_category_its_lines_are_in(self, conn, accounts):
        mine, _, _ = accounts
        tx = buy(conn, mine, 100, "2026-10-03", "groceries")
        conn.execute("INSERT INTO splits (transaction_id, line, amount, category, shared) VALUES "
                     "(?, 1, 60, 'groceries', 0), (?, 2, 40, 'eating_out', 0)", (tx, tx))
        conn.commit()
        rows = views.spending(conn, "2026-10", TODAY)["categories"]
        assert shares(row(rows, "groceries")["owners"])["me"] == (60.0, 1)
        assert shares(row(rows, "eating_out")["owners"])["me"] == (40.0, 1)

    def test_a_run_of_months_adds_its_months(self, conn, accounts):
        mine, hers, _ = accounts
        buy(conn, mine, 10, "2026-07-03", "groceries")
        buy(conn, hers, 20, "2026-08-03", "groceries")
        buy(conn, mine, 40, "2026-09-03", "groceries")
        buy(conn, mine, 99, "2026-10-03", "groceries")            # outside the quarter
        quarter = row(views.spending(conn, "2026-07..2026-09", TODAY)["categories"], "groceries")
        assert shares(quarter["owners"]) == {"me": (50.0, 2), "partner": (20.0, 1), "both": (0.0, 0)}


class TestWhoPaidSaysTheSame:
    """A category's shares are Who paid's, cut by category: add them up and you get its numbers."""

    @pytest.mark.parametrize("period", ["2026-10", "2026-07..2026-10"])
    def test_the_categories_and_bills_add_up_to_who_paid(self, conn, accounts, period):
        mine, hers, ours = accounts
        rent = conn.execute("SELECT id FROM categories WHERE id = 'rent'").fetchone()[0]
        buy(conn, mine, 60, "2026-10-03", "groceries")
        buy(conn, hers, 30, "2026-09-05", "eating_out")
        buy(conn, ours, 10, "2026-10-06", "coffee")
        buy(conn, mine, -12, "2026-10-07", "groceries")
        buy(conn, mine, 3000, "2026-10-01", rent)
        buy(conn, hers, 1500, "2026-08-01", rent)
        spending = views.spending(conn, period, TODAY)
        paid = views.who_paid(conn, period, TODAY)["owners"]
        for owner in OWNERS:
            added = sum(r["owners"][owner]["spent"] for r in spending["categories"]) \
                + spending["bills"]["owners"][owner]["spent"]
            assert round(added, 2) == paid[owner]["spent"], owner

    def test_bills_split_with_their_types(self, conn, accounts):
        mine, hers, _ = accounts
        buy(conn, mine, 3000, "2026-10-01", "rent")
        buy(conn, hers, 90, "2026-10-02", "internet")
        bills = views.spending(conn, "2026-10", TODAY)["bills"]
        assert shares(bills["owners"]) == {"me": (3000.0, 1), "partner": (90.0, 1), "both": (0.0, 0)}
        by_type = {t["id"]: t["owners"] for t in bills["types"]}
        assert shares(by_type["rent"])["me"] == (3000.0, 1) and shares(by_type["internet"])["partner"] == (90.0, 1)


class TestWhoPaidMeansWhoseMoneyPaid:
    def test_a_card_counts_for_the_account_that_pays_it_when_paid_from_says_one(self, conn, accounts):
        mine, hers, ours = accounts
        conn.execute("UPDATE accounts SET owner = 'both' WHERE id = ?", (mine,))
        conn.execute("UPDATE accounts SET owner = 'me' WHERE id = ?", (ours,))
        conn.execute("UPDATE accounts SET paid_from = ? WHERE id = ?", (ours, mine))
        buy(conn, mine, 60, "2026-10-03", "groceries")
        buy(conn, hers, 30, "2026-10-04", "groceries")
        groceries = row(views.spending(conn, "2026-10", TODAY)["categories"], "groceries")
        assert shares(groceries["owners"]) == {"me": (60.0, 1), "partner": (30.0, 1), "both": (0.0, 0)}

    def test_with_no_paid_from_it_is_the_account_it_went_on(self, conn, accounts):
        mine, _, _ = accounts
        conn.execute("UPDATE accounts SET owner = 'both' WHERE id = ?", (mine,))
        buy(conn, mine, 60, "2026-10-03", "groceries")
        groceries = row(views.spending(conn, "2026-10", TODAY)["categories"], "groceries")
        assert shares(groceries["owners"])["both"] == (60.0, 1)


class TestTheCountIsTheListBehindIt:
    """"See them" opens Activity for the category, the owner and the period: its count is the card's."""

    @pytest.mark.parametrize("viewer", ["owner", "partner"])
    @pytest.mark.parametrize("period", ["2026-10", "2026-07..2026-10"])
    def test_each_share_counts_what_activity_lists(self, conn, accounts, viewer, period):
        mine, hers, ours = accounts
        buy(conn, mine, 60, "2026-10-03", "groceries")
        buy(conn, mine, 40, "2026-08-04", "groceries")
        buy(conn, hers, 30, "2026-10-05", "groceries")
        buy(conn, ours, 10, "2026-09-06", "coffee")
        buy(conn, mine, -5, "2026-10-08", "groceries")
        buy(conn, mine, 7, "2026-10-09", "groceries", private=True)
        token = as_partner() if viewer == "partner" else None
        try:
            rows = views.spending(conn, period, TODAY)["categories"]
            first, last = views._month_bounds(period)
            for category in ("groceries", "eating_out"):
                for owner in OWNERS:
                    listed = views.activity(conn, limit=500, start=first.isoformat(), end=last.isoformat(),
                                            owner=owner, kind="spend,refund", category=category)
                    count = row(rows, category)["owners"][owner]["count"] if any(r["id"] == category for r in rows) else 0
                    assert len(listed["items"]) == count, (viewer, period, category, owner)
        finally:
            if token is not None:
                access.reset_viewer(token)


class TestForHer:
    """A private purchase's category is not hers to learn: it is in no share of hers (the list behind a
    category leaves it out the same way) and so does its total: nothing says one was left out."""

    @pytest.fixture
    def world(self, conn, accounts):
        mine, hers, _ = accounts
        buy(conn, mine, 100, "2026-10-03", "gifts")
        buy(conn, mine, 40, "2026-10-04", "gifts", private=True)
        buy(conn, hers, 25, "2026-10-05", "gifts")
        buy(conn, mine, 15, "2026-10-06", "coffee", private=True)
        return accounts

    def test_he_sees_every_one_in_its_share(self, conn, world):
        gifts = row(views.spending(conn, "2026-10", TODAY)["categories"], "gifts")
        assert shares(gifts["owners"]) == {"me": (140.0, 2), "partner": (25.0, 1), "both": (0.0, 0)}
        assert "owners_omitted" not in gifts

    def test_she_sees_no_private_purchase_in_any_category_and_nothing_says_one_was_left_out(self, conn, world):
        token = as_partner()
        try:
            out = views.spending(conn, "2026-10", TODAY)
        finally:
            access.reset_viewer(token)
        rows = out["categories"]
        gifts = row(rows, "gifts")
        assert shares(gifts["owners"]) == {"me": (100.0, 1), "partner": (25.0, 1), "both": (0.0, 0)}
        assert gifts["spent"] == 125.0                           # no private purchase in it, so total == shares
        assert "owners_omitted" not in gifts
        assert all(r["id"] != "eating_out" for r in rows)        # its only purchase was private: no row, no hint of one
        # What the categories leave out is one line with no category; the month's total is what it is for him.
        assert out["private_purchases"] == {"spent": 55.0, "count": 2}
        assert out["total"] == 180.0

    def test_the_sheets_month_and_year_leave_it_out_for_her_too(self, conn, world):
        token = as_partner()
        try:
            year = views.category_year(conn, "gifts", "2026-10", TODAY)
        finally:
            access.reset_viewer(token)
        assert shares(year["owners"])["me"] == (100.0, 1) and "owners_omitted" not in year
        assert shares(year["owners_history"][-1]["owners"])["me"] == (100.0, 1)
        assert year["history"][-1]["spent"] == 125.0             # her category's own bar holds no private purchase


class TestTheCategorySheet:
    def test_the_month_and_the_twelve_months_to_it_by_who_paid(self, conn, accounts):
        mine, hers, ours = accounts
        buy(conn, mine, 60, "2026-10-03", "groceries")
        buy(conn, hers, 30, "2026-10-05", "groceries")
        buy(conn, ours, 20, "2026-08-06", "groceries")
        buy(conn, mine, 11, "2025-11-06", "groceries")           # the oldest of the twelve
        buy(conn, mine, 99, "2025-10-30", "groceries")           # one month too old
        year = views.category_year(conn, "groceries", "2026-10", TODAY)
        assert shares(year["owners"]) == {"me": (60.0, 1), "partner": (30.0, 1), "both": (0.0, 0)}
        months = year["owners_history"]
        assert [h["month"] for h in months] == [h["month"] for h in year["history"]]
        assert (months[0]["month"], months[-1]["month"]) == ("2025-11", "2026-10")
        by = {h["month"]: h["owners"] for h in months}
        assert shares(by["2026-08"])["both"] == (20.0, 1) and shares(by["2025-11"])["me"] == (11.0, 1)
        assert shares(by["2026-09"]) == {o: (0.0, 0) for o in OWNERS}

    def test_for_him_each_months_shares_add_up_to_the_months_total(self, conn, accounts):
        mine, hers, _ = accounts
        buy(conn, mine, 60, "2026-10-03", "groceries")
        buy(conn, hers, 30, "2026-09-05", "groceries")
        buy(conn, mine, 7, "2026-09-06", "groceries", private=True)
        year = views.category_year(conn, "groceries", "2026-10", TODAY)
        for total, owned in zip(year["history"], year["owners_history"]):
            assert round(sum(owned["owners"][o]["spent"] for o in OWNERS), 2) == total["spent"], total["month"]

    def test_a_type_alone_and_what_is_not_sorted(self, conn, accounts):
        mine, hers, _ = accounts
        buy(conn, mine, 20, "2026-10-03", "coffee")
        buy(conn, hers, 50, "2026-10-04", "eating_out")
        coffee = views.category_year(conn, "coffee", "2026-10", TODAY)
        assert shares(coffee["owners"]) == {"me": (20.0, 1), "partner": (0.0, 0), "both": (0.0, 0)}
        parent = views.category_year(conn, "eating_out", "2026-10", TODAY)
        assert shares(parent["owners"])["partner"] == (50.0, 1) and shares(parent["owners"])["me"] == (20.0, 1)
        [tx] = insert(conn, plaid_tx(mine, 9, "2026-10-05"))
        conn.execute("UPDATE transactions SET category = NULL, kind = 'spend' WHERE id = ?", (tx,))
        conn.commit()
        assert shares(views.category_year(conn, "none", "2026-10", TODAY)["owners"])["me"] == (9.0, 1)

    def test_the_routes_carry_it(self, conn, accounts, client):
        mine, _, _ = accounts
        buy(conn, mine, 60, "2026-10-03", "groceries")
        spending = client.get("/api/money/spending", params={"month": "2026-10", "today": "2026-11-10"}).json()
        assert shares(row(spending["categories"], "groceries")["owners"])["me"] == (60.0, 1)
        year = client.get("/api/money/spending/category", params={"category": "groceries", "month": "2026-10",
                                                                 "today": "2026-11-10"}).json()
        assert shares(year["owners"])["me"] == (60.0, 1) and len(year["owners_history"]) == 12
