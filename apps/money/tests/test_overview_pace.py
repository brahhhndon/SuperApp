"""Overview's pace line (2026-11-06: "very limited ways to visualize
any of the data"): this month added up day by day, beside a usual month."""

from __future__ import annotations

from datetime import date

from apps.money import sorting, views
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx


def _card(conn):
    return add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Sapphire")


def test_this_month_adds_up_day_by_day(conn):
    card = _card(conn)
    ids = insert(conn, plaid_tx(card, 10, "2026-11-01"), plaid_tx(card, 5, "2026-11-01"),
                 plaid_tx(card, 20, "2026-11-04"))
    sorting.sort_new(conn, ids, claude=False)
    p = views.pace(conn, date(2026, 11, 6))
    assert (p["days"], p["today"]) == (30, 6)
    assert p["spent"] == [15, 15, 15, 35, 35, 35]
    assert p["usual"] is None                       # no earlier month to compare with


def test_usual_is_the_three_months_before_stretched_to_this_one(conn):
    card = _card(conn)
    ids = insert(conn, *[plaid_tx(card, 31, "2026-{:02d}-{:02d}".format(m, d)) for m in (8, 10) for d in (1, 31)],
                 *[plaid_tx(card, 60, "2026-09-{:02d}".format(d)) for d in (1, 30)])
    sorting.sort_new(conn, ids, claude=False)
    p = views.pace(conn, date(2026, 11, 6))
    assert len(p["usual"]) == 30
    # Day 1 of each month: 31, 60, 31; the last day: 62, 120, 62.
    assert p["usual"][0] == round((31 + 60 + 31) / 3, 2)
    assert p["usual"][-1] == round((62 + 120 + 62) / 3, 2)
    # It ends where Spending's usual month does.
    assert p["usual"][-1] == round(sum(views.usual(conn, date(2026, 11, 1)).values()), 2)


def test_card_payments_and_transfers_are_not_spending(conn):
    card = _card(conn)
    ids = insert(conn, plaid_tx(card, 40, "2026-11-02"),
                 plaid_tx(card, -500, "2026-11-03", merchant="Payment", primary="LOAN_PAYMENTS",
                          detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"))
    sorting.sort_new(conn, ids, claude=False)
    assert views.pace(conn, date(2026, 11, 3))["spent"] == [0, 40, 40]


def test_overview_carries_it(conn):
    _card(conn)
    assert views.overview(conn, date(2026, 11, 6))["pace"]["days"] == 30


def test_a_short_month_stretches_and_a_month_without_data_is_skipped(conn):
    """March against February (28 days, stretched to 31) and December; January
    has nothing at all, so it is not a zero month, as in `usual()`."""
    card = _card(conn)
    ids = insert(conn, plaid_tx(card, 10, "2026-02-01"), plaid_tx(card, 28, "2026-02-28"),
                 plaid_tx(card, 31, "2025-12-01"), plaid_tx(card, 31, "2025-12-31"))
    sorting.sort_new(conn, ids, claude=False)
    p = views.pace(conn, date(2026, 3, 10))
    assert p["days"] == 31 and len(p["usual"]) == 31
    assert p["usual"][0] == round((10 + 31) / 2, 2)
    assert p["usual"][29] == round((10 + 31) / 2, 2)     # Feb's day 27 and Dec's day 30
    assert p["usual"][-1] == round((38 + 62) / 2, 2)      # both months' last days
    assert p["usual"][-1] == round(sum(views.usual(conn, date(2026, 3, 1)).values()), 2)


def test_a_refund_can_take_the_month_below_zero(conn):
    card = _card(conn)
    ids = insert(conn, plaid_tx(card, -80, "2026-11-01"), plaid_tx(card, 30, "2026-11-02"))
    sorting.sort_new(conn, ids, claude=False)
    assert views.pace(conn, date(2026, 11, 2))["spent"] == [-80, -50]
