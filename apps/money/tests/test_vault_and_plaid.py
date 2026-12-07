"""The token vault and the Plaid client, against a MockTransport."""

from __future__ import annotations

import base64
import csv
import json
import pathlib

import httpx
import pytest

from apps.money import categories, plaid, vault

HERE = pathlib.Path(__file__).parent


class TestVault:
    def test_a_token_comes_back(self):
        blob = vault.seal("access-sandbox-abc", "item-1")
        assert b"access-sandbox-abc" not in blob
        assert vault.open_(blob, "item-1") == "access-sandbox-abc"

    def test_a_token_copied_to_another_login_does_not_open(self):
        blob = vault.seal("access-sandbox-abc", "item-1")
        with pytest.raises(vault.VaultError):
            vault.open_(blob, "item-2")

    def test_a_changed_key_says_reconnect_and_never_shows_the_key(self, monkeypatch):
        blob = vault.seal("access-sandbox-abc", "item-1")
        other = base64.urlsafe_b64encode(b"z" * 32).decode()
        monkeypatch.setenv("MONEY_TOKEN_KEY", other)
        with pytest.raises(vault.VaultError) as exc:
            vault.open_(blob, "item-1")
        assert "connecting again" in str(exc.value)
        assert other not in str(exc.value)

    @pytest.mark.parametrize("keep", [1, 5, 12, 20])
    def test_a_cut_short_login_says_reconnect_rather_than_crashing(self, keep):
        """Neon review Nov 22 #36: a stored blob shorter than its nonce raised AESGCM's
        ValueError, which no caller catches (they catch VaultError), so the daily sync
        crashed instead of marking the bank for reconnecting, and it could not be removed."""
        blob = vault.seal("access-sandbox-abc", "item-1")[:keep]
        with pytest.raises(vault.VaultError):
            vault.open_(blob, "item-1")

    @pytest.mark.parametrize("value", ["", "not base64 at all!", base64.urlsafe_b64encode(b"short").decode()])
    def test_a_missing_or_wrong_key_is_refused(self, monkeypatch, value):
        monkeypatch.setenv("MONEY_TOKEN_KEY", value)
        assert not vault.configured()
        with pytest.raises(vault.VaultError):
            vault.seal("t", "i")


def _client(handler) -> plaid.Client:
    config = plaid.Config(client_id="cid", secret="SECRET-VALUE", env="sandbox")
    return plaid.Client(config, transport=httpx.MockTransport(handler))


