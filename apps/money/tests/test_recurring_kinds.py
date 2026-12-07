"""What counts as a subscription (review of the owner's list, 2026-11-06):
$3,210.40 a month of "subscriptions" held a card payment, an investment
transfer, rent, and shops he buys from often. Each case from that list."""

from __future__ import annotations

from datetime import date, timedelta

from apps.money import recurring, sorting, store, views
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 6)


def _world(conn):
    login = add_login(conn, "Chase")
    card = add_account(conn, login, "card", "credit", "credit card", name="Sapphire")
    checking = add_account(conn, login, "chk", "depository", "checking", current=5000, name="Checking")
    return card, checking


def _stream(conn, name):
    return conn.execute("SELECT * FROM recurring WHERE name = ?", (name,)).fetchone()


def _monthly(day0, n, step=31):
    return [(day0 + timedelta(days=step * i)).isoformat() for i in range(n)]


class TestMisfiledCharges:
    def test_a_card_payment_filed_as_a_purchase_is_put_back(self, conn):
        card, checking = _world(conn)
        ids = insert(conn, *[plaid_tx(checking, 1162.73, d, merchant="CHASE CREDIT CRD", primary="LOAN_PAYMENTS",
                                      detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT")
                             for d in _monthly(date(2026, 6, 3), 5)])
        sorting.sort_new(conn, ids, claude=False)
        # The newest arrived pending, unlabeled, and was guessed as a purchase.
        conn.execute("UPDATE transactions SET kind='spend', category='other', category_source='claude' WHERE id=?",
                     (ids[-1],))
        recurring.detect(conn, TODAY)
        assert _stream(conn, "CHASE CREDIT CRD")["kind"] == "card_payment"     # by most charges, not the newest
        assert sorting.repair_kinds(conn) == 1
        row = store.transaction(conn, ids[-1])
        assert (row["kind"], row["category"], row["category_source"]) == ("card_payment", None, "none")
        assert views.recurring_list(conn)["subscriptions_monthly"] == 0

    def test_a_kind_you_set_or_a_rules_category_is_kept(self, conn):
        card, checking = _world(conn)
        [mine, ruled] = insert(conn, *[plaid_tx(checking, 2500, d, merchant="Pershing", primary="TRANSFER_OUT",
                                                detailed="TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS")
                                       for d in ("2026-10-01", "2026-11-01")])
        conn.execute("UPDATE transactions SET kind='spend', kind_source='you' WHERE id=?", (mine,))
        conn.execute("UPDATE transactions SET kind='spend', category='saving', category_source='rule' WHERE id=?", (ruled,))
        assert sorting.repair_kinds(conn) == 1
        assert store.transaction(conn, mine)["kind"] == "spend"
        row = store.transaction(conn, ruled)
        assert (row["kind"], row["category"]) == ("saving", "saving")

    def test_plaid_correcting_a_claude_guess_resorts_it(self, conn):
        card, checking = _world(conn)
        [tx] = insert(conn, plaid_tx(checking, 1162.73, "2026-11-03", merchant="CHASE CREDIT CRD", primary=None))
        conn.execute("UPDATE transactions SET kind='spend', category='other', category_source='claude' WHERE id=?", (tx,))
        conn.execute("UPDATE transactions SET pfc_primary='LOAN_PAYMENTS', "
                     "pfc_detailed='LOAN_PAYMENTS_CREDIT_CARD_PAYMENT' WHERE id=?", (tx,))
        assert sorting.unsort_for_resort(conn, [tx]) == [tx]
        sorting.sort_new(conn, [tx], claude=False)
        assert store.transaction(conn, tx)["kind"] == "card_payment"


class TestKinds:
    def test_rent_is_a_bill_whatever_it_was_filed_under(self, conn):
        card, checking = _world(conn)
        ids = insert(conn, *[plaid_tx(checking, 2000, d, merchant="ClickPay", primary="RENT_AND_UTILITIES",
                                      detailed="RENT_AND_UTILITIES_RENT") for d in _monthly(date(2026, 6, 1), 5)])
        sorting.sort_new(conn, ids, claude=False)
        conn.execute("UPDATE transactions SET category='home', category_source='claude'")
        recurring.detect(conn, TODAY)
        assert _stream(conn, "ClickPay")["kind"] == "bill"
        assert views.recurring_list(conn)["subscriptions_monthly"] == 0


class TestHabits:
    def test_shopping_somewhere_often_is_not_a_subscription(self, conn):
        card, _ = _world(conn)
        wine = dict(merchant="Greenpoint Wine & Liquor", primary="FOOD_AND_DRINK",
                    detailed="FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR")
        whenever = [("2026-04-02", 22.5), ("2026-04-19", 160.0), ("2026-05-30", 48.1), ("2026-06-04", 91.0),
                    ("2026-07-11", 35.2), ("2026-07-29", 120.4), ("2026-08-21", 64.0), ("2026-09-06", 27.9),
                    ("2026-09-30", 140.0)]
        on_beat = [("2026-10-01", 72.93), ("2026-10-16", 72.93), ("2026-10-31", 72.93)]
        ids = insert(conn, *[plaid_tx(card, a, d, **wine) for d, a in whenever + on_beat])
        sorting.sort_new(conn, ids, claude=False)
        # Last run's verdict, before the rule: it was a "subscription".
        conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, last_amount, "
                     "first_date, last_date, next_date, count, status, kind) VALUES "
                     "((SELECT merchant_key FROM transactions LIMIT 1), ?, 'out', 'Greenpoint Wine & Liquor', "
                     "'semimonthly', 72.93, 72.93, '2026-10-01', '2026-10-31', '2026-11-15', 3, 'established', "
                     "'subscription')", (card,))
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Greenpoint Wine & Liquor") is None

    def test_one_you_said_is_a_subscription_stays(self, conn):
        card, _ = _world(conn)
        wine = dict(merchant="Wine Club", primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR")
        ids = insert(conn, *[plaid_tx(card, a, d, **wine) for d, a in
                             [("2026-04-02", 22.5), ("2026-05-19", 160.0), ("2026-06-30", 48.1),
                              ("2026-09-01", 72.93), ("2026-10-01", 72.93), ("2026-10-31", 72.93)]])
        sorting.sort_new(conn, ids, claude=False)
        conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, last_amount, "
                     "first_date, last_date, next_date, count, status, kind, answer) VALUES "
                     "((SELECT merchant_key FROM transactions LIMIT 1), ?, 'out', 'Wine Club', 'monthly', 72.93, "
                     "72.93, '2026-09-01', '2026-10-31', '2026-11-30', 3, 'established', 'subscription', 'yes')",
                     (card,))
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Wine Club")["answer"] == "yes"

    def test_a_subscription_that_changed_price_is_not_a_habit(self, conn):
        card, _ = _world(conn)
        disney = dict(merchant="Disney+", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
        days = _monthly(date(2025, 11, 1), 13, step=30)
        amounts = [13.99] * 7 + [29.99] * 6
        # A skipped month splits the run: six at the new price, seven before.
        ids = insert(conn, *[plaid_tx(card, a, d, **disney) for d, a in zip(days[:7], amounts[:7])],
                     *[plaid_tx(card, a, d, **disney) for d, a in zip(_monthly(date(2026, 6, 15), 6, step=30), amounts[7:])])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, date(2026, 11, 13))
        assert _stream(conn, "Disney+")["status"] == "established"

    def test_twice_a_year_apart_at_different_amounts_is_asked_not_counted(self, conn):
        card, _ = _world(conn)
        ids = insert(conn, *[plaid_tx(card, a, d, merchant="Walgreens", primary="MEDICAL",
                                      detailed="MEDICAL_PHARMACIES_AND_SUPPLEMENTS")
                             for d, a in (("2025-11-02", 11.4), ("2026-11-03", 40.5))])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Walgreens")["status"] == "early"

    def test_a_yearly_fee_at_the_same_price_is_counted(self, conn):
        card, _ = _world(conn)
        ids = insert(conn, *[plaid_tx(card, 695, d, merchant="Annual Fee", primary="BANK_FEES",
                                      detailed="BANK_FEES_OTHER_BANK_FEES") for d in ("2025-11-02", "2026-11-03")])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, TODAY)
        assert _stream(conn, "Annual Fee")["status"] == "established"
