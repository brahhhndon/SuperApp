"""Names containing… and a faster review (2026-11-06): a rule on the
bank's own words for a shop that comes through under many names, and "Mark
all looked over" for the 2,748 waiting."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting, store, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

AMZ = dict(primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")


def _row(conn, tx):
    return store.transaction(conn, tx)


def _amazon(card, day, amount, raw, merchant=None):
    return plaid_tx(card, amount, day, merchant=merchant, name=raw, entity=None, **AMZ)


class TestNamesContaining:
    def test_one_rule_catches_every_spelling_now_and_later(self, conn, client, card):
        a, b = insert(conn, _amazon(card, "2026-10-01", 30, "AMZN MKTP US*2K4"),
                      _amazon(card, "2026-10-09", 12, "AMZN Mktp US*9Q1"))
        sorting.sort_new(conn, [a, b], claude=False)
        conn.commit()
        preview = client.post("/api/money/name-rules/preview", json={"pattern": "amzn mktp", "category": "shopping"})
        assert preview.json()["matches"] == 2
        r = client.post("/api/money/name-rules", json={"transaction_id": a, "pattern": " AMZN  MKTP ",
                                                        "category": "shopping"}).json()
        assert r["ok"] and r["id"]
        assert (_row(conn, a)["category"], _row(conn, b)["category"]) == ("shopping", "shopping")
        assert _row(conn, a)["category_reason"] == "Your rule: names containing “AMZN MKTP”"
        [c] = insert(conn, _amazon(card, "2026-11-02", 18, "AMZN MKTP US*7Z0"))
        sorting.sort_new(conn, [c], claude=False)
        row = _row(conn, c)
        assert (row["category"], row["category_source"], row["guess"]) == ("shopping", "rule", 0)

    def test_the_longest_words_win_and_a_shops_own_rule_beats_both(self, conn, client, card):
        client.post("/api/money/name-rules", json={"pattern": "AMZN", "category": "shopping"})
        client.post("/api/money/name-rules", json={"pattern": "AMZN PRIME", "category": "subscriptions"})
        [prime] = insert(conn, _amazon(card, "2026-11-01", 14.99, "AMZN PRIME*AB12"))
        sorting.sort_new(conn, [prime], claude=False)
        conn.commit()
        assert _row(conn, prime)["category"] == "subscriptions"
        [fresh] = insert(conn, plaid_tx(card, 40, "2026-11-03", merchant="Amazon Fresh", name="AMZN FRESH 123", **AMZ))
        sorting.sort_new(conn, [fresh], claude=False)
        conn.commit()
        client.post("/api/money/rules", json={"transaction_id": fresh, "category": "groceries"})
        [again] = insert(conn, plaid_tx(card, 22, "2026-11-04", merchant="Amazon Fresh", name="AMZN FRESH 456", **AMZ))
        sorting.sort_new(conn, [again], claude=False)
        conn.commit()
        assert _row(conn, again)["category"] == "groceries"
        # A later name rule doesn't move what the shop's own rule filed.
        client.post("/api/money/name-rules", json={"pattern": "AMZN FRESH", "category": "home"})
        assert _row(conn, again)["category"] == "groceries"

    def test_what_you_chose_by_hand_stays(self, conn, client, card):
        a, b = insert(conn, _amazon(card, "2026-10-01", 30, "AMZN MKTP 1"), _amazon(card, "2026-10-02", 9, "AMZN MKTP 2"))
        sorting.sort_new(conn, [a, b], claude=False)
        conn.commit()
        client.patch("/api/money/transactions/{}".format(b), json={"category": "gifts"})
        r = client.post("/api/money/name-rules", json={"pattern": "AMZN", "category": "home"}).json()
        assert r["changed"] == 1 and (_row(conn, a)["category"], _row(conn, b)["category"]) == ("home", "gifts")

    def test_too_short_or_a_missing_category_is_refused(self, client):
        assert client.post("/api/money/name-rules", json={"pattern": "AM", "category": "shopping"}).status_code == 400
        assert client.post("/api/money/name-rules", json={"pattern": "AMZN", "category": "nope"}).status_code == 400

    def test_never_from_a_private_purchase_and_never_naming_one(self, conn, client, card):
        [gift] = insert(conn, _amazon(card, "2026-11-01", 200, "TIFFANY NYC 0042"))
        sorting.sort_new(conn, [gift], claude=False)
        conn.execute("UPDATE transactions SET private=1, private_label='A present' WHERE id=?", (gift,))
        conn.commit()
        assert client.post("/api/money/name-rules", json={"transaction_id": gift, "pattern": "TIFFANY",
                                                           "category": "gifts"}).status_code == 400
        assert client.post("/api/money/name-rules/preview", json={"transaction_id": gift, "pattern": "TIFFANY"}).status_code == 400
        # Words made elsewhere that match it stay on the server.
        client.post("/api/money/name-rules", json={"pattern": "TIFFANY", "category": "gifts"})
        names = client.get("/api/money/rules").json()["names"]
        assert names[0]["pattern"] is None and "TIFFANY" not in str(names)

    def test_words_naming_a_private_shop_any_way_stay_on_the_server(self, conn, client, card):
        # The bank's words differ from the shop's name ("CB*NYC" is Catbird),
        # and the shop has a purchase that isn't private as well as one that is.
        gift, other = insert(conn, plaid_tx(card, 186, "2026-11-01", merchant="Catbird", name="CB*NYC 0042"),
                             plaid_tx(card, 24, "2026-11-03", merchant="Catbird", name="CATBIRD BKLYN"))
        sorting.sort_new(conn, [gift, other], claude=False)
        conn.execute("UPDATE transactions SET private=1, private_label='A present' WHERE id=?", (gift,))
        conn.commit()
        for words in ("Catbird", "CATBIRD BK"):
            assert client.post("/api/money/name-rules", json={"transaction_id": other, "pattern": words,
                                                               "category": "gifts"}).status_code == 200
        names = client.get("/api/money/rules").json()["names"]
        assert [n["pattern"] for n in names] == [None, None] and "catbird" not in str(names).lower()

    def test_settings_changes_and_removes_one(self, conn, client, card):
        [a] = insert(conn, _amazon(card, "2026-10-01", 30, "AMZN MKTP 1"))
        sorting.sort_new(conn, [a], claude=False)
        conn.commit()
        rule = client.post("/api/money/name-rules", json={"pattern": "AMZN", "category": "shopping"}).json()["id"]
        assert client.get("/api/money/rules").json()["names"] == [
            {"id": rule, "pattern": "AMZN", "category": "shopping", "category_name": "Shopping",
             "flag": 0, "amount_min": None, "amount_max": None, "account_id": None, "covers": 1}]
        assert client.patch("/api/money/name-rules/{}".format(rule), json={"category": "home"}).json()["changed"] == 1
        assert _row(conn, a)["category"] == "home"
        assert client.delete("/api/money/name-rules/{}".format(rule)).status_code == 200
        assert client.get("/api/money/rules").json()["names"] == []


class TestMarkAllLookedOver:
    def test_marks_the_filtered_set_and_undo_puts_them_back(self, conn, client, card):
        ids = insert(conn, *[plaid_tx(card, 5 + i, "2026-11-0{}".format(i + 1)) for i in range(3)],
                     plaid_tx(card, 50, "2026-10-15"))
        sorting.sort_new(conn, ids, claude=False)
        conn.commit()
        assert views.activity(conn)["summary"]["unreviewed"] == 4
        r = client.post("/api/money/review/accept-all", json={"start": "2026-11-01", "end": "2026-11-30"}).json()
        assert r["accepted"] == 3 and sorted(r["ids"]) == sorted(ids[:3])
        assert views.activity(conn)["summary"]["unreviewed"] == 1
        assert client.post("/api/money/review/unaccept", json={"ids": r["ids"]}).json() == {"restored": 3}
        assert views.activity(conn)["summary"]["unreviewed"] == 4

    def test_words_narrow_it_too(self, conn, client, card):
        ids = insert(conn, plaid_tx(card, 5, "2026-11-01", merchant="Blue Bottle"),
                     plaid_tx(card, 7, "2026-11-01", merchant="Joe Coffee"))
        sorting.sort_new(conn, ids, claude=False)
        conn.commit()
        r = client.post("/api/money/review/accept-all", json={"q": "joe"}).json()
        assert r["ids"] == [ids[1]]

    def test_totals_say_net(self, conn, card):
        # Pay arrives in checking (on a card, money back is a refund).
        checking = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Checking")
        ids = insert(conn, plaid_tx(card, 40, "2026-11-01"),
                     plaid_tx(checking, -100, "2026-11-02", merchant="Payroll", primary="INCOME",
                              detailed="INCOME_WAGES"))
        sorting.sort_new(conn, ids, claude=False)
        s = views.activity(conn)["summary"]
        assert (s["count"], s["spent"], s["income"], s["net"]) == (2, 40, 100, 60)
