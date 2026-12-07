"""Which account pays each card (migration 029, 2026-11-10): a note the owner
keeps, on the card, as one of his accounts or a bank's name; and a guess from
where the card's payments came from."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def accounts(conn):
    coastal = add_account(conn, add_login(conn, "Example Credit Union"), "coastal", "depository", "checking", name="Checking")
    schwab = add_account(conn, add_login(conn, "Charles Schwab"), "schwab", "depository", "checking", name="Schwab Checking")
    amex = add_account(conn, add_login(conn, "American Express"), "amex", "credit", "credit card", name="Gold")
    chase = add_account(conn, add_login(conn, "Chase"), "chase", "credit", "credit card", name="Amazon")
    return coastal, schwab, amex, chase


def _card(client, card_id):
    return next(c for c in client.get("/api/money/cards").json()["items"] if c["id"] == card_id)


def _pay(conn, card, bank, day, amount=300):
    """A payment: money out of `bank`, credited to `card`, both read as a card payment."""
    ids = insert(conn, plaid_tx(bank, amount, day, merchant=None, name="PAYMENT"),
                 plaid_tx(card, -amount, day, merchant=None, name="PAYMENT THANK YOU"))
    for i in ids:
        conn.execute("UPDATE transactions SET kind = 'card_payment' WHERE id = ?", (i,))
    conn.commit()


class TestNote:
    def test_a_card_can_be_noted_as_paid_from_one_of_his_accounts(self, client, accounts):
        r = client.patch("/api/money/accounts/amex", json={"paid_from": "coastal"})
        assert r.status_code == 200, r.text
        card = _card(client, "amex")
        assert card["paid_from"]["id"] == "coastal" and card["paid_from"]["institution_name"] == "Example Credit Union"
        assert card["paid_from_name"] == ""

    def test_or_as_a_bank_that_is_not_connected_by_name(self, client, accounts):
        client.patch("/api/money/accounts/chase", json={"paid_from_name": "  Navy   Federal "})
        card = _card(client, "chase")
        assert card["paid_from"] is None and card["paid_from_name"] == "Navy Federal"

    def test_one_or_the_other_setting_either_clears_the_other(self, client, accounts):
        client.patch("/api/money/accounts/amex", json={"paid_from": "coastal"})
        client.patch("/api/money/accounts/amex", json={"paid_from_name": "Navy Federal"})
        assert _card(client, "amex")["paid_from"] is None
        client.patch("/api/money/accounts/amex", json={"paid_from": "schwab"})
        assert _card(client, "amex")["paid_from_name"] == ""

    def test_it_can_be_taken_off(self, client, accounts):
        client.patch("/api/money/accounts/amex", json={"paid_from": "coastal"})
        client.patch("/api/money/accounts/amex", json={"paid_from": None, "paid_from_name": ""})
        card = _card(client, "amex")
        assert card["paid_from"] is None and card["paid_from_name"] == ""

    def test_a_note_leaves_the_rest_of_the_account_alone(self, client, accounts):
        client.patch("/api/money/accounts/amex", json={"owner": "partner"})
        client.patch("/api/money/accounts/amex", json={"paid_from": "coastal"})
        assert _card(client, "amex")["owner"] == "partner"

    @pytest.mark.parametrize("subject,source,why", [
        ("amex", "amex", "itself"),
        ("amex", "chase", "another card"),
        ("amex", "nowhere", "an account that isn't there"),
        ("coastal", "schwab", "a checking account is not paid from anything"),
    ])
    def test_nonsense_is_refused(self, client, accounts, subject, source, why):
        assert client.patch("/api/money/accounts/" + subject, json={"paid_from": source}).status_code == 400, why

    def test_the_overview_carries_it_for_the_paying_account_to_list(self, client, accounts):
        client.patch("/api/money/accounts/amex", json={"paid_from": "coastal"})
        rows = {a["id"]: a for a in client.get("/api/money/overview").json()["accounts"]}
        assert rows["amex"]["paid_from"] == "coastal"

    def test_a_paying_account_that_is_gone_shows_as_nothing(self, client, conn, accounts):
        client.patch("/api/money/accounts/amex", json={"paid_from": "coastal"})
        conn.execute("UPDATE logins SET status = 'removed' WHERE institution_name = 'Example Credit Union'")
        conn.commit()
        assert _card(client, "amex")["paid_from"] is None


class TestSuggestion:
    def test_the_account_most_payments_came_from_is_suggested(self, client, conn, accounts):
        for day in ("2026-07-10", "2026-08-10", "2026-09-10"):
            _pay(conn, "amex", "coastal", day)
        _pay(conn, "amex", "schwab", "2026-10-10")
        s = _card(client, "amex")["paid_from_suggestion"]
        assert s["id"] == "coastal" and (s["payments"], s["of"]) == (3, 4)

    def test_an_even_split_suggests_nothing(self, client, conn, accounts):
        _pay(conn, "amex", "coastal", "2026-09-10")
        _pay(conn, "amex", "schwab", "2026-10-10")
        assert _card(client, "amex")["paid_from_suggestion"] is None

    def test_a_card_never_paid_from_here_suggests_nothing(self, client, accounts):
        assert _card(client, "chase")["paid_from_suggestion"] is None

    def test_once_noted_it_is_no_longer_suggested(self, client, conn, accounts):
        _pay(conn, "amex", "coastal", "2026-09-10")
        assert _card(client, "amex")["paid_from_suggestion"]["id"] == "coastal"
        client.patch("/api/money/accounts/amex", json={"paid_from": "schwab"})
        assert _card(client, "amex")["paid_from_suggestion"] is None
