"""Re-saving "Amazon is Shopping" must not take the grocery deliveries back (second review, M1):
delivery-first sorting covers new purchases, and the same predicate covers a rule applied to past ones."""

from __future__ import annotations

import pytest

from apps.money import batch, shops, sorting
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Card")


def _amazon(card, amount, day, name, mcc, tx_id=None):
    tx = plaid_tx(card, amount, day, merchant="Amazon", primary="GENERAL_MERCHANDISE",
                  detailed="GENERAL_MERCHANDISE_ONLINE_MARKETPLACES", name=name, tx_id=tx_id)
    tx["merchant_category_code"] = mcc
    return tx


@pytest.fixture
def world(conn, card):
    """Amazon: two retail rows, three deliveries and two tips, sorted as the live data is
    (deliveries and tips in Groceries by the bank, retail in Shopping)."""
    ids = insert(conn,
                 _amazon(card, 22.52, "2026-10-22", "Amazon.com*RETAIL01", "5942"),
                 _amazon(card, 48.98, "2026-10-20", "AMAZON MKTPL*SELLER01", "5942"),
                 _amazon(card, 128.66, "2026-11-05", "Amazon.com*DELIVER01", "5411"),
                 _amazon(card, 84.46, "2026-10-20", "Amazon.com*DELIVER02", "5411"),
                 _amazon(card, 60.55, "2026-07-09", "Amazon.com*DELIVER03", "5411"),
                 _amazon(card, 7.0, "2026-11-06", "Amazon Tips*TIP00001", "5999"),
                 _amazon(card, 7.0, "2026-10-21", "Amazon Tips*TIP00002", "5999"))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM transactions")}
    key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (ids[0],)).fetchone()[0]
    return {"ids": ids, "names": names, "key": key,
            "retail": ids[:2], "deliveries": ids[2:5], "tips": ids[5:]}


def _cats(conn, ids):
    return {r["id"]: r["category"] for r in conn.execute(
        "SELECT id, category FROM transactions WHERE id IN ({})".format(",".join("?" * len(ids))), ids)}


def test_the_world_starts_as_the_live_data_is(conn, world):
    assert set(_cats(conn, world["retail"]).values()) == {"shopping"}
    assert set(_cats(conn, world["deliveries"] + world["tips"]).values()) == {"groceries"}


class TestMakeRule:
    def test_applying_amazon_is_shopping_to_the_past_moves_retail_and_leaves_deliveries_and_tips(self, conn, world):
        moved = sorting.make_rule(conn, world["key"], "shopping", label="Amazon", apply_to_past=True)
        assert moved == 2                      # the two retail rows are stamped as the rule's; no food moves
        assert set(_cats(conn, world["retail"]).values()) == {"shopping"}
        assert set(_cats(conn, world["deliveries"] + world["tips"]).values()) == {"groceries"}

    def test_a_rule_to_another_category_still_moves_the_retail_rows_but_not_deliveries(self, conn, world):
        moved = sorting.make_rule(conn, world["key"], "gifts", label="Amazon", apply_to_past=True)
        assert moved == 2
        assert set(_cats(conn, world["retail"]).values()) == {"gifts"}
        assert set(_cats(conn, world["deliveries"] + world["tips"]).values()) == {"groceries"}

    def test_through_the_rule_edit_path_with_its_undo(self, conn, world):
        changed, undo = shops.shop_rule(conn, world["key"], "shopping", label="Amazon", apply_to_past=True)
        assert set(_cats(conn, world["deliveries"] + world["tips"]).values()) == {"groceries"}
        assert isinstance(undo, int)

    def test_a_rule_whose_category_is_groceries_moves_everything_there(self, conn, world):
        sorting.make_rule(conn, world["key"], "groceries", label="Amazon", apply_to_past=True)
        assert set(_cats(conn, world["ids"]).values()) == {"groceries"}

    def test_a_purchase_you_sorted_by_hand_is_still_yours(self, conn, world):
        by_hand = world["deliveries"][0]
        conn.execute("UPDATE transactions SET category = 'gifts', category_source = 'you' WHERE id = ?", (by_hand,))
        conn.commit()
        sorting.make_rule(conn, world["key"], "shopping", label="Amazon", apply_to_past=True)
        assert _cats(conn, [by_hand])[by_hand] == "gifts"

    def test_a_delivery_a_rule_already_took_is_moved_back_only_by_the_migration_not_by_this(self, conn, world):
        # (what shop-rule 'Amazon -> Shopping' did before today: category_source 'rule' on a delivery)
        tip = world["tips"][0]
        conn.execute("UPDATE transactions SET category = 'shopping', category_source = 'rule' WHERE id = ?", (tip,))
        conn.commit()
        sorting.make_rule(conn, world["key"], "shopping", label="Amazon", apply_to_past=True)
        assert _cats(conn, [tip])[tip] == "shopping"      # it is not made worse, and not silently moved either

    def test_a_names_containing_rule_you_type_about_those_words_still_applies(self, conn, world):
        sorting.make_name_rule(conn, "amazon tips", "gifts", apply_to_past=True)
        assert set(_cats(conn, world["tips"]).values()) == {"gifts"}


class TestThePreview:
    def test_it_does_not_offer_deliveries_or_tips_and_says_it_is_leaving_them(self, conn, world):
        out = sorting.rule_preview(conn, world["key"], "gifts", {})
        offered = {i["id"] for i in out["items"]}
        assert offered == set(world["retail"])
        assert out["would_change"] == 2
        assert out["left_in_groceries"] == 5          # 3 deliveries and 2 tips stay

    def test_for_a_groceries_rule_there_is_nothing_to_say(self, conn, world):
        out = sorting.rule_preview(conn, world["key"], "groceries", {})
        assert out["left_in_groceries"] == 0
        assert out["would_change"] == 2               # retail would move there

    def test_the_batch_count_agrees_with_the_preview(self, conn, world):
        out = sorting.rule_would_change(conn, world["key"], "gifts")
        assert out["would_change"] == 2
