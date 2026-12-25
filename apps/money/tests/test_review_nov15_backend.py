"""Money backend review, Nov 15 2026 (review-nov-15/money-backend.md and the Money items of BRIEF.md).

Each class names the finding it holds. The partner is set the way the gate sets her
(`access.set_viewer(access.PARTNER)`); the gate's own allow-list is held in server/tests.
"""

from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import db, privacy, recurring, sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from apps.money.tests.test_p2p_bills import TODAY, _stream, _tx, world  # noqa: F401  (the Zelle rent world)
from core import access


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def as_partner():
    """Switch to the partner for the rest of a test; returns a function so setup can stay the owner's."""
    tokens = []

    def go():
        tokens.append(access.set_viewer(access.PARTNER))
    yield go
    for t in reversed(tokens):
        access.reset_viewer(t)


def _private_rule(conn, key):
    conn.execute("UPDATE rules SET private = 1, private_label = 'gift' WHERE merchant_key = ?", (key,))
    if conn.execute("SELECT changes()").fetchone()[0] == 0:
        sorting.make_rule(conn, key, "gifts", label="", private=True, private_label="gift", apply_to_past=False)
    conn.commit()


KEY = "p:zelle:jordan lee"


# ── F1: "Count it as a bill" Undo ─────────────────────────────────────────────

class TestBillUndo:
    @pytest.fixture
    def counted(self, client, conn, world):  # noqa: F811
        sid = _stream(conn)["id"]
        r = client.post("/api/money/recurring/{}/bill".format(sid), json={"category": "rent"})
        assert r.status_code == 200, r.text
        return {"id": sid, "undo": r.json()["undo"]}

    def test_partner_cannot_stop_a_private_shop_being_private(self, client, conn, counted, as_partner):
        _private_rule(conn, KEY)
        as_partner()
        forged = dict(counted["undo"], rule=None, transactions=[])
        r = client.post("/api/money/recurring/{}/bill/undo".format(counted["id"]), json=forged)
        assert r.status_code == 404, r.text
        assert KEY in privacy.kept_private_keys(conn)
        r = client.post("/api/money/recurring/{}/bill/undo".format(counted["id"]),
                        json=dict(forged, rule={"label": "", "category": "rent", "private": False}))
        assert r.status_code == 404, r.text
        assert conn.execute("SELECT private FROM rules WHERE merchant_key = ?", (KEY,)).fetchone()[0] == 1

    def test_the_owner_cannot_either_once_the_shop_is_private(self, client, conn, counted):
        _private_rule(conn, KEY)
        r = client.post("/api/money/recurring/{}/bill/undo".format(counted["id"]),
                        json=dict(counted["undo"], rule=None))
        assert r.status_code == 404
        assert KEY in privacy.kept_private_keys(conn)

    def test_a_payment_the_bill_did_not_move_is_not_rewritten(self, client, conn, world, counted):  # noqa: F811
        # The $40 dinner to the same payee, on the same account, was never moved by the bill.
        forged = dict(counted["undo"], transactions=[dict(counted["undo"]["transactions"][0], id=world["dinner"],
                                                          kind="income", category="rent")])
        r = client.post("/api/money/recurring/{}/bill/undo".format(counted["id"]), json=forged)
        assert r.status_code == 200, r.text
        assert (_tx(conn, world["dinner"])["kind"], _tx(conn, world["dinner"])["category"]) == ("transfer", None)

    def test_a_stream_never_counted_as_a_bill_is_refused(self, client, conn, world):  # noqa: F811
        s = _stream(conn)
        snap = {f: s[f] for f in recurring.UNDO_FIELDS + ("name",)}
        r = client.post("/api/money/recurring/{}/bill/undo".format(s["id"]),
                        json={"stream_id": s["id"], "stream": snap, "transactions": [], "rule": None})
        assert r.status_code == 400, r.text

    def test_a_broken_date_is_refused(self, client, conn, counted):
        undo = json.loads(json.dumps(counted["undo"]))
        undo["stream"]["next_date"] = "x"
        r = client.post("/api/money/recurring/{}/bill/undo".format(counted["id"]), json=undo)
        assert r.status_code == 400, r.text
        assert _stream(conn)["next_date"] != "x"


# ── F2: PATCH /recurring/{id} ────────────────────────────────────────────────

class TestAnswer:
    def test_partner_cannot_answer_a_private_shops_stream(self, client, conn, world, as_partner):  # noqa: F811
        _private_rule(conn, KEY)
        sid = _stream(conn)["id"]
        as_partner()
        r = client.patch("/api/money/recurring/{}".format(sid), json={"answer": "cancelled"})
        assert r.status_code == 404, r.text
        assert _stream(conn)["answer"] == ""

    def test_the_owner_still_can(self, client, conn, world):  # noqa: F811
        _private_rule(conn, KEY)
        sid = _stream(conn)["id"]
        assert client.patch("/api/money/recurring/{}".format(sid), json={"answer": "not_one"}).status_code == 200
        assert _stream(conn)["answer"] == "not_one"


# ── F3: Count as one payment's Undo ──────────────────────────────────────────

def _parts_stream(conn, key="n:landlord", private=False):
    chk = add_account(conn, add_login(conn, "Chase", item_id="item-parts-" + key), "chk-" + key, name="Chk")
    conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, last_amount, "
                 "first_date, last_date, next_date, count, status, kind, together, parts) VALUES "
                 "(?, ?, 'out', 'Landlord', 'monthly', 2400, 2400, '2026-07-01', '2026-11-01', '2026-12-01', 5, "
                 "'established', 'bill', 1, 2)", (key, chk))
    sid = conn.execute("SELECT id FROM recurring WHERE merchant_key = ?", (key,)).fetchone()[0]
    if private:
        conn.execute("INSERT INTO private_shops (merchant_key) VALUES (?)", (key,))
    conn.commit()
    row = conn.execute("SELECT * FROM recurring WHERE id = ?", (sid,)).fetchone()
    return sid, {"stream_id": sid, "before": {f: row[f] for f in recurring.TOGETHER_FIELDS}}


