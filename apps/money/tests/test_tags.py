"""Tags (roadmap X7): on and off a purchase and a selection, each with Undo;
Activity filtered by a tag and added up by tag; renamed and removed in
Settings; in the export; and never sent to Claude."""

from __future__ import annotations

import csv
import io
import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, batch, splits, tags, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 10, 31)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def world(conn):
    card = add_account(conn, add_login(conn, "American Express"), "amex", "credit", "credit card",
                       current=900, name="Amex")
    insert(
        conn,
        plaid_tx(card, 420.0, "2026-10-03", merchant="Delta", primary="TRAVEL", detailed="TRAVEL_FLIGHTS",
                 tx_id="flight"),
        plaid_tx(card, 80.0, "2026-10-05", merchant="Carbone", primary="FOOD_AND_DRINK",
                 detailed="FOOD_AND_DRINK_RESTAURANT", tx_id="dinner"),
        plaid_tx(card, 5.5, "2026-10-06", merchant="Blue Bottle", tx_id="coffee"),
        plaid_tx(card, 186.0, "2026-10-20", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="ring"),
    )
    for tx_id, category in (("flight", "travel"), ("dinner", "restaurants"), ("coffee", "coffee"), ("ring", "gifts")):
        conn.execute("UPDATE transactions SET category = ? WHERE id = ?", (category, tx_id))
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Christmas present', private_source = 'you' "
                 "WHERE id = 'ring'")
    conn.commit()
    return {"card": card}


def tag(conn, tx_id, words):
    out = tags.set_for(conn, tx_id, words)
    conn.commit()
    return out


def names(conn, tx_id):
    return [t["name"] for t in tags.of(conn, tx_id)]


class TestOnAPurchase:
    def test_set_add_and_take_off(self, conn, world):
        out = tag(conn, "flight", ["Trip", "  work  ", "trip"])
        assert [t["name"] for t in out["tags"]] == ["Trip", "work"]
        # "trip" is "Trip": one tag, matched without regard to case.
        assert [t["name"] for t in out["items"]] == ["Trip", "work"]
        assert out["suggested"] == ["reimbursable", "gift", "tax-deductible"]
        tag(conn, "dinner", ["trip"])
        assert names(conn, "dinner") == ["Trip"]
        tag(conn, "flight", ["work"])
        assert names(conn, "flight") == ["work"]
        assert {t["name"]: t["count"] for t in tags.every(conn)["items"]} == {"Trip": 1, "work": 1}

    def test_a_tag_needs_words_and_not_too_many(self, conn, world):
        with pytest.raises(ValueError, match="needs a name"):
            tag(conn, "flight", ["  "])
        with pytest.raises(ValueError, match="at most 40"):
            tag(conn, "flight", ["x" * 41])
        with pytest.raises(LookupError):
            tag(conn, "nope", ["trip"])

    def test_by_route_with_the_sheets_undo(self, client, conn, world):
        answer = client.put("/api/money/transactions/flight/tags", json={"names": ["trip", "reimbursable"]})
        assert answer.status_code == 200, answer.text
        assert [t["name"] for t in answer.json()["tags"]] == ["reimbursable", "trip"]
        got = client.get("/api/money/transactions/flight/tags").json()
        assert [t["name"] for t in got["tags"]] == ["reimbursable", "trip"]
        # Undo is the set before.
        client.put("/api/money/transactions/flight/tags", json={"names": []})
        assert names(conn, "flight") == []
        assert client.put("/api/money/transactions/flight/tags", json={"names": "trip"}).status_code == 400

    def test_a_pending_charges_tags_go_with_it(self, conn, world):
        insert(conn, plaid_tx(world["card"], 30.0, "2026-10-29", merchant="Joe's Pizza", tx_id="pend", pending=True))
        tag(conn, "pend", ["trip"])
        insert(conn, plaid_tx(world["card"], 30.0, "2026-10-30", merchant="Joe's Pizza", tx_id="posted",
                              pending_id="pend"))
        assert names(conn, "posted") == ["trip"] and names(conn, "pend") == []


class TestASelection:
    def test_tag_in_bulk_and_undo_takes_it_off_only_those_it_put_it_on(self, client, conn, world):
        tag(conn, "flight", ["trip"])
        answer = client.post("/api/money/transactions/batch", json={"action": "tag", "ids": ["flight", "dinner",
                                                                                            "coffee"], "tag": "Trip"})
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert (body["tagged"], body["tag"]["name"]) == (2, "trip")
        assert names(conn, "coffee") == ["trip"]
        assert client.post("/api/money/transactions/batch/undo", json={"undo": body["undo"]}).json()["restored"] == 2
        assert names(conn, "flight") == ["trip"] and names(conn, "dinner") == [] and names(conn, "coffee") == []

    def test_untag_in_bulk_and_undo_puts_it_back(self, conn, world):
        for tx_id in ("flight", "dinner"):
            tag(conn, tx_id, ["trip", "work"])
        out = tags.untag_many(conn, batch.picked(conn, ["flight", "dinner", "coffee"]), "trip")
        assert out["untagged"] == 2 and names(conn, "flight") == ["work"]
        batch.undo(conn, out["undo"])
        assert names(conn, "flight") == ["trip", "work"] and names(conn, "coffee") == []
        with pytest.raises(LookupError):
            tags.untag_many(conn, batch.picked(conn, ["flight"]), "gift")