class TestPlaidClient:
    def test_config_never_shows_the_secret(self):
        config = plaid.Config(client_id="cid", secret="SECRET-VALUE", env="sandbox")
        assert "SECRET-VALUE" not in repr(config)

    def test_missing_settings_say_which(self, monkeypatch):
        monkeypatch.delenv("PLAID_CLIENT_ID", raising=False)
        with pytest.raises(plaid.NotConfigured):
            plaid.Client()
        assert "PLAID_ENV" in plaid.Config(client_id="a", secret="b", env="development").problem()

    def test_a_bank_link_requires_transactions_and_takes_statements_where_offered(self):
        seen = {}

        def handler(request):
            seen.update(json.loads(request.content))
            seen["path"] = request.url.path
            seen["version"] = request.headers.get("Plaid-Version")
            return httpx.Response(200, json={"link_token": "link-sandbox-1", "expiration": "2026-11-01T20:00:00Z"})

        out = _client(handler).link_token("bank")
        assert out["link_token"] == "link-sandbox-1"
        assert seen["path"] == "/link/token/create"
        assert seen["products"] == ["transactions"]
        assert seen["required_if_supported_products"] == ["liabilities"]
        assert seen["transactions"] == {"days_requested": 730}
        assert "webhook" not in seen, "Money polls; a webhook would need a public path"
        assert "auth" not in json.dumps(seen["products"]) and "identity" not in json.dumps(seen)
        assert seen["version"] == plaid.API_VERSION

    def test_robinhood_is_linked_for_investments_with_transactions_alongside(self):
        seen = {}

        def handler(request):
            seen.update(json.loads(request.content))
            return httpx.Response(200, json={"link_token": "l"})

        _client(handler).link_token("investments")
        assert seen["products"] == ["investments"]
        assert seen["optional_products"] == ["transactions"]

    def test_update_mode_sends_the_token_and_no_products(self):
        seen = {}

        def handler(request):
            seen.update(json.loads(request.content))
            return httpx.Response(200, json={"link_token": "l"})

        _client(handler).link_token(access_token="access-1")
        assert seen["access_token"] == "access-1" and "products" not in seen

    def test_plain_update_mode_asks_for_no_account_choice(self):
        seen = {}

        def handler(request):
            seen.update(json.loads(request.content))
            return httpx.Response(200, json={"link_token": "l"})

        _client(handler).link_token(access_token="access-1")
        assert "update" not in seen and "additional_consented_products" not in seen

    def test_choose_accounts_turns_on_plaids_account_selection_and_asks_investments_consent(self):
        """#24, Schwab: update mode can add accounts to a login only with
        update.account_selection_enabled, and a product only through
        additional_consented_products, never products
        (plaid.com/docs/link/update-mode/)."""
        seen = {}

        def handler(request):
            seen.update(json.loads(request.content))
            return httpx.Response(200, json={"link_token": "l"})

        _client(handler).link_token(access_token="access-1", choose_accounts=True, add_products=["investments"])
        assert seen["access_token"] == "access-1"
        assert seen["update"] == {"account_selection_enabled": True}
        assert seen["additional_consented_products"] == ["investments"]
        assert "products" not in seen and "required_if_supported_products" not in seen

    def test_only_read_products_can_be_consented(self):
        with pytest.raises(ValueError):
            _client(lambda r: httpx.Response(200, json={})).link_token(access_token="a", add_products=["transfer"])

    def test_an_error_carries_plaids_code_and_never_the_secret(self):
        def handler(request):
            return httpx.Response(400, json={"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED",
                                             "error_message": "the login details of this item have changed"})

        with pytest.raises(plaid.PlaidError) as exc:
            _client(handler).accounts("access-1")
        assert exc.value.code == "ITEM_LOGIN_REQUIRED" and exc.value.needs_reconnect
        assert "SECRET-VALUE" not in str(exc.value)

    def test_sync_reads_every_page(self):
        pages = [
            {"added": [{"transaction_id": "a"}], "modified": [], "removed": [], "next_cursor": "c1",
             "has_more": True, "accounts": [], "transactions_update_status": "HISTORICAL_UPDATE_COMPLETE"},
            {"added": [{"transaction_id": "b"}], "modified": [{"transaction_id": "m"}],
             "removed": [{"transaction_id": "r", "account_id": "x"}], "next_cursor": "c2", "has_more": False,
             "accounts": [{"account_id": "acc"}]},
        ]
        cursors = []

        def handler(request):
            body = json.loads(request.content)
            cursors.append(body.get("cursor"))
            return httpx.Response(200, json=pages[len(cursors) - 1])

        out = _client(handler).transactions_sync("access-1", "")
        assert [t["transaction_id"] for t in out["added"]] == ["a", "b"]
        assert out["next_cursor"] == "c2" and out["accounts"] == [{"account_id": "acc"}]
        assert cursors == [None, "c1"], "the first call has no cursor; the second continues from the first"

    def test_a_mutation_mid_pagination_restarts_from_the_first_cursor(self):
        calls = []

        def handler(request):
            body = json.loads(request.content)
            calls.append(body.get("cursor"))
            if len(calls) == 2:
                return httpx.Response(400, json={"error_type": "TRANSACTIONS_ERROR",
                                                 "error_code": "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION",
                                                 "error_message": "underlying data changed"})
            more = len(calls) == 1
            return httpx.Response(200, json={"added": [{"transaction_id": str(len(calls))}], "modified": [],
                                             "removed": [], "next_cursor": "next{}".format(len(calls)),
                                             "has_more": more, "accounts": []})

        out = _client(handler).transactions_sync("access-1", "start")
        assert calls == ["start", "next1", "start"]
        assert [t["transaction_id"] for t in out["added"]] == ["3"], "the failed loop's pages are discarded"

    def test_investment_activity_pages_until_the_total(self):
        def handler(request):
            body = json.loads(request.content)
            offset = body["options"]["offset"]
            page = [{"investment_transaction_id": str(i)} for i in range(offset, min(offset + 2, 3))]
            return httpx.Response(200, json={"investment_transactions": page, "securities": [],
                                             "total_investment_transactions": 3})

        out = _client(handler).investment_activity("access-1", "2025-01-01", "2026-11-01")
        assert [a["investment_transaction_id"] for a in out["activity"]] == ["0", "1", "2"]


