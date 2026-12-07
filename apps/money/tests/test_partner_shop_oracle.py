"""A shop with ONE private purchase among ordinary ones behaves, for the partner, exactly like an
ordinary shop except for the private purchase itself (second review, H1).

The first fix opened the shop's sheet and Activity, but Spending's shops, a category's shops and
purchases, the tag route and the shop picker still treated such a shop as private as a whole, so
what disappeared named it: Catbird's ordinary $15 vanished into "Private purchases" and Catbird
could not be tagged. A shop kept private as a WHOLE (the private list, a private rule) stays unnamed.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

MONTH, TODAY = "2026-10", "2026-11-10"
SECRET = 777.31


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def partner():
    token = access.set_viewer(access.PARTNER)
    yield
    access.reset_viewer(token)


@pytest.fixture
def world(conn):
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")

    def file(amount, day, name, category, merchant, private=False):
        [i] = insert(conn, plaid_tx(chk, amount, day, merchant=merchant, name=name))
        conn.execute("UPDATE transactions SET kind = 'spend', category = ? WHERE id = ?", (category, i))
        if private:
            conn.execute("UPDATE transactions SET private = 1, private_label = 'a surprise', private_source = 'you' "
                         "WHERE id = ?", (i,))
        conn.commit()
        return i

    ordinary = file(15.00, "2026-10-15", "CATBIRD", "coffee", "Catbird")
    secret = file(SECRET, "2026-10-16", "CATBIRD", "gifts", "Catbird", private=True)
    control = file(33.00, "2026-10-17", "TRADER JOES", "coffee", "Trader Joes")
    return {"ordinary": ordinary, "secret": secret, "control": control}


def _names(items):
    return {i["name"]: i for i in items}


def test_spending_shops_names_the_shops_ordinary_purchase(client, partner, world):
    got = client.get("/api/money/spending/shops", params={"month": MONTH, "today": TODAY}).json()["items"]
    by = _names(got)
    assert by["Catbird"]["spent"] == 15.0 and by["Catbird"]["count"] == 1 and not by["Catbird"]["private"]
    # The private purchase is alone in its line, with its own amount: nothing of Catbird's is in it.
    assert by["Private purchases"]["spent"] == SECRET and by["Private purchases"]["count"] == 1


def test_a_categorys_shops_and_purchases_name_the_ordinary_purchase(client, partner, world):
    sheet = client.get("/api/money/spending/category", params={"category": "coffee", "month": MONTH, "today": TODAY}).json()
    assert "Catbird" in {s["name"] for s in sheet["shops"]}
    rows = client.get("/api/money/spending/category/purchases", params={"category": "coffee", "month": MONTH}).json()["items"]
    row = next(r for r in rows if r["id"] == world["ordinary"])
    assert row["name"] == "Catbird" and row["private"] is False


def test_the_shop_can_be_tagged_like_any_other_and_the_private_purchase_is_left_alone(client, partner, conn, world):
    tagged = client.post("/api/money/shops/tag", json={"shop": "e:ent-catbird", "tag": "treats"})
    control = client.post("/api/money/shops/tag", json={"shop": "e:ent-trader-joes", "tag": "treats"})
    assert tagged.status_code == control.status_code == 200
    assert tagged.json()["tagged"] == 1                    # her tag reaches the ordinary purchase only
    on_secret = conn.execute("SELECT COUNT(*) FROM transaction_tags WHERE transaction_id = ?", (world["secret"],)).fetchone()[0]
    assert on_secret == 0


def test_the_shop_picker_finds_the_shop_like_any_other(client, partner, world):
    found = client.post("/api/money/shops/find", json={"q": "catbird"}).json()
    control = client.post("/api/money/shops/find", json={"q": "trader"}).json()
    assert found["items"] and control["items"]


def test_a_shop_kept_private_as_a_whole_is_still_unnamed(client, partner, conn, world):
    conn.execute("INSERT INTO private_shops (merchant_key) VALUES ('e:ent-trader-joes')")
    conn.commit()
    got = client.get("/api/money/spending/shops", params={"month": MONTH, "today": TODAY}).json()["items"]
    assert "Trader Joes" not in _names(got)
    assert client.post("/api/money/shops/tag", json={"shop": "e:ent-trader-joes", "tag": "x"}).status_code == 404
    assert client.post("/api/money/shops/find", json={"q": "trader"}).json()["items"] == []


def test_the_owner_still_sees_a_shop_with_a_private_purchase_folded(client, world):
    got = client.get("/api/money/spending/shops", params={"month": MONTH, "today": TODAY}).json()["items"]
    by = _names(got)
    assert "Catbird" not in by                              # his own view is unchanged
    assert by["Private purchases"]["spent"] == pytest.approx(SECRET + 15.0)


def test_her_rule_for_the_shop_is_like_any_other_and_never_moves_his_private_purchase(client, partner, conn, world):
    made = client.post("/api/money/rules", json={"transaction_id": world["ordinary"], "category": "gifts"})
    assert made.status_code == 200, made.text
    cat = conn.execute("SELECT category FROM transactions WHERE id = ?", (world["secret"],)).fetchone()[0]
    assert cat == "gifts"                                   # (it was gifts already) ...
    conn.execute("UPDATE transactions SET category = 'travel' WHERE id = ?", (world["secret"],))
    conn.commit()
    rule_id = conn.execute("SELECT id FROM rules WHERE merchant_key = 'e:ent-catbird'").fetchone()[0]
    again = client.patch("/api/money/rules/{}".format(rule_id), json={"category": "gifts", "apply_to_past": True})
    assert again.status_code == 200, again.text
    assert conn.execute("SELECT category FROM transactions WHERE id = ?", (world["secret"],)).fetchone()[0] == "travel"


def test_her_rule_preview_does_not_list_his_private_purchase(client, partner, world):
    out = client.post("/api/money/rules/preview", json={"transaction_id": world["ordinary"], "category": "shopping"}).json()
    assert world["secret"] not in {i["id"] for i in out["items"]}
    assert out["would_change"] == 1                         # the ordinary $15 only


def test_her_unsorted_filter_does_not_list_a_private_purchase_by_its_missing_category(client, partner, conn, world):
    # A private purchase with no category: the filter would say "no category" about it.
    conn.execute("UPDATE transactions SET category = NULL WHERE id = ?", (world["secret"],))
    conn.execute("UPDATE transactions SET category = NULL WHERE id = ?", (world["control"],))
    conn.commit()
    got = client.get("/api/money/activity", params={"flag": "unsorted", "start": "2026-10-01", "end": "2026-10-31"}).json()
    ids = {i["id"] for i in got["items"]}
    assert world["control"] in ids                       # an ordinary unsorted purchase is listed
    assert world["secret"] not in ids                    # his private one is not
