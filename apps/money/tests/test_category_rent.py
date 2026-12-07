"""The category split and the rent rule agree (2026-11-11): rent counts once, shared as it was
paid, in Who paid, in Bills' card and in the Bills and Rent sheets, so they add up."""

from __future__ import annotations

from datetime import date

import pytest

from apps.money import views
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 10)
OWNERS = ("me", "partner", "both")


@pytest.fixture
def world(conn):
    venmo = add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", "depository", "checking", name="Personal Profile")
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")
    her = add_account(conn, add_login(conn, "Credit Union"), "her", "depository", "checking", name="Hers", owner="partner")

    def file(account, amount, day, name, category, merchant=None):
        [i] = insert(conn, plaid_tx(account, amount, day, merchant=merchant, name=name))
        conn.execute("UPDATE transactions SET kind = 'spend', category = ? WHERE id = ?", (category, i))
        conn.commit()

    # October: the landlord is paid 5,000 from her account; he sent her 2,500 in two payments,
    # one the day before; and he buys groceries and she buys coffee; both pay an internet bill.
    file(her, 5000.0, "2026-10-01", "LANDLORD PROPERTIES", "rent")
    file(venmo, 1400.0, "2026-09-30", 'Sam Rivera "🏠"', "rent")
    file(venmo, 1100.0, "2026-10-01", 'Sam Rivera "🏠"', "rent")
    file(chk, 120.0, "2026-10-04", "WHOLE FOODS", "groceries", merchant="Whole Foods")
    file(her, 15.0, "2026-10-05", "COFFEE", "coffee", merchant="Blue Bottle")
    file(chk, 70.0, "2026-10-06", "FIBER CO", "internet", merchant="Fiber Co")
    return chk


def _shares(conn, month):
    """Every Spending category's owners plus Bills', added up per owner."""
    out = views.spending(conn, month, TODAY)
    total = {o: 0.0 for o in OWNERS}
    for row in out["categories"]:
        for o in OWNERS:
            total[o] += row["owners"][o]["spent"]
    for o in OWNERS:
        total[o] += out["bills"]["owners"][o]["spent"]
    return {o: round(v, 2) for o, v in total.items()}, out


class TestRentIsCountedOnceInTheCategorySplit:
    def test_the_categories_add_up_to_who_paid(self, conn, world):
        shares, _ = _shares(conn, "2026-10")
        paid = views.who_paid(conn, "2026-10", TODAY)["owners"]
        assert shares == {o: paid[o]["spent"] for o in OWNERS}

    def test_bills_card_shares_rent_by_what_he_sent(self, conn, world):
        _, out = _shares(conn, "2026-10")
        bills = out["bills"]["owners"]
        # Rent 5,000 counted once (2,500 his, 2,500 hers) plus a 70 internet bill that is his.
        assert (bills["me"]["spent"], bills["partner"]["spent"]) == (2500.0 + 70.0, 2500.0)
        rent = next(t for t in out["bills"]["types"] if t["id"] == "rent")["owners"]
        assert (rent["me"]["spent"], rent["partner"]["spent"]) == (2500.0, 2500.0)

    def test_counts_stay_the_lines(self, conn, world):
        _, out = _shares(conn, "2026-10")
        rent = next(t for t in out["bills"]["types"] if t["id"] == "rent")["owners"]
        # The landlord payment is one line on her account; his payments are not on it.
        assert rent["partner"]["count"] == 1

    def test_the_sheet_for_rent_and_for_bills_agree_with_who_paid(self, conn, world):
        paid = views.who_paid(conn, "2026-10", TODAY)["owners"]
        rent_sheet = views.category_year(conn, "rent", "2026-10", TODAY)
        bills_sheet = views.category_year(conn, "bills", "2026-10", TODAY)
        assert (rent_sheet["owners"]["me"]["spent"], rent_sheet["owners"]["partner"]["spent"]) == (2500.0, 2500.0)
        assert bills_sheet["owners"]["me"]["spent"] == pytest.approx(paid["me"]["bills"])
        assert bills_sheet["owners"]["partner"]["spent"] == pytest.approx(paid["partner"]["bills"])

    def test_the_sheets_twelve_months_share_it_too(self, conn, world):
        sheet = views.category_year(conn, "rent", "2026-10", TODAY)
        octo = next(h for h in sheet["owners_history"] if h["month"] == "2026-10")["owners"]
        assert (octo["me"]["spent"], octo["partner"]["spent"]) == (2500.0, 2500.0)
        # September holds his early payment on the line, but its dollars belong to October's rent.
        sept = next(h for h in sheet["owners_history"] if h["month"] == "2026-09")["owners"]
        assert sept["me"]["spent"] == 0.0

    def test_a_category_that_is_not_rent_is_untouched(self, conn, world):
        sheet = views.category_year(conn, "groceries", "2026-10", TODAY)
        assert (sheet["owners"]["me"]["spent"], sheet["owners"]["partner"]["spent"]) == (120.0, 0.0)

    def test_without_her_account_it_is_what_it_was(self, conn):
        venmo = add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", "depository", "checking", name="Personal Profile")
        [i] = insert(conn, plaid_tx(venmo, 2500.0, "2026-10-01", merchant=None, name='Sam Rivera "🏠"'))
        conn.execute("UPDATE transactions SET kind = 'spend', category = 'rent' WHERE id = ?", (i,))
        conn.commit()
        shares, out = _shares(conn, "2026-10")
        paid = views.who_paid(conn, "2026-10", TODAY)["owners"]
        assert shares["me"] == paid["me"]["spent"] == 2500.0 and shares["partner"] == 0.0