class TestTogetherUndo:
    def test_a_date_that_does_not_parse_is_refused(self, client, conn):
        sid, undo = _parts_stream(conn)
        undo["before"].update(together=0, next_date="x")
        r = client.post("/api/money/recurring/{}/together/undo".format(sid), json=undo)
        assert r.status_code == 400, r.text
        assert conn.execute("SELECT next_date FROM recurring WHERE id = ?", (sid,)).fetchone()[0] == "2026-12-01"

    @pytest.mark.parametrize("field,value", [("last_amount", "lots"), ("average", None), ("parts", 1.5)])
    def test_an_amount_that_is_not_a_number_is_refused(self, client, conn, field, value):
        sid, undo = _parts_stream(conn)
        undo["before"][field] = value
        assert client.post("/api/money/recurring/{}/together/undo".format(sid), json=undo).status_code == 400

    def test_a_private_shops_stream_is_refused(self, client, conn, as_partner):
        sid, undo = _parts_stream(conn, private=True)
        undo["before"].update(together=0, last_amount=1.0, next_date="2027-06-01")
        as_partner()
        assert client.post("/api/money/recurring/{}/together/undo".format(sid), json=undo).status_code == 404
        assert conn.execute("SELECT last_amount FROM recurring WHERE id = ?", (sid,)).fetchone()[0] == 2400

    def test_a_true_undo_still_works(self, client, conn):
        sid, undo = _parts_stream(conn)
        undo["before"].update(together=0, parts=1, last_amount=1500.0)
        r = client.post("/api/money/recurring/{}/together/undo".format(sid), json=undo)
        assert r.status_code == 200, r.text
        assert conn.execute("SELECT together, last_amount FROM recurring WHERE id = ?", (sid,)).fetchone()[:] == (0, 1500.0)


# ── F4: the sheet's Undo checks the stream it changes ────────────────────────

class TestEditUndo:
    def test_partner_cannot_reach_a_private_purchases_stream_through_a_shown_one(self, client, conn, as_partner):
        card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
        ids = insert(conn, *[plaid_tx(card, 15.99, "2026-{:02d}-03".format(m), merchant="Netflix") for m in (8, 9, 10, 11)],
                     *[plaid_tx(card, 120.0, "2026-{:02d}-09".format(m), merchant="Jeweler") for m in (8, 9, 10, 11)])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, date(2026, 11, 20))
        for i in ids[4:]:
            privacy.make_private(conn, i, "gift")
        conn.commit()
        shown = conn.execute("SELECT id FROM recurring WHERE merchant_key = 'e:ent-netflix'").fetchone()[0]
        hidden = conn.execute("SELECT id FROM recurring WHERE merchant_key = 'e:ent-jeweler'").fetchone()[0]
        conn.execute("UPDATE recurring SET source = 'you' WHERE id = ?", (hidden,))     # he marked it himself
        conn.commit()
        as_partner()
        r = client.post("/api/money/recurring/{}/edit/undo".format(shown),
                        json={"tx_id": ids[7], "stream_id": hidden, "created": True})
        assert r.status_code == 404, r.text
        assert conn.execute("SELECT 1 FROM recurring WHERE id = ?", (hidden,)).fetchone() is not None


# ── A small world of his: a card, a checking, an ordinary shop and a private purchase ─────────────

@pytest.fixture
def shopworld(conn):
    card = add_account(conn, add_login(conn, "Amex", item_id="item-sw-card"), "sw-card", "credit", "credit card",
                       name="Amex")
    chk = add_account(conn, add_login(conn, "Coastal", item_id="item-sw-chk"), "sw-chk", "depository", "checking",
                      current=5000, available=5000, name="Checking")
    plain = insert(conn, *[plaid_tx(card, 12.0, "2026-11-0{}".format(d), merchant="Joe Coffee") for d in (1, 2, 3)])
    secret = insert(conn, plaid_tx(card, 180.0, "2026-11-03", merchant="Joe Coffee", tx_id="sw-secret",
                                   country="FR"))[0]
    sorting.sort_new(conn, plain + [secret], claude=False)
    conn.execute("UPDATE transactions SET category = 'gifts', note = 'for her' WHERE id = ?", (secret,))
    privacy.make_private(conn, secret, "gift")
    conn.commit()
    return {"card": card, "chk": chk, "plain": plain, "secret": secret,
            "key": conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (secret,)).fetchone()[0]}


# ── F5: undo batches are his or hers ──────────────────────────────────────────

