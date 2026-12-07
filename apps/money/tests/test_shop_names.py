"""Renamed shops (roadmap X5, migration 018; 2026-11-07: "I'd like
the option to overwrite the name of a vendor (and save for future
purchases)").

A shop's name reaches every purchase from it, past and future, and every
screen that names it (Activity, a purchase, Top shops, a shop's sheet, a
category's purchases, Recurring, the month's review, Needs you, the CSV), and
search finds it by either name. A name for one purchase wins over the
shop's. A private purchase's label wins over both, a private purchase can't
be renamed, and Claude reads only the bank's words.
"""

from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, names, recurring, signals, sorting, store, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

GROCER = dict(merchant="TRADER JOE S #552 QPS", entity="ent-tj552", primary="FOOD_AND_DRINK",
              detailed="FOOD_AND_DRINK_GROCERIES")
NICE = "Trader Joe's"


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")


@pytest.fixture
def tj(conn, card):
    """Four months of Trader Joe's on the 3rd, the same amount (a stream),
    and a coffee elsewhere."""
    ids = insert(conn, *[plaid_tx(card, 42.0, "2026-{:02d}-03".format(m), tx_id="tj{}".format(m), **GROCER)
                         for m in (7, 8, 9, 10)])
    ids += insert(conn, plaid_tx(card, 5.5, "2026-10-04", merchant="Blue Bottle", tx_id="coffee"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET category = 'groceries' WHERE id LIKE 'tj%'")
    recurring.detect(conn, date(2026, 10, 31))
    conn.commit()
    return ids


def _rename(client, tx, name, scope="shop", status=200):
    r = client.post("/api/money/transactions/{}/name".format(tx), json={"name": name, "scope": scope})
    assert r.status_code == status, r.text
    return r.json()


def _activity(client, **params):
    return {t["id"]: t for t in client.get("/api/money/activity", params=params).json()["items"]}


def _search(client, q):
    return [t["id"] for t in client.post("/api/money/search", json={"q": q}).json()["items"]]


class TestEveryPurchaseFromTheShop:
    def test_it_shows_everywhere_a_shop_is_named(self, client, conn, tj):
        answer = _rename(client, "tj10", NICE)
        tx = answer["transaction"]
        # The bank's words stay, beside the name it shows by.
        assert tx["shown_name"] == NICE and tx["shop_rename"] == NICE
        assert tx["merchant_name"] == "TRADER JOE S #552 QPS" and tx["own_name"] == ""
        rows = _activity(client)
        assert {rows["tj{}".format(m)]["shown_name"] for m in (7, 8, 9, 10)} == {NICE}
        assert rows["coffee"]["shown_name"] == "Blue Bottle" and rows["coffee"]["shop_rename"] is None
        assert client.get("/api/money/transactions/tj7").json()["shown_name"] == NICE

        shops = client.get("/api/money/spending/shops", params={"month": "2026-10", "today": "2026-10-31"}).json()
        assert NICE in [s["name"] for s in shops["items"]]
        key = store.transaction(conn, "tj10")["merchant_key"]
        sheet = client.get("/api/money/shops/{}".format(key), params={"month": "2026-10"}).json()
        assert sheet["name"] == NICE and sheet["bank_name"] == "TRADER JOE S #552 QPS"
        # Its sheet can take the name back by its id (roadmap X2's Rename on a shop).
        named = conn.execute("SELECT id FROM shop_names WHERE merchant_key = ?", (key,)).fetchone()[0]
        assert sheet["name_id"] == named
        assert client.get("/api/money/shops/{}".format(store.transaction(conn, "coffee")["merchant_key"]),
                          params={"month": "2026-10"}).json()["name_id"] is None
        bought = client.get("/api/money/spending/category/purchases",
                            params={"category": "groceries", "month": "2026-10"}).json()["items"]
        assert [i["name"] for i in bought] == [NICE]

    def test_recurring_takes_it_and_keeps_it_through_the_detector(self, client, conn, tj):
        stream = [s for s in client.get("/api/money/recurring").json()["items"] if s["merchant_key"].startswith("e:")]
        assert stream and stream[0]["name"] == "TRADER JOE S #552 QPS"
        _rename(client, "tj10", NICE)
        assert [s["name"] for s in client.get("/api/money/recurring").json()["items"]] == [NICE]
        recurring.detect(conn, date(2026, 10, 31))
        conn.commit()
        assert [s["name"] for s in client.get("/api/money/recurring").json()["items"]] == [NICE]
        cal = client.get("/api/money/recurring/calendar", params={"month": "2026-10", "today": "2026-10-31"}).json()
        assert NICE in [i["name"] for i in cal["items"]]

    def test_a_purchase_still_to_come_arrives_named(self, client, conn, card, tj):
        _rename(client, "tj10", NICE)
        insert(conn, plaid_tx(card, 38.0, "2026-11-03", tx_id="tj11", **GROCER))
        assert _activity(client)["tj11"]["shown_name"] == NICE
        # Pending to posted keeps it too.
        insert(conn, plaid_tx(card, 12.0, "2026-11-05", tx_id="p1", pending=True, **GROCER))
        _rename(client, "p1", "Snacks", scope="this")
        insert(conn, plaid_tx(card, 12.0, "2026-11-06", tx_id="p1-posted", pending_id="p1", **GROCER))
        assert store.transaction(conn, "p1-posted")["shown_name"] == "Snacks"

    def test_the_month_review_needs_you_and_the_csv_use_it(self, client, conn, card, tj):
        _rename(client, "tj10", NICE)
        review = client.get("/api/money/month-review", params={"month": "2026-10", "today": "2026-11-02"}).json()
        assert NICE in [b["name"] for b in review["biggest"]]
        insert(conn, plaid_tx(card, 420.0, "2026-11-05", tx_id="big", **GROCER))
        titles = [i["title"] for i in signals.items(conn, date(2026, 11, 6))]
        assert "{}: $420.00".format(NICE) in titles
        csv = client.post("/api/money/activity/export", json={}).json()["csv"]
        assert NICE in csv

    def test_its_rule_is_listed_by_the_name(self, client, conn, tj):
        client.post("/api/money/rules", json={"transaction_id": "tj10", "category": "groceries"})
        _rename(client, "tj10", NICE)
        assert NICE in [r["label"] for r in client.get("/api/money/rules").json()["items"]]


class TestThisPurchaseOnly:
    def test_only_this_one_and_it_wins_over_the_shops(self, client, conn, tj):
        _rename(client, "tj10", NICE)
        tx = _rename(client, "tj9", "Trader Joe's, party food", scope="this")["transaction"]
        assert tx["shown_name"] == "Trader Joe's, party food" and tx["own_name"] == "Trader Joe's, party food"
        rows = _activity(client)
        assert rows["tj9"]["shown_name"] == "Trader Joe's, party food"
        assert rows["tj8"]["shown_name"] == NICE
        # A shop's list still names the shop, not this purchase.
        assert [s["name"] for s in client.get("/api/money/recurring").json()["items"]] == [NICE]
        # An empty name takes it back.
        assert _rename(client, "tj9", "", scope="this")["transaction"]["shown_name"] == NICE

    def test_renaming_the_shop_from_it_drops_its_own(self, client, conn, tj):
        _rename(client, "tj9", "Party food", scope="this")
        _rename(client, "tj9", NICE)
        assert store.transaction(conn, "tj9")["shown_name"] == NICE

    def test_a_purchase_with_no_shop_can_only_be_renamed_itself(self, client, conn, card):
        insert(conn, plaid_tx(card, 9.0, "2026-10-09", merchant=None, name="", tx_id="blank"))
        conn.execute("UPDATE transactions SET merchant_key = '' WHERE id = 'blank'")
        conn.commit()
        _rename(client, "blank", "Parking", status=400)
        assert _rename(client, "blank", "Parking", scope="this")["transaction"]["shown_name"] == "Parking"


class TestSearch:
    def test_it_finds_either_name(self, client, tj):
        _rename(client, "tj10", NICE)
        _rename(client, "tj9", "Party food", scope="this")
        # Every purchase from the shop, the one with a name of its own too.
        assert set(_search(client, "Trader Joe's")) == {"tj7", "tj8", "tj9", "tj10"}
        assert set(_search(client, "JOE S #552")) == {"tj7", "tj8", "tj9", "tj10"}
        assert _search(client, "Party") == ["tj9"]


class TestPrivacyWins:
    def test_a_private_purchase_shows_its_label_never_a_name(self, client, conn, tj):
        _rename(client, "tj9", "Party food", scope="this")
        _rename(client, "tj10", NICE)
        conn.execute("UPDATE transactions SET private = 1, private_label = 'Surprise', private_source = 'you' "
                     "WHERE id = 'tj9'")
        conn.commit()
        body = client.get("/api/money/transactions/tj9").json()
        assert body["name"] == body["shown_name"] == "Surprise"
        assert body["own_name"] is None and body["shop_rename"] is None
        said = json.dumps(_activity(client)["tj9"])
        assert "Party" not in said and "Trader" not in said and "TRADER" not in said
        assert _search(client, "Party") == []
        # Not renamed while private, by either door.
        _rename(client, "tj9", "Gift", scope="this", status=400)
        _rename(client, "tj9", "Gift", status=400)

    def test_a_shop_with_one_private_purchase_is_renamed_on_its_ordinary_ones(self, client, conn, tj):
        # 2026-11-08: one private purchase used to lock the whole shop's name.
        conn.execute("UPDATE transactions SET private = 1, private_label = 'Surprise' WHERE id = 'tj7'")
        conn.commit()
        assert _rename(client, "tj8", NICE)["transaction"]["shown_name"] == NICE
        assert store.transaction(conn, "tj10")["shown_name"] == NICE
        # The private one keeps its label, and nothing about it says the new name.
        body = client.get("/api/money/transactions/tj7").json()
        assert body["name"] == body["shown_name"] == "Surprise" and body["shop_rename"] is None
        assert NICE not in json.dumps(_activity(client)["tj7"])
        # Settings lists it, counting only the ordinary purchases.
        listed = client.get("/api/money/shop-names").json()
        assert [(i["name"], i["count"]) for i in listed["items"]] == [(NICE, 3)]
        assert listed["hidden"] == 0
        # Once every purchase is private, nothing ordinary names it: gone from Settings.
        conn.execute("UPDATE transactions SET private = 1, private_label = 'Surprise' WHERE merchant_key = "
                     "(SELECT merchant_key FROM transactions WHERE id = 'tj7')")
        conn.commit()
        assert client.get("/api/money/shop-names").json() == {"items": [], "hidden": 1}
        name_id = conn.execute("SELECT id FROM shop_names").fetchone()[0]
        assert client.patch("/api/money/shop-names/{}".format(name_id), json={"name": "x"}).status_code == 404

    def test_a_shop_whose_purchases_were_all_removed_is_not_called_private(self, client, conn, tj):
        """Removed by the bank, not kept private: Settings mustn't say "1 more
        is at a shop kept private" for it (review, Nov 8)."""
        _rename(client, "tj10", NICE)
        conn.execute("UPDATE transactions SET removed = 1 WHERE merchant_key = "
                     "(SELECT merchant_key FROM transactions WHERE id = 'tj10')")
        conn.commit()
        assert client.get("/api/money/shop-names").json() == {"items": [], "hidden": 0}
        # Some private and the rest removed: private, so counted.
        conn.execute("UPDATE transactions SET removed = 0, private = 1, private_label = 'Surprise' WHERE id = 'tj7'")
        conn.commit()
        assert client.get("/api/money/shop-names").json() == {"items": [], "hidden": 1}

    def test_a_shop_kept_private_is_not_renamed_or_listed(self, client, conn, tj):
        _rename(client, "tj10", NICE)
        assert [i["name"] for i in client.get("/api/money/shop-names").json()["items"]] == [NICE]
        conn.execute("INSERT INTO private_shops (merchant_key, label) SELECT merchant_key, 'Surprise' "
                     "FROM transactions WHERE id = 'tj10'")
        conn.commit()
        listed = client.get("/api/money/shop-names").json()
        assert listed == {"items": [], "hidden": 1}
        _rename(client, "tj8", "TJ", status=400)
        # Recurring folds it away by name; Settings can't reach it by id.
        assert all(s["name"] != NICE for s in client.get("/api/money/recurring").json()["items"])
        name_id = conn.execute("SELECT id FROM shop_names").fetchone()[0]
        assert client.patch("/api/money/shop-names/{}".format(name_id), json={"name": "x"}).status_code == 404
        assert client.delete("/api/money/shop-names/{}".format(name_id)).status_code == 404

    def test_needs_you_still_never_names_a_payee(self, conn, client):
        chk = add_account(conn, add_login(conn, "Coastal"), "chk", current=5000, name="Checking")
        insert(conn, plaid_tx(chk, 900.0, "2026-11-06", merchant=None, name="Zelle payment to Jordan Lee",
                              tx_id="z1"))
        _rename(client, "z1", "Jordan, rent")
        got = signals.items(conn, date(2026, 11, 7))
        said = json.dumps(got)
        assert "Jordan" not in said
        assert "A payment on Checking: $900.00" in {i["title"] for i in got}


class TestClaudeReadsTheBanksWords:
    def test_sorting_and_ask_money_never_see_a_name_you_gave(self, client, conn, card, tj):
        _rename(client, "tj10", "Jordan's favorite shop")
        rows = [store.transaction(conn, "tj10")]
        assert "Jordan" not in sorting.prompt_for(conn, rows)
        assert "TRADER JOE S" in sorting.prompt_for(conn, rows)
        streams = agent.recurring_for_claude(conn)
        assert [s["name"] for s in streams] == ["TRADER JOE S #552 QPS"]
        bought = agent.t_purchases(conn, {"start": "2026-07-01", "end": "2026-10-31"}, date(2026, 10, 31))
        assert "Jordan" not in json.dumps(bought)


class TestUndoAndSettings:
    def test_undo_puts_back_both_names(self, client, conn, tj):
        _rename(client, "tj10", "TJ's")
        _rename(client, "tj9", "Party food", scope="this")
        answer = _rename(client, "tj9", NICE)
        assert answer["undo"] == {"own_name": "Party food", "shop_name": "TJ's"}
        r = client.post("/api/money/transactions/tj9/name/undo", json=answer["undo"])
        assert r.status_code == 200 and r.json()["transaction"]["shown_name"] == "Party food"
        assert store.transaction(conn, "tj10")["shown_name"] == "TJ's"
        assert [s["name"] for s in client.get("/api/money/recurring").json()["items"]] == ["TJ's"]
        # The first rename's undo: no name of the shop's at all.
        first = _rename(client, "tj8", "Joe's")["undo"]
        client.post("/api/money/transactions/tj8/name/undo", json={"own_name": "", "shop_name": None})
        assert first["shop_name"] == "TJ's"
        assert store.transaction(conn, "tj8")["shown_name"] == "TRADER JOE S #552 QPS"
        assert client.post("/api/money/transactions/tj8/name/undo", json={"own_name": 5}).status_code == 400

    def test_settings_lists_edits_removes_and_undoes(self, client, conn, tj):
        _rename(client, "tj10", NICE)
        [item] = client.get("/api/money/shop-names").json()["items"]
        assert item["name"] == NICE and item["bank_name"] == "TRADER JOE S #552 QPS" and item["count"] == 4
        edited = client.patch("/api/money/shop-names/{}".format(item["id"]), json={"name": "TJ's"}).json()
        assert edited["undo"]["name"] == NICE
        assert _activity(client)["tj7"]["shown_name"] == "TJ's"
        assert client.patch("/api/money/shop-names/{}".format(item["id"]), json={"name": "  "}).status_code == 400

        removed = client.delete("/api/money/shop-names/{}".format(item["id"])).json()
        assert client.get("/api/money/shop-names").json() == {"items": [], "hidden": 0}
        assert _activity(client)["tj7"]["shown_name"] == "TRADER JOE S #552 QPS"
        # Remove takes the recurring name back to the bank's too.
        assert [s["name"] for s in client.get("/api/money/recurring").json()["items"]] == ["TRADER JOE S #552 QPS"]

        back = client.post("/api/money/shop-names", json=removed["undo"])
        assert back.status_code == 200
        assert _activity(client)["tj7"]["shown_name"] == "TJ's"
        # Only a shop that has an ordinary purchase here.
        assert client.post("/api/money/shop-names", json={"merchant_key": "n:nowhere", "name": "x"}).status_code == 404

    def test_the_banks_own_name_takes_the_name_back(self, client, conn, tj):
        _rename(client, "tj10", NICE)
        _rename(client, "tj10", "TRADER JOE S #552 QPS")
        assert client.get("/api/money/shop-names").json()["items"] == []

    def test_a_long_name_is_cut_and_spaces_collapse(self):
        assert names.clean("  Trader \n Joe's  ") == "Trader Joe's"
        assert len(names.clean("x" * 200)) == names.MOST

    def test_a_payee_keyed_again_keeps_its_name(self, conn):
        """store.rekey_p2p moves what was said about an old key to the new
        one: a shop's name follows like its rule."""
        conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES ('n:old', 'Rent')")
        store._carry_keys(conn, {"n:old": {"p:zelle:jordan lee"}})
        assert store.shop_rename(conn, "p:zelle:jordan lee") == "Rent"


def test_views_name_columns_agree_with_privacy(conn, card):
    """Every name column a transaction carries is blanked for a private one."""
    from apps.money import privacy

    insert(conn, plaid_tx(card, 5.0, "2026-10-01", tx_id="one"))
    row = conn.execute(views.TX_SELECT + "WHERE t.id = 'one'").fetchone()
    for column in ("shown_name", "shop_rename", "own_name"):
        assert column in row.keys() and column in privacy.REVEALING
