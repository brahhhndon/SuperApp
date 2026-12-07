"""A category's purchases, in its sheet (2026-11-06: "why can't I
click into a category to see the transactions that make up that category?
What if I want to easily fix 'No type' or see 'Internet and TV'?").

  * the month's purchases of what's open, newest first, a few at a time
    with how many there are;
  * a parent narrowed to one type, or to "No type": its own purchases only,
    without its types;
  * never a private shop's name, label or note;
  * rent counted as Bills by Recurring's "Count it as a bill" pins the payee's
    rule to Bills: moving one payment to Rent leaves next month's in Bills,
    and the payee's rule (POST /rules, what the sheet offers) moves them all.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import recurring, sorting, store, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from apps.money.tests.test_p2p_bills import zelle

TODAY = date(2026, 11, 6)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def bills(conn):
    """November's bills: rent of no type, internet in its type, and one from
    a shop kept private (the private list names it; this one isn't private
    itself) and one private purchase, both in Bills of no type."""
    card = add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Sapphire")
    ids = insert(conn,
                 plaid_tx(card, 1825.0, "2026-11-01", merchant="Sam Rent", tx_id="rent-a"),
                 plaid_tx(card, 1825.0, "2026-11-02", merchant="Sam Rent", tx_id="rent-b"),
                 plaid_tx(card, 12.0, "2026-11-03", merchant="Spectrum", tx_id="internet"),
                 plaid_tx(card, 40.0, "2026-11-04", merchant="Catbird", tx_id="hidden-shop"),
                 plaid_tx(card, 60.0, "2026-11-05", merchant="Tiffany", tx_id="secret"),
                 plaid_tx(card, 9.0, "2026-10-30", merchant="Sam Rent", tx_id="october"))
    sorting.sort_new(conn, ids, claude=False)
    for tx_id, category in (("rent-a", "bills"), ("rent-b", "bills"), ("internet", "internet"),
                            ("hidden-shop", "bills"), ("secret", "bills"), ("october", "bills")):
        conn.execute("UPDATE transactions SET category = ?, kind = 'spend' WHERE id = ?", (category, tx_id))
    conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES "
                 "((SELECT merchant_key FROM transactions WHERE id = 'hidden-shop'), 'A present')")
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Her ring', note = 'size 6' WHERE id = 'secret'")
    conn.commit()
    return card


def _ids(answer):
    return [i["id"] for i in answer["items"]]


def test_a_parents_month_newest_first_with_its_types(conn, bills):
    out = views.category_purchases(conn, "bills", "2026-11")
    assert _ids(out) == ["secret", "hidden-shop", "internet", "rent-b", "rent-a"]
    assert (out["count"], out["spent"]) == (5, 3762.0)
    assert out["items"][-1] == {"id": "rent-a", "date": "2026-11-01", "amount": 1825.0, "category": "bills",
                                "category_name": "Bills", "pending": False, "private": False, "name": "Sam Rent"}


def test_no_type_is_the_parents_own_only(conn, bills):
    own = views.category_purchases(conn, "bills", "2026-11", only="own")
    assert "internet" not in _ids(own)
    assert _ids(own) == ["secret", "hidden-shop", "rent-b", "rent-a"]
    assert own["spent"] == 3750.0
    # The same as the "No type" bar it's opened from.
    [untyped] = [t for t in views.category_year(conn, "bills", "2026-11", TODAY)["types"] if t.get("untyped")]
    assert untyped["spent"] == own["spent"]


def test_a_type_alone(conn, bills):
    out = views.category_purchases(conn, "bills", "2026-11", only="internet")
    assert (_ids(out), out["spent"]) == (["internet"], 12.0)


def test_a_few_at_a_time_and_how_many(conn, bills):
    out = views.category_purchases(conn, "bills", "2026-11", limit=2)
    assert (len(out["items"]), out["count"]) == (2, 5)


def test_a_type_of_another_category_is_refused(client, bills):
    r = client.get("/api/money/spending/category/purchases?category=bills&month=2026-11&type=coffee")
    assert r.status_code == 400
    ok = client.get("/api/money/spending/category/purchases?category=bills&month=2026-11&type=own")
    assert ok.status_code == 200 and ok.json()["count"] == 4


def test_a_private_purchase_and_a_private_shop_are_never_named(client, bills):
    r = client.get("/api/money/spending/category/purchases?category=bills&month=2026-11")
    assert r.status_code == 200
    text = r.text.lower()
    for secret in ("catbird", "tiffany", "her ring", "size 6", "a present"):
        assert secret not in text, secret
    hidden = [i for i in r.json()["items"] if i["private"]]
    assert {i["id"] for i in hidden} == {"secret", "hidden-shop"}
    assert {i["name"] for i in hidden} == {"Private purchase"}


class TestRentCountedAsBills:
    """The owner's rent: counted as a bill in Bills, so the payee's rule says
    Bills. One payment moved to Rent is just that one; the payee's rule is
    what files next month's."""

    @pytest.fixture
    def world(self, conn):
        chk = add_account(conn, add_login(conn, "Chase"), "chk", "depository", "checking", current=6000,
                          available=6000, name="Chase checking")
        confs = ["ab12cd34", "xy98kl76", "q7w2e9r4", "mm55nn66", "zt31ux80"]
        ids = insert(conn, *[zelle(chk, 2000.0, "2026-{:02d}-01".format(m), conf=confs[i])
                             for i, m in enumerate(range(7, 12))])
        sorting.sort_new(conn, ids, claude=False)
        recurring.detect(conn, date(2026, 11, 25))
        conn.commit()
        return {"chk": chk, "rent": ids}

    def _next_month(self, conn, world, day, conf):
        [tx_id] = insert(conn, zelle(world["chk"], 2000.0, day, conf=conf))
        sorting.sort_new(conn, [tx_id], claude=False)
        recurring.detect(conn, date.fromisoformat(day) + timedelta(days=3))
        conn.commit()
        return store.transaction(conn, tx_id)

    def test_moving_one_leaves_next_month_in_bills_and_the_rule_moves_them(self, client, conn, world):
        sid = conn.execute("SELECT id FROM recurring WHERE merchant_key = 'p:zelle:jordan lee'").fetchone()[0]
        assert client.post("/api/money/recurring/{}/bill".format(sid), json={"category": "bills"}).status_code == 200
        november = world["rent"][-1]
        r = client.patch("/api/money/transactions/{}".format(november), json={"category": "rent"})
        assert r.status_code == 200
        # The rule the sheet reads says Bills, so it offers to change it.
        assert client.get("/api/money/transactions/{}/rule".format(november)).json()["rule"]["category"] == "bills"
        assert self._next_month(conn, world, "2026-12-01", "dec00001")["category"] == "bills"

        r = client.post("/api/money/rules", json={"transaction_id": november, "category": "rent"})
        assert r.status_code == 200
        assert r.json()["changed"] >= 4            # the earlier payments, and December's
        assert {store.transaction(conn, i)["category"] for i in world["rent"]} == {"rent"}
        # The payee's rule keeps the payee's name, not the bank's line.
        rule = conn.execute("SELECT * FROM rules WHERE merchant_key = 'p:zelle:jordan lee'").fetchone()
        assert (rule["category"], rule["label"]) == ("rent", "Jordan Lee")
        later = self._next_month(conn, world, "2027-01-01", "jan00001")
        assert (later["kind"], later["category"]) == ("spend", "rent")
