"""Rent shared with the partner (2026-11-11): he sends her half by Venmo, she
pays the whole to the landlord. Counted once, shared as it was paid."""

from __future__ import annotations

from datetime import date

import pytest

from apps.money import insights, rent, views
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 10)
HIS_HALF = (1400.0, 1100.0)      # the two Venmo payments, 2,500 together
WHOLE = 5000.0                   # the rent the landlord is paid


@pytest.fixture
def his(conn):
    """His Venmo account (a payment app, so its lines naming a person are payments to one)
    and his checking."""
    venmo = add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", "depository", "checking",
                        name="Personal Profile")
    checking = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")
    return venmo, checking


@pytest.fixture
def hers(conn):
    """Her checking, connected (the second state); tests of the first state don't ask for it."""
    return add_account(conn, add_login(conn, "Credit Union"), "her", "depository", "checking", name="Hers",
                       owner="partner")


def _rent(conn, account, amount, day, name):
    """A purchase filed under Rent, as the lines are in the owner's data."""
    [i] = insert(conn, plaid_tx(account, amount, day, merchant=None, name=name))
    conn.execute("UPDATE transactions SET kind = 'spend', category = 'rent' WHERE id = ?", (i,))
    conn.commit()
    return i


def _his_half(conn, venmo, day, amounts=HIS_HALF):
    return [_rent(conn, venmo, a, day, 'Sam Rivera "🏠"') for a in amounts]


def _owners(conn, month="2026-10"):
    return views.who_paid(conn, month, TODAY)["owners"]


class TestHerAccountNotConnected:
    def test_his_half_is_his_and_the_card_says_where_the_rest_is_not_seen(self, conn, his):
        venmo, _ = his
        _his_half(conn, venmo, "2026-10-01")
        out = views.who_paid(conn, "2026-10", TODAY)
        assert (out["owners"]["me"]["spent"], out["owners"]["me"]["bills"]) == (2500.0, 2500.0)
        assert out["owners"]["partner"]["spent"] == 0.0
        assert out["rent"] == {"events": 0, "landlord": 0.0, "his": 0.0, "hers": 0.0, "alone": 2500.0, "alone_count": 2}

    def test_nothing_else_moves(self, conn, his):
        venmo, _ = his
        _his_half(conn, venmo, "2026-10-01")
        assert rent.exclusion(conn, date(2026, 10, 1), date(2026, 10, 31)) == ("", [])
        assert rent.owner_shift(conn, date(2026, 10, 1), date(2026, 10, 31))["partner"] == {"spent": 0.0, "bills": 0.0}


