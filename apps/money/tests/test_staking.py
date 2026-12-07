"""Staking and rewards ledger (roadmap X13): Coinbase's rewards per coin,
month and year, with their value when received and now, and a yield where
one can be worked out. Activity rows are built by coinbase.activity_row from
Coinbase-shaped transactions, so the ledger reads what a sync would keep."""

from __future__ import annotations

from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import coinbase, portfolio, routes, staking, store

from .conftest import add_account, add_login

TODAY = date(2026, 11, 7)
ACCOUNT = "coinbase:portfolio-1"


def _tx(id_, kind, code, units, usd, when):
    return {"id": id_, "type": kind, "status": "completed", "created_at": when + "T15:00:00Z",
            "amount": {"amount": str(units), "currency": code},
            "native_amount": {"amount": str(usd), "currency": "USD"}}


def _keep(conn, rows):
    wallet = lambda code: {"currency": {"code": code, "name": code, "type": "crypto"}}  # noqa: E731
    store.upsert_activity(conn, [coinbase.activity_row(_tx(*r), ACCOUNT, wallet(r[2])) for r in rows])


def _security(conn, code, close=None):
    store.upsert_securities(conn, [{"security_id": "coinbase:" + code, "name": code, "ticker_symbol": code,
                                    "type": "cryptocurrency", "close_price": close}])


def _hold(conn, code, quantity, price, day="2026-11-07", account=ACCOUNT):
    store.upsert_holdings(conn, day, [{"account_id": account, "security_id": "coinbase:" + code, "quantity": quantity,
                                       "institution_price": price, "institution_value": quantity * price}])


def _world(conn):
    cb = add_login(conn, "Coinbase", kind="investments")
    conn.execute("UPDATE logins SET source = 'coinbase' WHERE id = ?", (cb,))
    add_account(conn, cb, ACCOUNT, "investment", "crypto exchange", current=0, name="Coinbase")
    for code in ("ETH", "ETH2", "USDC", "VARA", "ALGO"):
        _security(conn, code)
    _security(conn, "ALGO", close=0.2)            # sold out of, but its last close is kept
    _keep(conn, [
        # ETH2 until the move to ETH, then ETH: one coin.
        ("r1", "staking_reward", "ETH2", 0.01, 20.0, "2024-12-10"),
        ("r2", "staking_reward", "ETH", 0.02, 60.0, "2026-05-10"),
        ("r3", "staking_reward", "ETH", 0.03, 90.0, "2026-10-10"),
        ("r4", "staking_reward", "ETH", 0.01, 31.0, "2026-11-03"),
        ("i1", "interest", "USDC", 0.04, 0.04, "2026-10-01"),
        ("e1", "earn_payout", "VARA", 23.5, 3.0, "2024-06-01"),
        ("a1", "inflation_reward", "ALGO", 9.0, 3.0, "2022-08-04"),
        # Not rewards: a buy, a send and a stake of his own coins.
        ("b1", "buy", "ETH", 1.0, 2000.0, "2026-01-02"),
        ("s1", "send", "ETH", -0.5, -1500.0, "2026-02-02"),
        ("t1", "staking_transfer", "ETH", 1.0, 3000.0, "2026-03-02"),
    ])
    _hold(conn, "ETH", 2.0, 3000.0)
    _hold(conn, "USDC", 100.0, 1.0)
    _hold(conn, "VARA", 23.5, 0.001)
    conn.commit()
    return cb