class TestCategories:
    def test_every_one_of_plaids_categories_has_a_home(self):
        """Plaid's own list (tests/pfc_v2.csv, 2026-11-01): each detailed
        category becomes a kind or a category, never nothing."""
        with open(HERE / "pfc_v2.csv", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) >= 100
        homeless = []
        for row in rows:
            kind, category = categories.from_plaid(row["primary"], row["detailed"])
            if kind == "spend" and not category:
                homeless.append(row["detailed"])
        assert homeless == []

    def test_money_that_is_not_spending_gets_a_kind(self):
        assert categories.from_plaid("LOAN_PAYMENTS", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT") == ("card_payment", None)
        assert categories.from_plaid("TRANSFER_OUT", "TRANSFER_OUT_SAVINGS") == ("saving", None)
        assert categories.from_plaid("INCOME", "INCOME_SALARY") == ("income", None)
        assert categories.from_plaid("FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES") == ("spend", "groceries")

    def test_a_reason_names_the_kind_in_plain_words(self):
        assert categories.describe("FOOD_AND_DRINK_COFFEE") == "Coffee"
        assert categories.describe("ENTERTAINMENT_TV_AND_MOVIES") == "TV and movies"
        assert categories.describe("TRANSFER_OUT_SAVINGS") == "Savings"


class TestProbe:
    def test_it_names_settings_by_length_and_never_shows_a_value(self, monkeypatch, capsys):
        from apps.money import probe

        monkeypatch.setenv("PLAID_CLIENT_ID", "client-id-value")
        monkeypatch.setenv("PLAID_SECRET", "SECRET-VALUE")
        monkeypatch.delenv("PLAID_ENV", raising=False)
        assert probe.main() == 1
        out = capsys.readouterr().out
        assert "15 characters" in out and "12 characters" in out
        assert "SECRET-VALUE" not in out and "client-id-value" not in out
        assert "PLAID_ENV must be one of" in out

    def test_in_the_sandbox_it_pulls_sorts_and_removes_the_test_login(self, monkeypatch, capsys):
        from apps.money import probe

        monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
        monkeypatch.setenv("PLAID_SECRET", "secret")
        monkeypatch.setenv("PLAID_ENV", "sandbox")
        paths = []

        def handler(request):
            paths.append(request.url.path)
            answers = {
                "/link/token/create": {"link_token": "l"},
                "/sandbox/public_token/create": {"public_token": "public-sandbox"},
                "/item/public_token/exchange": {"access_token": "access-sandbox", "item_id": "item"},
                "/transactions/sync": {"added": [{"personal_finance_category": {
                    "primary": "FOOD_AND_DRINK", "detailed": "FOOD_AND_DRINK_COFFEE"}}],
                    "modified": [], "removed": [], "accounts": [{}], "next_cursor": "c", "has_more": False},
                "/liabilities/get": {"liabilities": {"credit": [{}]}, "accounts": []},
                "/item/remove": {},
            }
            return httpx.Response(200, json=answers[request.url.path])

        real = plaid.Client.__init__
        monkeypatch.setattr(plaid.Client, "__init__",
                            lambda self, config=None, transport=None: real(self, config,
                                                                          transport=httpx.MockTransport(handler)))
        assert probe.main() == 0
        out = capsys.readouterr().out
        assert "1 transactions" in out and "coffee" in out and "Removed the test login" in out
        # The statements step answered, not its catch-all: a NameError there once printed "not available" every run.
        assert "Card statements: 1" in out and "Loans: mortgage 0, student 0, loan 0, line_of_credit 0" in out
        assert "not available" not in out
        assert paths[-1] == "/item/remove"