class TestHerAccountConnected:
    def test_the_whole_rent_counts_once_shared_by_what_he_sent(self, conn, his, hers):
        venmo, _ = his
        _his_half(conn, venmo, "2026-10-01")
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")
        out = views.who_paid(conn, "2026-10", TODAY)
        me, her = out["owners"]["me"], out["owners"]["partner"]
        assert (me["spent"], her["spent"]) == (2500.0, 2500.0)
        assert me["spent"] + her["spent"] == WHOLE
        assert (me["bills"], her["bills"]) == (2500.0, 2500.0)
        # Lines are listed where they were paid: his two payments, her one.
        assert (me["count"], her["count"]) == (2, 1)
        assert out["rent"] == {"events": 1, "landlord": WHOLE, "his": 2500.0, "hers": 2500.0, "alone": 0.0, "alone_count": 0}

    def test_one_payment_a_different_amount_or_none(self, conn, his, hers):
        venmo, _ = his
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")
        assert (_owners(conn)["me"]["spent"], _owners(conn)["partner"]["spent"]) == (0.0, WHOLE)
        _rent(conn, venmo, 2000.0, "2026-10-01", 'Sam Rivera "🏠"')
        assert (_owners(conn)["me"]["spent"], _owners(conn)["partner"]["spent"]) == (2000.0, 3000.0)
        _rent(conn, venmo, 1000.0, "2026-10-02", 'Sam Rivera "🏠"')
        assert (_owners(conn)["me"]["spent"], _owners(conn)["partner"]["spent"]) == (3000.0, 2000.0)

    def test_what_he_overpays_is_not_a_reimbursement_and_the_shares_still_add_up(self, conn, his, hers):
        # 1,500 against a 1,000 rent is more than the landlord was paid: it is not his half of it, so it
        # stays his own payment as it was, and hers is the landlord payment whole. Shares = Bills total
        # (pre-deploy review M1: they once added up to more than the total).
        venmo, _ = his
        _rent(conn, hers, 1000.0, "2026-10-01", "ClickPay rent")
        _rent(conn, venmo, 1500.0, "2026-10-01", 'Sam Rivera "🏠"')
        o = _owners(conn)
        assert (o["me"]["spent"], o["partner"]["spent"]) == (1500.0, 1000.0)
        assert o["me"]["bills"] + o["partner"]["bills"] == views.spending(conn, "2026-10", TODAY)["bills"]["spent"]

    def test_rent_sent_the_day_before_belongs_to_the_next_months_rent(self, conn, his, hers):
        # Aug 31 for Sept 1, as in the owner's data: August is not left with two of his halves.
        venmo, _ = his
        _his_half(conn, venmo, "2026-08-31")
        _rent(conn, hers, WHOLE, "2026-09-01", "ClickPay rent")
        aug, sep = _owners(conn, "2026-08"), _owners(conn, "2026-09")
        assert (aug["me"]["spent"], aug["partner"]["spent"]) == (0.0, 0.0)
        assert (sep["me"]["spent"], sep["partner"]["spent"]) == (2500.0, 2500.0)
        both = views.who_paid(conn, "2026-08..2026-09", TODAY)["owners"]
        assert (both["me"]["spent"], both["partner"]["spent"]) == (2500.0, 2500.0)

    def test_a_late_payment_belongs_to_it_and_one_too_far_is_just_his(self, conn, his, hers):
        venmo, _ = his
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")
        _rent(conn, venmo, 2500.0, "2026-10-05", 'Sam Rivera "🏠"')
        o = _owners(conn)
        assert (o["me"]["spent"], o["partner"]["spent"]) == (2500.0, 2500.0)
        _rent(conn, venmo, 500.0, "2026-10-25", 'Sam Rivera "🏠"')
        o = _owners(conn)
        assert (o["me"]["spent"], o["partner"]["spent"]) == (3000.0, 2500.0)
        assert views.who_paid(conn, "2026-10", TODAY)["rent"]["alone"] == 500.0

    def test_a_zelle_line_from_his_bank_counts_as_a_payment_to_her(self, conn, his, hers):
        _, checking = his
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")
        _rent(conn, checking, 2500.0, "2026-10-01", "Zelle payment to Sam Rivera Conf# abc123")
        o = _owners(conn)
        assert (o["me"]["spent"], o["partner"]["spent"]) == (2500.0, 2500.0)

    def test_his_own_payment_to_the_landlord_is_not_a_reimbursement(self, conn, his, hers):
        _, checking = his
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")
        _rent(conn, checking, 900.0, "2026-10-01", "ACH payment to Landlord LLC")
        o = _owners(conn)
        assert (o["me"]["spent"], o["partner"]["spent"]) == (900.0, WHOLE)

    def test_a_month_without_her_payment_keeps_his_half_his(self, conn, his, hers):
        venmo, _ = his
        _his_half(conn, venmo, "2026-09-01")      # before her account was connected
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")
        _his_half(conn, venmo, "2026-10-01")
        assert _owners(conn, "2026-09")["me"]["spent"] == 2500.0
        assert _owners(conn, "2026-10")["partner"]["spent"] == 2500.0

    def test_a_run_of_months_adds_the_months(self, conn, his, hers):
        venmo, _ = his
        for month in ("2026-07", "2026-08", "2026-09"):
            _his_half(conn, venmo, month + "-01")
            _rent(conn, hers, WHOLE, month + "-01", "ClickPay rent")
        q = views.who_paid(conn, "2026-07..2026-09", TODAY)
        assert (q["owners"]["me"]["spent"], q["owners"]["partner"]["spent"]) == (3 * 2500.0, 3 * 2500.0)
        assert q["rent"]["events"] == 3 and q["rent"]["landlord"] == 3 * WHOLE
        by = {h["month"]: h["owners"] for h in q["history"]}
        assert by["2026-08"]["me"]["spent"] == by["2026-08"]["partner"]["spent"] == 2500.0