class TestLedger:
    def test_per_coin_units_value_then_and_now(self, conn):
        _world(conn)
        got = staking.ledger(conn, TODAY)
        by = {c["code"]: c for c in got["coins"]}
        assert set(by) == {"ETH", "USDC", "ALGO"}       # VARA's Learn and earn is Dividends and rewards
        eth = by["ETH"]
        assert eth["also"] == ["ETH2"] and eth["kinds"] == ["Staking"]
        assert eth["units"] == 0.07 and eth["usd"] == 201.0 and eth["count"] == 4
        assert eth["value_now"] == 210.0                # 0.07 ETH at today's $3,000
        assert (eth["first"], eth["last"]) == ("2024-12-10", "2026-11-03")
        assert by["USDC"]["kinds"] == ["Interest"]
        assert by["ALGO"]["value_now"] == 1.8           # no holding: the last close
        assert got["usd"] == round(201 + 0.04 + 3, 2)
        assert got["count"] == 6 and got["since"] == "2022-08-04"
        assert got["without_price"] == 0 and got["unpriced"] == 0
        # Largest worth now first.
        assert [c["code"] for c in got["coins"]][0] == "ETH"

    def test_by_year_and_month_newest_first(self, conn):
        _world(conn)
        got = staking.ledger(conn, TODAY)
        assert [y["key"] for y in got["years"]] == ["2026", "2024", "2022"]
        y2026 = got["years"][0]
        assert y2026["usd"] == 181.04 and y2026["count"] == 4
        assert y2026["coins"] == [{"code": "ETH", "units": 0.06, "usd": 181.0},
                                  {"code": "USDC", "units": 0.04, "usd": 0.04}]
        assert [m["key"] for m in got["months"]][:3] == ["2026-11", "2026-10", "2026-05"]
        assert got["months"][1]["coins"][0] == {"code": "ETH", "units": 0.03, "usd": 90.0}

    def test_a_yield_only_on_what_is_still_held_and_still_earning(self, conn):
        _world(conn)
        by = {c["code"]: c for c in staking.ledger(conn, TODAY)["coins"]}
        # ETH: 0.06 ETH in the last year (2024's ETH2 reward is older) on 2 ETH held.
        assert by["ETH"]["yield"] == round(0.06 / 2.0, 4)
        # USDC: one reward 37 days ago, a window of 37 days.
        assert by["USDC"]["yield"] == round(0.04 / 100.0 * 365 / 37, 4)
        assert by["ALGO"]["yield"] is None              # not held

    def test_no_yield_without_a_recent_reward_or_a_month_of_them(self, conn):
        _world(conn)
        assert staking.ledger(conn, date(2027, 2, 1))["coins"][0]["yield"] is None      # none in 45 days
        _keep(conn, [("n1", "staking_reward", "SOL", 0.1, 15.0, "2026-11-01")])
        _security(conn, "SOL")
        _hold(conn, "SOL", 5.0, 150.0)
        by = {c["code"]: c for c in staking.ledger(conn, TODAY)["coins"]}
        assert by["SOL"]["yield"] is None                                              # 6 days isn't a rate

    def test_a_reward_without_a_dollar_value_is_counted_and_said(self, conn):
        _world(conn)
        conn.execute("UPDATE investment_activity SET amount = NULL WHERE id = 'coinbase:r4'")
        got = staking.ledger(conn, TODAY)
        assert got["unpriced"] == 1
        assert {c["code"]: c for c in got["coins"]}["ETH"]["usd"] == 170.0

    def test_only_coinbase_and_only_what_is_shown(self, conn):
        _world(conn)
        rh = add_login(conn, "Robinhood", kind="investments")
        add_account(conn, rh, "rh-1", "investment", "brokerage", current=0)
        store.upsert_activity(conn, [{"investment_transaction_id": "p1", "account_id": "rh-1",
                                      "security_id": "coinbase:ETH", "date": "2026-11-01", "name": "Interest",
                                      "type": "cash", "subtype": "interest", "quantity": 5, "amount": 5}])
        _hold(conn, "ETH", 100.0, 3000.0, account="rh-1")
        conn.commit()
        eth = {c["code"]: c for c in staking.ledger(conn, TODAY)["coins"]}["ETH"]
        assert eth["count"] == 4 and eth["held"] == 2.0
        conn.execute("UPDATE accounts SET hidden = 1 WHERE id = ?", (ACCOUNT,))
        assert staking.ledger(conn, TODAY)["coins"] == []

    def test_nothing_kept_is_an_empty_ledger(self, conn):
        got = staking.ledger(conn, TODAY)
        assert (got["coins"], got["years"], got["usd"], got["value_now"], got["since"]) == ([], [], 0, None, None)

    def test_the_route_answers(self, conn):
        _world(conn)
        app = FastAPI()
        app.include_router(routes.api_router, prefix="/api/money")
        response = TestClient(app).get("/api/money/staking", params={"today": "2026-11-07"})
        assert response.status_code == 200
        assert response.json()["coins"][0]["code"] == "ETH"


