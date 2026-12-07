"""Activity's search, filters and sorts (2026-11-05: "There's no way
to sort or filter?").

Filters ride in GET /activity's address; words go only in POST /search's
body, which takes the same filters, so nothing typed lands in a log. Every
answer adds up the whole filtered set, not just the page. A private purchase
is found by its label and amount, never by the shop it hides, and never by
"everything from this shop".
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def world(conn):
    card = add_account(conn, add_login(conn, "American Express"), "amex", "credit", "credit card",
                       current=900, name="Amex")
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=6000,
                      available=6000, name="Coastal checking")
    ids = insert(
        conn,
        plaid_tx(card, 5.5, "2026-10-01", merchant="Blue Bottle", tx_id="coffee-1"),
        plaid_tx(card, 6.25, "2026-10-15", merchant="Blue Bottle", tx_id="coffee-2"),
        plaid_tx(card, 84.0, "2026-10-20", merchant="Uniqlo", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="shirt"),
        plaid_tx(card, 186.0, "2026-10-28", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="ring"),
        plaid_tx(chk, -3450.0, "2026-10-30", merchant="Acme Payroll", primary="INCOME",
                 detailed="INCOME_WAGES", tx_id="pay"),
        plaid_tx(card, 12.0, "2026-10-31", merchant="Joe Coffee", tx_id="pending", pending=True),
    )
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET private=1, private_label='Christmas present', private_source='you' "
                 "WHERE id='ring'")
    conn.execute("UPDATE transactions SET note='for the office' WHERE id='shirt'")
    conn.commit()
    return {"card": card, "chk": chk}


def ids(body):
    return [i["id"] for i in body["items"]]


def get(client, **params):
    response = client.get("/api/money/activity", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def find(client, **body):
    response = client.post("/api/money/search", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_newest_first_with_totals_for_everything(client, world):
    body = get(client)
    assert ids(body) == ["pending", "pay", "ring", "shirt", "coffee-2", "coffee-1"]
    assert body["summary"] == {"count": 6, "spent": 293.75, "income": 3450.0, "net": 3156.25, "unreviewed": 5}


@pytest.mark.parametrize("sort,expected", [
    ("oldest", ["coffee-1", "coffee-2", "shirt", "ring", "pay", "pending"]),
    ("largest", ["pay", "ring", "shirt", "pending", "coffee-2", "coffee-1"]),
    ("smallest", ["coffee-1", "coffee-2", "pending", "shirt", "ring", "pay"]),
])
def test_each_sort(client, world, sort, expected):
    assert ids(get(client, sort=sort)) == expected


@pytest.mark.parametrize("sort", ["newest", "largest"])
def test_pages_join_up_in_every_sort(client, world, sort):
    whole = ids(get(client, sort=sort))
    seen, before = [], None
    while True:
        page = get(client, sort=sort, limit=4, **({"before": before} if before else {}))
        seen += ids(page)
        before = page["next"]
        if not before:
            break
    assert seen == whole


def test_filters_narrow_and_the_totals_follow(client, world):
    spend = get(client, kind="spend")
    assert "pay" not in ids(spend) and spend["summary"]["income"] == 0
    assert ids(get(client, kind="income")) == ["pay"]
    assert ids(get(client, account=world["chk"])) == ["pay"]
    october_half = get(client, start="2026-10-10", end="2026-10-20")
    assert ids(october_half) == ["shirt", "coffee-2"]
    assert october_half["summary"] == {"count": 2, "spent": 90.25, "income": 0, "net": -90.25, "unreviewed": 2}
    assert ids(get(client, least=50, most=200)) == ["ring", "shirt"]
    assert ids(get(client, flag="pending")) == ["pending"]
    assert ids(get(client, flag="private")) == ["ring"]
    assert ids(get(client, flag="noted")) == ["shirt"]
    assert set(ids(get(client, category="eating_out"))) == {"coffee-1", "coffee-2", "pending"}


def test_words_go_in_the_body_with_the_same_filters(client, world):
    assert ids(find(client, q="blue bottle")) == ["coffee-2", "coffee-1"]
    assert ids(find(client, q="blue bottle", start="2026-10-10")) == ["coffee-2"]
    assert ids(find(client, q="office")) == ["shirt"]          # a note
    assert ids(find(client, q="$84")) == ["shirt"]             # an amount
    assert find(client, q="blue bottle")["summary"] == {"count": 2, "spent": 11.75, "income": 0, "net": -11.75,
                                                         "unreviewed": 2}
    assert ids(find(client, sort="largest", kind="spend"))[0] == "ring"


def test_a_private_purchase_is_found_by_its_label_never_its_shop(client, world):
    assert "ring" not in ids(find(client, q="catbird"))
    assert ids(find(client, q="christmas")) == ["ring"]
    assert ids(find(client, q="186")) == ["ring"]
    key = store.merchant_key({"merchant_entity_id": "ent-catbird"})
    assert ids(get(client, shop=key)) == []
    assert ids(find(client, shop=key)) == []
    for body in (get(client), find(client, q="christmas"), get(client, flag="private")):
        assert "catbird" not in str(body).lower()


def test_everything_from_one_shop(client, world):
    key = store.merchant_key({"merchant_entity_id": "ent-blue-bottle"})
    assert ids(get(client, shop=key)) == ["coffee-2", "coffee-1"]


def test_nonsense_is_a_422_that_says_why(client, world):
    assert client.get("/api/money/activity", params={"start": "2026-13-45"}).status_code == 422
    assert client.get("/api/money/activity", params={"sort": "random"}).status_code == 422
    assert client.post("/api/money/search", json={"least": "lots"}).status_code == 422
    assert client.post("/api/money/search", json={"before": "o:x", "sort": "largest"}).status_code == 422
    # A kind it doesn't know filters nothing rather than everything.
    assert len(ids(get(client, kind="bogus"))) == 6