class TestActivity:
    def test_filter_by_tag_and_total_by_tag(self, client, conn, world):
        tag(conn, "flight", ["trip", "reimbursable"])
        tag(conn, "dinner", ["trip"])
        tag(conn, "ring", ["gift"])
        trip = tags.find(conn, "trip")["id"]
        page = views.activity(conn, tag=trip)
        assert [t["id"] for t in page["items"]] == ["dinner", "flight"]
        assert page["summary"]["spent"] == 500.0
        assert page["summary"]["tags"] == [
            {"id": trip, "name": "trip", "count": 2, "spent": 500.0},
            {"id": tags.find(conn, "reimbursable")["id"], "name": "reimbursable", "count": 1, "spent": 420.0}]
        # By the address, with its id; and every tag's total on the whole list.
        answer = client.get("/api/money/activity", params={"tag": trip})
        assert [t["id"] for t in answer.json()["items"]] == ["dinner", "flight"]
        everything = views.activity(conn)["summary"]["tags"]
        assert [t["name"] for t in everything] == ["trip", "reimbursable", "gift"]
        assert client.get("/api/money/activity", params={"tag": "trip"}).status_code == 422

    def test_a_split_purchase_by_tag_and_category_adds_only_its_lines(self, conn, world):
        splits.set_lines(conn, "dinner", [{"amount": 50, "category": "restaurants"},
                                          {"amount": 30, "category": "travel"}])
        tag(conn, "dinner", ["trip"])
        page = views.activity(conn, tag=tags.find(conn, "trip")["id"], category="travel")
        assert page["summary"]["tags"][0]["spent"] == 30.0

    def test_search_takes_the_tag_in_its_body(self, client, conn, world):
        tag(conn, "coffee", ["work"])
        answer = client.post("/api/money/search", json={"q": "blue", "tag": tags.find(conn, "work")["id"]})
        assert [t["id"] for t in answer.json()["items"]] == ["coffee"]

    def test_the_export_has_tags_but_not_a_private_purchases(self, client, conn, world):
        tag(conn, "flight", ["work", "trip"])
        tag(conn, "ring", ["for Sam"])
        answer = client.post("/api/money/activity/export", json={}, params={"today": "2026-11-07"})
        table = list(csv.reader(io.StringIO(answer.json()["csv"])))
        assert table[0][-1] == "tags"
        by_name = {r[1]: r[-1] for r in table[1:]}
        assert by_name["Delta"] == "trip, work"
        assert by_name["Christmas present"] == ""


class TestSettings:
    def test_rename_everywhere_and_two_names_made_one(self, client, conn, world):
        tag(conn, "flight", ["work trip"])
        tag(conn, "dinner", ["trip"])
        tag(conn, "coffee", ["trip", "work trip"])
        work = tags.find(conn, "work trip")["id"]
        answer = client.patch("/api/money/tags/{}".format(work), json={"name": "Work"})
        assert answer.json() == {"id": work, "name": "Work", "was": "work trip", "merged": False}
        assert names(conn, "flight") == ["Work"]
        merged = client.patch("/api/money/tags/{}".format(work), json={"name": "TRIP"}).json()
        assert merged["merged"] and merged["name"] == "trip"
        assert names(conn, "flight") == ["trip"] and names(conn, "coffee") == ["trip"]
        assert [t["name"] for t in tags.every(conn)["items"]] == ["trip"]
        assert client.patch("/api/money/tags/999", json={"name": "x"}).status_code == 404

    def test_remove_and_its_undo(self, client, conn, world):
        tag(conn, "flight", ["trip"])
        tag(conn, "dinner", ["trip", "work"])
        trip = tags.find(conn, "trip")["id"]
        answer = client.delete("/api/money/tags/{}".format(trip)).json()
        assert (answer["removed"], answer["purchases"]) == ("trip", 2)
        assert names(conn, "dinner") == ["work"] and tags.find(conn, "trip") is None
        client.post("/api/money/transactions/batch/undo", json={"undo": answer["undo"]})
        assert names(conn, "flight") == ["trip"] and names(conn, "dinner") == ["trip", "work"]


class TestNeverToClaude:
    def test_no_tool_sends_a_tag(self, conn, world):
        tag(conn, "flight", ["zanzibar-honeymoon"])
        tag(conn, "ring", ["surprise-for-sam"])
        seen = json.dumps([
            agent.t_spending(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY),
            agent.t_purchases(conn, {"start": "2026-10-01", "end": "2026-10-31", "limit": 50}, TODAY),
            agent.t_top_shops(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY),
            agent.t_cash_flow(conn, {"months": 2}, TODAY),
            agent.t_trips(conn, {}, TODAY),
            agent.t_categories(conn, {}, TODAY),
            agent.t_recurring(conn, {}, TODAY),
        ]).lower()
        assert "zanzibar" not in seen and "surprise" not in seen
