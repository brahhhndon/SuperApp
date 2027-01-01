"""The weekly check-in's card (apps/money/checkin.py): a week's spending, what is left to sort, and the
bills of the next seven days, with nothing private in any of them."""

from __future__ import annotations

from datetime import date

import pytest

from apps.money import checkin
from apps.money.tests.conftest import insert, plaid_tx
from apps.money.tests.test_insights import client, money, store_key, stream  # noqa: F401
from core import access

MON, SUN = date(2026, 11, 16), date(2026, 11, 22)


@pytest.fixture
def week(conn, money):  # noqa: F811
    ids = insert(conn, *[plaid_tx("amex", amount, day, shop, tx_id=shop) for shop, amount, day in (
        ("Before", 100, "2026-11-15"), ("Monday", 20, "2026-11-16"), ("Sunday", 30.5, "2026-11-22"),
        ("After", 100, "2026-11-23"), ("Present", 75, "2026-11-20"))])
    conn.execute("UPDATE transactions SET guess = id IN ('Monday', 'Sunday', 'Present')")
    conn.execute("UPDATE transactions SET private = 1 WHERE id = 'Present'")
    conn.execute("UPDATE transactions SET looked_at = '2026-11-20' WHERE id = 'Sunday'")
    conn.commit()
    return ids


def test_the_week_from_its_first_day_to_its_last_without_what_is_private(conn, week):
    out = checkin.compute(conn, MON, SUN, SUN)
    assert out["spent"] == 50.5
    assert out["to_sort"] == 1                    # Monday: Sunday was looked over, Present is private


def test_bills_run_seven_days_from_today_and_a_private_one_is_in_neither_list_nor_total(conn, week):
    stream(conn, "power", "chk", 80, "monthly", "2026-11-22", kind="bill")
    stream(conn, "tunes", "amex", 12, "monthly", "2026-11-29")
    stream(conn, "later", "chk", 40, "monthly", "2026-11-30", kind="bill")
    stream(conn, store_key(conn, "Present"), "chk", 75, "monthly", "2026-11-25", kind="bill", name="Secret")
    out = checkin.compute(conn, MON, SUN, SUN)
    assert [(b["name"], b["amount"]) for b in out["bills"]] == [("Power", 80), ("Tunes", 12)]
    assert out["bills_total"] == 92
    assert "Secret" not in str(out) and "private" not in str(out).lower()


def test_a_bank_not_read_lately_is_named(conn, week, money):  # noqa: F811
    conn.execute("UPDATE logins SET synced_at = '2026-11-22T12:00:00Z'")
    assert checkin.compute(conn, MON, SUN, SUN)["behind"] == []
    conn.execute("UPDATE logins SET read_at = '2026-11-10T12:00:00Z' WHERE id = ?", (money["login"],))
    assert checkin.compute(conn, MON, SUN, SUN)["behind"] == ["Coastal"]


def test_nothing_connected_says_so(conn):
    assert checkin.compute(conn, MON, SUN, SUN)["connected"] is False


def test_the_route_wants_a_week_and_is_never_the_partners(client, conn, week):  # noqa: F811
    ask = lambda **q: client.get("/api/money/check-in", params={"today": "2026-11-22", **q})  # noqa: E731
    assert ask(start="2026-11-16", end="2026-11-22").json()["spent"] == 50.5
    assert (ask().json()["start"], ask().json()["spent"]) == ("2026-11-16", 50.5)     # the seven days to today
    for start, end in (("2026-11-22", "2026-11-16"), ("2026-01-01", "2026-11-22"), ("soon", "2026-11-22")):
        assert ask(start=start, end=end).status_code == 422
    assert access.partner_allows("GET", "/api/money/check-in") is False