class TestUndoIsWhoseItWas:
    def test_she_cannot_undo_his_batch_by_its_id(self, client, conn, shopworld, as_partner):
        r = client.post("/api/money/transactions/batch", json={"action": "category", "category": "groceries",
                                                               "ids": shopworld["plain"]})
        assert r.status_code == 200, r.text
        his = r.json()["undo"]
        as_partner()
        assert client.post("/api/money/transactions/batch/undo", json={"undo": his}).status_code == 403
        assert {_tx(conn, i)["category"] for i in shopworld["plain"]} == {"groceries"}

    def test_her_own_batch_is_hers_to_undo(self, client, conn, shopworld, as_partner):
        as_partner()
        r = client.post("/api/money/transactions/batch", json={"action": "category", "category": "groceries",
                                                               "ids": shopworld["plain"]})
        assert r.status_code == 200, r.text
        assert conn.execute("SELECT who FROM undo_batches WHERE id = ?", (r.json()["undo"],)).fetchone()[0] == "partner"
        assert client.post("/api/money/transactions/batch/undo", json={"undo": r.json()["undo"]}).status_code == 200

    def test_a_split_undo_is_for_its_own_purchase(self, client, conn, shopworld):
        a, b = shopworld["plain"][:2]
        r = client.put("/api/money/transactions/{}/split".format(a),
                       json={"lines": [{"amount": 6, "category": "groceries"}, {"amount": 6, "category": "coffee"}]})
        assert r.status_code == 200, r.text
        r2 = client.post("/api/money/transactions/{}/split/undo".format(b), json={"undo": r.json()["undo"]})
        assert r2.status_code == 400, r2.text
        assert conn.execute("SELECT COUNT(*) FROM splits WHERE transaction_id = ?", (a,)).fetchone()[0] == 2


# ── F6: a Money trip's categories ────────────────────────────────────────────

class TestTripCostForHer:
    def test_a_private_purchase_gives_her_no_category_and_no_abroad(self, conn, shopworld, as_partner):
        from apps.money import insights
        trip = {"id": 0, "name": "Day", "start": "2026-11-03", "end": "2026-11-03", "source": "you"}
        his = insights._trip_cost(conn, trip)
        assert any(c["id"] == "gifts" for c in his["categories"]) and his["abroad"] == 180.0
        as_partner()
        hers = insights._trip_cost(conn, trip)
        assert not any(c["id"] == "gifts" for c in hers["categories"])
        assert hers["abroad"] == 0
        assert hers["during"] == his["during"]          # its amount still counts


# ── F7: Activity's filters ───────────────────────────────────────────────────

class TestActivityFiltersForHer:
    @pytest.mark.parametrize("query", ["flag=noted", "work=only"])
    def test_a_filter_on_what_her_copy_hides_never_finds_it(self, client, conn, shopworld, as_partner, query):
        conn.execute("UPDATE transactions SET work = 1 WHERE id = ?", (shopworld["secret"],))
        conn.commit()
        assert any(i["id"] == shopworld["secret"] for i in client.get("/api/money/activity?" + query).json()["items"])
        as_partner()
        assert not any(i["id"] == shopworld["secret"]
                       for i in client.get("/api/money/activity?" + query).json()["items"])

    def test_a_tag_on_it_never_finds_it(self, client, conn, shopworld, as_partner):
        from apps.money import tags
        tags.set_for(conn, shopworld["secret"], ["engagement"])
        conn.commit()
        tag = conn.execute("SELECT id FROM tags WHERE name = 'engagement'").fetchone()[0]
        as_partner()
        assert client.get("/api/money/activity?tag={}".format(tag)).json()["items"] == []


# ── F8: POST /rules and a private rule ──────────────────────────────────────

class TestRuleFromAnOrdinaryPurchase:
    def test_she_cannot_change_a_private_rule_from_an_ordinary_purchase_at_its_shop(self, client, conn, shopworld,
                                                                                    as_partner):
        sorting.make_rule(conn, shopworld["key"], "gifts", label="", private=True, private_label="gift",
                          apply_to_past=False)
        conn.execute("UPDATE transactions SET private = 0 WHERE id = ?", (shopworld["plain"][0],))
        conn.commit()
        as_partner()
        for body in ({"category": "groceries"}, {"category": "groceries", "private": False}):
            r = client.post("/api/money/rules", json=dict(body, transaction_id=shopworld["plain"][0]))
            assert r.status_code == 403, r.text
        rule = conn.execute("SELECT category, private FROM rules WHERE merchant_key = ?", (shopworld["key"],)).fetchone()
        assert tuple(rule) == ("gifts", 1)


# ── F10, F11, F23: the detector's rhythms ────────────────────────────────────

class TestRhythms:
    def test_the_15th_and_the_months_end_is_twice_a_month(self):
        days = [date(2026, 8, 15), date(2026, 8, 31), date(2026, 9, 15), date(2026, 9, 30), date(2026, 10, 15),
                date(2026, 10, 31), date(2026, 11, 15)]
        assert recurring.rhythm(days)[0] == "semimonthly"

    def test_every_other_friday_is_still_every_two_weeks(self):
        days = [date(2026, 8, 7), date(2026, 8, 21), date(2026, 9, 4), date(2026, 9, 18), date(2026, 10, 2)]
        assert recurring.rhythm(days) == ("biweekly", 5)

    @pytest.mark.parametrize("amounts", [[9.99, 9.99, 9.99, 12.99, 12.99], [9.99, 9.99, 12.99, 12.99, 12.99]])
    def test_a_price_rise_is_not_a_swing_on_the_charges_after(self, amounts):
        assert recurring.variable_without_last(amounts) is False

    def test_a_real_swing_is_still_one(self):
        assert recurring.variable_without_last([96.12, 131.40, 84.75, 110.0]) is True

    def test_the_31st_comes_back_after_february(self):
        assert recurring._next(date(2027, 2, 28), "monthly", 31) == date(2027, 3, 31)
        assert recurring._next(date(2027, 3, 15), "monthly", 31) == date(2027, 4, 15)    # not a month's end
        days = [date(2026, 11, 30), date(2026, 12, 31), date(2027, 1, 31), date(2027, 2, 28)]
        rows = [{"authorized_date": d.isoformat(), "date": d.isoformat(), "amount": 50.0} for d in days]
        assert recurring.classify(rows, date(2027, 3, 1))["next_date"] == "2027-03-31"


# ── F12: Safe to spend counts every charge, and one a day late ───────────────

