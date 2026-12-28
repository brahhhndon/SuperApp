"""Rent, after the pre-deploy review (2026-11-11): the findings, each as a test.

B1 the Rent and Bills sheets count rent once; H1 her landlord payment can come early (Aug 31 for Sept);
H2 hiding or disconnecting her account must not bring the double rent back; M1 shares never add to more
than the Bills total; M2 a split purchase is matched by its lines, never half-excluded."""

from __future__ import annotations

from datetime import date

import pytest

from apps.money import rent, splits, views
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 10)
HALF = 2500.0
WHOLE = 5000.0


@pytest.fixture
def his(conn):
    venmo = add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", "depository", "checking", name="Personal Profile")
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")
    return venmo, chk


@pytest.fixture
def hers(conn):
    return add_account(conn, add_login(conn, "Credit Union"), "her", "depository", "checking", name="Hers", owner="partner")


def _line(conn, account, amount, day, name, category="rent"):
    [i] = insert(conn, plaid_tx(account, amount, day, merchant=None, name=name))
    conn.execute("UPDATE transactions SET kind = 'spend', category = ? WHERE id = ?", (category, i))
    conn.commit()
    return i


def _landlord(conn, hers, day, amount=WHOLE):
    return _line(conn, hers, amount, day, "LANDLORD PROPERTIES")


def _venmo(conn, venmo, day, amount=HALF):
    return _line(conn, venmo, amount, day, 'Sam Rivera "🏠"')


def _who(conn, month):
    return views.who_paid(conn, month, TODAY)


def _bills(conn, month):
    return views.spending(conn, month, TODAY)["bills"]


class TestAnEarlyLandlordPayment:
    """H1: the owner's own data has 'Aug 31' Venmo halves; her payment can move too."""

    def test_two_rents_in_one_calendar_month_are_two_rents(self, conn, his, hers):
        venmo, _ = his
        _landlord(conn, hers, "2026-08-01")                 # August's rent
        _landlord(conn, hers, "2026-08-31")                 # September's, paid early
        _venmo(conn, venmo, "2026-07-31")                   # his half of August's, the day before
        _venmo(conn, venmo, "2026-08-31")                   # his half of September's
        out = _who(conn, "2026-08")
        # Counted once each: two rents of 5,000 = 10,000, his two halves 5,000, hers the rest.
        assert out["owners"]["me"]["spent"] + out["owners"]["partner"]["spent"] == pytest.approx(2 * WHOLE)
        assert (out["owners"]["me"]["spent"], out["owners"]["partner"]["spent"]) == (2 * HALF, 2 * HALF)
        assert _who(conn, "2026-09")["owners"]["me"]["spent"] == 0.0

    def test_two_rents_days_apart_across_a_month_end_are_two_rents(self, conn, his, hers):
        _landlord(conn, hers, "2026-08-31")                 # August's, paid late
        _landlord(conn, hers, "2026-09-01")                 # September's, on time
        for month in ("2026-08", "2026-09"):
            assert _who(conn, month)["rent"]["events"] == 1, month
            assert _who(conn, month)["rent"]["landlord"] == WHOLE, month

    def test_a_run_of_months_does_not_double_it(self, conn, his, hers):
        venmo, _ = his
        _landlord(conn, hers, "2026-08-01")
        _landlord(conn, hers, "2026-08-31")
        _venmo(conn, venmo, "2026-07-31")
        _venmo(conn, venmo, "2026-08-31")
        out = _who(conn, "2026-08..2026-09")["owners"]
        assert round(out["me"]["spent"] + out["partner"]["spent"], 2) == 2 * WHOLE
        assert round(sum(e["landlord"] for e in rent.events(conn, date(2026, 8, 1), date(2026, 9, 30))), 2) == 2 * WHOLE

    def test_each_half_belongs_to_the_nearest_payment(self, conn, his, hers):
        venmo, _ = his
        _landlord(conn, hers, "2026-08-01")
        _landlord(conn, hers, "2026-08-31")
        a = _venmo(conn, venmo, "2026-07-31")
        b = _venmo(conn, venmo, "2026-08-31")
        events = {e["date"]: [x["id"] for x in e["lines"]] for e in rent.events(conn, date(2026, 8, 1), date(2026, 9, 30))}
        assert events == {"2026-08-01": [a], "2026-08-31": [b]}


