"""The recurring detector and Safe to spend, against hand counts."""

from __future__ import annotations

from datetime import date

import pytest

from apps.money import db, insights, recurring, safe, sorting, store
from apps.money.tests.conftest import add_account, add_login, insert, plaid_account, plaid_tx

TODAY = date(2026, 10, 30)


def _monthly(conn, account, merchant, amounts, start_month=6, day=7, **kw):
    txs = [plaid_tx(account, a, "2026-{:02d}-{:02d}".format(start_month + i, day), merchant=merchant, **kw)
           for i, a in enumerate(amounts)]
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    return ids


def _stream(conn, merchant):
    return conn.execute("SELECT * FROM recurring WHERE name = ?", (merchant,)).fetchone()


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn), "amex", "credit", "credit card", name="Amex")


class TestRecurring:
    def test_three_on_rhythm_is_established_and_the_next_date_follows(self, conn, card):
        _monthly(conn, card, "Spotify", [11.99, 11.99, 11.99, 11.99], start_month=7,
                 primary="ENTERTAINMENT", detailed="ENTERTAINMENT_MUSIC_AND_AUDIO")
        recurring.detect(conn, TODAY)
        s = _stream(conn, "Spotify")
        assert (s["cadence"], s["status"], s["count"], s["next_date"], s["variable"]) == (
            "monthly", "established", 4, "2026-11-07", 0)

    def test_two_is_only_early(self, conn, card):
        _monthly(conn, card, "Peloton", [44, 44], start_month=9)
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Peloton")["status"] == "early"

    def test_a_new_price_is_noticed(self, conn, card):
        _monthly(conn, card, "Netflix", [17.99, 17.99, 17.99, 19.99], start_month=7,
                 primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
        recurring.detect(conn, TODAY)
        s = _stream(conn, "Netflix")
        assert (s["previous_amount"], s["last_amount"], s["price_changed_on"], s["variable"]) == (
            17.99, 19.99, "2026-10-07", 0)

    def test_a_bill_that_swings_is_variable_not_a_price_change(self, conn, card):
        _monthly(conn, card, "Con Edison", [82.10, 104.55, 95.20, 110.40], start_month=7,
                 primary="RENT_AND_UTILITIES", detailed="RENT_AND_UTILITIES_GAS_AND_ELECTRICITY")
        recurring.detect(conn, TODAY)
        s = _stream(conn, "Con Edison")
        assert (s["variable"], s["previous_amount"], s["kind"]) == (1, None, "bill")

    def test_it_ends_when_a_charge_does_not_come(self, conn, card):
        _monthly(conn, card, "Hulu", [17.99, 17.99, 17.99], start_month=5, day=14)
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Hulu")["status"] == "ended"

    def test_a_yearly_charge_counts_after_two(self, conn, card):
        ids = insert(conn, plaid_tx(card, 139, "2024-11-12", merchant="Amazon Prime"),
                     plaid_tx(card, 139, "2025-11-12", merchant="Amazon Prime"))
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, TODAY)
        s = _stream(conn, "Amazon Prime")
        assert (s["cadence"], s["status"], s["next_date"]) == ("yearly", "established", "2026-11-12")

    def test_your_answer_survives_the_next_run(self, conn, card):
        _monthly(conn, card, "Spotify", [11.99] * 4, start_month=7)
        recurring.detect(conn, TODAY)
        recurring.answer(conn, _stream(conn, "Spotify")["id"], "not_one")
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Spotify")["answer"] == "not_one"

    def test_irregular_charges_are_not_a_subscription(self, conn, card):
        ids = insert(conn, *[plaid_tx(card, 5, d, merchant="Blue Bottle")
                             for d in ("2026-10-01", "2026-10-03", "2026-10-09", "2026-10-21", "2026-10-22")])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, TODAY)
        s = _stream(conn, "Blue Bottle")
        assert s is None or s["status"] != "established"


    def test_refunds_on_a_rhythm_are_not_money_coming_in(self, conn, card):
        ids = _monthly(conn, card, "Greenleaf", [-20, -20, -20, -20], start_month=7)
        conn.execute("UPDATE transactions SET kind = 'refund'")
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Greenleaf") is None
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (ids[0],)).fetchone()[0]
        assert recurring.group_charges(conn, key, card, "in") == []

    def test_a_payment_more_than_half_a_cycle_away_answers_another_date(self):
        """However wide the days early or late: a weekly charge 5 days off is nearer another week's."""
        weekly = {"cadence": "weekly", "day_window": 6}
        paid = [{"authorized_date": "2026-10-10", "date": "2026-10-10"}]
        assert recurring.paid_on(weekly, paid, date(2026, 10, 13)) is paid[0]
        assert recurring.paid_on(weekly, paid, date(2026, 10, 15)) is None