def _stream_row(conn, account, key, cadence, next_date, amount, name):
    conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, last_amount, "
                 "first_date, last_date, next_date, count, status, kind, answer, source) VALUES "
                 "(?, ?, 'out', ?, ?, ?, ?, '2026-06-01', '2026-10-30', ?, 6, 'established', 'bill', 'yes', 'you')",
                 (key, account, name, cadence, amount, amount, next_date))
    conn.commit()


class TestSafeToSpend:
    def test_a_weekly_bill_counts_each_week_to_payday(self, conn, shopworld):
        from apps.money import safe
        _stream_row(conn, shopworld["chk"], "n:dogwalker", "weekly", "2026-11-17", 60.0, "Dog walker")
        out = safe.leaving(conn, date(2026, 11, 16), date(2026, 11, 30), partner=False)
        assert [x["date"] for x in out if x["name"] == "Dog walker"] == ["2026-11-17", "2026-11-24"]

    def test_rent_a_day_late_still_leaves(self, conn, shopworld):
        from apps.money import safe
        _stream_row(conn, shopworld["chk"], "n:landlord", "monthly", "2026-11-01", 2000.0, "Landlord")
        out = safe.leaving(conn, date(2026, 11, 2), date(2026, 11, 15), partner=False)
        assert [(x["date"], x["amount"], x["late"]) for x in out if x["name"] == "Landlord"] == [
            ("2026-11-02", 2000.0, True)]

    def test_a_stored_cushion_that_is_not_a_number_reads_as_none(self, conn):
        from apps.money import safe
        db.set_setting(conn, "cushion", "inf")
        assert safe.cushion(conn, partner=False) == 0.0


# ── F13, F14, F24, F26: investments ──────────────────────────────────────────

class TestInvestments:
    def test_an_advanced_fill_is_typed_by_the_wallets_direction(self):
        from apps.money import coinbase
        fill = {"advanced_trade_fill": {"order_side": "BUY"}}
        assert coinbase._plaid_type("advanced_trade_fill", -1000.0, fill) == "sell"       # USDC leaving
        assert coinbase._plaid_type("advanced_trade_fill", 0.01, fill) == "buy"           # BTC arriving
        assert coinbase._words("advanced_trade_fill", -1000.0, "USDC", fill) == "Sold USDC"

    def test_a_same_day_buy_and_sell_meet(self):
        from apps.money import taxes
        rows = [{"id": "a-sell", "date": "2026-03-02", "type": "sell", "subtype": "sell", "quantity": -10,
                 "amount": -1100},
                {"id": "z-buy", "date": "2026-03-02", "type": "buy", "subtype": "buy", "quantity": 10, "amount": 1000}]
        lots, sales = taxes.replay(rows)
        assert lots == []
        assert [(p["lot"], p["acquired"]) for p in sales[0]["pieces"]] == [("z-buy", "2026-03-02")]

    def test_investments_and_taxes_agree_across_a_split(self, conn):
        from apps.money import portfolio, store, taxes
        _brokerage(conn)
        conn.execute("DELETE FROM investment_activity")
        conn.execute("DELETE FROM holdings")
        rows = [{"id": "b", "date": "2025-01-02", "type": "buy", "subtype": "buy", "quantity": 10, "amount": 1000},
                {"id": "s", "date": "2025-06-02", "type": "transfer", "subtype": "split", "quantity": 10},
                {"id": "x", "date": "2026-01-05", "type": "sell", "subtype": "sell", "quantity": -20, "amount": -2400}]
        store.upsert_activity(conn, [dict(r, investment_transaction_id=r["id"], account_id="rh-closed",
                                          security_id="s-aapl") for r in rows])
        store.upsert_holdings(conn, "2026-01-06", [{"account_id": "rh-closed", "security_id": "s-aapl", "quantity": 0}])
        today = date(2026, 11, 15)
        [mine], [tax] = portfolio.realized(conn, [], today)["sales"], taxes.sales(conn, today)
        assert mine["cost"] == tax["cost_basis"] == 1000.0

    def test_interest_in_coin_has_a_cost(self):
        from apps.money import portfolio
        assert portfolio._cost_each({"type": "transfer", "subtype": "interest", "quantity": 10, "amount": 10.0}) == 1.0


def _brokerage(conn):
    login = add_login(conn, "Robinhood", kind="investments", item_id="item-rh-closed")
    add_account(conn, login, "rh-closed", "investment", "brokerage", current=0, name="Individual")
    from apps.money import store
    store.upsert_securities(conn, [{"security_id": "s-aapl", "name": "Apple", "ticker_symbol": "AAPL",
                                    "type": "equity"}])
    store.upsert_holdings(conn, "2026-03-01", [{"account_id": "rh-closed", "security_id": "s-aapl", "quantity": 10,
                                                "institution_price": 200, "institution_value": 2000,
                                                "cost_basis": 1500}])
    store.upsert_activity(conn, [
        {"investment_transaction_id": "buy-1", "account_id": "rh-closed", "security_id": "s-aapl",
         "date": "2024-01-10", "name": "Buy", "type": "buy", "subtype": "buy", "quantity": 10, "amount": 1500},
        {"investment_transaction_id": "sell-1", "account_id": "rh-closed", "security_id": "s-aapl",
         "date": "2026-03-05", "name": "Sell", "type": "sell", "subtype": "sell", "quantity": -10, "amount": -2100}])
    conn.commit()


