"""Sorting, pending charges posting, transfers, privacy on arrival, and sync."""

from __future__ import annotations

import httpx
import json
import pytest

from apps.money import plaid, sorting, store, sync
from apps.money.tests.conftest import add_account, add_login, insert, plaid_account, plaid_tx


@pytest.fixture
def card(conn):
    login = add_login(conn)
    return add_account(conn, login, "amex", "credit", "credit card", current=500, name="Amex")


@pytest.fixture
def checking(conn):
    login = add_login(conn, "Coastal")
    return add_account(conn, login, "chk", "depository", "checking", current=6000, available=6000,
                       name="Coastal checking")


def _get(conn, tx_id):
    return conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()


ASKED = []


def _no_claude(prompt):
    """Records rather than raises: sorting swallows a failing model call on
    purpose (Plaid's guess stands), so a raise here could never fail a test.
    `no_unexpected_claude` below fails it instead."""
    ASKED.append(prompt)
    return "none", []


@pytest.fixture(autouse=True)
def no_unexpected_claude():
    ASKED.clear()
    yield
    assert ASKED == [], "Claude was asked when nothing needed it:\n{}".format(ASKED[0][-300:] if ASKED else "")


class TestWhereACategoryComesFrom:
    def test_a_confident_bank_category_is_taken_and_says_so(self, conn, card):
        [tx] = insert(conn, plaid_tx(card, 5.5, "2026-10-28"))
        sorting.sort_new(conn, [tx], call=_no_claude)
        row = _get(conn, tx)
        assert (row["category"], row["category_source"], row["guess"]) == ("coffee", "plaid", 0)
        assert row["category_reason"] == "Your bank calls it Coffee"

    def test_your_rule_beats_everything(self, conn, card):
        [first] = insert(conn, plaid_tx(card, 5.5, "2026-10-01"))
        sorting.make_rule(conn, store.merchant_key({"merchant_entity_id": "ent-blue-bottle"}), "groceries")
        [tx] = insert(conn, plaid_tx(card, 5.5, "2026-10-28"))
        sorting.sort_new(conn, [tx], call=_no_claude)
        assert (_get(conn, tx)["category"], _get(conn, tx)["category_source"]) == ("groceries", "rule")
        assert _get(conn, first)["category"] == "groceries", "a new rule changes the past too"

    def test_two_matching_choices_and_money_does_it_for_you(self, conn, card):
        key = "e:ent-blue-bottle"
        sorting.record_choice(conn, key, "health")
        [tx] = insert(conn, plaid_tx(card, 5.5, "2026-10-28"))
        sorting.sort_new(conn, [tx], call=_no_claude)
        assert _get(conn, tx)["category_source"] == "plaid", "one choice is not yet a habit"
        sorting.record_choice(conn, key, "health")
        [tx2] = insert(conn, plaid_tx(card, 5.5, "2026-10-29"))
        sorting.sort_new(conn, [tx2], call=_no_claude)
        row = _get(conn, tx2)
        assert (row["category"], row["category_source"], row["category_reason"]) == (
            "health", "memory", "What you chose the last 2 times")

    def test_a_rule_never_overrides_what_you_changed_by_hand(self, conn, card):
        [tx] = insert(conn, plaid_tx(card, 5.5, "2026-10-28"))
        conn.execute("UPDATE transactions SET category='gifts', category_source='you' WHERE id=?", (tx,))
        sorting.make_rule(conn, "e:ent-blue-bottle", "groceries")
        assert _get(conn, tx)["category"] == "gifts"

    def test_an_unsure_bank_guess_stands_until_claude_answers(self, conn, card):
        asked = []

        def claude(prompt):
            asked.append(prompt)
            return "claude-haiku-5-5", [{"i": 0, "category": "shopping"}]

        [tx] = insert(conn, plaid_tx(card, 40, "2026-10-28", merchant="Odd Shop", primary="GENERAL_SERVICES",
                                     detailed="GENERAL_SERVICES_OTHER_GENERAL_SERVICES", confidence="LOW"))
        report = sorting.sort_new(conn, [tx], call=claude)
        row = _get(conn, tx)
        assert (row["category"], row["category_source"], row["guess"]) == ("shopping", "claude", 1)
        assert report["claude"] == 1 and "Odd Shop" in asked[0]

    def test_claude_is_asked_once_per_shop_ever(self, conn, card):
        calls = []

        def claude(prompt):
            calls.append(prompt)
            return "m", [{"i": 0, "category": "home"}]

        low = dict(merchant="Odd Shop", primary=None, confidence=None)
        [a] = insert(conn, plaid_tx(card, 10, "2026-10-27", **low))
        [b] = insert(conn, plaid_tx(card, 12, "2026-10-28", **low))
        sorting.sort_new(conn, [a, b], call=claude)
        [c] = insert(conn, plaid_tx(card, 14, "2026-10-29", **low))
        sorting.sort_new(conn, [c], call=claude)
        assert len(calls) == 1
        assert {_get(conn, x)["category"] for x in (a, b, c)} == {"home"}

    def test_an_answer_outside_the_list_is_ignored(self, conn, card):
        [tx] = insert(conn, plaid_tx(card, 10, "2026-10-27", merchant="Odd", primary=None))
        sorting.sort_new(conn, [tx], call=lambda p: ("m", [{"i": 0, "category": "DROP TABLE"}]))
        assert _get(conn, tx)["category"] is None and _get(conn, tx)["guess"] == 1

    def test_a_failing_claude_leaves_the_guess_and_sorting_finishes(self, conn, card):
        def broken(prompt):
            raise RuntimeError("overloaded")

        [tx] = insert(conn, plaid_tx(card, 10, "2026-10-27", merchant="Odd", detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE",
                                     primary="GENERAL_MERCHANDISE", confidence="MEDIUM"))
        sorting.sort_new(conn, [tx], call=broken)
        assert (_get(conn, tx)["category"], _get(conn, tx)["guess"]) == ("shopping", 1)

    def test_claude_never_sees_a_private_purchase(self, conn, card):
        conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES ('e:ent-catbird', 'Christmas present')")
        [tx] = insert(conn, plaid_tx(card, 186, "2026-10-31", merchant="Catbird", primary=None))
        sorting.sort_new(conn, [tx], call=_no_claude)
        assert _get(conn, tx)["private"] == 1

    def test_claude_never_sees_a_joint_account_purchase_by_default(self, conn):
        login = add_login(conn, "Capital One")
        joint = add_account(conn, login, "joint", "depository", "checking", joint=1)
        [tx] = insert(conn, plaid_tx(joint, 30, "2026-10-31", merchant="Somewhere", primary=None))
        sorting.sort_new(conn, [tx], call=_no_claude)
        assert _get(conn, tx)["guess"] == 1

    def test_a_shop_made_private_later_is_never_an_example(self, conn, card):
        # June: an ordinary Catbird purchase, sorted by hand, so Catbird -> gifts
        # became one of "how this person has sorted shops before". Later the
        # shop went on the private list: its name must not reach Claude (or
        # the stored prompt in ai_log) as an example any more.
        [old] = insert(conn, plaid_tx(card, 60, "2026-06-01", merchant="Catbird", primary=None))
        sorting.record_choice(conn, _get(conn, old)["merchant_key"], "gifts")
        [other] = insert(conn, plaid_tx(card, 12, "2026-06-02", merchant="Blue Bottle", primary=None))
        sorting.record_choice(conn, _get(conn, other)["merchant_key"], "eating_out")
        [tx] = insert(conn, plaid_tx(card, 10, "2026-10-27", merchant="Odd", primary=None))
        assert "Catbird" in sorting.prompt_for(conn, sorting._rows(conn, [tx]))
        conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES (?, 'A present')",
                     (_get(conn, old)["merchant_key"],))
        prompt = sorting.prompt_for(conn, sorting._rows(conn, [tx]))
        assert "Catbird" not in prompt and "Blue Bottle" in prompt

    def test_the_prompt_carries_no_account_or_balance(self, conn, card):
        [tx] = insert(conn, plaid_tx(card, 10, "2026-10-27", merchant="Odd", primary=None))
        prompt = sorting.prompt_for(conn, sorting._rows(conn, [tx]))
        assert "amex" not in prompt.lower() and "500" not in prompt


