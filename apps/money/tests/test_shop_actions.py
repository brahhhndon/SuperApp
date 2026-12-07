"""Acting on a shop and on many purchases at once (2026-11-09).

The owner: "Let's add the functionality [to un-private a shop]. In fact,
let's do a review and make sure we have better functionality across all of
the tagging and rules. For example, if I want to search for everything from
a vendor and create a rule or rename or tag."

  * A shop kept private (the private list, a private rule) can stop being
    private, behind Face ID, with the choice to show the purchases private
    only because of it; those made private one at a time stay. With Undo.
  * A whole search, by its words in the body, can be acted on at once:
    category, rule, tag, rename, looked over, private. With Undo, and the
    preview never names a private shop.
  * Rules made, changed or stopped have Undo; a private rule's Stop keeps
    hiding its shop; each rule says how many purchases it covers.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import passkeys, sorting, store, tags
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

SECRETS = ("catbird", "logo.example/catbird", "catbird.example")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn), "amex", "credit", "credit card", name="Amex")


@pytest.fixture
def shop(conn, card):
    """Blue Bottle three times, one Whole Foods, and Catbird twice: one
    private by itself, one on its own."""
    ids = insert(conn,
                 plaid_tx(card, 5.0, "2026-10-01", tx_id="b1", name="SQ *BLUE BOTTLE 01"),
                 plaid_tx(card, 6.0, "2026-10-08", tx_id="b2", name="SQ *BLUE BOTTLE 02"),
                 plaid_tx(card, 7.0, "2026-10-15", tx_id="b3", name="SQ *BLUE BOTTLE 03"),
                 plaid_tx(card, 80.0, "2026-10-10", merchant="Whole Foods", primary="FOOD_AND_DRINK",
                          detailed="FOOD_AND_DRINK_GROCERIES", tx_id="wf"),
                 plaid_tx(card, 186.0, "2026-10-20", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                          detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="cat1"),
                 plaid_tx(card, 40.0, "2026-10-22", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                          detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="cat2"))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    return ids


def _face(conn):
    token = passkeys.grant(conn)["token"]
    conn.commit()
    return {passkeys.HEADER: token}


def _row(conn, tx_id):
    return store.transaction(conn, tx_id)


class TestStopKeepingPrivate:
    @pytest.fixture
    def kept(self, conn, client, shop):
        # cat1 made private on its own first ("Just this purchase"), then the
        # shop put on the list from cat2: cat2 is private because of the shop.
        conn.execute("UPDATE transactions SET private=1, private_label='Ring', private_source='you' WHERE id='cat1'")
        conn.commit()
        added = client.post("/api/money/private-shops", json={"transaction_id": "cat2", "label": "Gifts"}).json()
        assert added["made_private"] == 1 and added["undo"]
        assert _row(conn, "cat2")["private_source"] == "shop"
        return added

    def test_it_takes_face_id_and_names_nothing(self, conn, client, kept):
        key = _row(conn, "cat2")["merchant_key"]
        refused = client.post("/api/money/private-shops/stop", json={"merchant_key": key})
        assert refused.status_code == 423
        assert _row(conn, "cat2")["private"] == 1
        done = client.post("/api/money/private-shops/stop", json={"merchant_key": key}, headers=_face(conn))
        assert done.status_code == 200, done.text
        assert not any(s in done.text.lower() for s in SECRETS)
        body = done.json()
        assert body["made_ordinary"] == 1 and body["still_private"] == 1
        # The shop's purchase shows again; the one made private by itself stays.
        assert _row(conn, "cat2")["private"] == 0
        assert _row(conn, "cat1")["private"] == 1 and _row(conn, "cat1")["private_label"] == "Ring"
        assert conn.execute("SELECT COUNT(*) FROM private_shops").fetchone()[0] == 0
        # Its next purchase arrives ordinary.
        [new] = insert(conn, plaid_tx("amex", 22.0, "2026-10-29", merchant="Catbird", tx_id="cat3"))
        sorting.sort_new(conn, [new], claude=False)
        assert _row(conn, "cat3")["private"] == 0

    def test_undo_keeps_it_private_again(self, conn, client, kept):
        done = client.post("/api/money/private-shops/stop", json={"transaction_id": "cat2"},
                           headers=_face(conn)).json()
        # Hiding again shows nothing: no Face ID needed for this Undo.
        back = client.post("/api/money/transactions/batch/undo", json={"undo": done["undo"]})
        assert back.status_code == 200 and back.json()["restored"] == 1
        assert _row(conn, "cat2")["private"] == 1 and _row(conn, "cat2")["private_source"] == "shop"
        assert conn.execute("SELECT label FROM private_shops").fetchone()[0] == "Gifts"

    def test_its_purchases_can_stay_private(self, conn, client, kept):
        done = client.post("/api/money/private-shops/stop", json={"transaction_id": "cat2", "ordinary": False},
                           headers=_face(conn)).json()
        assert done["made_ordinary"] == 0
        assert _row(conn, "cat2")["private"] == 1
        assert conn.execute("SELECT COUNT(*) FROM private_shops").fetchone()[0] == 0

    def test_a_private_rule_too_keeping_its_category(self, conn, client, shop):
        key = _row(conn, "cat2")["merchant_key"]
        sorting.make_rule(conn, key, "gifts", label="Catbird", private=True, private_label="Gifts")
        conn.execute("UPDATE transactions SET private=1, private_label='Ring', private_source='you' WHERE id='cat1'")
        conn.commit()
        assert _row(conn, "cat2")["private_source"] == "rule"
        rules = client.get("/api/money/rules").json()["items"]
        rule_id = rules[0]["id"]
        assert rules[0]["merchant_key"] is None          # never the key of a private rule
        done = client.post("/api/money/private-shops/stop", json={"rule_id": rule_id}, headers=_face(conn)).json()
        assert done["made_ordinary"] == 1
        rule = conn.execute("SELECT private, category FROM rules WHERE id = ?", (rule_id,)).fetchone()
        assert tuple(rule) == (0, "gifts")
        assert _row(conn, "cat2")["private"] == 0 and _row(conn, "cat1")["private"] == 1
        client.post("/api/money/transactions/batch/undo", json={"undo": done["undo"]})
        assert conn.execute("SELECT private FROM rules WHERE id = ?", (rule_id,)).fetchone()[0] == 1
        assert _row(conn, "cat2")["private"] == 1

    def test_the_list_counts_both_kinds_and_names_them_behind_face_id(self, conn, client, kept):
        key = _row(conn, "wf")["merchant_key"]
        sorting.make_rule(conn, key, "groceries", label="Whole Foods", private=True, private_label="Food")
        conn.commit()
        locked = client.get("/api/money/private-shops")
        assert locked.json() == {"locked": True, "count": 2, "items": []}
        assert not any(s in locked.text.lower() for s in SECRETS)
        named = client.get("/api/money/private-shops", headers=_face(conn)).json()
        by = {i["shop"]: i for i in named["items"]}
        assert set(by) == {"Catbird", "Whole Foods"}
        assert by["Catbird"]["because"] == 1 and by["Catbird"]["count"] == 2 and by["Catbird"]["on_list"]
        assert by["Whole Foods"]["rule_id"] and not by["Whole Foods"]["on_list"]

    def test_only_a_shop_kept_private(self, conn, client, shop):
        refused = client.post("/api/money/private-shops/stop", json={"transaction_id": "b1"}, headers=_face(conn))
        assert refused.status_code == 404

    def test_undoing_the_private_list_takes_face_id(self, conn, client, kept):
        refused = client.post("/api/money/transactions/batch/undo", json={"undo": kept["undo"]})
        assert refused.status_code == 423
        back = client.post("/api/money/transactions/batch/undo", json={"undo": kept["undo"]}, headers=_face(conn))
        assert back.json()["restored"] == 1
        assert _row(conn, "cat2")["private"] == 0 and _row(conn, "cat1")["private"] == 1
        assert conn.execute("SELECT COUNT(*) FROM private_shops").fetchone()[0] == 0


class TestAllResults:
    """"All N results": the whole search, its words in the body."""

    def test_preview_counts_by_words_and_tells_what_it_may_do(self, conn, client, shop):
        tags.set_for(conn, "b1", ["work"])
        conn.commit()
        found = client.post("/api/money/transactions/batch/preview", json={"match": {"q": "blue bottle"}}).json()
        assert found["count"] == 3 and found["one_shop"] and found["open_shop"]
        assert found["tags"] == [{"id": 1, "name": "work", "count": 1}]
        assert found["new"] == 3

    def test_a_private_purchase_found_by_its_label_closes_the_shop(self, conn, client, shop):
        conn.execute("UPDATE transactions SET private=1, private_label='Gifts', private_source='you' WHERE id='cat1'")
        tags.set_for(conn, "cat1", ["catbird ring"])
        conn.commit()
        found = client.post("/api/money/transactions/batch/preview", json={"match": {"q": "gifts"}})
        body = found.json()
        assert body["count"] == 1 and body["private"] == 1 and body["open_shop"] is False
        assert body["tags"] == []           # a private purchase's own words stay on its sheet
        assert not any(s in found.text.lower() for s in SECRETS)

    def test_category_tag_and_looked_with_undo(self, conn, client, shop):
        match = {"q": "blue bottle"}
        moved = client.post("/api/money/transactions/batch",
                            json={"action": "category", "match": match, "category": "eating_out"}).json()
        assert moved["changed"] == 3
        assert {_row(conn, i)["category"] for i in ("b1", "b2", "b3")} == {"eating_out"}
        assert _row(conn, "wf")["category"] != "eating_out"
        client.post("/api/money/transactions/batch/undo", json={"undo": moved["undo"]})
        assert {_row(conn, i)["category"] for i in ("b1", "b2", "b3")} == {"coffee"}
        tagged = client.post("/api/money/transactions/batch", json={"action": "tag", "match": match, "tag": "work"})
        assert tagged.json()["tagged"] == 3
        looked = client.post("/api/money/transactions/batch", json={"action": "looked", "match": match}).json()
        assert looked["accepted"] == 3 and sorted(looked["ids"]) == ["b1", "b2", "b3"]
        assert all(_row(conn, i)["looked_at"] for i in ("b1", "b2", "b3"))

    def test_a_filter_alone_works_too(self, conn, client, shop):
        key = _row(conn, "b1")["merchant_key"]
        found = client.post("/api/money/transactions/batch/preview", json={"match": {"shop": key}}).json()
        assert found["count"] == 3

    def test_rename_the_shop_they_share_with_undo(self, conn, client, shop):
        done = client.post("/api/money/transactions/batch",
                           json={"action": "rename", "match": {"q": "blue bottle"}, "name": "Blue Bottle Coffee"})
        assert done.status_code == 200, done.text
        undo = done.json()["undo"]
        assert _row(conn, "b2")["shown_name"] == "Blue Bottle Coffee"
        client.post("/api/money/transactions/{}/name/undo".format(undo["transaction_id"]), json=undo["before"])
        assert _row(conn, "b2")["shown_name"] == "Blue Bottle"

    def test_rename_and_rule_need_one_shop(self, conn, client, shop):
        mixed = client.post("/api/money/transactions/batch",
                            json={"action": "rename", "ids": ["b1", "wf"], "name": "Something"})
        assert mixed.status_code == 400

    def test_every_purchase_from_the_shop_private_with_face_id(self, conn, client, shop):
        body = {"action": "private", "every": True, "match": {"q": "catbird"}, "label": "Gifts"}
        assert client.post("/api/money/transactions/batch", json=body).status_code == 423
        done = client.post("/api/money/transactions/batch", json=body, headers=_face(conn))
        assert done.status_code == 200 and done.json()["made_private"] == 2
        assert not any(s in done.text.lower() for s in SECRETS)
        assert conn.execute("SELECT label FROM private_shops").fetchone()[0] == "Gifts"

    def test_nothing_matches(self, conn, client, shop):
        nothing = client.post("/api/money/transactions/batch/preview", json={"match": {"q": "zzzz"}})
        assert nothing.status_code == 400


class TestRulesWithUndo:
    def test_a_new_rule_and_its_undo(self, conn, client, shop):
        made = client.post("/api/money/rules", json={"transaction_id": "b1", "category": "eating_out"}).json()
        assert made["changed"] == 3 and made["undo"]
        rules = client.get("/api/money/rules").json()["items"]
        assert rules[0]["covers"] == 3
        back = client.post("/api/money/transactions/batch/undo", json={"undo": made["undo"]}).json()
        assert back["restored"] == 3
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0
        assert {_row(conn, i)["category"] for i in ("b1", "b2", "b3")} == {"coffee"}

    def test_undo_leaves_one_you_changed_since(self, conn, client, shop):
        made = client.post("/api/money/rules", json={"transaction_id": "b1", "category": "eating_out"}).json()
        client.patch("/api/money/transactions/b2", json={"category": "shopping"})
        client.post("/api/money/transactions/batch/undo", json={"undo": made["undo"]})
        assert _row(conn, "b2")["category"] == "shopping" and _row(conn, "b1")["category"] == "coffee"

    def test_a_changed_rule_and_its_undo(self, conn, client, shop):
        made = client.post("/api/money/rules", json={"transaction_id": "b1", "category": "eating_out"}).json()
        changed = client.patch("/api/money/rules/{}".format(made["id"]), json={"category": "shopping"}).json()
        assert changed["changed"] == 3
        client.post("/api/money/transactions/batch/undo", json={"undo": changed["undo"]})
        assert conn.execute("SELECT category FROM rules").fetchone()[0] == "eating_out"
        assert {_row(conn, i)["category"] for i in ("b1", "b2", "b3")} == {"eating_out"}

    def test_stop_and_undo_put_the_same_rule_back(self, conn, client, shop):
        made = client.post("/api/money/rules", json={"transaction_id": "b1", "category": "eating_out"}).json()
        stopped = client.delete("/api/money/rules/{}".format(made["id"])).json()
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0
        # Purchases it sorted stay where they are.
        assert _row(conn, "b1")["category"] == "eating_out"
        client.post("/api/money/transactions/batch/undo", json={"undo": stopped["undo"]})
        assert conn.execute("SELECT id, category FROM rules").fetchone()[:] == (made["id"], "eating_out")

    def test_stopping_a_private_rule_keeps_its_shop_private(self, conn, client, shop):
        key = _row(conn, "cat1")["merchant_key"]
        sorting.make_rule(conn, key, "gifts", label="Catbird", private=True, private_label="Gifts")
        conn.commit()
        rule_id = conn.execute("SELECT id FROM rules").fetchone()[0]
        client.delete("/api/money/rules/{}".format(rule_id))
        assert tuple(conn.execute("SELECT private, category FROM rules").fetchone()) == (1, None)
        [new] = insert(conn, plaid_tx("amex", 22.0, "2026-10-29", merchant="Catbird", tx_id="cat3"))
        sorting.sort_new(conn, [new], claude=False)
        assert _row(conn, "cat3")["private"] == 1

    def test_names_containing_from_search_words_with_undo(self, conn, client, shop):
        preview = client.post("/api/money/name-rules/preview", json={"pattern": "BLUE BOTTLE", "category": "eating_out"})
        assert preview.json()["matches"] == 3 and preview.json()["would_change"] == 3
        made = client.post("/api/money/name-rules", json={"pattern": "BLUE BOTTLE", "category": "eating_out"}).json()
        assert made["changed"] == 3
        assert client.get("/api/money/rules").json()["names"][0]["covers"] == 3
        client.post("/api/money/transactions/batch/undo", json={"undo": made["undo"]})
        assert conn.execute("SELECT COUNT(*) FROM name_rules").fetchone()[0] == 0
        assert {_row(conn, i)["category"] for i in ("b1", "b2", "b3")} == {"coffee"}
        again = client.post("/api/money/name-rules", json={"pattern": "BLUE BOTTLE", "category": "eating_out"}).json()
        stopped = client.delete("/api/money/name-rules/{}".format(again["id"])).json()
        client.post("/api/money/transactions/batch/undo", json={"undo": stopped["undo"]})
        assert conn.execute("SELECT pattern FROM name_rules").fetchone()[0] == "BLUE BOTTLE"


class TestShopSheet:
    def test_it_has_its_rule_tags_and_recurring(self, conn, client, shop):
        key = _row(conn, "b1")["merchant_key"]
        client.post("/api/money/rules", json={"transaction_id": "b1", "category": "eating_out"})
        tags.set_for(conn, "b2", ["work"])
        conn.commit()
        sheet = client.get("/api/money/shops/{}".format(key)).json()
        assert sheet["rule"]["category"] == "eating_out" and sheet["rule"]["covers"] == 3 and sheet["rule"]["id"]
        assert sheet["tags"] == [{"id": 1, "name": "work", "count": 1}]
        assert sheet["streams"] == [] and sheet["new"] == 3


class TestFaceIdDevices:
    def test_begin_says_which_devices_have_it(self, conn, client):
        conn.execute("INSERT INTO passkeys (id, public_key, sign_count, name, rp_id, created_at) "
                     "VALUES ('k1', x'00', 0, 'Mac', 'money.example', '2026-11-03T10:00:00Z')")
        conn.commit()
        ready = client.post("/api/money/face-id/begin", json={}, headers={"Origin": "https://money.example"}).json()
        assert ready["mode"] == "unlock"
        assert ready["devices"] == [{"name": "Mac", "created_at": "2026-11-03T10:00:00Z", "backed_up": 0}]


class TestReviewFixes:
    """The code review of PR #168 (2026-11-09): each fails without its fix."""

    def test_undoing_a_rule_never_unhides_its_shop(self, conn, client, shop):
        made = client.post("/api/money/rules", json={"transaction_id": "cat1", "category": "gifts",
                                                     "private": True, "private_label": "Gifts"}).json()
        assert _row(conn, "cat1")["private"] == 1
        assert client.post("/api/money/transactions/batch/undo", json={"undo": made["undo"]}).status_code == 200
        assert tuple(conn.execute("SELECT private, private_label FROM rules").fetchone()) == (1, "Gifts")
        assert client.get("/api/money/private-shops").json()["count"] == 1
        [new] = insert(conn, plaid_tx("amex", 22.0, "2026-10-29", merchant="Catbird", tx_id="cat3"))
        sorting.sort_new(conn, [new], claude=False)
        assert _row(conn, "cat3")["private"] == 1
        # And it can still be stopped, behind Face ID.
        assert client.post("/api/money/private-shops/stop", json={"transaction_id": "cat1"},
                           headers=_face(conn)).status_code == 200

    def test_undoing_an_earlier_rule_keeps_a_later_privacy(self, conn, client, shop):
        first = client.post("/api/money/rules", json={"transaction_id": "cat1", "category": "gifts"}).json()
        client.post("/api/money/rules", json={"transaction_id": "cat1", "private": True, "private_label": "Gifts"})
        client.post("/api/money/transactions/batch/undo", json={"undo": first["undo"]})
        assert conn.execute("SELECT private FROM rules").fetchone()[0] == 1

    def test_a_rule_turned_ordinary_takes_face_id(self, conn, client, shop):
        key = _row(conn, "cat1")["merchant_key"]
        sorting.make_rule(conn, key, "gifts", label="Catbird", private=True, private_label="Gifts")
        conn.commit()
        body = {"transaction_id": "cat1", "category": "gifts", "private": False}
        assert client.post("/api/money/rules", json=body).status_code == 423
        assert conn.execute("SELECT private FROM rules").fetchone()[0] == 1
        assert client.post("/api/money/rules", json=body, headers=_face(conn)).status_code == 200
        assert conn.execute("SELECT private FROM rules").fetchone()[0] == 0

    def test_undoing_the_list_shows_a_purchase_synced_meanwhile(self, conn, client, shop):
        added = client.post("/api/money/private-shops", json={"transaction_id": "cat2", "label": "Gifts"}).json()
        [new] = insert(conn, plaid_tx("amex", 22.0, "2026-10-29", merchant="Catbird", tx_id="cat3"))
        sorting.sort_new(conn, [new], claude=False)
        conn.commit()
        assert _row(conn, "cat3")["private_source"] == "shop"
        client.post("/api/money/transactions/batch/undo", json={"undo": added["undo"]}, headers=_face(conn))
        assert _row(conn, "cat3")["private"] == 0 and _row(conn, "cat3")["private_source"] == ""

    def test_stop_keeping_them_private_leaves_none_private_by_the_shop(self, conn, client, shop):
        client.post("/api/money/private-shops", json={"transaction_id": "cat2", "label": "Gifts"})
        assert client.get("/api/money/transactions/cat2/shop-private").json() == {"kept": True}
        done = client.post("/api/money/private-shops/stop", json={"transaction_id": "cat2", "ordinary": False},
                           headers=_face(conn)).json()
        assert _row(conn, "cat2")["private"] == 1 and _row(conn, "cat2")["private_source"] == "you"
        assert client.get("/api/money/transactions/cat2/shop-private").json() == {"kept": False}
        client.post("/api/money/transactions/batch/undo", json={"undo": done["undo"]})
        assert _row(conn, "cat2")["private_source"] == "shop"

    def test_a_merged_shop_is_one_shop(self, conn, client, shop):
        from apps.money import merges
        b, wf = _row(conn, "b1")["merchant_key"], _row(conn, "wf")["merchant_key"]
        merges.merge(conn, wf, b)
        conn.commit()
        found = client.post("/api/money/transactions/batch/preview", json={"match": {"shop": b}}).json()
        assert found["count"] == 4 and found["one_shop"] and found["open_shop"] and found["shops"] == 1
        done = client.post("/api/money/transactions/batch", json={"action": "private", "every": True,
                                                                  "match": {"shop": b}, "label": "X"},
                           headers=_face(conn))
        assert done.status_code == 200, done.text
        assert {r[0] for r in conn.execute("SELECT merchant_key FROM private_shops")} == {b, wf}
        assert _row(conn, "wf")["private"] == 1
        stopped = client.post("/api/money/private-shops/stop", json={"merchant_key": b}, headers=_face(conn)).json()
        assert stopped["made_ordinary"] == 4
        assert conn.execute("SELECT COUNT(*) FROM private_shops").fetchone()[0] == 0

    def test_a_shop_rules_undo_leaves_what_a_later_rule_moved(self, conn, client, shop):
        made = client.post("/api/money/rules", json={"transaction_id": "b1", "category": "eating_out"}).json()
        client.post("/api/money/name-rules", json={"pattern": "BLUE BOTTLE 01", "category": "shopping"})
        # The words rule moves nothing a shop's rule sorts, so file b1 as it would have.
        conn.execute("UPDATE transactions SET category='shopping', category_reason=? WHERE id='b1'",
                     (sorting._name_reason("BLUE BOTTLE 01"),))
        conn.commit()
        client.post("/api/money/transactions/batch/undo", json={"undo": made["undo"]})
        assert _row(conn, "b1")["category"] == "shopping"
        assert _row(conn, "b2")["category"] == "coffee"

    def test_stop_and_its_undo_reach_every_purchase_past_5000(self, conn, client, shop):
        client.post("/api/money/private-shops", json={"transaction_id": "cat2", "label": "Gifts"})
        cols = [r[1] for r in conn.execute("PRAGMA table_info(transactions)")]
        rest = [c for c in cols if c not in ("id", "pending_transaction_id")]
        conn.executemany("INSERT INTO transactions (id, {0}) SELECT ?, {0} FROM transactions WHERE id = 'cat2'".format(
            ", ".join(rest)), [("x{}".format(i),) for i in range(5001)])
        conn.commit()
        done = client.post("/api/money/private-shops/stop", json={"transaction_id": "cat2"}, headers=_face(conn)).json()
        assert done["made_ordinary"] == 5003          # cat1, cat2 and the 5,001 more
        key = _row(conn, "cat2")["merchant_key"]
        assert conn.execute("SELECT COUNT(*) FROM transactions WHERE merchant_key = ? AND private_source = 'shop'",
                            (key,)).fetchone()[0] == 0
        back = client.post("/api/money/transactions/batch/undo", json={"undo": done["undo"]}).json()
        assert back["restored"] == 5003

    def test_looked_over_is_spending_and_refunds_only(self, conn, client, shop):
        conn.execute("UPDATE transactions SET kind = 'transfer' WHERE id = 'wf'")
        conn.commit()
        done = client.post("/api/money/transactions/batch", json={"action": "looked", "ids": ["wf", "b1"]}).json()
        assert done["accepted"] == 1 and done["ids"] == ["b1"]
        assert _row(conn, "wf")["looked_at"] is None

    def test_a_private_rules_count_is_behind_face_id(self, conn, client, shop):
        client.post("/api/money/rules", json={"transaction_id": "b1", "category": "eating_out"})
        key = _row(conn, "cat1")["merchant_key"]
        sorting.make_rule(conn, key, "gifts", label="Catbird", private=True, private_label="Gifts")
        conn.commit()
        locked = {r["label"]: r["covers"] for r in client.get("/api/money/rules").json()["items"]}
        assert locked["Gifts"] is None and locked["Blue Bottle"] == 3
        opened = {r["label"]: r["covers"] for r in
                  client.get("/api/money/rules", headers=_face(conn)).json()["items"]}
        assert opened["Gifts"] == 2
