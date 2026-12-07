"""Activity's CSV export (roadmap X15): the list as filtered, every page of
it, by POST so words never reach an address, with a private purchase as its
label only (P1)."""

from __future__ import annotations

import csv
import io

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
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
def world(conn):
    card = add_account(conn, add_login(conn, "American Express"), "amex", "credit", "credit card",
                       current=900, name="Amex")
    hers = add_account(conn, add_login(conn, "Chase"), "her-card", "credit", "credit card", current=100,
                       name="Sapphire", owner="partner")
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=6000,
                      available=6000, name="Coastal checking")
    ids = insert(
        conn,
        plaid_tx(card, 5.5, "2026-10-01", merchant="Blue Bottle", tx_id="coffee-1"),
        plaid_tx(card, 84.0, "2026-10-20", merchant="Uniqlo", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="shirt"),
        plaid_tx(card, 186.0, "2026-10-28", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES", tx_id="ring"),
        plaid_tx(chk, -3450.0, "2026-10-30", merchant="Acme Payroll", primary="INCOME",
                 detailed="INCOME_WAGES", tx_id="pay"),
        plaid_tx(hers, 40.0, "2026-10-29", merchant="Sephora", primary="GENERAL_MERCHANDISE",
                 detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE", tx_id="hers"),
        plaid_tx(card, 9.0, "2026-10-31", merchant="=HYPERLINK(evil)", tx_id="formula"),
    )
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET private=1, private_label='Christmas present', private_source='you', "
                 "note='her ring size' WHERE id='ring'")
    conn.execute("UPDATE transactions SET note='for the office' WHERE id='shirt'")
    conn.commit()
    return {"card": card}


def rows(client, **body):
    answer = client.post("/api/money/activity/export", json=body, params={"today": "2026-11-07"})
    assert answer.status_code == 200, answer.text
    out = answer.json()
    table = list(csv.reader(io.StringIO(out["csv"])))
    assert table[0] == list(views.EXPORT_COLUMNS)
    assert out["count"] == len(table) - 1
    assert out["filename"] == "money-activity-2026-11-07.csv"
    return [dict(zip(table[0], r)) for r in table[1:]]


@pytest.mark.usefixtures("world")
class TestExport:
    def test_every_purchase_newest_first_with_its_columns(self, client):
        got = rows(client)
        assert [r["date"] for r in got] == sorted((r["date"] for r in got), reverse=True)
        shirt = next(r for r in got if r["name"] == "Uniqlo")
        assert shirt["amount"] == "-84.0" and shirt["account"] == "Amex ••0000"
        assert shirt["kind"] == "spending" and shirt["note"] == "for the office" and shirt["private label"] == ""
        pay = next(r for r in got if r["kind"] == "income")
        assert float(pay["amount"]) == 3450.0

    def test_a_private_purchase_is_its_label_and_nothing_that_names_the_shop(self, client):
        got = rows(client)
        ring = next(r for r in got if r["private label"])
        assert ring["name"] == "Christmas present" and ring["private label"] == "Christmas present"
        assert ring["note"] == "" and ring["amount"] == "-186.0"
        text = str(got).lower()
        assert "catbird" not in text and "ring size" not in text
        # Asked for by the shop's name, it is not found at all.
        assert all(r["name"] != "Christmas present" for r in rows(client, q="Catbird"))

    def test_the_same_filters_and_words_as_the_list(self, client):
        assert [r["name"] for r in rows(client, q="Uniqlo")] == ["Uniqlo"]
        assert {r["name"] for r in rows(client, start="2026-10-29", end="2026-10-30")} == {"Acme Payroll", "Sephora"}
        assert [r["name"] for r in rows(client, kind="income")] == ["Acme Payroll"]
        assert [r["name"] for r in rows(client, least=50, most=100)] == ["Uniqlo"]
        largest = rows(client, sort="largest")
        assert largest[0]["name"] == "Acme Payroll"

    def test_the_partners_purchases_say_whose(self, client):
        hers = rows(client, owner="partner")
        assert [r["name"] for r in hers] == ["Sephora"]
        assert hers[0]["account"].endswith("· Partner's")

    def test_a_cell_a_spreadsheet_would_run_is_written_as_text(self, client):
        formula = next(r for r in rows(client) if "HYPERLINK" in r["name"])
        assert formula["name"].startswith("'=")

    def test_every_page_not_just_the_first(self, client, conn, world):
        insert(conn, *[plaid_tx(world["card"], 1.0 + i, "2026-09-{:02d}".format(1 + i % 28), merchant="Shop {}".format(i))
                       for i in range(150)])
        assert len(rows(client)) == 156

    def test_words_never_in_an_address(self):
        posts = [r for r in api_router.routes if isinstance(r, APIRoute) and r.path == "/activity/export"]
        assert posts and all(r.methods == {"POST"} for r in posts)