class TestHerAccountHiddenOrDisconnected:
    """H2: the same accounts are counted by the rent rule as by every total."""

    def _world(self, conn, his, hers):
        venmo, _ = his
        _landlord(conn, hers, "2026-10-01")
        _venmo(conn, venmo, "2026-10-01")

    def test_hidden_account_rent_is_still_counted_once(self, conn, his, hers):
        self._world(conn, his, hers)
        conn.execute("UPDATE accounts SET hidden = 1 WHERE id = ?", (hers,))
        conn.commit()
        out = _who(conn, "2026-10")
        assert (out["owners"]["me"]["spent"], out["owners"]["partner"]["spent"]) == (HALF, HALF)
        assert out["rent"]["events"] == 1 and out["rent"]["alone"] == 0.0
        assert _bills(conn, "2026-10")["spent"] == WHOLE

    def test_a_removed_login_does_not_bring_the_double_rent_back(self, conn, his, hers):
        self._world(conn, his, hers)
        conn.execute("UPDATE logins SET status = 'removed' WHERE id = (SELECT login_id FROM accounts WHERE id = ?)", (hers,))
        conn.commit()
        out = _who(conn, "2026-10")
        assert (out["owners"]["me"]["spent"], out["owners"]["partner"]["spent"]) == (HALF, HALF)
        assert out["rent"]["alone"] == 0.0
        assert _bills(conn, "2026-10")["spent"] == WHOLE


class TestHeSendsMoreThanTheLandlordWasPaid:
    """M1: the shares are never more than the Bills total."""

    def test_the_shares_add_up_to_the_bills_total(self, conn, his, hers):
        venmo, _ = his
        _landlord(conn, hers, "2026-10-01", 2000.0)
        _venmo(conn, venmo, "2026-10-01", HALF)             # 2,500 against a 2,000 rent
        bills = _bills(conn, "2026-10")
        owners = bills["owners"]
        assert round(owners["me"]["spent"] + owners["partner"]["spent"] + owners["both"]["spent"], 2) == bills["spent"]
        who = _who(conn, "2026-10")["owners"]
        assert round(who["me"]["bills"] + who["partner"]["bills"], 2) == bills["spent"]
        # the 2,500 is not a reimbursement of a 2,000 rent: it is his own payment, counted as it was
        assert rent.summary(conn, date(2026, 10, 1), date(2026, 10, 31))["his"] == 0.0

    def test_a_reimbursement_that_fits_is_matched_and_a_second_that_does_not_is_left_alone(self, conn, his, hers):
        venmo, _ = his
        _landlord(conn, hers, "2026-10-01", 4000.0)
        fits = _venmo(conn, venmo, "2026-10-01", 3000.0)
        _venmo(conn, venmo, "2026-10-02", 2000.0)           # 3,000 + 2,000 would be more than 4,000
        events = rent.events(conn, date(2026, 10, 1), date(2026, 10, 31))
        assert [[l["id"] for l in e["lines"]] for e in events] == [[fits]]
        assert (events[0]["his"], events[0]["hers"]) == (3000.0, 1000.0)