class TestAClosedAccount:
    def test_a_sale_after_the_last_reading_still_has_its_term(self, conn):
        from apps.money import taxes
        _brokerage(conn)             # sold out after its last reading: no holdings after it
        [sale] = taxes.sales(conn, date(2026, 11, 15))
        assert (sale["term"], sale["cost_basis"]) == ("long", 1500.0)

    def test_sold_out_today_reads_as_nothing_held(self, conn):
        from apps.money import portfolio, store, taxes
        _brokerage(conn)
        assert store.close_out(conn, "rh-closed", "2026-03-06") == 1
        assert [i for i in portfolio._latest(conn) if i["account_id"] == "rh-closed"] == []
        [sale] = taxes.sales(conn, date(2026, 11, 15))
        assert (sale["term"], sale["cost_basis"]) == ("long", 1500.0)
        assert portfolio.realized(conn, portfolio._latest(conn), date(2026, 11, 15))["sales"][0]["method"] == "fifo"


# ── F15: a scheduled pull behind one already running ─────────────────────────

class TestScheduledSyncWaits:
    def test_a_skip_behind_a_running_sync_is_a_failure_not_a_success(self, monkeypatch):
        from apps.money import sync
        monkeypatch.setattr(sync, "LOCK_WAIT_SECONDS", 0.05)
        assert sync._lock.acquire(blocking=False)
        try:
            with pytest.raises(RuntimeError, match="already running"):
                sync.run_daily_job()
            with pytest.raises(RuntimeError, match="already running"):
                sync.run_transactions_job()
        finally:
            sync._lock.release()

    def test_it_waits_for_the_one_before_it(self, monkeypatch):
        import threading
        import time as time_
        from apps.money import sync
        monkeypatch.setattr(sync, "_client", lambda: None)
        assert sync._lock.acquire(blocking=False)
        threading.Thread(target=lambda: (time_.sleep(0.2), sync._lock.release()), daemon=True).start()
        out = sync.run_all("daily", wait=5)
        assert out.get("skipped") != sync.BUSY


# ── F16, F17, F28: what a request may say ────────────────────────────────────

class TestInputs:
    def test_an_empty_match_is_not_every_purchase(self, client, conn, shopworld):
        r = client.post("/api/money/transactions/batch", json={"action": "category", "category": "groceries",
                                                               "match": {}})
        assert r.status_code == 400, r.text
        assert {_tx(conn, i)["category"] for i in shopworld["plain"]} != {"groceries"}

    @pytest.mark.parametrize("value", ["nan", "inf", "-inf", "1e999", "99999999999"])
    def test_a_cushion_must_be_a_real_amount(self, client, conn, value):
        assert client.patch("/api/money/settings", json={"cushion": value}).status_code == 400
        assert client.patch("/api/money/settings", json={"cushion": "250"}).status_code == 200

    def test_a_work_trips_place_must_be_numbers(self, conn):
        from apps.money import work
        trip = work.create_trip(conn, "Chicago", "2026-11-01", "2026-11-03")["id"]
        with pytest.raises(ValueError):
            work.update_trip(conn, trip, lat={})

    def test_heads_up_days_not_a_number_is_a_400(self, client):
        r = client.post("/api/money/heads-up", json={"amount": 50, "days": "soon"})
        assert r.status_code == 400, r.text

    def test_always_work_is_stopped_by_the_body_not_the_address(self, client, conn):
        from apps.money import work
        work.add_rule(conn, "n:joe coffee", "Joe Coffee")
        conn.commit()
        assert client.request("DELETE", "/api/money/work/rules?merchant_key=n:joe%20coffee").status_code in (400, 422)
        r = client.request("DELETE", "/api/money/work/rules", json={"merchant_key": "n:joe coffee"})
        assert r.status_code == 200, r.text

    def test_an_unknown_coinbase_type_is_logged_once(self, caplog):
        from apps.money import staking
        rows = [{"subtype": "brand_new_type_xq"}]
        with caplog.at_level("WARNING"):
            staking._unknown(rows)
            staking._unknown(rows)
        assert sum("brand_new_type_xq" in r.getMessage() for r in caplog.records) == 1


# ── F18, F19, F20, F21, F22: more of what reaches her ───────────────────────

