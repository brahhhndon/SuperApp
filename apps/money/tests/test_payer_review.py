"""PAYER (whoever pays the card), after the pre-deploy review (M5): a 'Paid from' that points at an account
that is hidden, or whose login was removed, no longer decides who paid; the card's own owner does."""

from __future__ import annotations

from datetime import date

import pytest

from apps.money import views
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 10)


@pytest.fixture
def world(conn):
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")
    card = add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Joint card", owner="both")
    conn.execute("UPDATE accounts SET paid_from = ? WHERE id = ?", (chk, card))
    [i] = insert(conn, plaid_tx(card, 50.0, "2026-10-04", merchant="Whole Foods"))
    conn.execute("UPDATE transactions SET kind = 'spend', category = 'groceries' WHERE id = ?", (i,))
    conn.commit()
    return chk, card


def _owners(conn):
    return {o: v["spent"] for o, v in views.who_paid(conn, "2026-10", TODAY)["owners"].items()}


def test_a_card_paid_from_a_visible_account_is_that_owners(conn, world):
    assert _owners(conn) == {"me": 50.0, "partner": 0.0, "both": 0.0}


def test_a_paid_from_that_is_hidden_does_not_decide(conn, world):
    chk, _ = world
    conn.execute("UPDATE accounts SET hidden = 1 WHERE id = ?", (chk,))
    conn.commit()
    assert _owners(conn) == {"me": 0.0, "partner": 0.0, "both": 50.0}


def test_a_paid_from_whose_login_was_removed_does_not_decide(conn, world):
    chk, _ = world
    conn.execute("UPDATE logins SET status = 'removed' WHERE id = (SELECT login_id FROM accounts WHERE id = ?)", (chk,))
    conn.commit()
    assert _owners(conn) == {"me": 0.0, "partner": 0.0, "both": 50.0}


def test_the_whose_filter_in_activity_follows_the_same_rule(conn, world):
    chk, _ = world
    conn.execute("UPDATE accounts SET hidden = 1 WHERE id = ?", (chk,))
    conn.commit()
    both = views.activity(conn, limit=50, start="2026-10-01", end="2026-10-31", owner="both", kind="spend,refund")
    me = views.activity(conn, limit=50, start="2026-10-01", end="2026-10-31", owner="me", kind="spend,refund")
    assert len(both["items"]) == 1 and len(me["items"]) == 0