class TestSafeToSpend:
    @pytest.fixture
    def setup(self, conn, card):
        login = add_login(conn, "Coastal")
        chk = add_account(conn, login, "chk", "depository", "checking", current=6200, available=6120,
                          name="Coastal checking")
        # Paychecks every other Friday, the last on Oct 16 and Oct 30.
        pays = [plaid_tx(chk, -3450, d, merchant="Acme Payroll", primary="INCOME", detailed="INCOME_SALARY")
                for d in ("2026-08-21", "2026-09-04", "2026-09-18", "2026-10-02", "2026-10-16", "2026-10-30")]
        rent = [plaid_tx(chk, 2400, "2026-{:02d}-09".format(m), merchant="Rent Co", primary="RENT_AND_UTILITIES",
                         detailed="RENT_AND_UTILITIES_RENT") for m in (7, 8, 9, 10)]
        ids = insert(conn, *(pays + rent))
        sorting.sort_new(conn, ids, claude=False)
        # The Amex statement: $1,284.16 due Nov 5, $200 paid since.
        store.upsert_statements(conn, [{"account_id": card, "last_statement_issue_date": "2026-10-10",
                                        "last_statement_balance": 1284.16, "next_payment_due_date": "2026-11-05",
                                        "minimum_payment_amount": 40, "aprs": []}])
        paid = insert(conn, plaid_tx(card, -200, "2026-10-20", merchant=None, name="PAYMENT RECEIVED",
                                     primary="LOAN_PAYMENTS", detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"))
        sorting.sort_new(conn, paid, claude=False)
        recurring.detect(conn, TODAY)
        conn.commit()
        return chk

    def test_the_sum_written_out_matches_a_hand_count(self, conn, setup):
        s = safe.compute(conn, TODAY)
        assert s["payday"] == {"date": "2026-11-13", "how": "found", "amount": 3450.0, "name": "Acme Payroll"}
        assert [(x["name"], x["date"], x["amount"]) for x in s["leaving"]] == [
            ("Amex statement", "2026-11-05", 1084.16),
            ("Rent Co", "2026-11-09", 2400.0),
        ]
        # 6,120 available, less 3,484.16 leaving, less the 500 cushion.
        assert s["checking_total"] == 6120.0
        assert s["safe"] == 2135.84
        assert s["low"] == {"date": "2026-11-09", "balance": 2635.84}
        assert s["short"] == 0

    def test_dipping_below_the_cushion_says_how_short_and_when(self, conn, setup):
        conn.execute("UPDATE accounts SET available = 3000 WHERE id = ?", (setup,))
        s = safe.compute(conn, TODAY)
        assert s["low"]["date"] == "2026-11-09" and s["short"] == round(500 - (3000 - 3484.16), 2)

    def test_a_pinned_payday_and_cushion_are_used(self, conn, setup):
        db.set_setting(conn, "payday", "2026-11-06")
        db.set_setting(conn, "cushion", "0")
        s = safe.compute(conn, TODAY)
        assert s["payday"]["how"] == "set"
        assert [x["name"] for x in s["leaving"]] == ["Amex statement"]
        assert s["safe"] == round(6120 - 1084.16, 2)

    def test_a_statement_paid_in_full_is_not_counted(self, conn, setup, card):
        paid = insert(conn, plaid_tx(card, -1084.16, "2026-10-25", merchant=None, name="PAYMENT",
                                     primary="LOAN_PAYMENTS", detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"))
        sorting.sort_new(conn, paid, claude=False)
        assert [x["name"] for x in safe.compute(conn, TODAY)["leaving"]] == ["Rent Co"]

    def test_a_statement_due_after_payday_is_not_counted(self, conn, setup):
        login = add_login(conn, "Capital One")
        c1 = add_account(conn, login, "c1", "credit", "credit card", name="Capital One")
        store.upsert_statements(conn, [{"account_id": c1, "last_statement_issue_date": "2026-10-20",
                                        "last_statement_balance": 612.30, "next_payment_due_date": "2026-11-18",
                                        "aprs": []}])
        assert "Capital One statement" not in [x["name"] for x in safe.compute(conn, TODAY)["leaving"]]

    def test_an_unpaid_statement_a_few_days_late_leaves_today_and_an_older_one_does_not(self, conn, setup):
        lines = lambda day: [(x["name"], x["date"]) for x in safe.compute(conn, day)["leaving"]]  # noqa: E731
        assert ("Amex statement", "2026-11-10") in lines(date(2026, 11, 10))      # due the 5th
        assert "Amex statement" not in [name for name, _ in lines(date(2026, 11, 11))]

    def test_a_bank_connected_again_counts_once(self, conn, setup):
        """Disconnected, nothing of it counts; connected again, with its history sent again under new ids,
        the sum is the hand count above, not twice it."""
        from apps.money import relink, sync

        conn.execute("UPDATE accounts SET mask = '4321' WHERE id = ?", (setup,))
        login = conn.execute("SELECT login_id FROM accounts WHERE id = ?", (setup,)).fetchone()[0]
        bank = {"institution_id": "ins_9", "name": "Coastal"}
        conn.execute("UPDATE logins SET institution_id = 'ins_9', status = 'removed', token = X'' WHERE id = ?", (login,))
        conn.commit()
        assert safe.compute(conn, TODAY)["connected"] is False

        accounts = [plaid_account("chk-2", "depository", "checking", 6200, 6120, name="Coastal checking", mask="4321")]
        rows = [self._pay("chk-2", d) for d in ("2026-08-21", "2026-09-04", "2026-09-18", "2026-10-02",
                                               "2026-10-16", "2026-10-30")]
        rows += [self._rent("chk-2", "2026-{:02d}-09".format(m)) for m in (7, 8, 9, 10)]

        class Plaid:
            def signed_in(self, _token):
                return {}

            def transactions_sync(self, _token, _cursor):
                return {"added": rows, "modified": [], "removed": [], "accounts": accounts, "next_cursor": "1",
                        "status": "HISTORICAL_UPDATE_COMPLETE"}

        found = relink.plan(conn, bank, accounts, "me", "new")
        assert found.action == "adopt"
        relink.adopt(conn, found, {"item_id": "new", "access_token": "access-new"}, bank, "bank", accounts)
        conn.commit()
        assert sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone(),
                                      Plaid())["ok"]
        recurring.detect(conn, TODAY)
        s = safe.compute(conn, TODAY)
        assert (s["checking_total"], s["safe"], s["payday"]["date"]) == (6120.0, 2135.84, "2026-11-13")
        assert [(x["name"], x["amount"]) for x in s["leaving"]] == [("Amex statement", 1084.16), ("Rent Co", 2400.0)]

    def _add(self, conn, *txs):
        """Charges that arrive after the detector last ran."""
        sorting.sort_new(conn, insert(conn, *txs), claude=False)

    def _rent(self, chk, day, amount=2400, **kw):
        return plaid_tx(chk, amount, day, merchant="Rent Co", primary="RENT_AND_UTILITIES",
                        detailed="RENT_AND_UTILITIES_RENT", **kw)

    def _pay(self, chk, day, **kw):
        return plaid_tx(chk, -3450, day, merchant="Acme Payroll", primary="INCOME", detailed="INCOME_SALARY", **kw)

    def test_a_pending_bill_is_not_taken_twice(self, conn, setup):
        """The available balance already holds it; the detector reads only
        posted charges, so its date hadn't moved on (Dec 23)."""
        day = date(2026, 11, 9)
        conn.execute("UPDATE accounts SET available = 2600 WHERE id = ?", (setup,))
        self._add(conn, self._rent(setup, "2026-11-09", pending=True))
        s = safe.compute(conn, day)
        assert "Rent Co" not in [x["name"] for x in s["leaving"]]
        rent = [e for e in insights.forecast(conn, day)["events"] if e["name"] == "Rent Co"]
        assert [e["date"] for e in rent][:1] == ["2026-12-09"]
        # A bank that gives only a current balance hasn't taken it yet: it still leaves.
        conn.execute("UPDATE accounts SET available = NULL, current = 5000 WHERE id = ?", (setup,))
        assert ("Rent Co", 2400.0) in [(x["name"], x["amount"]) for x in safe.compute(conn, day)["leaving"]]

    def test_a_posted_bill_the_detector_has_not_seen_has_left(self, conn, setup):
        self._add(conn, self._rent(setup, "2026-11-09"))
        assert "Rent Co" not in [x["name"] for x in safe.compute(conn, date(2026, 11, 10))["leaving"]]

    def test_last_months_rent_does_not_answer_this_months(self, conn, setup):
        assert "Rent Co" in [x["name"] for x in safe.compute(conn, date(2026, 11, 4))["leaving"]]

    def test_payday_is_today_until_the_paycheck_posts(self, conn, setup):
        """It moved on two weeks at midnight, so two weeks of bills came out
        of a balance with no paycheck in it (Dec 23)."""
        day = date(2026, 11, 13)
        assert safe.compute(conn, day)["payday"]["date"] == "2026-11-13"
        pays = [e["date"] for e in insights.forecast(conn, day)["events"] if e["kind"] == "in"]
        assert pays[:2] == ["2026-11-13", "2026-11-27"]
        # Pending is not in the balance yet.
        self._add(conn, self._pay(setup, "2026-11-13", pending=True))
        assert safe.compute(conn, day)["payday"]["date"] == "2026-11-13"
        conn.execute("UPDATE transactions SET removed = 1 WHERE pending = 1")    # as Plaid does when it posts
        self._add(conn, self._pay(setup, "2026-11-13"))
        assert safe.compute(conn, day)["payday"]["date"] == "2026-11-27"
        # And the forecast doesn't add the one that is already in the balance.
        pays = [e["date"] for e in insights.forecast(conn, day)["events"] if e["kind"] == "in"]
        assert pays[0] == "2026-11-27"

    def test_a_pinned_payday_is_kept_until_income_posts(self, conn, setup):
        db.set_setting(conn, "payday", "2026-11-13")
        day = date(2026, 11, 13)
        assert safe.payday(conn, day) == {"date": "2026-11-13", "how": "set"}
        self._add(conn, self._pay(setup, "2026-11-13"))
        assert safe.payday(conn, day)["date"] == "2026-11-27"

    def test_with_nothing_connected_it_says_so(self, conn):
        s = safe.compute(conn, TODAY)
        assert s["connected"] is False and s["payday"]["how"] == "month_end"


class TestHabitsAreNotSubscriptions:
    """Found in the demo (Nov 1): weekly dinners out at different prices each
    time came up as a subscription."""

    def test_a_weekly_dinner_at_varying_prices_is_not_recurring(self, conn, card):
        from datetime import timedelta
        start = date(2026, 9, 3)
        ids = insert(conn, *[plaid_tx(card, amount, (start + timedelta(days=7 * i)).isoformat(), merchant="Corner Bistro",
                                      primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_RESTAURANT")
                             for i, amount in enumerate([42.10, 118.40, 63.00, 95.75, 51.20, 140.00, 77.30])])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Corner Bistro") is None

    def test_a_utility_at_varying_amounts_still_is(self, conn, card):
        _monthly(conn, card, "Con Edison", [82.10, 104.55, 95.20, 110.40], start_month=7,
                 primary="RENT_AND_UTILITIES", detailed="RENT_AND_UTILITIES_GAS_AND_ELECTRICITY")
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Con Edison") is not None
