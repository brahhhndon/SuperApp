"""Amazon grocery delivery in Groceries (2026-11-11): the bank codes a delivery
as a grocery store (5411), Amazon's retail 5942, and the tip posts apart."""

from __future__ import annotations

import os
import shutil
import sqlite3

import pytest

from apps.money import categories, db, sorting
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

MIGRATION = "032_amazon_grocery.sql"


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Card")


def _amazon(card, amount, day, name, mcc, **kw):
    tx = plaid_tx(card, amount, day, merchant="Amazon", primary="GENERAL_MERCHANDISE",
                  detailed="GENERAL_MERCHANDISE_ONLINE_MARKETPLACES", name=name, **kw)
    tx["merchant_category_code"] = mcc
    return tx


def _sort(conn, *txs):
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    return ids


def _cat(conn, tx_id):
    r = conn.execute("SELECT category, category_source, category_reason FROM transactions WHERE id = ?", (tx_id,)).fetchone()
    return r["category"], r["category_source"]


class TestTheSignal:
    @pytest.mark.parametrize("name,merchant,mcc,expected", [
        ("Amazon.com*AB1CD2EF3", "Amazon", "5411", True),
        ("AMAZON MKTPL*AB1CD2EF3", "Amazon", "5411", True),
        ("Amazon.com*AB1CD2EF3", "Amazon", "5942", False),
        ("AMAZON MKTPL*AB1CD2EF3", "Amazon", "5942", False),
        ("Amazon Tips*AB1CD2EF3", "Amazon Tips", "5999", True),
        ("Amazon Prime*AB1CD2EF3", "Amazon Prime", "5968", False),
        ("Blue Bottle", "Blue Bottle", "5411", False),
        ("Amazon.com*AB1CD2EF3", "Amazon", None, False),
    ])
    def test_a_delivery_and_its_tip_but_not_retail(self, name, merchant, mcc, expected):
        assert bool(categories.grocery_delivery(name, merchant, mcc)) is expected


class TestNewPurchases:
    def test_a_delivery_and_its_tip_are_groceries_and_retail_stays_shopping(self, conn, card):
        delivery, tip, retail, seller = _sort(
            conn,
            _amazon(card, 128.66, "2026-11-05", "Amazon.com*I849924A3", "5411"),
            _amazon(card, 7.0, "2026-11-06", "Amazon Tips*QR4XZ99P3", "5999"),
            _amazon(card, 22.52, "2026-10-22", "Amazon.com*7F06N05B3", "5942"),
            _amazon(card, 48.98, "2026-10-20", "AMAZON MKTPL*5E3HE6WQ2", "5942"))
        assert _cat(conn, delivery) == ("groceries", "plaid")
        assert _cat(conn, tip) == ("groceries", "plaid")
        assert _cat(conn, retail)[0] == "shopping" and _cat(conn, seller)[0] == "shopping"

    def test_the_reason_says_why(self, conn, card):
        [delivery] = _sort(conn, _amazon(card, 80.0, "2026-11-05", "Amazon.com*I849924A3", "5411"))
        reason = conn.execute("SELECT category_reason FROM transactions WHERE id = ?", (delivery,)).fetchone()[0]
        assert "grocery" in reason.lower()

    def test_a_shop_rule_for_amazon_does_not_override_a_delivery_but_still_sorts_the_rest(self, conn, card):
        # One shop key covers Amazon's retail and its grocery delivery, so "Amazon is Shopping" (the owner's
        # own rule 29, 2026-11-11) must not take a delivery of food: the bank's grocery code wins over a
        # shop rule, while the rule keeps sorting everything that is not a delivery.
        [first] = insert(conn, _amazon(card, 10.0, "2026-10-01", "Amazon.com*AAAA1111", "5942"))
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (first,)).fetchone()[0]
        sorting.make_rule(conn, key, "shopping", label="Amazon", apply_to_past=False)
        delivery, tip, retail = _sort(conn, _amazon(card, 80.0, "2026-11-05", "Amazon.com*I849924A3", "5411"),
                                      _amazon(card, 5.0, "2026-11-06", "Amazon Tips*QR4XZ99P3", "5999"),
                                      _amazon(card, 22.0, "2026-11-07", "Amazon.com*7F06N05B3", "5942"))
        assert _cat(conn, delivery) == ("groceries", "plaid")
        assert _cat(conn, tip) == ("groceries", "plaid")
        assert _cat(conn, retail) == ("shopping", "rule")

    def test_a_name_rule_you_typed_still_wins(self, conn, card):
        # A "names containing" rule is a pattern you wrote yourself about these very words: it comes first.
        sorting.make_name_rule(conn, "amazon tips", "entertainment", apply_to_past=False)
        [tip] = _sort(conn, _amazon(card, 5.0, "2026-11-06", "Amazon Tips*QR4XZ99P3", "5999"))
        assert _cat(conn, tip) == ("entertainment", "rule")

    def test_what_you_chose_last_time_for_amazon_does_not_beat_it(self, conn, card):
        # "Amazon is Shopping" was learnt from many purchases; a delivery is not one of them.
        [first] = insert(conn, _amazon(card, 10.0, "2026-09-01", "Amazon.com*AAAA1111", "5942"))
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (first,)).fetchone()[0]
        assert key
        conn.execute("INSERT INTO choices (merchant_key, category, n, last_at) VALUES (?, 'shopping', 5, '2026-10-30T00:00:00Z')", (key,))
        conn.commit()
        assert sorting._memory(conn, key) == ("shopping", 5)
        [other, delivery] = _sort(conn, _amazon(card, 12.0, "2026-11-01", "Amazon.com*BBBB2222", "5942"),
                                  _amazon(card, 80.0, "2026-11-05", "Amazon.com*I849924A3", "5411"))
        assert _cat(conn, other) == ("shopping", "memory")      # the memory is live for the rest of Amazon
        assert _cat(conn, delivery) == ("groceries", "plaid")


