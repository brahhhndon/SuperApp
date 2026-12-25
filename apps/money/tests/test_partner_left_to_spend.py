"""Left to spend for the partner names no category a private purchase or a private shop's bill is in
(Neon review, Nov 22, finding 1).

A budget's spent and coming are per category, and Spending already leaves his private purchases out
of every category for her (views.spend_by_category): with them in here, a category's spent less its
Spending total was the private purchase's exact amount, and a private shop's subscription showed in
its category's coming. Their dollars still count, in spent and in the one unnamed "Private" bill line.
"""

from __future__ import annotations

import pytest

from apps.money import left
from apps.money.tests.test_left_to_spend import TODAY, home  # noqa: F401  (the fixture)
from core import access


@pytest.fixture
def partner():
    token = access.set_viewer(access.PARTNER)
    yield
    access.reset_viewer(token)


def _budgets(conn):
    secret_cat = conn.execute("SELECT COALESCE(c.parent, c.id) FROM transactions t JOIN categories c "
                              "ON c.id = t.category WHERE t.private = 1").fetchone()[0]
    conn.execute("UPDATE categories SET target = 500 WHERE id = ?", (secret_cat,))
    conn.execute("UPDATE categories SET target = 60 WHERE id = 'entertainment'")
    conn.commit()
    return secret_cat


def test_her_budgets_leave_out_his_private_purchase_and_private_bill(conn, home, partner):  # noqa: F811
    secret_cat = _budgets(conn)
    out = left.compute(conn, TODAY)
    by = {b["id"]: b for b in out["budgets"]}
    assert by[secret_cat]["spent"] == 999.0                # her own $999; the private $186 is in no category of hers
    assert by["entertainment"]["coming"] == 11.99          # Spotify; the private $30 is not filed here
    # Its dollars still count, category-free.
    assert out["spent"] == 456.99
    assert [x for x in out["bills"] if x["private"]][0]["amount"] == 30.0
    assert out["spent_budgeted"] == 250.0 + 15.49


def test_his_own_budgets_still_count_them(conn, home):  # noqa: F811
    secret_cat = _budgets(conn)
    by = {b["id"]: b for b in left.compute(conn, TODAY)["budgets"]}
    assert by[secret_cat]["spent"] == 186.0 + 999.0        # and what she spent in it: a budget is for both
    assert by["entertainment"]["coming"] == round(11.99 + 30, 2)