class TestASplitPurchase:
    """M2: matched by its lines; a purchase that is only partly rent is left alone, whole."""

    def _split(self, conn, tx_id, lines):
        splits.save(conn, tx_id, lines) if hasattr(splits, "save") else None

    def test_a_purchase_split_into_rent_and_utilities_is_not_matched_or_half_removed(self, conn, his, hers):
        venmo, _ = his
        _landlord(conn, hers, "2026-10-01")
        tx = _venmo(conn, venmo, "2026-10-01", HALF)
        conn.execute("INSERT INTO splits (transaction_id, line, amount, category, shared, note) VALUES (?, 1, 3000, 'rent', 0, '')", (tx,))
        conn.execute("INSERT INTO splits (transaction_id, line, amount, category, shared, note) VALUES (?, 2, 650, 'utilities', 0, '')", (tx,))
        conn.commit()
        events = rent.events(conn, date(2026, 10, 1), date(2026, 10, 31))
        # not matched as a reimbursement (it is part utilities), so nothing of it is taken off hers
        assert events and events[0]["lines"] == [] and events[0]["reimbursed"] == 0.0
        assert tx not in rent.excluded_ids(conn, date(2026, 10, 1), date(2026, 10, 31))
        # and its utilities line is still in Bills
        types = {t["id"]: t["spent"] for t in _bills(conn, "2026-10")["types"]}
        assert types.get("utilities") == 650.0


class TestTheSheetsCountRentOnce:
    """B1: the Rent and Bills sheets: bars, average, list total and shares agree with the Bills card."""

    def _world(self, conn, his, hers):
        venmo, _ = his
        for month in ("2026-08", "2026-09", "2026-10"):
            _landlord(conn, hers, month + "-01")
            _venmo(conn, venmo, month + "-01", 1400.0)
            _venmo(conn, venmo, month + "-01", 1100.0)

    def test_the_rent_sheets_bars_average_and_total_are_the_rent_once(self, conn, his, hers):
        self._world(conn, his, hers)
        sheet = views.category_year(conn, "rent", "2026-10", TODAY)
        by_month = {h["month"]: h["spent"] for h in sheet["history"]}
        assert by_month["2026-10"] == WHOLE and by_month["2026-09"] == WHOLE and by_month["2026-08"] == WHOLE
        assert sheet["average"] == WHOLE
        listed = views.category_purchases(conn, "rent", "2026-10")
        assert listed["spent"] == WHOLE and listed["count"] == 1
        owners = sheet["owners"]
        assert (owners["me"]["spent"], owners["partner"]["spent"]) == (HALF, HALF)

    def test_the_bills_sheet_agrees_with_the_bills_card(self, conn, his, hers):
        self._world(conn, his, hers)
        card = _bills(conn, "2026-10")
        sheet = views.category_year(conn, "bills", "2026-10", TODAY)
        assert next(h for h in sheet["history"] if h["month"] == "2026-10")["spent"] == card["spent"] == WHOLE
        assert round(sum(v["spent"] for v in sheet["owners"].values()), 2) == card["spent"]
        assert views.category_purchases(conn, "bills", "2026-10")["spent"] == card["spent"]
        types = {t["id"]: t["spent"] for t in sheet["types"]}
        assert types["rent"] == WHOLE

    def test_a_category_that_is_not_rent_is_untouched_by_all_this(self, conn, his, hers):
        self._world(conn, his, hers)
        _line(conn, his[1], 120.0, "2026-10-04", "WHOLE FOODS", "groceries")
        sheet = views.category_year(conn, "groceries", "2026-10", TODAY)
        assert next(h for h in sheet["history"] if h["month"] == "2026-10")["spent"] == 120.0


class TestTheAssistantNeverDoubleCountsRent:
    """M3 (reviewed, not a defect): Ask Money's tools only ever see his accounts (db.claude_accounts: the
    partner's are hers, not his to share), so her landlord payment is never in what the assistant adds up;
    only his own half is. Held here so that a change to what it may see cannot bring the double rent back."""

    def test_with_her_account_connected_the_assistants_rent_is_his_half_only(self, conn, his, hers):
        from apps.money import agent
        venmo, _ = his
        _landlord(conn, hers, "2026-10-01")
        _venmo(conn, venmo, "2026-10-01", 1400.0)
        _venmo(conn, venmo, "2026-10-01", 1100.0)
        answer = agent.t_spending(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY)
        text = str(answer)
        bills = answer["bills"]
        types = {t["type"]: t["spent"] for b in bills for t in b.get("types", [])}
        assert sum(b["spent"] for b in bills) == HALF, text[:400]
        assert types.get("Rent") == HALF, (types, text[:400])
