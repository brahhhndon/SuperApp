"""What a bank's rows are counted as: refunds to checking, a charge that posts, transfers, net worth when a
bank is linked, the line against the S&P 500, a bill across the month's end, a night Plaid is down (Dec 24)."""

from __future__ import annotations

import sqlite3
from datetime import date

import httpx
import pytest

from apps.money import batch, db, insights, left, plaid, portfolio, recurring, sorting, store, sync, tags, views
from apps.money.tests.conftest import add_account, add_login, insert, plaid_account, plaid_tx
from core import access


@pytest.fixture
def chk(conn):
    return add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=5000)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Amex"), "card", "credit", "credit card", current=0)


def land(conn, *txs, claude=False):
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=claude)
    conn.commit()
    return ids


def row(conn, tx_id):
    return conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()


def shirt(account, amount, day, **more):
    return plaid_tx(account, amount, day, merchant="Rowan Supply", primary="GENERAL_MERCHANDISE",
                    detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", **more)


# ── Refunds to checking ───────────────────────────────────────────────────────

def test_a_refund_that_posts_is_still_a_refund(conn, chk):
    buy = land(conn, shirt(chk, 80.0, "2026-11-01"))[0]
    held = land(conn, shirt(chk, -80.0, "2026-11-08", pending=True))[0]
    assert row(conn, held)["kind"] == "refund"
    posted = land(conn, shirt(chk, -80.0, "2026-11-09", pending_id=held))[0]
    assert (row(conn, posted)["kind"], row(conn, posted)["refund_of"]) == ("refund", buy)


def test_one_purchase_refunded_in_two_parts_is_two_refunds_and_never_more_than_it_cost(conn, chk):
    buy = land(conn, shirt(chk, 80.0, "2026-11-01"))[0]
    one, two, three = land(conn, shirt(chk, -30.0, "2026-11-05"), shirt(chk, -50.0, "2026-11-06"),
                           shirt(chk, -10.0, "2026-11-07"))
    assert [(row(conn, i)["kind"], row(conn, i)["refund_of"]) for i in (one, two)] == [("refund", buy)] * 2
    assert row(conn, three)["kind"] == "income"


def test_the_second_refund_of_a_private_purchase_is_private_too(conn, chk):
    buy = land(conn, shirt(chk, 80.0, "2026-11-01"))[0]
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Gift', private_source = 'you' WHERE id = ?", (buy,))
    one, two, over = land(conn, shirt(chk, -30.0, "2026-11-05"), shirt(chk, -50.0, "2026-11-06"),
                          shirt(chk, -10.0, "2026-11-07"))
    assert [(row(conn, i)["private"], row(conn, i)["private_label"]) for i in (one, two, over)] == [(1, "Gift")] * 3


def test_refunds_filed_as_income_before_are_counted_and_changed_only_when_asked(conn, chk):
    land(conn, shirt(chk, 80.0, "2026-11-01"))
    back = land(conn, shirt(chk, -80.0, "2026-11-08"))[0]
    conn.execute("UPDATE transactions SET kind = 'income', refund_of = NULL, category = NULL WHERE id = ?", (back,))
    pay = land(conn, plaid_tx(chk, -900.0, "2026-11-10", merchant="Acme", primary="INCOME", detailed="INCOME_SALARY"))[0]
    assert [r["id"] for r in sorting.misfiled_refunds(conn)] == [back]
    assert row(conn, back)["kind"] == "income"
    assert sorting.refile_refunds(conn) == 1
    assert row(conn, back)["kind"] == "refund" and row(conn, pay)["kind"] == "income"


# ── A pending charge that posts ───────────────────────────────────────────────

def test_a_posted_charge_is_sorted_again_unless_you_chose(conn, card):
    vague = dict(merchant="Sq Hold", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE", confidence="LOW")
    guessed, chosen = land(conn, plaid_tx(card, 20.0, "2026-11-01", pending=True, **vague),
                           plaid_tx(card, 21.0, "2026-11-01", pending=True, **vague))
    conn.execute("UPDATE transactions SET category = 'shopping', category_source = 'claude', guess = 1 WHERE id = ?", (guessed,))
    conn.execute("UPDATE transactions SET category = 'gifts', category_source = 'you', guess = 0 WHERE id = ?", (chosen,))
    a, b = land(conn, plaid_tx(card, 20.0, "2026-11-02", merchant="Blue Bottle", pending_id=guessed),
                plaid_tx(card, 21.0, "2026-11-02", merchant="Blue Bottle", pending_id=chosen))
    assert row(conn, a)["category"] == "coffee" and row(conn, a)["guess"] == 0
    assert (row(conn, b)["category"], row(conn, b)["category_source"]) == ("gifts", "you")


def test_a_private_charge_that_posts_without_the_banks_link_stays_private(conn, card):
    held = land(conn, shirt(card, 60.0, "2026-11-01", pending=True))[0]
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Gift', private_source = 'you' WHERE id = ?", (held,))
    posted = insert(conn, shirt(card, 72.0, "2026-11-03"))
    store.mark_removed(conn, [{"transaction_id": held}])
    store.inherit_unlinked(conn, posted, [held])
    assert (row(conn, posted[0])["private"], row(conn, posted[0])["private_label"]) == (1, "Gift")


# ── Transfers, loans, Claude ──────────────────────────────────────────────────

def test_a_loan_payment_counts_as_a_bill_once(conn, chk):
    loan = add_account(conn, add_login(conn, "Harbor Loans"), "loan", "loan", "student", current=9000)
    out, got = land(conn, plaid_tx(chk, 300.0, "2026-11-01", merchant="Harbor Loans", primary="LOAN_PAYMENTS",
                                   detailed="LOAN_PAYMENTS_STUDENT_LOAN_PAYMENT"),
                    plaid_tx(loan, -300.0, "2026-11-02", merchant="Harbor Loans", primary="GENERAL_MERCHANDISE",
                             detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE"))
    assert (row(conn, out)["kind"], row(conn, out)["category"]) == ("spend", "loans")
    assert row(conn, got)["kind"] == "transfer"


def test_a_paycheck_the_size_of_a_transfer_is_still_pay_and_a_half_is_used_once(conn, chk):
    save = add_account(conn, add_login(conn, "Harbor"), "sav", "depository", "savings", current=5000)
    move = dict(merchant=None, primary="TRANSFER_OUT", detailed="TRANSFER_OUT_ACCOUNT_TRANSFER", name="TRANSFER")
    out, pay = land(conn, plaid_tx(save, 500.0, "2026-11-01", **move),
                    plaid_tx(chk, -500.0, "2026-11-01", merchant="Acme", primary="INCOME", detailed="INCOME_SALARY"))
    assert row(conn, pay)["kind"] == "income"
    back = land(conn, plaid_tx(chk, -500.0, "2026-11-02", merchant=None, primary="TRANSFER_IN", name="TRANSFER",
                               detailed="TRANSFER_IN_ACCOUNT_TRANSFER"))[0]
    assert row(conn, back)["paired_with"] == out and row(conn, out)["paired_with"] == back


def test_claude_does_not_undo_what_you_chose_while_it_was_thinking(conn, card):
    tx = land(conn, plaid_tx(card, 20.0, "2026-11-01", merchant="Zorb", primary=None))[0]
    conn.execute("UPDATE transactions SET category = 'gifts', category_source = 'you', guess = 0 WHERE id = ?", (tx,))
    assert sorting._guess(conn, tx, "shopping") == 0
    assert row(conn, tx)["category"] == "gifts"


# ── Net worth, and the line against the S&P 500 ───────────────────────────────

def test_linking_a_bank_is_not_a_rise_in_net_worth(conn, chk):
    conn.executemany("INSERT OR REPLACE INTO balances (account_id, day, current) VALUES ('chk', ?, ?)",
                     [("2026-10-01", 5000), ("2026-10-31", 5100)])
    add_account(conn, add_login(conn, "Harbor"), "sav", "depository", "savings", current=20000)
    conn.execute("INSERT OR REPLACE INTO balances (account_id, day, current) VALUES ('sav', '2026-10-20', 20000)")
    conn.commit()
    net = insights.month_review(conn, "2026-10", date(2026, 11, 2))["net_worth"]
    assert (net["change"], net["added"], net["to"]) == (100.0, 1, 25100.0)
    days = views.net_worth(conn)["history"]
    assert [(d["total"], d["new"]["total"]) for d in days] == [(5000, 5000), (25000, 20000), (25100, 0)]


def test_a_day_one_account_was_not_read_does_not_move_the_line(conn):
    login = add_login(conn, "Rowan Invest", kind="investments")
    for a in ("big", "small"):
        add_account(conn, login, a, "investment", "brokerage", current=1)
    store.upsert_securities(conn, [{"security_id": s, "name": s, "ticker_symbol": s, "type": "equity"} for s in ("B", "S")])

    def hold(day, *rows):
        store.upsert_holdings(conn, day, [{"account_id": a, "security_id": s, "quantity": q, "institution_price": p,
                                           "institution_value": q * p, "cost_basis": 1} for a, s, q, p in rows])
    hold("2026-10-01", ("big", "B", 950, 100), ("small", "S", 50, 100))
    hold("2026-10-02", ("small", "S", 50, 110))                     # the small one up 10%, the big one unread
    hold("2026-10-03", ("big", "B", 950, 100), ("small", "S", 50, 110))
    conn.commit()
    got = [round(p["index"] if isinstance(p, dict) else p[1], 2) for p in portfolio.portfolio_index(conn)]
    assert got == [100.0, 100.5, 100.5]


# ── Left to spend ─────────────────────────────────────────────────────────────

def test_a_bill_due_last_month_and_not_paid_yet_still_comes_out(conn, chk):
    land(conn, *[plaid_tx(chk, 2400, "2026-{:02d}-30".format(m), merchant="Rent Co", primary="RENT_AND_UTILITIES",
                          detailed="RENT_AND_UTILITIES_RENT") for m in (6, 7, 8, 9)])
    recurring.detect(conn, date(2026, 10, 15))
    bills = left.compute(conn, date(2026, 11, 1))["bills"]
    assert [(b["date"], b["amount"]) for b in bills] == [("2026-10-30", 2400), ("2026-11-30", 2400)]


def test_a_subscription_on_a_joint_card_keeps_its_name_when_he_bought_there_once(conn, card):
    hers = add_account(conn, add_login(conn, "Her bank"), "hers", "credit", "credit card", owner="both")
    land(conn, *[plaid_tx(hers, 12, "2026-{:02d}-20".format(m), merchant="Lumen Studio", primary="ENTERTAINMENT",
                          detailed="ENTERTAINMENT_OTHER_ENTERTAINMENT") for m in (7, 8, 9, 10)])
    pay = add_account(conn, conn.execute("SELECT id FROM logins WHERE institution_name = 'Her bank'").fetchone()[0],
                      "herpay", "depository", "checking", owner="both")
    land(conn, *[plaid_tx(pay, -2000, "2026-{:02d}-02".format(m), merchant="Acme", primary="INCOME",
                          detailed="INCOME_SALARY") for m in (8, 9, 10, 11)])
    once = land(conn, plaid_tx(card, 60, "2026-10-02", merchant="Lumen Studio"))[0]
    conn.execute("UPDATE transactions SET private = 1, private_source = 'you' WHERE id = ?", (once,))
    recurring.detect(conn, date(2026, 11, 8))
    conn.commit()
    token = access.set_viewer(access.PARTNER)
    try:
        bills = left.compute(conn, date(2026, 11, 8))["bills"]
    finally:
        access.reset_viewer(token)
    assert [(b["name"], b["private"]) for b in bills] == [("Lumen Studio", False)]


# ── The sync ──────────────────────────────────────────────────────────────────

def _client(answers):
    def handler(request):
        got = answers(request.url.path, request)
        return got if isinstance(got, httpx.Response) else httpx.Response(200, json=got)
    return plaid.Client(plaid.Config("cid", "secret", "sandbox"), transport=httpx.MockTransport(handler))


def test_every_page_keeps_its_accounts(conn):
    import json

    def answers(_path, request):
        second = json.loads(request.content).get("cursor") == "p2"
        return {"added": [], "modified": [], "removed": [], "has_more": not second, "next_cursor": "end" if second else "p2",
                "accounts": [plaid_account("b" if second else "a", "depository", "checking", 1)]}
    got = _client(answers).transactions_sync("t", "")
    assert [a["account_id"] for a in got["accounts"]] == ["a", "b"]


def test_a_night_plaid_is_down_is_a_failed_run(conn, chk):
    down = httpx.Response(500, json={"error_type": "API_ERROR", "error_code": "INTERNAL_SERVER_ERROR", "error_message": "x"})
    login = conn.execute("SELECT * FROM logins").fetchone()
    out = sync.sync_daily(conn, login, _client(lambda _p, _r: down), date(2026, 11, 2))
    assert out["ok"] is False and "INTERNAL_SERVER_ERROR" in out["message"]
    assert conn.execute("SELECT ok FROM sync_runs ORDER BY id DESC").fetchone()[0] == 0


def _brokerage(conn, rows, during=lambda: None):
    login = add_login(conn, "Rowan Invest", kind="investments")
    conn.execute("UPDATE logins SET investments = 1 WHERE id = ?", (login,))
    add_account(conn, login, "ira", "investment", "ira", current=100)

    def answers(path, _request):
        if path.endswith("/transactions/get"):
            during()
            return {"investment_transactions": rows, "securities": [], "total_investment_transactions": len(rows)}
        return {"accounts": [plaid_account("ira", "investment", "ira", 100)], "holdings": [], "securities": []}
    return conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone(), _client(answers)


def _trade(tx_id, day):
    return {"investment_transaction_id": tx_id, "account_id": "ira", "security_id": None, "date": day, "name": "Sell",
            "quantity": -1, "amount": -10, "price": 10, "fees": 0, "type": "sell", "subtype": "sell"}


def test_a_trade_the_brokerage_canceled_goes_and_older_ones_stay(conn):
    login, client = _brokerage(conn, [_trade("kept", "2026-10-01")])
    store.upsert_activity(conn, [_trade("canceled", "2026-10-05"), _trade("older", "2026-09-01")])
    conn.commit()
    sync._holdings(conn, login, client, plaid_token(login), date(2026, 11, 2))
    assert {r[0] for r in conn.execute("SELECT id FROM investment_activity")} == {"kept", "older"}


def plaid_token(login):
    return sync._token(login)


def test_money_can_be_saved_while_a_brokerage_answers(conn):
    def save():
        other = sqlite3.connect(db.DB_PATH, timeout=0.2)
        other.execute("UPDATE categories SET target = 5 WHERE id = 'coffee'")
        other.commit()
        other.close()
    login, client = _brokerage(conn, [], save)
    sync._holdings(conn, login, client, plaid_token(login), date(2026, 11, 2))
    assert conn.execute("SELECT target FROM categories WHERE id = 'coffee'").fetchone()[0] == 5


# ── A shop's tag, when the tag is merged or removed ───────────────────────────

def _tag_rule(conn, card, name="Studio"):
    buy = land(conn, plaid_tx(card, 20.0, "2026-11-01", merchant="Lumen Studio"))[0]
    tags.tag_shop(conn, row(conn, buy)["merchant_key"], [row(conn, buy)], name, True)
    return tags.find(conn, name)["id"]


def _next_purchase_tags(conn, card):
    tx = land(conn, plaid_tx(card, 21.0, "2026-11-09", merchant="Lumen Studio"))[0]
    return [t["name"] for t in tags.of(conn, tx)]


def test_a_tag_renamed_to_another_still_goes_on_the_shops_purchases(conn, card):
    tag = _tag_rule(conn, card)
    tags.get_or_make(conn, "Classes")
    assert tags.rename(conn, tag, "Classes")["merged"]
    assert _next_purchase_tags(conn, card) == ["Classes"]


def test_undoing_a_removed_tag_starts_its_shops_again(conn, card):
    tag = _tag_rule(conn, card)
    batch.undo(conn, tags.remove(conn, tag)["undo"])
    assert _next_purchase_tags(conn, card) == ["Studio"]