class TestMoreForHer:
    def test_her_pull_answers_whether_it_ran_only(self, client, monkeypatch, as_partner):
        from apps.money import routes, sync
        monkeypatch.setattr(routes.cooldown, "hold", lambda *a, **k: False)
        monkeypatch.setattr(sync, "run_all", lambda *a, **k: {"ok": False, "logins": {
            "His Credit Union": {"ok": False, "message": "His Credit Union needs you to sign in again"}}})
        as_partner()
        assert client.post("/api/money/sync", json={}).json() == {"ok": False}

    def test_her_accept_leaves_his_private_purchases_at_the_shop(self, client, conn, shopworld, as_partner):
        conn.execute("UPDATE transactions SET category = 'coffee', looked_at = NULL, guess = 1 "
                     "WHERE merchant_key = ?", (shopworld["key"],))
        conn.commit()
        as_partner()
        out = client.post("/api/money/review/accept", json={"ids": shopworld["plain"][:1], "shops": True}).json()
        assert shopworld["secret"] not in out["ids"]
        assert _tx(conn, shopworld["secret"])["looked_at"] is None

    def test_her_unaccept_never_takes_his_rule(self, client, conn, shopworld, as_partner):
        sorting.make_rule(conn, "n:his shop", "groceries", label="His shop", apply_to_past=False)
        conn.commit()
        rule = conn.execute("SELECT id FROM rules WHERE merchant_key = 'n:his shop'").fetchone()[0]
        as_partner()
        client.post("/api/money/review/unaccept", json={"ids": [], "rules": [rule]})
        assert conn.execute("SELECT 1 FROM rules WHERE id = ?", (rule,)).fetchone() is not None

    def test_she_cannot_stop_a_private_shops_tag_rule(self, client, conn, shopworld, as_partner):
        conn.execute("INSERT INTO private_shops (merchant_key) VALUES (?)", (shopworld["key"],))
        conn.execute("INSERT INTO tags (name) VALUES ('anniversary')")
        conn.execute("INSERT INTO shop_tags (merchant_key, tag_id) VALUES (?, (SELECT id FROM tags WHERE name = "
                     "'anniversary'))", (shopworld["key"],))
        conn.commit()
        rule = conn.execute("SELECT id FROM shop_tags").fetchone()[0]
        as_partner()
        assert client.delete("/api/money/shop-tags/{}".format(rule)).status_code == 404
        assert conn.execute("SELECT 1 FROM shop_tags WHERE id = ?", (rule,)).fetchone() is not None

    def test_a_hidden_rules_conditions_are_blank_to_her(self, client, conn, shopworld, as_partner):
        sorting.make_rule(conn, shopworld["key"], "gifts", label="", private=True, private_label="gift",
                          apply_to_past=False)
        conn.execute("UPDATE rules SET amount_min = 170, amount_max = 190, account_id = ? WHERE merchant_key = ?",
                     (shopworld["card"], shopworld["key"]))
        conn.commit()
        as_partner()
        [rule] = [r for r in client.get("/api/money/rules").json()["items"] if r["label"] == privacy.FALLBACK]
        assert (rule["amount_min"], rule["amount_max"], rule["account_id"], rule["created_at"]) == (None,) * 4

    def test_a_reimbursed_trip_is_not_owed_in_full_to_her(self, conn, shopworld, as_partner):
        from apps.money import work
        trip = work.create_trip(conn, "Chicago", "2026-11-01", "2026-11-03")["id"]
        work.flag(conn, shopworld["plain"], True, trip)
        conn.execute("UPDATE work_trips SET status = 'reimbursed', reimbursed_amount = 36 WHERE id = ?", (trip,))
        assert work.trip_row(conn, trip)["total"] == 36.0
        as_partner()
        assert work.trip_row(conn, trip)["owed"] == 0.0


# ── F25: quotes never hold the write lock across Finnhub ─────────────────────