class TestKinds:
    def test_a_card_payment_is_never_spending_on_either_side(self, conn, card, checking):
        out = plaid_tx(checking, 1284.16, "2026-11-05", merchant="American Express", primary="LOAN_PAYMENTS",
                       detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT")
        arrive = plaid_tx(card, -1284.16, "2026-11-06", merchant=None, primary="LOAN_PAYMENTS",
                          detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", name="PAYMENT RECEIVED")
        ids = insert(conn, out, arrive)
        sorting.sort_new(conn, ids, call=_no_claude)
        assert {_get(conn, i)["kind"] for i in ids} == {"card_payment"}
        assert {_get(conn, i)["category"] for i in ids} == {None}

    def test_moving_money_to_savings_is_saving(self, conn, checking):
        login = add_login(conn, "Schwab")
        savings = add_account(conn, login, "schwab", "depository", "savings")
        ids = insert(conn,
                     plaid_tx(checking, 500, "2026-10-27", merchant=None, primary="TRANSFER_OUT",
                              detailed="TRANSFER_OUT_ACCOUNT_TRANSFER", name="TRANSFER TO SCHWAB"),
                     plaid_tx(savings, -500, "2026-10-28", merchant=None, primary="TRANSFER_IN",
                              detailed="TRANSFER_IN_ACCOUNT_TRANSFER", name="TRANSFER FROM COASTAL"))
        sorting.sort_new(conn, ids, call=_no_claude)
        assert {_get(conn, i)["kind"] for i in ids} == {"saving"}

    def test_between_your_own_accounts_a_matching_amount_alone_is_not_a_transfer(self, conn, checking):
        """A $20 debit purchase and $20 of interest into savings the same day
        match on amount and accounts; neither is a transfer, which the bank
        would have labeled."""
        login = add_login(conn, "Schwab")
        savings = add_account(conn, login, "schwab", "depository", "savings")
        ids = insert(conn,
                     plaid_tx(checking, 20, "2026-10-27", merchant="Blue Bottle"),
                     plaid_tx(savings, -20, "2026-10-27", merchant=None, name="INTEREST", primary="INCOME",
                              detailed="INCOME_INTEREST_EARNED"))
        sorting.sort_new(conn, ids, call=_no_claude)
        assert [_get(conn, i)["kind"] for i in ids] == ["spend", "income"]

    def test_a_coffee_the_day_a_friend_pays_you_the_same_is_not_a_transfer(self, conn, card, checking):
        ids = insert(conn,
                     plaid_tx(card, 20, "2026-10-27", merchant="Blue Bottle"),
                     plaid_tx(checking, -20, "2026-10-27", merchant="Venmo", primary="INCOME",
                              detailed="INCOME_OTHER"))
        sorting.sort_new(conn, ids, call=_no_claude)
        assert _get(conn, ids[0])["kind"] == "spend" and _get(conn, ids[0])["category"] == "coffee"

    def test_a_refund_takes_the_category_of_what_it_refunds(self, conn, card):
        [buy] = insert(conn, plaid_tx(card, 80, "2026-10-01", merchant="Everlane", primary="GENERAL_MERCHANDISE",
                                      detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
        sorting.sort_new(conn, [buy], call=_no_claude)
        [back] = insert(conn, plaid_tx(card, -80, "2026-10-20", merchant="Everlane", primary="GENERAL_MERCHANDISE",
                                       detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
        sorting.sort_new(conn, [back], call=_no_claude)
        row = _get(conn, back)
        assert (row["kind"], row["refund_of"], row["category"]) == ("refund", buy, "shopping")


class TestPrivateOnArrival:
    def test_a_heads_up_makes_the_first_charge_that_fits_private(self, conn, card):
        conn.execute("INSERT INTO heads_up (account_id, amount, opens, closes, label, category, show_after) "
                     "VALUES (?, 300, '2026-10-30', '2026-11-06', 'Anniversary dinner', 'eating_out', '2026-11-14')",
                     (card,))
        small, fits, later = insert(conn,
                                    plaid_tx(card, 12, "2026-11-01", merchant="Blue Bottle"),
                                    plaid_tx(card, 287.5, "2026-11-02", merchant="Le Bernardin"),
                                    plaid_tx(card, 290, "2026-11-03", merchant="Somewhere else"))
        sorting.sort_new(conn, [small, fits, later], call=_no_claude)
        assert _get(conn, small)["private"] == 0
        row = _get(conn, fits)
        assert (row["private"], row["private_label"], row["private_until"], row["private_source"]) == (
            1, "Anniversary dinner", "2026-11-14", "heads_up")
        assert _get(conn, later)["private"] == 0, "a heads-up covers one purchase"

    def test_a_heads_up_on_another_card_does_not_match(self, conn, card, checking):
        conn.execute("INSERT INTO heads_up (account_id, amount, opens, closes) VALUES (?, 300, '2026-10-30', '2026-11-06')",
                     (card,))
        [tx] = insert(conn, plaid_tx(checking, 300, "2026-11-02", merchant="Le Bernardin"))
        sorting.sort_new(conn, [tx], call=_no_claude)
        assert _get(conn, tx)["private"] == 0


class TestPendingThenPosted:
    def test_what_you_decided_about_a_pending_charge_carries_to_the_posted_one(self, conn, card):
        [pending] = insert(conn, plaid_tx(card, 142.80, "2026-10-29", merchant="Lilia", tx_id="p1", pending=True,
                                          primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_RESTAURANT"))
        sorting.sort_new(conn, [pending], call=_no_claude)
        conn.execute("UPDATE transactions SET private=1, private_label='Birthday dinner', private_source='you', "
                     "note='her birthday', category='gifts', category_source='you' WHERE id='p1'")
        # With the tip, posted two days later as a new transaction.
        [posted] = insert(conn, plaid_tx(card, 171.36, "2026-10-31", merchant="Lilia", tx_id="t1",
                                         pending_id="p1", detailed="FOOD_AND_DRINK_RESTAURANT"))
        sorting.sort_new(conn, [posted], call=_no_claude)
        row = _get(conn, "t1")
        assert (row["private"], row["private_label"], row["note"], row["category"], row["amount"]) == (
            1, "Birthday dinner", "her birthday", "gifts", 171.36)
        assert _get(conn, "p1")["removed"] == 1


def _sync_client(pages):
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path == "/transactions/sync":
            page = pages.pop(0)
            if isinstance(page, Exception):
                raise page
            if isinstance(page, httpx.Response):
                return page
            return httpx.Response(200, json=page)
        return httpx.Response(200, json={})

    client = plaid.Client(plaid.Config("cid", "secret", "sandbox"), transport=httpx.MockTransport(handler))
    return client, calls


class TestSync:
    def test_a_sync_stores_accounts_and_transactions_and_saves_the_cursor(self, conn):
        login = add_login(conn)
        page = {"added": [plaid_tx("amex", 5.5, "2026-10-28")], "modified": [], "removed": [],
                "accounts": [plaid_account("amex", "credit", "credit card", 500)],
                "next_cursor": "cursor-1", "has_more": False}
        client, calls = _sync_client([page])
        out = sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id=?", (login,)).fetchone(),
                                     client, claude=False)
        assert out["ok"] and out["added"] == 1
        assert conn.execute("SELECT cursor FROM logins WHERE id=?", (login,)).fetchone()[0] == "cursor-1"
        assert calls[0][1]["access_token"] == "access-sandbox-1", "the stored token is decrypted for the call"
        assert conn.execute("SELECT role FROM accounts WHERE id='amex'").fetchone()[0] == "card"

    def test_a_failed_sync_keeps_the_old_cursor_and_stores_nothing(self, conn):
        login = add_login(conn)
        conn.execute("UPDATE logins SET cursor='old' WHERE id=?", (login,))
        conn.commit()
        page = {"added": [plaid_tx("amex", 5.5, "2026-10-28")], "modified": [], "removed": [],
                "accounts": [], "next_cursor": "new", "has_more": False}
        client, _ = _sync_client([page])
        # No account row for "amex": storing the transaction fails part-way.
        out = sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id=?", (login,)).fetchone(),
                                     client, claude=False)
        assert not out["ok"]
        assert conn.execute("SELECT cursor, status FROM logins WHERE id=?", (login,)).fetchone()[:] == ("old", "error")
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0

    def test_a_bank_that_wants_a_new_sign_in_is_marked_for_reconnecting(self, conn):
        login = add_login(conn, "American Express")
        client, _ = _sync_client([httpx.Response(400, json={"error_type": "ITEM_ERROR",
                                                            "error_code": "ITEM_LOGIN_REQUIRED",
                                                            "error_message": "login changed"})])
        sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id=?", (login,)).fetchone(),
                               client, claude=False)
        row = conn.execute("SELECT status, status_detail FROM logins WHERE id=?", (login,)).fetchone()
        assert row["status"] == "reconnect" and "American Express" in row["status_detail"]

    def test_removed_transactions_are_kept_and_marked(self, conn):
        login = add_login(conn)
        add_account(conn, login, "amex", "credit", "credit card")
        insert(conn, plaid_tx("amex", 5.5, "2026-10-28", tx_id="gone"))
        page = {"added": [], "modified": [], "removed": [{"transaction_id": "gone", "account_id": "amex"}],
                "accounts": [], "next_cursor": "c", "has_more": False}
        client, _ = _sync_client([page])
        sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id=?", (login,)).fetchone(),
                               client, claude=False)
        assert conn.execute("SELECT removed FROM transactions WHERE id='gone'").fetchone()[0] == 1

    def test_without_plaid_settings_the_job_says_so_and_does_not_fail(self, monkeypatch):
        monkeypatch.delenv("PLAID_CLIENT_ID", raising=False)
        assert "not configured" in sync.run_transactions_job()


class TestRuleOffer:
    def test_the_third_matching_change_offers_a_rule_with_what_it_would_change(self, conn, card):
        ids = insert(conn, *[plaid_tx(card, 30, "2026-10-{:02d}".format(d), merchant="Uniqlo",
                                      primary="GENERAL_MERCHANDISE",
                                      detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES") for d in (1, 2, 3, 4)])
        sorting.sort_new(conn, ids, call=_no_claude)
        key = _get(conn, ids[0])["merchant_key"]
        for n, tx in enumerate(ids[:3], start=1):
            conn.execute("UPDATE transactions SET category='gifts', category_source='you' WHERE id=?", (tx,))
            sorting.record_choice(conn, key, "gifts")
            offer = sorting.rule_offer(conn, key, "gifts")
            assert (offer is not None) == (n == 3)
        assert offer["would_change"] == 1 and offer["would_change_total"] == 30


class TestFoundInReview:
    """Each of these was a bug in the first version, found by reading it again."""

    def test_a_refund_of_a_private_purchase_is_private_too(self, conn, card):
        [buy] = insert(conn, plaid_tx(card, 186, "2026-10-01", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                                      detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
        sorting.sort_new(conn, [buy], call=_no_claude)
        conn.execute("UPDATE transactions SET private=1, private_label='Christmas present', private_source='you' "
                     "WHERE id=?", (buy,))
        [back] = insert(conn, plaid_tx(card, -186, "2026-10-10", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                                       detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
        sorting.sort_new(conn, [back], call=_no_claude)
        row = _get(conn, back)
        assert (row["kind"], row["private"], row["private_label"], row["private_source"]) == (
            "refund", 1, "Christmas present", "refund")

    def test_a_refund_from_a_shop_on_the_private_list_is_private(self, conn, card):
        conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES ('e:ent-catbird', 'A gift')")
        [back] = insert(conn, plaid_tx(card, -40, "2026-10-10", merchant="Catbird"))
        sorting.sort_new(conn, [back], call=_no_claude)
        assert _get(conn, back)["private"] == 1

    def test_money_back_to_a_debit_card_from_a_shop_is_a_refund_not_income(self, conn, checking):
        [buy] = insert(conn, plaid_tx(checking, 60, "2026-10-01", merchant="Target", primary="GENERAL_MERCHANDISE",
                                      detailed="GENERAL_MERCHANDISE_SUPERSTORES"))
        sorting.sort_new(conn, [buy], call=_no_claude)
        [back] = insert(conn, plaid_tx(checking, -60, "2026-10-05", merchant="Target", primary="GENERAL_MERCHANDISE",
                                       detailed="GENERAL_MERCHANDISE_SUPERSTORES"))
        sorting.sort_new(conn, [back], call=_no_claude)
        assert (_get(conn, back)["kind"], _get(conn, back)["refund_of"]) == ("refund", buy)

    def test_a_paycheck_stays_income(self, conn, checking):
        [pay] = insert(conn, plaid_tx(checking, -3450, "2026-10-30", merchant="Acme Payroll", primary="INCOME",
                                      detailed="INCOME_SALARY"))
        sorting.sort_new(conn, [pay], call=_no_claude)
        assert _get(conn, pay)["kind"] == "income"

    def test_pairing_a_transfer_keeps_a_category_you_chose(self, conn, checking):
        login = add_login(conn, "Schwab")
        savings = add_account(conn, login, "schwab", "depository", "savings")
        [out] = insert(conn, plaid_tx(checking, 500, "2026-10-27", merchant=None, primary="TRANSFER_OUT",
                                      detailed="TRANSFER_OUT_ACCOUNT_TRANSFER", name="TRANSFER"))
        conn.execute("UPDATE transactions SET category='gifts', category_source='you' WHERE id=?", (out,))
        [arrive] = insert(conn, plaid_tx(savings, -500, "2026-10-28", merchant=None, primary="TRANSFER_IN",
                                         detailed="TRANSFER_IN_ACCOUNT_TRANSFER", name="TRANSFER"))
        sorting.sort_new(conn, [arrive], call=_no_claude)
        assert _get(conn, out)["category"] == "gifts"

    def test_a_brokerage_cash_account_is_not_checking(self):
        assert store.role_for("depository", "cash management") == "savings"
        assert store.role_for("depository", "paypal") == "other"
        assert store.role_for("depository", "checking") == "checking"

    def test_a_correction_from_plaid_is_sorted_again(self, conn):
        login = add_login(conn)
        add_account(conn, login, "amex", "credit", "credit card")
        insert(conn, plaid_tx("amex", 30, "2026-10-28", tx_id="t", merchant="SQ *KIOSK 0423", entity=None,
                              primary="GENERAL_SERVICES", detailed="GENERAL_SERVICES_OTHER_GENERAL_SERVICES",
                              confidence="LOW"))
        sorting.sort_new(conn, ["t"], claude=False)
        assert _get(conn, "t")["guess"] == 1
        corrected = plaid_tx("amex", 30, "2026-10-28", tx_id="t", merchant="Blue Bottle",
                             detailed="FOOD_AND_DRINK_COFFEE")
        page = {"added": [], "modified": [corrected], "removed": [], "accounts": [], "next_cursor": "c",
                "has_more": False}
        client, _ = _sync_client([page])
        sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id=?", (login,)).fetchone(),
                               client, claude=False)
        row = _get(conn, "t")
        assert (row["category"], row["category_source"], row["guess"]) == ("coffee", "plaid", 0)

    def test_a_correction_never_undoes_your_choice(self, conn):
        login = add_login(conn)
        add_account(conn, login, "amex", "credit", "credit card")
        insert(conn, plaid_tx("amex", 30, "2026-10-28", tx_id="t"))
        conn.execute("UPDATE transactions SET category='gifts', category_source='you' WHERE id='t'")
        page = {"added": [], "modified": [plaid_tx("amex", 30, "2026-10-28", tx_id="t")], "removed": [],
                "accounts": [], "next_cursor": "c", "has_more": False}
        client, _ = _sync_client([page])
        sync.sync_transactions(conn, conn.execute("SELECT * FROM logins WHERE id=?", (login,)).fetchone(),
                               client, claude=False)
        assert _get(conn, "t")["category"] == "gifts"


class TestPlanLinks:
    """A plan finder ties a purchase to its plan whatever sorted it, and a
    surprise plan makes it private (sorting.PLAN_LINKS)."""

    def test_a_found_plan_is_linked_and_a_surprise_made_private(self, conn, monkeypatch):
        from apps.money import sorting

        def finder(conn, row):
            if (row["merchant_name"] or "") == "Le Bernardin":
                return {"key": "dining:7", "private": True, "label": "Surprise date night"}
            return None

        monkeypatch.setattr(sorting, "PLAN_LINKS", [finder])
        login = add_login(conn)
        acct = add_account(conn, login, "amex", "credit", "credit card", 0)
        ids = insert(conn, plaid_tx(acct, 412.0, "2026-11-06", merchant="Le Bernardin"),
                     plaid_tx(acct, 6.5, "2026-11-06", merchant="Blue Bottle"))
        report = sorting.sort_new(conn, ids, claude=False)
        rows = {r["merchant_name"]: r for r in conn.execute("SELECT * FROM transactions")}
        assert (rows["Le Bernardin"]["private"], rows["Le Bernardin"]["private_source"]) == (1, "plan")
        assert rows["Blue Bottle"]["private"] == 0
        assert report["private"] == 1
        links = conn.execute("SELECT plan_key, transaction_id FROM plan_links").fetchall()
        assert [(l["plan_key"], l["transaction_id"]) for l in links] == [("dining:7", rows["Le Bernardin"]["id"])]

    def test_a_plan_made_a_surprise_after_the_charge_landed_is_caught_later(self, conn, monkeypatch):
        from datetime import date

        from apps.money import sorting

        surprise = {"on": False}
        monkeypatch.setattr(sorting, "PLAN_LINKS", [lambda c, r: None if not surprise["on"] else
                                                    {"key": "dining:8", "private": True, "label": "Surprise"}])
        login = add_login(conn)
        acct = add_account(conn, login, "amex", "credit", "credit card", 0)
        ids = insert(conn, plaid_tx(acct, 180.0, "2026-11-06", merchant="Lilia"))
        sorting.sort_new(conn, ids, claude=False)
        surprise["on"] = True
        assert sorting.link_recent(conn, date(2026, 11, 8)) == 1
        assert conn.execute("SELECT private FROM transactions WHERE id = ?", (ids[0],)).fetchone()[0] == 1
        # Ten days on, it is history: nothing is looked at again.
        assert sorting.link_recent(conn, date(2026, 11, 30)) == 0

    def test_a_tied_charge_is_hidden_when_its_plan_becomes_a_surprise_and_can_be_shown_again(self, conn, monkeypatch):
        from datetime import date

        from apps.money import privacy, sorting

        plan = {"key": "dining:8", "private": False, "label": ""}
        monkeypatch.setattr(sorting, "PLAN_LINKS", [lambda c, r: plan if r["merchant_name"] == "Lilia" else None])
        monkeypatch.setattr(sorting, "PLAN_SINCE", [lambda today: date(2026, 11, 1)])
        acct = add_account(conn, add_login(conn), "amex", "credit", "credit card", 0)
        ids = insert(conn, plaid_tx(acct, 180.0, "2026-11-06", merchant="Lilia"),
                     plaid_tx(acct, 9.0, "2026-11-06", merchant="Blue Bottle"))
        refund = insert(conn, plaid_tx(acct, -20.0, "2026-11-07", merchant="Lilia"))[0]
        sorting.sort_new(conn, ids, claude=False)
        conn.execute("UPDATE transactions SET refund_of = ? WHERE id = ?", (ids[0], refund))
        assert sorting.link_recent(conn, date(2026, 11, 25)) == 0

        def private():
            return {r["id"]: r["private"] for r in conn.execute("SELECT id, private FROM transactions")}

        plan.update(private=True, label="Surprise")
        # Nineteen days on: past the ten an ordinary plan has, not past the day this one was made.
        assert sorting.link_recent(conn, date(2026, 11, 25)) == 1
        assert private() == {ids[0]: 1, ids[1]: 0, refund: 1}
        privacy.make_public(conn, ids[0])
        assert sorting.link_recent(conn, date(2026, 11, 25)) == 0
        assert private()[ids[0]] == 0, "shown again on purpose, and hidden again by the next sync"

    def test_an_old_charge_is_still_not_tied_to_an_ordinary_plan(self, conn, monkeypatch):
        from datetime import date

        from apps.money import sorting

        monkeypatch.setattr(sorting, "PLAN_LINKS", [])
        monkeypatch.setattr(sorting, "PLAN_SINCE", [lambda today: date(2026, 11, 1), lambda today: 1 / 0])
        acct = add_account(conn, add_login(conn), "amex", "credit", "credit card", 0)
        ids = insert(conn, plaid_tx(acct, 180.0, "2026-11-06", merchant="Lilia"))
        sorting.sort_new(conn, ids, claude=False)
        sorting.PLAN_LINKS.append(lambda c, r: {"key": "dining:8", "private": False, "label": ""})
        sorting.link_recent(conn, date(2026, 11, 25))
        assert conn.execute("SELECT COUNT(*) FROM plan_links").fetchone()[0] == 0

    def test_a_broken_finder_never_stops_sorting(self, conn, monkeypatch):
        from apps.money import sorting

        def broken(conn, row):
            raise RuntimeError("Date Night is down")

        monkeypatch.setattr(sorting, "PLAN_LINKS", [broken])
        login = add_login(conn)
        acct = add_account(conn, login, "amex", "credit", "credit card", 0)
        ids = insert(conn, plaid_tx(acct, 6.5, "2026-11-06"))
        assert sorting.sort_new(conn, ids, claude=False)["sorted"] == 1


    def test_a_heads_up_is_used_by_its_purchase_even_when_a_surprise_plan_matches_it(self, conn, monkeypatch):
        """Your heads-up first: left unclaimed it would make a later purchase private."""
        from apps.money import sorting

        monkeypatch.setattr(sorting, "PLAN_LINKS", [lambda c, r: {"key": "dining:9", "private": True,
                                                                  "label": "Surprise date night"}])
        login = add_login(conn)
        acct = add_account(conn, login, "amex", "credit", "credit card", 0)
        conn.execute("INSERT INTO heads_up (amount, opens, closes, label) VALUES (300, '2026-11-01', '2026-11-10', "
                     "'Anniversary dinner')")
        ids = insert(conn, plaid_tx(acct, 290.0, "2026-11-06", merchant="Le Bernardin"))
        sorting.sort_new(conn, ids, claude=False)
        row = conn.execute("SELECT private, private_label, private_source FROM transactions").fetchone()
        assert tuple(row) == (1, "Anniversary dinner", "heads_up")
        assert conn.execute("SELECT transaction_id FROM heads_up").fetchone()[0] == ids[0]
        assert conn.execute("SELECT plan_key FROM plan_links").fetchone()[0] == "dining:9"


class TestHowClaudeIsAskedToSort:
    """AI model review, Nov 19, items 7 and 8: shop sorting is classification,
    so its default call is structured output with thinking off."""

    def test_the_default_call_sends_the_schema_with_thinking_off(self, monkeypatch):
        from core import llm

        seen = {}

        def personal(prompt, max_tokens, config, **kw):
            seen.update(kw, max_tokens=max_tokens)
            return llm.PERSONAL_MODEL, []

        monkeypatch.setattr(llm, "call_personal", personal)
        sorting._default_call("Sort each purchase")
        assert seen["schema"] == sorting.ANSWER_SCHEMA and seen["thinking"] is False
        assert seen["max_tokens"] == 1500 and seen["feature"] == "money"
        assert llm.strict_schema_problems([llm.array_schema(sorting.ANSWER_SCHEMA)]) == []
        # No enum of category ids: a schema is cached outside zero retention.
        assert "enum" not in json.dumps(sorting.ANSWER_SCHEMA)


def test_042_keeps_a_surprise_charge_you_had_shown_again(conn):
    """The column is new, so the migration has to tell one never hidden from one you chose to show."""
    import os

    from apps.money import db as money_db

    add_account(conn, add_login(conn, "Union"), "union", "credit", "credit card", current=10)
    ids = insert(conn, *[plaid_tx("union", 90 + i, "2026-10-28", tx_id="t{}".format(i), merchant="Place {}".format(i))
                         for i in range(3)])
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Surprise date night' WHERE id = ?", (ids[0],))
    conn.execute("UPDATE transactions SET private = 0, private_label = 'Surprise date night' WHERE id = ?", (ids[1],))
    conn.executemany("INSERT INTO plan_links (plan_key, transaction_id) VALUES ('dining:1', ?)", [(i,) for i in ids])
    conn.execute("ALTER TABLE plan_links DROP COLUMN hid")
    with open(os.path.join(money_db.MIGRATIONS_DIR, "042_plan_link_hid.sql")) as f:
        conn.executescript(f.read())
    hid = dict(conn.execute("SELECT transaction_id, hid FROM plan_links").fetchall())
    assert [hid[i] for i in ids] == [1, 1, 0]
