"""Money data correctness from the Nov 22 review (Gemini 4 Neon's findings 16, 17, 32, 33, 34, 35):
each test fails on main b5e9c717 and passes with its fix."""

from __future__ import annotations

from datetime import date, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from apps.money import coinbase, rent, store, sync, views, work
from apps.money.tests.conftest import add_account, add_login, insert, plaid_account, plaid_tx
from apps.money.tests.test_coinbase import NAME, _pem, _tx


class TestPostedChargeKeepsWhatYouDecided:
    """Finding 16: a pending charge's work flag, work trip and refund link survive it posting."""

    def test_work_flag_and_trip_carry_to_the_posted_charge(self, conn):
        login = add_login(conn)
        acct = add_account(conn, login, "amex-1", "credit", "credit card")
        insert(conn, plaid_tx(acct, 412.0, "2026-11-18", merchant="Marriott", tx_id="pend-1", pending=True))
        trip = work.create_trip(conn, "Chicago offsite", "2026-11-18", "2026-11-20")
        work.flag(conn, ["pend-1"], trip_id=trip["id"])
        conn.commit()

        insert(conn, plaid_tx(acct, 412.0, "2026-11-19", merchant="Marriott", tx_id="post-1", pending_id="pend-1"))
        row = conn.execute("SELECT work, work_trip_id FROM transactions WHERE id = 'post-1'").fetchone()
        assert (row["work"], row["work_trip_id"]) == (1, trip["id"])
        assert work.trip_total(conn, trip["id"]) == 412.0

    def test_refund_link_carries_to_the_posted_refund(self, conn):
        login = add_login(conn)
        acct = add_account(conn, login, "amex-1", "credit", "credit card")
        insert(conn, plaid_tx(acct, 80.0, "2026-11-01", merchant="Uniqlo", tx_id="buy-1"))
        insert(conn, plaid_tx(acct, -80.0, "2026-11-10", merchant="Uniqlo", tx_id="pend-r", pending=True))
        # As sorting.sort_new links a refund: it also sets category_source, so
        # the posted refund is never linked afresh and must inherit the link.
        conn.execute("UPDATE transactions SET kind = 'refund', refund_of = 'buy-1', category_source = 'plaid' "
                     "WHERE id = 'pend-r'")
        conn.commit()

        insert(conn, plaid_tx(acct, -80.0, "2026-11-11", merchant="Uniqlo", tx_id="post-r", pending_id="pend-r"))
        assert conn.execute("SELECT refund_of FROM transactions WHERE id = 'post-r'").fetchone()[0] == "buy-1"

    def test_a_refund_of_the_pending_charge_follows_it(self, conn):
        login = add_login(conn)
        acct = add_account(conn, login, "amex-1", "credit", "credit card")
        insert(conn, plaid_tx(acct, 80.0, "2026-11-10", merchant="Uniqlo", tx_id="pend-b", pending=True),
               plaid_tx(acct, -80.0, "2026-11-11", merchant="Uniqlo", tx_id="ref-1"))
        conn.execute("UPDATE transactions SET kind = 'refund', refund_of = 'pend-b' WHERE id = 'ref-1'")
        conn.commit()

        insert(conn, plaid_tx(acct, 80.0, "2026-11-12", merchant="Uniqlo", tx_id="post-b", pending_id="pend-b"))
        assert conn.execute("SELECT refund_of FROM transactions WHERE id = 'ref-1'").fetchone()[0] == "post-b"