def test_each_quote_is_committed_before_the_next_call(conn, monkeypatch):
    import httpx
    from apps.money import market
    monkeypatch.setenv("FINNHUB_API_KEY", "test-key")
    monkeypatch.setattr(market, "symbols", lambda c: ["SPY", "AAPL", "MSFT"])
    open_during = []

    def handler(request):
        open_during.append(conn.in_transaction)
        return httpx.Response(200, json={"c": 100.0, "d": 1.0, "dp": 1.0, "pc": 99.0, "t": 1})

    out = market.fetch_daily(conn, date(2026, 11, 13), transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert out["kept"] == 3
    assert open_during == [False, False, False]


# ── F26: a Coinbase history longer than MAX_PAGES ────────────────────────────

class TestCoinbaseLongHistory:
    def _client(self, pages):
        from apps.money import coinbase
        c = object.__new__(coinbase.Client)
        asked = []

        def get(target):
            asked.append(target)
            return pages[target]
        c._get = get
        return c, asked

    def test_a_cut_off_history_is_read_on_next_time(self, monkeypatch):
        from apps.money import coinbase
        monkeypatch.setattr(coinbase, "MAX_PAGES", 2)
        base = "/v2/accounts/w1/transactions"
        pages = {
            base + "?limit={}".format(coinbase.PAGE): {"data": [{"id": "t5"}], "pagination": {"next_uri": base + "?p=2"}},
            base + "?p=2": {"data": [{"id": "t4"}], "pagination": {"next_uri": base + "?p=3"}},
            base + "?p=3": {"data": [{"id": "t3"}], "pagination": {"next_uri": None}},
        }
        c, asked = self._client(pages)
        monkeypatch.setattr(coinbase.Client._pages, "__defaults__", (2,))
        got = c.transactions("w1", lambda page: False)
        assert [t["id"] for t in got] == ["t5", "t4"] and c.resume_at["w1"] == base + "?p=3"
        # Next run: the newest are known, then on from where it stopped.
        got = c.transactions("w1", lambda page: True, resume=base + "?p=3")
        assert [t["id"] for t in got] == ["t5", "t3"] and c.resume_at["w1"] is None

    def test_a_cut_off_wallet_is_not_marked_read(self, conn):
        from apps.money import coinbase
        login = add_login(conn, "Coinbase", kind="investments", item_id="coinbase:pf")
        conn.execute("UPDATE logins SET source = 'coinbase' WHERE id = ?", (login,))
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
        wallet = {"id": "w1", "currency": {"code": "BTC", "name": "Bitcoin", "type": "crypto"},
                  "updated_at": "2026-11-14T00:00:00Z", "balance": {"amount": "0.1", "currency": "BTC"}}
        coinbase._store(conn, row, date(2026, 11, 15), {"portfolio_uuid": "pf"},
                        {"portfolio": {"uuid": "pf"}, "spot_positions": []}, [wallet], {"w1": []},
                        {"w1": "/v2/accounts/w1/transactions?p=3"})
        got = conn.execute("SELECT read_for, resume_uri FROM coinbase_wallets WHERE id = 'w1'").fetchone()
        assert tuple(got) == (None, "/v2/accounts/w1/transactions?p=3")


# ── F27: the same bank linked again ──────────────────────────────────────────

def test_linking_a_bank_already_connected_is_refused_before_plaid_makes_a_second(client, conn, monkeypatch):
    import httpx
    from apps.money import plaid
    monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
    monkeypatch.setenv("PLAID_SECRET", "secret")
    monkeypatch.setenv("PLAID_ENV", "sandbox")
    login = add_login(conn, "Chase", item_id="item-old")
    conn.execute("UPDATE logins SET institution_id = 'ins_3' WHERE id = ?", (login,))
    add_account(conn, login, "old-chk", "depository", "checking", name="Total Checking")
    conn.execute("UPDATE accounts SET mask = '1234' WHERE id = 'old-chk'")
    conn.commit()
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/item/public_token/exchange":
            return httpx.Response(200, json={"access_token": "access-new", "item_id": "item-new"})
        return httpx.Response(200, json={})

    real = plaid.Client.__init__
    monkeypatch.setattr(plaid.Client, "__init__",
                        lambda self, config=None, transport=None: real(self, config, transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("apps.money.routes._first_sync", lambda: None)
    body = {"public_token": "public-x", "kind": "bank", "institution": {"institution_id": "ins_3", "name": "Chase"},
            "accounts": [{"name": "Total Checking", "mask": "1234"}]}
    r = client.post("/api/money/link/exchange", json=body)
    assert r.status_code == 409, r.text
    # Refused before the exchange, so there is no second connection to end (Dec 24).
    assert "/item/public_token/exchange" not in calls
    assert conn.execute("SELECT 1 FROM logins WHERE item_id = 'item-new'").fetchone() is None
    # Another sign-in at the same bank, with other accounts, is its own connection.
    other = dict(body, accounts=[{"name": "Business Checking", "mask": "9876"}])
    assert client.post("/api/money/link/exchange", json=other).status_code == 200


# ── BRIEF (Nov 15): renamed purchases and the partner's keys ─────────────────

def _renamed_row(**over):
    row = {"id": "r1", "private": 0, "name": "ZORB 44", "merchant_name": "Zorb", "own_name": "",
           "shop_rename": "Corner shop", "merchant_key": "e:ent-zorb", "merchant_entity_id": "ent-zorb",
           "city": "Brooklyn", "region": "NY", "lat": 40.7, "lon": -73.9, "mcc": "5944", "pfc_primary": "SHOPS",
           "pfc_detailed": "SHOPS_JEWELRY", "pfc_confidence": "HIGH", "pfc_version": "v2",
           "payment_channel": "in store", "category_reason": "", "category_source": "you"}
    row.update(over)
    return row


class TestRenamedForHer:
    def test_nothing_the_bank_said_about_where_reaches_her(self, as_partner):
        as_partner()
        out = privacy.show(_renamed_row())
        for key in ("city", "region", "lat", "lon", "mcc", "pfc_primary", "pfc_detailed", "pfc_confidence",
                    "pfc_version", "payment_channel", "merchant_entity_id"):
            assert out[key] is None, key
        assert out["name"] == "Corner shop"
        assert out["merchant_key"].startswith("h:") and "ent-zorb" not in out["merchant_key"]

    def test_his_copy_is_untouched(self):
        assert privacy.show(_renamed_row())["city"] == "Brooklyn"

    def test_an_entity_key_alias_reads_back_as_the_shop(self, conn, as_partner):
        conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES ('e:ent-zorb', 'Corner shop')")
        conn.commit()
        as_partner()
        alias = privacy.key_for_her(conn, "e:ent-zorb")
        assert alias.startswith("h:") and privacy.key_from_her(conn, alias) == "e:ent-zorb"
        assert privacy.key_from_her(conn, "e:ent-zorb") is None

    def test_no_token_key_no_alias(self, monkeypatch):
        monkeypatch.delenv("MONEY_TOKEN_KEY", raising=False)
        with pytest.raises(privacy.NoAliasKey):
            privacy._alias("n:corner")


class TestOneReadPerRequest:
    @pytest.fixture
    def renamed_rules(self, conn, shopworld):
        for i in range(5):
            key = "n:shop{}".format(i)
            conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES (?, ?)", (key, "Mine {}".format(i)))
            sorting.make_rule(conn, key, "groceries", label="Shop {}".format(i), apply_to_past=False)
        conn.commit()

    def test_rules_reads_the_renamed_shops_once_and_opens_no_connection_a_rule(self, client, monkeypatch,
                                                                              renamed_rules, as_partner):
        from apps.money import db as money_db
        reads, opened = [], []
        real_keys, real_connect = privacy.renamed_keys, money_db.connect
        monkeypatch.setattr(privacy, "renamed_keys", lambda c: reads.append(1) or real_keys(c))
        monkeypatch.setattr(money_db, "connect", lambda *a, **k: opened.append(1) or real_connect(*a, **k))
        as_partner()
        items = client.get("/api/money/rules").json()["items"]
        assert all(i["merchant_key"].startswith("h:") for i in items if i["label"].startswith("Mine"))
        assert len(reads) == 1 and len(opened) <= 3

    def test_spending_shops_and_find_a_shop_read_them_once(self, conn, monkeypatch, shopworld, as_partner):
        from apps.money import merges, views
        conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES (?, 'My coffee')", (shopworld["key"],))
        conn.commit()
        reads = []
        real_keys = privacy.renamed_keys
        monkeypatch.setattr(privacy, "renamed_keys", lambda c: reads.append(1) or real_keys(c))
        as_partner()
        views.shops(conn, "2026-11", "all", today=date(2026, 11, 15))
        assert len(reads) == 1
        reads.clear()
        merges.find(conn, "")
        assert len(reads) == 1


class TestShopSheetStreamsForHer:
    def test_a_stream_of_a_purchase_he_renamed_by_itself_is_not_on_her_sheet(self, conn, shopworld, as_partner):
        from apps.money import views
        card = shopworld["card"]
        ids = insert(conn, *[plaid_tx(card, 15.99, "2026-{:02d}-04".format(m), merchant="Streamly") for m in (8, 9, 10, 11)])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, date(2026, 11, 10))
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (ids[0],)).fetchone()[0]
        assert views.shop_detail(conn, key, "2026-11", date(2026, 11, 10))["streams"]
        conn.execute("UPDATE transactions SET own_name = 'Kids channel' WHERE id = ?", (ids[3],))
        conn.commit()
        as_partner()
        assert views.shop_detail(conn, key, "2026-11", date(2026, 11, 10))["streams"] == []


# ── BRIEF (Nov 15): the investments flag after consent is refused ────────────

def test_holdings_refused_clears_the_investments_flag(conn, monkeypatch):
    import httpx
    from apps.money import plaid, sync
    from apps.money.tests.test_choose_accounts import TODAY as CA_TODAY
    monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
    monkeypatch.setenv("PLAID_SECRET", "secret")
    monkeypatch.setenv("PLAID_ENV", "sandbox")
    answers = {"/liabilities/get": httpx.Response(200, json={"accounts": [], "liabilities": {}}),
               "/investments/holdings/get": httpx.Response(400, json={
                   "error_type": "ITEM_ERROR", "error_code": "ACCESS_NOT_GRANTED", "error_message": "no"})}

    def handler(request):
        return answers.get(request.url.path) or httpx.Response(200, json={})

    real = plaid.Client.__init__
    monkeypatch.setattr(plaid.Client, "__init__",
                        lambda self, config=None, transport=None: real(self, config, transport=httpx.MockTransport(handler)))
    login = add_login(conn, "Charles Schwab")
    add_account(conn, login, "sch-brk", "investment", "brokerage", current=25000)
    conn.execute("UPDATE logins SET investments = 1 WHERE id = ?", (login,))
    conn.commit()
    row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
    assert sync.sync_daily(conn, row, plaid.Client(), CA_TODAY)["holdings"] == "skipped: ACCESS_NOT_GRANTED"
    assert conn.execute("SELECT investments FROM logins WHERE id = ?", (login,)).fetchone()[0] == 0


# ── F9 / core: every model request of Ask Money counts ───────────────────────

class TestAskMoneyBudget:
    def test_the_tool_loop_asks_the_budget_before_each_request(self, monkeypatch):
        from core import llm
        from apps.money.tests.test_agent import _scripted
        post, sent = _scripted(
            {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "a", "name": "one", "input": {}}]},
            {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "b", "name": "answer",
                                                     "input": {"summary": "ok"}}]})
        monkeypatch.setattr(llm, "_post", post)
        asked = []
        out = llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"),
                                    budget=lambda: asked.append(1) or True)
        assert out == {"summary": "ok"} and len(asked) == 2 == len(sent)

    def test_the_loop_stops_when_the_budget_does(self, monkeypatch):
        from core import llm
        from apps.money.tests.test_agent import _scripted
        post, sent = _scripted(
            {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "a", "name": "one", "input": {}}]})
        monkeypatch.setattr(llm, "_post", post)
        left = iter([True, False])
        with pytest.raises(llm.ProviderError, match="hourly limit"):
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"),
                                  budget=lambda: next(left))
        assert len(sent) == 1

    def test_ask_money_counts_each_request(self, conn, monkeypatch, tmp_path):
        from core import budget, llm
        from apps.money import agent
        from apps.money.tests.test_agent import _scripted
        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
        counted = []
        monkeypatch.setattr(budget, "within_budget", lambda *a, **k: counted.append(a[0]) or True)
        post, sent = _scripted(
            {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "a", "name": "cash_flow",
                                                     "input": {"months": 2}}]},
            {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "b", "name": "cash_flow",
                                                     "input": {"months": 3}}]},
            {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "c", "name": "answer",
                                                     "input": {"summary": "Fine."}}]})
        monkeypatch.setattr(llm, "_post", post)
        job = agent.ask("Cash flow?", date(2026, 11, 15), background=False)
        assert job["status"] == "done", job
        assert len(sent) == 3 and counted == [llm.PERSONAL_BUDGET_KEY] * 3

    def test_two_questions_at_once_at_most(self, monkeypatch):
        from apps.money import agent
        from core import access
        monkeypatch.setattr(agent, "_jobs", {
            str(i): {"person": access.viewer(), "status": "working", "created": 9e18} for i in range(2)})
        with pytest.raises(ValueError, match="Wait"):
            agent.ask("And now?", date(2026, 11, 15), call=lambda *a, **k: {"summary": "x"}, background=False)


def test_her_repeats_undo_reaches_only_a_stream_she_is_shown(client, conn, shopworld, as_partner):
    # The stream found at Joe Coffee reads the private purchase there too: it is off her Recurring.
    _stream_row(conn, shopworld["card"], shopworld["key"], "monthly", "2026-12-01", 12.0, "Joe Coffee")
    conn.execute("UPDATE recurring SET source = 'found'")
    conn.commit()
    sid = conn.execute("SELECT id FROM recurring WHERE merchant_key = ?", (shopworld["key"],)).fetchone()[0]
    row = conn.execute("SELECT * FROM recurring WHERE id = ?", (sid,)).fetchone()
    before = {f: row[f] for f in recurring.UNDO_FIELDS}
    before.update(last_amount=1.0, average=1.0)
    as_partner()
    r = client.post("/api/money/transactions/{}/repeats/undo".format(shopworld["plain"][0]),
                    json={"stream_id": sid, "created": False, "before": before})
    assert r.status_code == 404, r.text
    assert conn.execute("SELECT last_amount FROM recurring WHERE id = ?", (sid,)).fetchone()[0] == 12.0