class TestTheMoveOfWhatWasSortedBefore:
    @staticmethod
    def _before_and_after(tmp_path, rows):
        """Apply every migration before this one, add `rows` (id, name, mcc, category, source),
        then apply it and return {id: (category, source)}."""
        from core import migrate
        folder = tmp_path / "migrations"
        folder.mkdir()
        for name in sorted(os.listdir(db.MIGRATIONS_DIR)):
            if name.endswith(".sql") and name < MIGRATION:
                shutil.copy(os.path.join(db.MIGRATIONS_DIR, name), folder / name)
        c = sqlite3.connect(tmp_path / "m.db")
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        migrate.run(c, str(folder))
        c.execute("INSERT INTO logins (id, item_id, token) VALUES (1, 'item', x'00')")
        c.execute("INSERT INTO accounts (id, login_id, name, type, subtype, role) "
                  "VALUES ('a', 1, 'Card', 'credit', 'credit card', 'card')")
        for tx_id, name, mcc, category, source in rows:
            c.execute("INSERT INTO transactions (id, account_id, amount, date, name, merchant_name, mcc, category, "
                      "category_source, kind) VALUES (?, 'a', 10, '2026-10-01', ?, 'Amazon', ?, ?, ?, 'spend')",
                      (tx_id, name, mcc, category, source))
        c.commit()
        shutil.copy(os.path.join(db.MIGRATIONS_DIR, MIGRATION), folder / MIGRATION)
        assert migrate.run(c, str(folder)) == [MIGRATION]
        return {r["id"]: (r["category"], r["category_source"]) for r in c.execute("SELECT id, category, category_source FROM transactions")}

    def test_deliveries_and_tips_move_and_what_is_yours_does_not(self, tmp_path):
        out = self._before_and_after(tmp_path, [
            ("by_bank", "Amazon.com*A1", "5411", "shopping", "plaid"),
            ("by_model", "Amazon.com*A2", "5411", "shopping", "claude"),
            ("a_tip", "Amazon Tips*A3", "5999", "shopping", "claude"),
            ("retail", "Amazon.com*A4", "5942", "shopping", "plaid"),
            ("seller", "AMAZON MKTPL*A5", "5942", "shopping", "claude"),
            ("you", "Amazon.com*A6", "5411", "shopping", "you"),
            ("rule", "Amazon.com*A7", "5411", "shopping", "rule"),
            ("plan", "Amazon.com*A8", "5411", "shopping", "plan"),
        ])
        assert out == {
            "by_bank": ("groceries", "plaid"), "by_model": ("groceries", "plaid"), "a_tip": ("groceries", "plaid"),
            "retail": ("shopping", "plaid"), "seller": ("shopping", "claude"),
            "you": ("shopping", "you"), "rule": ("shopping", "rule"), "plan": ("shopping", "plan"),
        }