class TestCountedOnceElsewhere:
    def _both(self, conn, his, hers):
        venmo, _ = his
        _his_half(conn, venmo, "2026-10-01")
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")

    def test_the_bills_card_the_cash_flow_and_where_it_went_count_the_rent_once(self, conn, his, hers):
        first, last = date(2026, 10, 1), date(2026, 10, 31)
        self._both(conn, his, hers)
        assert views.bills(conn, first, last)["spent"] == WHOLE
        assert insights._flows(conn, first, last)["out"] == WHOLE
        flow = views.flow(conn, "2026-10", TODAY)
        assert flow["bills"] == WHOLE and flow["bills"] + flow["bought"] == insights._flows(conn, first, last)["out"]

    def test_without_her_account_it_is_what_it_was(self, conn, his):
        venmo, _ = his
        _his_half(conn, venmo, "2026-10-01")
        first, last = date(2026, 10, 1), date(2026, 10, 31)
        assert views.bills(conn, first, last)["spent"] == 2500.0
        assert insights._flows(conn, first, last)["out"] == 2500.0

    def test_the_days_running_total_agrees(self, conn, his, hers):
        self._both(conn, his, hers)
        assert insights._out_running(conn, date(2026, 10, 1), 31)[-1] == WHOLE

    def test_the_count_and_the_activity_list_behind_each_share_agree(self, conn, his, hers):
        self._both(conn, his, hers)
        o = _owners(conn)
        for who in ("me", "partner", "both"):
            listed = views.activity(conn, limit=50, start="2026-10-01", end="2026-10-31", owner=who, kind="spend,refund")
            assert len(listed["items"]) == o[who]["count"], who


class TestAnythingElseIsLeftAlone:
    def test_an_ordinary_month_is_unchanged(self, conn, his, hers):
        venmo, checking = his
        [i] = insert(conn, plaid_tx(checking, 30.0, "2026-10-03"))
        o = _owners(conn)
        assert (o["me"]["spent"], o["partner"]["spent"]) == (30.0, 0.0)
        assert views.who_paid(conn, "2026-10", TODAY)["rent"]["events"] == 0

    def test_a_rent_line_that_is_not_in_the_rent_category_is_not_matched(self, conn, his, hers):
        venmo, _ = his
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")
        [i] = insert(conn, plaid_tx(venmo, 2500.0, "2026-10-01", merchant=None, name='Sam Rivera "🍕"'))
        conn.execute("UPDATE transactions SET kind = 'spend', category = 'restaurants' WHERE id = ?", (i,))
        conn.commit()
        o = _owners(conn)
        assert (o["me"]["spent"], o["partner"]["spent"]) == (2500.0, WHOLE)

    def test_a_removed_line_counts_for_nothing(self, conn, his, hers):
        venmo, _ = his
        ids = _his_half(conn, venmo, "2026-10-01")
        _rent(conn, hers, WHOLE, "2026-10-01", "ClickPay rent")
        conn.execute("UPDATE transactions SET removed = 1 WHERE id IN (?, ?)", ids)
        conn.commit()
        o = _owners(conn)
        assert (o["me"]["spent"], o["partner"]["spent"]) == (0.0, WHOLE)


def test_rent_and_who_paid_share_one_payer_definition():
    """Second review, L8: two copies could drift and tell two stories about whose a purchase is."""
    from apps.money import db
    assert views.PAYER is db.PAYER and rent._PAYER is db.PAYER
