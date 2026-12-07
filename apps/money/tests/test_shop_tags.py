"""Tags on every purchase from a shop, later ones too (migration 028).

2026-11-09: "If I tag a shop, I want future purchases tagged the same." A
new purchase gets its shop's tags as it arrives, a shop merged into it too;
a tag taken off one purchase stays off across syncs; stopping the rule
leaves the tags already on purchases; a private shop's rule is never named
without Face ID.
"""

from __future__ import annotations

import pytest

from apps.money import merges, sorting, store, tags
from apps.money.tests.conftest import insert, plaid_tx
from apps.money.tests.test_shop_actions import _face, _row, card, client, shop  # noqa: F401 (fixtures)


def _tags(conn, tx_id):
    return [t["name"] for t in tags.of(conn, tx_id)]


def _tag_shop(client, conn, tx_id="b1", tag="work", future=True):
    key = _row(conn, tx_id)["merchant_key"]
    r = client.post("/api/money/shops/tag", json={"shop": key, "tag": tag, "future": future})
    assert r.status_code == 200, r.text
    return r.json()


def _arrives(conn, tx_id, **over):
    tx = plaid_tx("amex", 4.5, "2026-10-29", tx_id=tx_id, name="SQ *BLUE BOTTLE 04", **over)
    insert(conn, tx)
    return tx


class TestShopTags:
    def test_now_and_later(self, conn, client, shop):
        done = _tag_shop(client, conn)
        assert done["tagged"] == 3 and done["future"] is True
        assert _tags(conn, "b2") == ["work"]
        _arrives(conn, "b4")
        assert _tags(conn, "b4") == ["work"]
        # Another shop's purchase doesn't.
        assert _tags(conn, "wf") == []

    def test_now_only(self, conn, client, shop):
        _tag_shop(client, conn, future=False)
        _arrives(conn, "b4")
        assert _tags(conn, "b4") == []

    def test_a_shop_merged_into_it_gets_them(self, conn, client, shop):
        b, wf = _row(conn, "b1")["merchant_key"], _row(conn, "wf")["merchant_key"]
        merges.merge(conn, wf, b)
        conn.commit()
        _tag_shop(client, conn)
        assert _tags(conn, "wf") == ["work"]
        insert(conn, plaid_tx("amex", 30.0, "2026-10-30", merchant="Whole Foods", primary="FOOD_AND_DRINK",
                              detailed="FOOD_AND_DRINK_GROCERIES", tx_id="wf2"))
        assert _tags(conn, "wf2") == ["work"]

    def test_a_tag_taken_off_one_stays_off_across_syncs(self, conn, client, shop):
        _tag_shop(client, conn)
        tx = _arrives(conn, "b4")
        client.put("/api/money/transactions/b4/tags", json={"names": []})
        insert(conn, dict(tx, amount=4.75))           # the bank's correction: a modified purchase
        sorting.sort_new(conn, ["b4"], claude=False)
        assert _tags(conn, "b4") == []

    def test_a_posted_charge_carries_its_pending_charges_tags(self, conn, client, shop):
        _tag_shop(client, conn)
        _arrives(conn, "pend", pending=True)
        assert _tags(conn, "pend") == ["work"]
        client.put("/api/money/transactions/pend/tags", json={"names": ["trip"]})
        _arrives(conn, "posted", pending_id="pend")
        assert _tags(conn, "posted") == ["trip"]

    def test_stop_leaves_the_tags_and_undo_puts_the_rule_back(self, conn, client, shop):
        _tag_shop(client, conn)
        key = _row(conn, "b1")["merchant_key"]
        sheet = client.get("/api/money/shops/{}".format(key)).json()
        [rule] = sheet["auto_tags"]
        assert rule["name"] == "work"
        stopped = client.delete("/api/money/shop-tags/{}".format(rule["id"])).json()
        assert _tags(conn, "b1") == ["work"]
        _arrives(conn, "b4")
        assert _tags(conn, "b4") == []
        client.post("/api/money/transactions/batch/undo", json={"undo": stopped["undo"]})
        _arrives(conn, "b5")
        assert _tags(conn, "b5") == ["work"]

    def test_undo_of_tagging_takes_both_back(self, conn, client, shop):
        done = _tag_shop(client, conn)
        client.post("/api/money/transactions/batch/undo", json={"undo": done["undo"]})
        assert _tags(conn, "b1") == []
        _arrives(conn, "b4")
        assert _tags(conn, "b4") == []

    def test_never_a_private_shop(self, conn, client, shop):
        conn.execute("UPDATE transactions SET private=1, private_source='you' WHERE id='cat1'")
        conn.commit()
        key = _row(conn, "cat2")["merchant_key"]
        r = client.post("/api/money/shops/tag", json={"shop": key, "tag": "work"})
        assert r.status_code == 404 and "catbird" not in r.text.lower()

    def test_your_changes_names_a_private_shops_rule_only_behind_face_id(self, conn, client, shop):
        _tag_shop(client, conn, tx_id="cat2", tag="gift")
        _tag_shop(client, conn, tx_id="b1", tag="work")
        client.post("/api/money/private-shops", json={"transaction_id": "cat2", "label": "Gifts"})

        def part(headers=None):
            body = client.get("/api/money/changes", headers=headers or {})
            [notes] = [g for g in body.json()["groups"] if g["id"] == "notes"]
            return body.text, next(p for p in notes["parts"] if p["id"] == "shop_tags")

        text, locked = part()
        assert [i["title"] for i in locked["items"]] == ["Blue Bottle"] and locked["hidden"] == 1
        assert "catbird" not in text.lower()
        _, opened = part(_face(conn))
        assert {i["title"] for i in opened["items"]} == {"Blue Bottle", "Catbird"}

    def test_a_payees_new_key_keeps_its_rule(self, conn, client, shop):
        assert "shop_tags" in store._KEYED