def test_each_reward_type_has_one_home(conn):
    """Staking and USDC interest are the ledger's; Coinbase's one-off rewards
    (Learn and earn, referrals) are Dividends and rewards'. None is in both,
    so nothing is counted twice (review, Nov 8)."""
    _world(conn)
    _keep(conn, [("e2", "earn_payout", "VARA", 1.0, 2.0, "2026-10-20"),
                 ("p1", "incentives_rewards_payout", "ETH", 0.001, 3.0, "2026-10-21"),
                 ("i2", "interest", "USDC", 0.05, 0.05, "2026-10-22"),
                 ("r5", "staking_reward", "ETH", 0.001, 3.1, "2026-10-23")])
    conn.commit()
    assert set(staking.KINDS).isdisjoint(portfolio.REWARDS)
    ledger = staking.ledger(conn, TODAY)
    october = next(m for m in ledger["months"] if m["key"] == "2026-10")
    assert october["usd"] == round(90 + 0.04 + 0.05 + 3.1, 2)        # staking and interest only
    income = {m["month"]: m for m in portfolio.income(conn, TODAY)["months"]}
    assert income["2026-10"]["rewards"] == 5.0                         # the two one-off rewards only


class TestRenamedTypes:
    """Coinbase's documented types include none of staking_reward,
    inflation_reward or interest (review, Nov 13), and its list "will be
    added" to. A renamed reward is counted by its shape and said; a type
    nobody knows is said; staking that moves to earn_payout is said."""

    def test_a_renamed_staking_reward_is_still_counted_and_listed(self, conn):
        _world(conn)
        _keep(conn, [("n1", "staking_rewards", "ETH", 0.01, 30.0, "2026-11-04"),
                     ("n2", "usdc_interest_payout", "USDC", 0.02, 0.02, "2026-11-04")])
        conn.commit()
        got = staking.ledger(conn, TODAY)
        by = {c["code"]: c for c in got["coins"]}
        assert by["ETH"]["count"] == 5 and by["USDC"]["count"] == 2
        assert {t["type"]: t["counted"] for t in got["unknown_types"]} == {
            "staking_rewards": True, "usdc_interest_payout": True}

    def test_an_unknown_type_is_listed_not_dropped_in_silence(self, conn):
        _world(conn)
        _keep(conn, [("u1", "mystery_credit", "ETH", 0.5, 1500.0, "2026-11-04"),
                     ("u2", "mystery_credit", "ETH", 0.5, 1500.0, "2026-11-05")])
        conn.commit()
        got = staking.ledger(conn, TODAY)
        assert got["unknown_types"] == [{"type": "mystery_credit", "count": 2, "counted": False}]
        assert {c["code"]: c for c in got["coins"]}["ETH"]["count"] == 4

    def test_documented_and_known_types_are_not_flagged(self, conn):
        _world(conn)
        got = staking.ledger(conn, TODAY)
        assert got["unknown_types"] == [] and got["rewards_moved"] is False
        for t in ("staking_transfer", "unstaking_transfer", "earn_payout", "incentives_rewards_payout",
                  "wrap_asset", "send"):
            assert staking.kind_of(t) is None

    def test_staking_that_stops_while_earn_payout_arrives_is_said(self, conn):
        _world(conn)
        _keep(conn, [("e3", "earn_payout", "ETH", 0.01, 30.0, "2027-01-20")])
        conn.commit()
        # Staking's last reward was 2026-11-03; on Feb 1 that's 90 days, with an earn_payout 12 days ago.
        assert staking.ledger(conn, date(2027, 2, 1))["rewards_moved"] is True
        assert staking.ledger(conn, TODAY)["rewards_moved"] is False
