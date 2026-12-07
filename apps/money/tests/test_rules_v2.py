"""Rules, version 2 (roadmap X8, migration 016): a rule can flag what it
sorts for review, can match only an amount range or one account, and moves
purchases already here only after a preview, and only the ones kept ticked.
Rules made before keep sorting exactly as they did."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import batch, sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

GROCER = dict(merchant="Whole Foods", primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_RESTAURANT")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def cards(conn):
    amex = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    chase = add_account(conn, add_login(conn, "Chase"), "chase", "credit", "credit card", name="Sapphire")
    return amex, chase


def _row(conn, tx):
    r = store.transaction(conn, tx)
    return r["category"], r["category_source"], r["guess"]


def _sorted(conn, *txs):
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    return ids


def _rule(client, tx, **body):
    r = client.post("/api/money/rules", json=dict(transaction_id=tx, **body))
    assert r.status_code == 200, r.text
    return r.json()


class TestFlagForReview:
    def test_a_flagged_rule_sorts_it_and_still_puts_it_in_need_you(self, client, conn, cards):
        [first] = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", **GROCER))
        _rule(client, first, category="groceries", flag=True)
        [later] = _sorted(conn, plaid_tx(cards[0], 64, "2026-11-02", **GROCER))
        assert _row(conn, later) == ("groceries", "rule", 1)
        assert store.transaction(conn, later)["category_reason"] == sorting.FLAG_REASON
        assert later in [t["id"] for t in client.get("/api/money/review").json()["need_you"]]
        # Approving it is Accept, as for any guess.
        client.post("/api/money/review/accept", json={"ids": [later]})
        assert _row(conn, later) == ("groceries", "rule", 0)

    def test_the_nightly_accept_leaves_a_flagged_one_for_you(self, client, conn, cards):
        [first] = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", **GROCER))
        _rule(client, first, category="groceries", flag=True)
        [later] = _sorted(conn, plaid_tx(cards[0], 64, "2026-10-02", **GROCER))
        old = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute("UPDATE transactions SET first_seen = ?, updated_at = ? WHERE id = ?", (old, old, later))
        conn.commit()
        batch.auto_accept(conn)
        assert store.transaction(conn, later)["looked_at"] is None

    def test_a_flagged_name_rule_too(self, client, conn, cards):
        [first] = _sorted(conn, plaid_tx(cards[0], 30, "2026-10-01", merchant=None, name="AMZN MKTP US*1"))
        r = client.post("/api/money/name-rules", json={"pattern": "AMZN MKTP", "category": "shopping", "flag": True})
        assert r.status_code == 200, r.text
        [later] = _sorted(conn, plaid_tx(cards[0], 31, "2026-11-01", merchant=None, name="AMZN MKTP US*2"))
        assert _row(conn, later) == ("shopping", "rule", 1)
        assert store.transaction(conn, later)["category_reason"].endswith("flagged to look over")


class TestConditions:
    def test_an_amount_range_files_only_what_fits(self, client, conn, cards):
        [first] = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", **GROCER))
        _rule(client, first, category="groceries", amount_min=50, amount_max=200)
        small, big, inside = _sorted(conn, plaid_tx(cards[0], 12, "2026-11-01", **GROCER),
                                     plaid_tx(cards[0], 400, "2026-11-02", **GROCER),
                                     plaid_tx(cards[0], 200, "2026-11-03", **GROCER))
        assert _row(conn, inside)[:2] == ("groceries", "rule")
        assert _row(conn, small)[1] != "rule" and _row(conn, big)[1] != "rule"

    def test_one_end_of_the_range_may_be_open(self, client, conn, cards):
        [first] = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", **GROCER))
        _rule(client, first, category="groceries", amount_min=50)
        cheap, dear = _sorted(conn, plaid_tx(cards[0], 49, "2026-11-01", **GROCER),
                              plaid_tx(cards[0], 5000, "2026-11-02", **GROCER))
        assert _row(conn, cheap)[1] != "rule" and _row(conn, dear)[:2] == ("groceries", "rule")

    def test_an_account_files_only_that_accounts(self, client, conn, cards):
        amex, chase = cards
        [first] = _sorted(conn, plaid_tx(amex, 80, "2026-10-01", **GROCER))
        _rule(client, first, category="groceries", account_id=chase)
        on_amex, on_chase = _sorted(conn, plaid_tx(amex, 60, "2026-11-01", **GROCER),
                                    plaid_tx(chase, 60, "2026-11-02", **GROCER))
        assert _row(conn, on_chase)[:2] == ("groceries", "rule") and _row(conn, on_amex)[1] != "rule"

    def test_a_name_rule_with_conditions_falls_through_to_a_shorter_one_that_fits(self, client, conn, cards):
        _sorted(conn, plaid_tx(cards[0], 30, "2026-10-01", merchant=None, name="AMZN MKTP US*1"))
        client.post("/api/money/name-rules", json={"pattern": "AMZN MKTP", "category": "home", "amount_min": 100})
        client.post("/api/money/name-rules", json={"pattern": "AMZN", "category": "shopping"})
        small, big = _sorted(conn, plaid_tx(cards[0], 20, "2026-11-01", merchant=None, name="AMZN MKTP US*2"),
                             plaid_tx(cards[0], 150, "2026-11-02", merchant=None, name="AMZN MKTP US*3"))
        assert _row(conn, small)[0] == "shopping" and _row(conn, big)[0] == "home"

    def test_rules_made_before_keep_working_and_a_purchase_keeps_its_conditions(self, client, conn, cards):
        [first] = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", **GROCER))
        sorting.make_rule(conn, store.transaction(conn, first)["merchant_key"], "groceries", label="Whole Foods")
        conn.commit()
        [later] = _sorted(conn, plaid_tx(cards[0], 9, "2026-11-02", **GROCER))
        assert _row(conn, later) == ("groceries", "rule", 0)
        rule = client.get("/api/money/rules").json()["items"][0]
        assert (rule["flag"], rule["amount_min"], rule["amount_max"], rule["account_id"]) == (0, None, None, None)
        # Conditions set in Settings survive the sheet's "Always use" later.
        client.patch("/api/money/rules/{}".format(rule["id"]), json={"amount_min": 20, "flag": True})
        _rule(client, first, category="home")
        rule = client.get("/api/money/rules").json()["items"][0]
        assert (rule["category"], rule["amount_min"], rule["flag"]) == ("home", 20, 1)

    @pytest.mark.parametrize("body, words", [
        ({"amount_min": 90, "amount_max": 20}, "smaller amount to the larger"),
        ({"amount_min": 0}, "above $0"),
        ({"amount_max": "lots"}, "dollar amounts"),
        ({"account_id": "nope"}, "no account"),
    ])
    def test_nonsense_is_a_400_that_says_why(self, client, conn, cards, body, words):
        [first] = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", **GROCER))
        r = client.post("/api/money/rules", json=dict(transaction_id=first, category="groceries", **body))
        assert r.status_code == 400 and words in r.text


class TestPreviewAndPick:
    def test_the_preview_lists_what_would_move_and_only_the_ticked_ones_do(self, client, conn, cards):
        a, b, c, mine = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", **GROCER),
                                plaid_tx(cards[0], 60, "2026-10-08", **GROCER),
                                plaid_tx(cards[0], 300, "2026-10-09", **GROCER),
                                plaid_tx(cards[0], 40, "2026-10-10", **GROCER))
        client.patch("/api/money/transactions/{}".format(mine), json={"category": "home"})
        preview = client.post("/api/money/rules/preview", json={"transaction_id": a, "category": "groceries"}).json()
        assert sorted(i["id"] for i in preview["items"]) == sorted([a, b, c])   # never one you chose
        assert preview["would_change"] == 3 and preview["would_change_total"] == 440.0
        assert preview["items"][0]["name"] == "WHOLE FOODS" and preview["items"][0]["merchant_name"] == "Whole Foods"
        # With a range, the big one is out.
        ranged = client.post("/api/money/rules/preview",
                             json={"transaction_id": a, "category": "groceries", "amount_max": 100}).json()
        assert sorted(i["id"] for i in ranged["items"]) == sorted([a, b])
        # b unticked: a moves, b stays where it was.
        made = _rule(client, a, category="groceries", amount_max=100, only=[a])
        assert made["changed"] == 1
        assert _row(conn, a)[0] == "groceries" and _row(conn, b)[0] != "groceries"
        assert _row(conn, c)[0] != "groceries" and _row(conn, mine)[0] == "home"

    def test_a_changed_rule_is_previewed_by_its_id_and_applied_to_the_ticks(self, client, conn, cards):
        a, b = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", **GROCER), plaid_tx(cards[0], 60, "2026-10-08", **GROCER))
        rule = _rule(client, a, category="groceries")["id"]
        preview = client.post("/api/money/rules/preview", json={"rule_id": rule, "category": "shopping"}).json()
        assert {i["id"] for i in preview["items"]} == {a, b}
        r = client.patch("/api/money/rules/{}".format(rule), json={"category": "shopping", "only": [b]})
        assert r.status_code == 200
        assert (_row(conn, a)[0], _row(conn, b)[0]) == ("groceries", "shopping")
        # Changing only the conditions keeps the category; nothing ticked, nothing moves.
        r = client.patch("/api/money/rules/{}".format(rule), json={"flag": True, "only": []})
        assert r.status_code == 200
        assert client.get("/api/money/rules").json()["items"][0]["category"] == "shopping"

    def test_a_name_rules_preview_lists_its_purchases_and_takes_ticks(self, client, conn, cards):
        a, b = _sorted(conn, plaid_tx(cards[0], 30, "2026-10-01", merchant=None, name="AMZN MKTP US*1"),
                       plaid_tx(cards[0], 130, "2026-10-02", merchant=None, name="AMZN MKTP US*2"))
        preview = client.post("/api/money/name-rules/preview",
                              json={"pattern": "AMZN MKTP", "category": "home", "amount_min": 100}).json()
        assert [i["id"] for i in preview["items"]] == [b] and preview["would_change"] == 1
        made = client.post("/api/money/name-rules", json={"pattern": "AMZN MKTP", "category": "home", "only": []}).json()
        assert made["changed"] == 0 and _row(conn, a)[0] != "home"
        by_id = client.post("/api/money/name-rules/preview", json={"rule_id": made["id"]}).json()
        assert {i["id"] for i in by_id["items"]} == {a, b}

    def test_a_private_purchase_in_a_preview_is_its_label(self, client, conn, cards):
        a, b = _sorted(conn, plaid_tx(cards[0], 80, "2026-10-01", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                                      detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
                       plaid_tx(cards[0], 60, "2026-10-08", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                                detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
        conn.execute("UPDATE transactions SET private = 1, private_label = 'A present', note = 'her ring' WHERE id = ?", (b,))
        conn.commit()
        preview = client.post("/api/money/rules/preview", json={"transaction_id": a, "category": "gifts"})
        text = preview.text.lower()
        assert "a present" in text and "her ring" not in text
        hidden = next(i for i in preview.json()["items"] if i["id"] == b)
        assert hidden["name"] == "A present" and hidden["merchant_name"] is None

    def test_preview_holds_at_most_a_page_but_counts_them_all(self, client, conn, cards):
        ids = _sorted(conn, *[plaid_tx(cards[0], 10 + i, "2026-09-{:02d}".format(1 + i % 28), **GROCER)
                              for i in range(sorting.PREVIEW_MOST + 5)])
        preview = client.post("/api/money/rules/preview", json={"transaction_id": ids[0], "category": "home"}).json()
        assert len(preview["items"]) == sorting.PREVIEW_MOST and preview["would_change"] == len(ids)


def test_the_migration_adds_empty_columns(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(rules)")}
    assert {"flag", "amount_min", "amount_max", "account_id"} <= cols
    cols = {r[1] for r in conn.execute("PRAGMA table_info(name_rules)")}
    assert {"flag", "amount_min", "amount_max", "account_id"} <= cols