class TestMigration033MovesWhatAShopRuleTook:
    """033 (2026-11-11, after the review): the owner's shop rule 'Amazon -> Shopping' took deliveries
    and tips that arrived after 032 ran. Move those, once; never one you or a plan sorted."""

    M033 = "033_amazon_grocery_rules.sql"

    @classmethod
    def _run(cls, tmp_path, rows):
        from core import migrate
        folder = tmp_path / "migrations"
        folder.mkdir()
        for name in sorted(os.listdir(db.MIGRATIONS_DIR)):
            if name.endswith(".sql") and name < cls.M033:
                shutil.copy(os.path.join(db.MIGRATIONS_DIR, name), folder / name)
        c = sqlite3.connect(tmp_path / "m.db")
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        migrate.run(c, str(folder))
        c.execute("INSERT INTO logins (id, item_id, token) VALUES (1, 'item', x'00')")
        c.execute("INSERT INTO accounts (id, login_id, name, type, subtype, role) "
                  "VALUES ('a', 1, 'Card', 'credit', 'credit card', 'card')")
        for tx_id, name, merchant, mcc, category, source, *reason in rows:
            c.execute("INSERT INTO transactions (id, account_id, amount, date, name, merchant_name, mcc, category, "
                      "category_source, category_reason, kind) VALUES (?, 'a', 10, '2026-11-11', ?, ?, ?, ?, ?, ?, 'spend')",
                      (tx_id, name, merchant, mcc, category, source, reason[0] if reason else ""))
        c.commit()
        path = os.path.join(db.MIGRATIONS_DIR, cls.M033)
        assert os.path.exists(path), "migration 033 is missing"
        shutil.copy(path, folder / cls.M033)
        assert migrate.run(c, str(folder)) == [cls.M033]
        return {r["id"]: (r["category"], r["category_source"]) for r in c.execute("SELECT id, category, category_source FROM transactions")}

    def test_a_delivery_and_a_tip_a_shop_rule_took_move_and_yours_and_plans_do_not(self, tmp_path):
        out = self._run(tmp_path, [
            ("rule_delivery", "Amazon.com*A1", "Amazon", "5411", "shopping", "rule", "Your rule"),
            ("rule_tip", "Amazon Tips*A2", "Amazon Tips", "5999", "shopping", "rule", "Your rule"),
            ("flagged_rule_tip", "Amazon Tips*A8", "Amazon Tips", "5999", "shopping", "rule", "Your rule, flagged to look over"),
            ("name_rule_you_typed", "Amazon Tips*A9", "Amazon Tips", "5999", "entertainment", "rule", "Your rule: names containing \u201camazon tips\u201d"),
            ("tip_in_merchant_only", "AMZN*A3", "Amazon Tips", "5999", "shopping", "claude"),
            ("retail_by_rule", "Amazon.com*A4", "Amazon", "5942", "shopping", "rule"),
            ("you", "Amazon.com*A5", "Amazon", "5411", "shopping", "you"),
            ("plan", "Amazon.com*A6", "Amazon", "5411", "shopping", "plan"),
            ("already_groceries", "Amazon.com*A7", "Amazon", "5411", "groceries", "plaid"),
        ])
        assert out == {
            "rule_delivery": ("groceries", "plaid"), "rule_tip": ("groceries", "plaid"),
            "flagged_rule_tip": ("groceries", "plaid"), "name_rule_you_typed": ("entertainment", "rule"),
            "tip_in_merchant_only": ("groceries", "plaid"),
            "retail_by_rule": ("shopping", "rule"), "you": ("shopping", "you"), "plan": ("shopping", "plan"),
            "already_groceries": ("groceries", "plaid"),
        }