class TestRentPaidInPartsLate:
    """Finding 17: her rent in two parts late in a month, his half a few days into the next."""

    def _world(self, conn):
        venmo = add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", "depository", "checking",
                            name="Personal Profile")
        hers = add_account(conn, add_login(conn, "Credit Union"), "her", "depository", "checking", name="Hers",
                           owner="partner")

        def rent_line(account, amount, day, name):
            [i] = insert(conn, plaid_tx(account, amount, day, merchant=None, name=name))
            conn.execute("UPDATE transactions SET kind = 'spend', category = 'rent' WHERE id = ?", (i,))
            conn.commit()
            return i

        rent_line(hers, 2500.0, "2026-10-20", "ClickPay rent")
        rent_line(hers, 2500.0, "2026-10-28", "ClickPay rent")
        return rent_line(venmo, 2500.0, "2026-11-05", 'Sam Rivera "🏠"')

    def test_his_half_counts_once_in_the_month_of_her_rent(self, conn):
        his = self._world(conn)
        today = date(2026, 11, 22)
        oct_, nov = views.who_paid(conn, "2026-10", today)["owners"], views.who_paid(conn, "2026-11", today)["owners"]
        assert (oct_["me"]["spent"], oct_["partner"]["spent"]) == (2500.0, 2500.0)
        # November: his Nov 5 line is October's half, not a second rent of his.
        assert (nov["me"]["spent"], nov["partner"]["spent"]) == (0.0, 0.0)
        assert his in rent.excluded_ids(conn, date(2026, 11, 1), date(2026, 11, 30))
        both = views.who_paid(conn, "2026-10..2026-11", today)["owners"]
        assert (both["me"]["spent"], both["partner"]["spent"]) == (2500.0, 2500.0)


class TestEveryLoginsSyncIsCounted:
    """Finding 32: two logins at one bank are two results, so one failing fails the run."""

    def test_one_of_two_logins_at_the_same_bank_failing_fails_the_job(self, conn, monkeypatch):
        bad, good = add_login(conn, "Chase"), add_login(conn, "Chase")
        monkeypatch.setattr(sync, "sync_transactions", lambda c, login, client: (
            {"ok": False, "message": "Chase needs you to sign in again"} if login["id"] == bad else {"ok": True}))
        out = sync.run_all("transactions", client=object(), today=date(2026, 11, 22))
        assert out["ok"] is False
        assert sorted(r.get("ok") for r in out["logins"].values()) == [False, True]
        # And the scheduled job says so, naming the failure.
        monkeypatch.setattr(sync, "run_all", lambda *a, **k: out)
        with pytest.raises(RuntimeError, match="sign in again"):
            sync.run_transactions_job()
        assert good != bad


class TestCoinbaseDollarWalletPaging:
    """Finding 34: the dollar wallet's copies of trades are never stored, so a page of them is
    still a page already read; a history past MAX_PAGES is then read on next time."""

    def test_a_long_dollar_wallet_history_is_read_to_its_end(self, conn, monkeypatch):
        monkeypatch.setattr(coinbase, "MAX_PAGES", 1)
        monkeypatch.setattr(coinbase.Client._pages, "__defaults__", (1,))
        base = "/v2/accounts/usd-1/transactions"
        pages = {
            base + "?limit={}".format(coinbase.PAGE): {
                "data": [_tx("t-buy", "buy", "-100.00", "USD", "-100.00", "2026-11-10"),
                         _tx("t-in", "fiat_deposit", "500.00", "USD", "500.00", "2026-11-09")],
                "pagination": {"next_uri": base + "?p=2"}},
            base + "?p=2": {"data": [_tx("t-old", "fiat_deposit", "250.00", "USD", "250.00", "2025-01-02")],
                            "pagination": {"next_uri": None}},
        }
        wallet = {"id": "usd-1", "name": "Cash (USD)", "type": "fiat",
                  "currency": {"code": "USD", "name": "US Dollar", "type": "fiat"},
                  "balance": {"amount": "650.00", "currency": "USD"}, "updated_at": "2026-11-10T00:00:00Z"}

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            target = path + ("?" + request.url.query.decode() if request.url.query else "")
            if path == "/api/v3/brokerage/key_permissions":
                return httpx.Response(200, json={"can_view": True, "portfolio_uuid": "pf-1"})
            if path == "/api/v3/brokerage/portfolios/pf-1":
                return httpx.Response(200, json={"breakdown": {"portfolio": {"uuid": "pf-1", "name": "Default"},
                                                               "spot_positions": []}})
            if path == "/v2/accounts":
                return httpx.Response(200, json={"pagination": {"next_uri": None}, "data": [wallet]})
            return httpx.Response(200, json=pages[target])

        key = coinbase.Key.parse(NAME, _pem(ec.generate_private_key(ec.SECP256R1())))
        monkeypatch.setattr(coinbase.Key, "loads", classmethod(lambda cls, text: key))
        monkeypatch.setattr(coinbase.vault, "open_", lambda token, item: "key")
        login = add_login(conn, "Coinbase", kind="investments", item_id="coinbase:pf-1")
        conn.execute("UPDATE logins SET source = 'coinbase' WHERE id = ?", (login,))
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
        for when in ("2026-11-10T00:00:00Z", "2026-11-11T00:00:00Z"):
            wallet["updated_at"] = when
            coinbase.sync(conn, row, date(2026, 11, 22), transport=httpx.MockTransport(handler))
            conn.commit()
        have = {r[0] for r in conn.execute("SELECT id FROM investment_activity")}
        assert "coinbase:t-old" in have
        assert conn.execute("SELECT resume_uri FROM coinbase_wallets WHERE id = 'usd-1'").fetchone()[0] is None


