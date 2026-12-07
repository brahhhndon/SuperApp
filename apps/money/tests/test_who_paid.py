"""Who paid (2026-11-10): a month's purchases by whose account they went on,
mine, the partner's or joint, with the twelve months to it."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def accounts(conn):
    mine = add_account(conn, add_login(conn, "Chase"), "mine", "credit", "credit card", name="Mine")
    hers = add_account(conn, add_login(conn, "Amex"), "hers", "credit", "credit card", name="Hers", owner="partner")
    ours = add_account(conn, add_login(conn, "Coastal"), "ours", "depository", "checking", name="Joint", owner="both")
    return mine, hers, ours


def _sorted(conn, *txs):
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    return ids


def _bills_category(conn):
    return conn.execute("SELECT id FROM categories WHERE kind = 'bills' AND parent IS NULL LIMIT 1").fetchone()[0]


class TestAMonth:
    def test_each_purchase_counts_for_the_owner_of_its_account(self, conn, accounts):
        mine, hers, ours = accounts
        _sorted(conn, plaid_tx(mine, 60, "2026-10-03"), plaid_tx(mine, 40, "2026-10-04"),
                plaid_tx(hers, 30, "2026-10-05"), plaid_tx(ours, 10, "2026-10-06"))
        o = views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert (o["me"]["spent"], o["me"]["count"]) == (100.0, 2)
        assert (o["partner"]["spent"], o["partner"]["count"]) == (30.0, 1)
        assert (o["both"]["spent"], o["both"]["count"]) == (10.0, 1)

    def test_a_card_counts_for_the_owner_of_the_account_that_pays_it(self, conn, accounts):
        # The owner, 2026-11-11: a joint card paid out of his own account is his.
        mine, hers, ours = accounts
        conn.execute("UPDATE accounts SET owner = 'both' WHERE id = ?", (mine,))
        conn.execute("UPDATE accounts SET owner = 'me' WHERE id = ?", (ours,))
        conn.execute("UPDATE accounts SET paid_from = ? WHERE id = ?", (ours, mine))
        _sorted(conn, plaid_tx(mine, 60, "2026-10-03"), plaid_tx(hers, 30, "2026-10-05"))
        o = views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert (o["me"]["spent"], o["me"]["count"]) == (60.0, 1)
        assert (o["both"]["spent"], o["both"]["count"]) == (0.0, 0)
        # Hers has no "Paid from", so it stays on her own account.
        assert (o["partner"]["spent"], o["partner"]["count"]) == (30.0, 1)

    def test_a_card_paid_from_a_typed_name_only_stays_its_own_owners(self, conn, accounts):
        mine, _hers, _ours = accounts
        conn.execute("UPDATE accounts SET owner = 'both', paid_from_name = 'Coastal checking' WHERE id = ?", (mine,))
        _sorted(conn, plaid_tx(mine, 60, "2026-10-03"))
        o = views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert (o["both"]["spent"], o["me"]["spent"]) == (60.0, 0.0)

    def test_the_count_and_the_activity_list_behind_a_share_agree(self, conn, accounts):
        mine, hers, ours = accounts
        conn.execute("UPDATE accounts SET owner = 'both' WHERE id = ?", (mine,))
        conn.execute("UPDATE accounts SET owner = 'me' WHERE id = ?", (ours,))
        conn.execute("UPDATE accounts SET paid_from = ? WHERE id = ?", (ours, mine))
        _sorted(conn, plaid_tx(mine, 60, "2026-10-03"), plaid_tx(ours, 5, "2026-10-04"), plaid_tx(hers, 30, "2026-10-05"))
        o = views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]
        for who in ("me", "partner", "both"):
            listed = views.activity(conn, limit=50, start="2026-10-01", end="2026-10-31", owner=who, kind="spend,refund")
            assert len(listed["items"]) == o[who]["count"], who

    def test_only_that_month(self, conn, accounts):
        mine, _hers, _ours = accounts
        _sorted(conn, plaid_tx(mine, 5, "2026-09-30"), plaid_tx(mine, 7, "2026-10-01"),
                plaid_tx(mine, 11, "2026-10-31"), plaid_tx(mine, 13, "2026-11-01"))
        assert views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]["me"]["spent"] == 18.0

    def test_a_refund_takes_from_its_owner_and_a_transfer_or_removed_purchase_counts_for_nothing(self, conn, accounts):
        mine, hers, _ours = accounts
        ids = _sorted(conn, plaid_tx(mine, 50, "2026-10-03"), plaid_tx(mine, -20, "2026-10-04"),
                      plaid_tx(hers, 99, "2026-10-05"), plaid_tx(hers, 77, "2026-10-06"))
        conn.execute("UPDATE transactions SET kind = 'refund' WHERE id = ?", (ids[1],))
        conn.execute("UPDATE transactions SET kind = 'transfer' WHERE id = ?", (ids[2],))
        conn.execute("UPDATE transactions SET removed = 1 WHERE id = ?", (ids[3],))
        conn.commit()
        o = views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert o["me"]["spent"] == 30.0 and o["partner"]["spent"] == 0.0

    def test_bills_count_and_are_said_apart(self, conn, accounts):
        mine, _hers, ours = accounts
        ids = _sorted(conn, plaid_tx(mine, 40, "2026-10-03"), plaid_tx(ours, 1500, "2026-10-01"))
        conn.execute("UPDATE transactions SET category = ? WHERE id = ?", (_bills_category(conn), ids[1]))
        conn.commit()
        o = views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert (o["both"]["spent"], o["both"]["bills"]) == (1500.0, 1500.0)
        assert (o["me"]["spent"], o["me"]["bills"]) == (40.0, 0.0)

    def test_a_private_purchase_counts_by_amount_only(self, conn, accounts):
        mine, _hers, _ours = accounts
        ids = _sorted(conn, plaid_tx(mine, 25, "2026-10-03", merchant="Secret Shop"))
        conn.execute("UPDATE transactions SET private = 1 WHERE id = ?", (ids[0],))
        conn.commit()
        out = views.who_paid(conn, "2026-10", date(2026, 11, 10))
        assert out["owners"]["me"]["spent"] == 25.0
        assert "Secret" not in str(out)

    def test_a_split_purchase_is_counted_once_for_its_owner(self, conn, accounts):
        mine, _hers, _ours = accounts
        ids = _sorted(conn, plaid_tx(mine, 100, "2026-10-03"))
        conn.execute("INSERT INTO splits (transaction_id, line, amount, category, shared) VALUES (?, 1, 60, NULL, 0), "
                     "(?, 2, 40, NULL, 1)", (ids[0], ids[0]))
        conn.commit()
        o = views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert o["me"]["spent"] == 100.0 and o["me"]["count"] == 1

    def test_an_empty_month_is_zeros_for_all_three(self, conn, accounts):
        o = views.who_paid(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert set(o) == {"me", "partner", "both"}
        assert all(v == {"spent": 0.0, "bills": 0.0, "count": 0} for v in o.values())

    def test_this_month_says_it_is_partway(self, conn, accounts):
        assert views.who_paid(conn, "2026-11", date(2026, 11, 10))["current"] is True
        assert views.who_paid(conn, "2026-10", date(2026, 11, 10))["current"] is False


class TestTheYear:
    def test_twelve_months_to_this_one_each_by_owner(self, conn, accounts):
        mine, hers, _ours = accounts
        _sorted(conn, plaid_tx(mine, 10, "2025-12-15"), plaid_tx(hers, 20, "2026-10-15"), plaid_tx(mine, 5, "2025-11-30"))
        out = views.who_paid(conn, "2026-10", date(2026, 11, 10))
        months = [h["month"] for h in out["history"]]
        assert len(months) == 12 and months[0] == "2025-11" and months[-1] == "2026-10"
        by = {h["month"]: h["owners"] for h in out["history"]}
        assert by["2025-12"]["me"]["spent"] == 10.0 and by["2026-10"]["partner"]["spent"] == 20.0
        assert by["2025-11"]["me"]["spent"] == 5.0
        assert out["history"][-1]["owners"] == out["owners"]


class TestTheRoute:
    def test_it_answers_for_a_month(self, client, conn, accounts):
        mine, _hers, _ours = accounts
        _sorted(conn, plaid_tx(mine, 12, "2026-10-03"))
        r = client.get("/api/money/who-paid", params={"month": "2026-10", "today": "2026-11-10"})
        assert r.status_code == 200
        assert r.json()["owners"]["me"]["spent"] == 12.0

    def test_a_month_that_is_not_one_is_refused(self, client):
        assert client.get("/api/money/who-paid", params={"month": "October"}).status_code == 422

    def test_without_a_month_it_is_this_one(self, client):
        assert client.get("/api/money/who-paid").status_code == 200
