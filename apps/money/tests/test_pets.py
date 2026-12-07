"""Pets (2026-11-11): a Spending category with a vet, day care and food, for
the bank's own pet labels and for a shop rule."""

from __future__ import annotations

import sqlite3

import pytest

from apps.money import categories, db, sorting
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Card")


def _category(conn, tx_id):
    return conn.execute("SELECT category FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


class TestTheCategory:
    def test_pets_is_a_spending_category_with_three_types(self, conn):
        rows = {r["id"]: (r["name"], r["kind"], r["parent"]) for r in conn.execute(
            "SELECT id, name, kind, parent FROM categories WHERE id = 'pets' OR parent = 'pets'")}
        assert rows == {
            "pets": ("Pets", "spend", None),
            "vet": ("Vet", "spend", "pets"),
            "pet_care": ("Daycare, grooming and boarding", "spend", "pets"),
            "pet_supplies": ("Food and supplies", "spend", "pets"),
        }

    def test_it_sorts_after_home_and_before_health(self, conn):
        order = [r["id"] for r in conn.execute(
            "SELECT id FROM categories WHERE parent IS NULL AND kind = 'spend' ORDER BY sort")]
        assert order.index("home") < order.index("pets") < order.index("health")

    def test_the_banks_pet_labels_land_in_it(self):
        assert categories.DETAILED["MEDICAL_VETERINARY_SERVICES"] == "vet"
        assert categories.DETAILED["GENERAL_MERCHANDISE_PET_SUPPLIES"] == "pet_supplies"

    def test_a_new_vet_or_food_purchase_is_sorted_into_it(self, conn, card):
        vet, food = insert(
            conn,
            plaid_tx(card, 207.14, "2026-08-24", merchant="Greenpoint Veterinary Hospital",
                     primary="MEDICAL", detailed="MEDICAL_VETERINARY_SERVICES"),
            plaid_tx(card, 80.0, "2026-10-23", merchant="Chewy", primary="GENERAL_MERCHANDISE",
                     detailed="GENERAL_MERCHANDISE_PET_SUPPLIES"))
        sorting.sort_new(conn, [vet, food], claude=False)
        assert (_category(conn, vet), _category(conn, food)) == ("vet", "pet_supplies")

    def test_pets_counts_as_one_category_with_its_types_in_it(self, conn, card):
        from apps.money import views
        ids = insert(
            conn,
            plaid_tx(card, 200.0, "2026-10-03", merchant="Vet", primary="MEDICAL", detailed="MEDICAL_VETERINARY_SERVICES"),
            plaid_tx(card, 50.0, "2026-10-04", merchant="Chewy", primary="GENERAL_MERCHANDISE",
                     detailed="GENERAL_MERCHANDISE_PET_SUPPLIES"))
        sorting.sort_new(conn, ids, claude=False)
        rows = {c["id"]: c["spent"] for c in views.spending(conn, "2026-10")["categories"]}
        assert rows["pets"] == 250.0


MIGRATION = "031_pets.sql"


class TestTheMoveOfWhatWasSortedBefore:
    """Migration 031 moves, once, what the bank's label or the model sorted into Home,
    Health or Other. Never one you, a rule or a plan sorted."""

    @staticmethod
    def _before_and_after(tmp_path, rows):
        """Apply every migration before 031, add `rows` (id, label, category, source),
        then apply 031 and return {id: category}."""
        import os
        import shutil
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
        for tx_id, label, category, source in rows:
            c.execute("INSERT INTO transactions (id, account_id, amount, date, name, pfc_detailed, category, "
                      "category_source, kind) VALUES (?, 'a', 10, '2026-10-01', ?, ?, ?, ?, 'spend')",
                      (tx_id, tx_id, label, category, source))
        c.commit()
        shutil.copy(os.path.join(db.MIGRATIONS_DIR, MIGRATION), folder / MIGRATION)
        assert migrate.run(c, str(folder)) == [MIGRATION]
        return {r["id"]: r["category"] for r in c.execute("SELECT id, category FROM transactions")}

    def test_the_banks_and_the_models_sorting_moves_and_yours_does_not(self, tmp_path):
        vet, pet = "MEDICAL_VETERINARY_SERVICES", "GENERAL_MERCHANDISE_PET_SUPPLIES"
        out = self._before_and_after(tmp_path, [
            ("by_bank_vet", vet, "home", "plaid"), ("by_model_vet", vet, "health", "claude"),
            ("by_bank_food", pet, "home", "plaid"), ("by_model_food", pet, "other", "claude"),
            ("you_vet", vet, "home", "you"), ("rule_vet", vet, "home", "rule"), ("plan_food", pet, "home", "plan"),
            ("not_a_pet", "FOOD_AND_DRINK_RESTAURANT", "eating_out", "plaid"),
        ])
        assert out == {"by_bank_vet": "vet", "by_model_vet": "vet", "by_bank_food": "pet_supplies",
                       "by_model_food": "pet_supplies", "you_vet": "home", "rule_vet": "home",
                       "plan_food": "home", "not_a_pet": "eating_out"}