class TestAnAddedBrokerageAccountGetsItsHistory:
    """Finding 35: an account newly shared on a login that already has activity is read back
    ACTIVITY_DAYS, not from the login's latest activity."""

    class _Client:
        def __init__(self, accounts, holdings):
            self.accounts, self.held, self.asked = accounts, holdings, []

        def holdings(self, token):
            return {"accounts": self.accounts, "holdings": self.held,
                    "securities": [{"security_id": "s-1", "name": "Total Market", "ticker_symbol": "VTI",
                                    "type": "etf"}]}

        def investment_activity(self, token, start, end):
            self.asked.append(start)
            return {"activity": [], "securities": []}

    def test_a_new_account_holding_something_starts_from_two_years_back(self, conn):
        login = add_login(conn, "Schwab", kind="investments")
        a = add_account(conn, login, "sw-a", "investment", "brokerage", current=1000)
        store.upsert_activity(conn, [{"investment_transaction_id": "v1", "account_id": a, "date": "2026-11-20",
                                      "type": "buy", "subtype": "buy", "quantity": 1, "amount": 100}])
        # Account B, ticked in Choose accounts: holds a fund, no activity read yet.
        add_account(conn, login, "sw-b", "investment", "ira", current=5000)
        conn.commit()
        accounts = [plaid_account("sw-a", "investment", "brokerage", 1000),
                    plaid_account("sw-b", "investment", "ira", 5000)]
        held = [{"account_id": "sw-a", "security_id": "s-1", "quantity": 1, "institution_value": 1000},
                {"account_id": "sw-b", "security_id": "s-1", "quantity": 5, "institution_value": 5000}]
        client = self._Client(accounts, held)
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
        today = date(2026, 11, 22)
        sync._holdings(conn, row, client, "tok", today)
        assert client.asked == [(today - timedelta(days=sync.ACTIVITY_DAYS)).isoformat()]

    def test_once_every_account_has_history_it_reads_from_the_latest(self, conn):
        login = add_login(conn, "Schwab", kind="investments")
        a = add_account(conn, login, "sw-a", "investment", "brokerage", current=1000)
        store.upsert_activity(conn, [{"investment_transaction_id": "v1", "account_id": a, "date": "2026-11-20",
                                      "type": "buy", "subtype": "buy", "quantity": 1, "amount": 100}])
        conn.commit()
        client = self._Client([plaid_account("sw-a", "investment", "brokerage", 1000)],
                              [{"account_id": "sw-a", "security_id": "s-1", "quantity": 1, "institution_value": 1000}])
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
        sync._holdings(conn, row, client, "tok", date(2026, 11, 22))
        assert client.asked == ["2026-11-06"]
