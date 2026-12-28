"""Merged shops and the bank's own words (roadmap X5, migration 023).

Two shops the bank names two ways, merged: their purchases show under one
name and count as one shop in Top shops, a shop's sheet, Activity's "every
purchase from this shop" and its rule; Unmerge and Undo part them. A shop
kept private is never merged, offered or listed (P1), and a merge whose shop
later turns private stops counting. The bank's original description is
asked for in every sync and never shown for a private purchase.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import merges, plaid, privacy, recurring, sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

COFFEE = dict(primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_COFFEE")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def shops(conn):
    """Blue Bottle as the bank names it two ways, monthly at one of them, and
    a bakery elsewhere."""
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    ids = insert(conn, *[plaid_tx(card, 6.5, "2026-{:02d}-04".format(m), merchant="Blue Bottle", tx_id="bb{}".format(m),
                                  **COFFEE) for m in (8, 9, 10)])
    ids += insert(conn, *[plaid_tx(card, 7.0, "2026-10-{:02d}".format(d), merchant="Blue Bottle Coffee Inc",
                                   tx_id="bbc{}".format(d), **COFFEE) for d in (12, 20)])
    ids += insert(conn, plaid_tx(card, 4.0, "2026-10-15", merchant="Balthazar Bakery", tx_id="bread", **COFFEE))
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, date(2026, 10, 31))
    conn.commit()
    key = lambda tx: store.transaction(conn, tx)["merchant_key"]  # noqa: E731
    return {"bb": key("bb10"), "bbc": key("bbc20"), "bread": key("bread"), "card": card}


def _merge(client, key, into, status=200):
    r = client.post("/api/money/shop-merges", json={"merchant_key": key, "into": into})
    assert r.status_code == status, r.text
    return r.json()


def _shops(client):
    return client.get("/api/money/spending/shops", params={"month": "2026-10", "today": "2026-10-31"}).json()["items"]


def _names(client):
    return {t["id"]: t["shown_name"] for t in client.get("/api/money/activity").json()["items"]}


class TestMerge:
    def test_two_shops_count_and_show_as_one(self, client, conn, shops):
        assert len([s for s in _shops(client) if s["name"].startswith("Blue Bottle")]) == 2
        done = _merge(client, shops["bbc"], shops["bb"])
        assert done["into"] == shops["bb"] and done["name"] == "Blue Bottle"
        names = _names(client)
        assert names["bbc12"] == names["bbc20"] == names["bb10"] == "Blue Bottle"
        # The bank's words stay.
        assert store.transaction(conn, "bbc12")["merchant_name"] == "Blue Bottle Coffee Inc"
        top = [s for s in _shops(client) if s["name"] == "Blue Bottle"]
        assert len(top) == 1 and top[0]["count"] == 3 and top[0]["spent"] == 20.5 and top[0]["key"] == shops["bb"]
        # Its sheet, by either key, is the one shop, and says what was merged in.
        for key in (shops["bb"], shops["bbc"]):
            sheet = client.get("/api/money/shops/{}".format(key), params={"month": "2026-10"}).json()
            assert sheet["key"] == shops["bb"] and sheet["count"] == 5 and sheet["name"] == "Blue Bottle"
            assert sheet["merged"] == [{"key": shops["bbc"], "name": "Blue Bottle Coffee Inc"}]
        # Every purchase from it, by either key.
        for key in (shops["bb"], shops["bbc"]):
            got = client.get("/api/money/activity", params={"shop": key}).json()["items"]
            assert sorted(t["id"] for t in got) == ["bb10", "bb8", "bb9", "bbc12", "bbc20"]
        # A name you give it reaches both.
        client.post("/api/money/transactions/bbc12/name", json={"name": "Blue Bottle (Soho)", "scope": "shop"})
        assert set(_names(client)[t] for t in ("bb8", "bbc20")) == {"Blue Bottle (Soho)"}
        assert conn.execute("SELECT merchant_key FROM shop_names").fetchall()[0][0] == shops["bb"]

    def test_undo_and_unmerge_part_them(self, client, shops):
        done = _merge(client, shops["bbc"], shops["bb"])
        assert client.post("/api/money/shop-merges/undo", json={"before": done["undo"]}).status_code == 200
        assert _names(client)["bbc12"] == "Blue Bottle Coffee Inc"
        _merge(client, shops["bbc"], shops["bb"])
        listed = client.get("/api/money/shop-merges").json()
        assert listed == {"items": [{"key": shops["bbc"], "into": shops["bb"], "bank_name": "Blue Bottle Coffee Inc",
                                     "name": "Blue Bottle", "count": 2}], "hidden": 0}
        parted = client.post("/api/money/shop-merges/unmerge", json={"merchant_key": shops["bbc"]})
        assert parted.status_code == 200
        assert _names(client)["bbc12"] == "Blue Bottle Coffee Inc"
        assert client.get("/api/money/shop-merges").json()["items"] == []
        client.post("/api/money/shop-merges/undo", json={"before": parted.json()["undo"]})
        assert _names(client)["bbc12"] == "Blue Bottle"

    def test_merging_into_a_merged_shop_goes_to_the_end_of_the_line(self, client, conn, shops):
        _merge(client, shops["bbc"], shops["bb"])
        second = _merge(client, shops["bb"], shops["bread"])
        rows = dict(conn.execute("SELECT merchant_key, into_key FROM shop_merges").fetchall())
        assert rows == {shops["bbc"]: shops["bread"], shops["bb"]: shops["bread"]}
        assert _names(client)["bbc12"] == "Balthazar Bakery"
        client.post("/api/money/shop-merges/undo", json={"before": second["undo"]})
        assert dict(conn.execute("SELECT merchant_key, into_key FROM shop_merges").fetchall()) == {
            shops["bbc"]: shops["bb"]}
        # Back the other way would be a loop: they're one already.
        _merge(client, shops["bb"], shops["bbc"], status=400)
        _merge(client, shops["bb"], shops["bb"], status=400)

    def test_the_one_shops_rule_covers_both(self, client, conn, shops):
        _merge(client, shops["bbc"], shops["bb"])
        # A rule made from either is the one shop's.
        made = client.post("/api/money/rules", json={"transaction_id": "bbc12", "category": "groceries"})
        assert made.status_code == 200 and made.json()["changed"] == 5
        assert [r[0] for r in conn.execute("SELECT merchant_key FROM rules")] == [shops["bb"]]
        assert client.get("/api/money/transactions/bbc20/rule").json()["rule"]["category"] == "groceries"
        assert client.get("/api/money/transactions/bb8/rule").json()["rule"]["category"] == "groceries"
        # A purchase arriving at the other name follows it.
        new = insert(conn, plaid_tx(shops["card"], 7.0, "2026-10-28", merchant="Blue Bottle Coffee Inc", tx_id="bbc28",
                                    **COFFEE))
        sorting.sort_new(conn, new, claude=False)
        assert store.transaction(conn, "bbc28")["category"] == "groceries"
        assert store.transaction(conn, "bbc28")["category_source"] == "rule"

    def test_its_recurring_payment_takes_the_name(self, client, conn, shops):
        assert conn.execute("SELECT name FROM recurring WHERE merchant_key = ?", (shops["bb"],)).fetchone()
        _merge(client, shops["bb"], shops["bbc"])
        assert [r[0] for r in conn.execute("SELECT name FROM recurring WHERE merchant_key = ?", (shops["bb"],))] \
            == ["Blue Bottle Coffee Inc"]
        client.post("/api/money/shop-merges/unmerge", json={"merchant_key": shops["bb"]})
        assert [r[0] for r in conn.execute("SELECT name FROM recurring WHERE merchant_key = ?", (shops["bb"],))] \
            == ["Blue Bottle"]

    def test_find_takes_words_in_the_body_and_leaves_out_this_shop(self, client, shops):
        found = client.post("/api/money/shops/find", json={"q": "blue", "not": shops["bb"]}).json()["items"]
        assert [s["key"] for s in found] == [shops["bbc"]] and found[0]["count"] == 2
        everything = client.post("/api/money/shops/find", json={"not": shops["bb"]}).json()["items"]
        assert {s["key"] for s in everything} == {shops["bbc"], shops["bread"]}
        _merge(client, shops["bbc"], shops["bb"])
        # Merged, they're one shop: it is not offered to itself.
        assert client.post("/api/money/shops/find", json={"q": "blue", "not": shops["bbc"]}).json()["items"] == []


class TestPrivate:
    def test_a_private_shop_is_never_merged_offered_or_named(self, client, conn, shops):
        conn.execute("UPDATE transactions SET private = 1, private_label = 'A gift' WHERE id = 'bread'")
        conn.commit()
        for key, into in ((shops["bread"], shops["bb"]), (shops["bb"], shops["bread"])):
            r = client.post("/api/money/shop-merges", json={"merchant_key": key, "into": into})
            assert r.status_code == 404 and "balthazar" not in r.text.lower()
        found = client.post("/api/money/shops/find", json={"q": "b"}).json()["items"]
        assert shops["bread"] not in [s["key"] for s in found]
        assert "balthazar" not in str(found).lower()

    def test_a_merge_whose_shop_turns_private_stops_counting(self, client, conn, shops):
        _merge(client, shops["bbc"], shops["bb"])
        conn.execute("UPDATE transactions SET private = 1, private_label = 'A gift' WHERE id = 'bbc20'")
        conn.commit()
        names = _names(client)
        assert names["bbc20"] == "A gift" and names["bbc12"] == "Blue Bottle Coffee Inc"
        top = _shops(client)
        assert [s["count"] for s in top if s["name"] == "Blue Bottle"] == [1]
        assert all("coffee inc" not in s["name"].lower() for s in top)
        listed = client.get("/api/money/shop-merges").json()
        assert listed == {"items": [], "hidden": 1}
        sheet = client.get("/api/money/shops/{}".format(shops["bb"]), params={"month": "2026-10"}).json()
        assert sheet["count"] == 3 and sheet["merged"] == []
        assert client.get("/api/money/shops/{}".format(shops["bbc"]), params={"month": "2026-10"}).status_code == 404
        # Nor can it be put back or unmerged while private.
        assert client.post("/api/money/shop-merges/unmerge", json={"merchant_key": shops["bbc"]}).status_code == 404


class TestTheBanksText:
    def test_sync_asks_for_it_and_it_is_kept(self, conn, shops):
        tx = plaid_tx(shops["card"], 3.0, "2026-10-30", merchant="Blue Bottle", tx_id="od")
        tx["original_description"] = "SQ *BLUE BOTTLE 0423 NEW YORK NY"
        store.upsert_transactions(conn, [tx])
        assert store.transaction(conn, "od")["original_description"] == "SQ *BLUE BOTTLE 0423 NEW YORK NY"
        # A changed purchase brings it too; one without it keeps nothing.
        tx["original_description"] = "SQ *BLUE BOTTLE 0423 NY"
        store.upsert_transactions(conn, [tx])
        assert store.transaction(conn, "od")["original_description"] == "SQ *BLUE BOTTLE 0423 NY"
        assert store.transaction(conn, "bb8")["original_description"] is None

    def test_the_sync_request_turns_it_on(self, monkeypatch):
        sent = []

        def post(self, path, body):
            sent.append((path, body))
            return {"added": [], "modified": [], "removed": [], "accounts": [], "next_cursor": "c1", "has_more": False}

        monkeypatch.setattr(plaid.Client, "_post", post)
        client = plaid.Client.__new__(plaid.Client)
        client.transactions_sync("access-sandbox-1", "")
        assert sent[0][0] == "/transactions/sync"
        assert sent[0][1]["options"]["include_original_description"] is True

    def test_never_for_a_private_purchase(self, client, conn, shops):
        conn.execute("UPDATE transactions SET original_description = 'SQ *BALTHAZAR 12', private = 1, "
                     "private_label = 'A gift' WHERE id = 'bread'")
        conn.execute("UPDATE transactions SET original_description = 'SQ *BLUE BOTTLE 0423' WHERE id = 'bb10'")
        conn.commit()
        rows = {t["id"]: t for t in client.get("/api/money/activity").json()["items"]}
        assert rows["bb10"]["original_description"] == "SQ *BLUE BOTTLE 0423"
        assert rows["bread"]["original_description"] is None
        assert "balthazar" not in client.get("/api/money/activity").text.lower()
        assert privacy.show(dict(store.transaction(conn, "bread")))["original_description"] is None
        # Search finds an ordinary one by it, never a private one.
        found = client.post("/api/money/search", json={"q": "0423"}).json()["items"]
        assert [t["id"] for t in found] == ["bb10"]
        assert client.post("/api/money/search", json={"q": "SQ *BALTHAZAR"}).json()["items"] == []


def test_merges_module_lists_nothing_private(conn, shops):
    merges.merge(conn, shops["bbc"], shops["bb"])
    conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES (?, 'A gift')", (shops["bb"],))
    assert merges.listing(conn) == {"items": [], "hidden": 1}
    assert merges.merged_into(conn, shops["bb"]) == []


class TestPrivacyRenamesStreams:
    """A merge's shop turning private stops the merge counting, so its
    partner's recurring payments must stop carrying the private shop's name
    (review, Nov 8), however the shop turned private."""

    def _gift(self, client, conn, shops):
        r = client.post("/api/money/shop-names", json={"merchant_key": shops["bbc"], "name": "Jordan gift shop"})
        assert r.status_code == 200, r.text
        _merge(client, shops["bb"], shops["bbc"])
        stream = conn.execute("SELECT name FROM recurring WHERE merchant_key = ?", (shops["bb"],)).fetchone()
        assert stream["name"] == "Jordan gift shop"

    def _streams(self, client):
        return client.get("/api/money/recurring").json()

    def test_a_private_purchase_at_the_partner(self, client, conn, shops):
        self._gift(client, conn, shops)
        assert client.post("/api/money/transactions/bbc20/private", json={"label": "A present"}).status_code == 200
        assert "Jordan gift shop" not in client.get("/api/money/recurring").text
        names = [s["name"] for s in self._streams(client)["items"]]
        assert "Blue Bottle" in names
        # Stored too, for Needs you and the review, which read the row.
        assert conn.execute("SELECT name FROM recurring WHERE merchant_key = ?",
                            (shops["bb"],)).fetchone()[0] == "Blue Bottle"
        # Ordinary again: the merge counts, and the name is back.
        privacy.make_public(conn, "bbc20")
        assert conn.execute("SELECT name FROM recurring WHERE merchant_key = ?",
                            (shops["bb"],)).fetchone()[0] == "Jordan gift shop"

    def test_a_purchase_a_plan_hides(self, client, conn, shops, monkeypatch):
        """Date Night hides a surprise's charge when Surprise is switched on, outside a sync."""
        self._gift(client, conn, shops)
        monkeypatch.setattr(sorting, "PLAN_LINKS", [lambda _conn, row: (
            {"key": "dining:1", "private": True, "label": "A plan"} if row["id"] == "bbc20" else None)])
        sorting.link_recent(conn, date(2026, 10, 25))
        assert store.transaction(conn, "bbc20")["private"] == 1
        assert conn.execute("SELECT name FROM recurring WHERE merchant_key = ?",
                            (shops["bb"],)).fetchone()[0] == "Blue Bottle"

    def test_the_private_list_and_a_shown_again_date(self, client, conn, shops):
        self._gift(client, conn, shops)
        # The private list writes the purchases itself: no rename runs, so
        # the stream is kept unnamed until one does.
        assert client.post("/api/money/private-shops", json={"transaction_id": "bbc12", "label": "Gift"}).json()["ok"]
        assert "Jordan gift shop" not in client.get("/api/money/recurring").text
        assert "Jordan gift shop" not in client.get("/api/money/signals").text
        # The next sync renames it, and it is listed again.
        recurring.detect(conn, date(2026, 10, 31))
        conn.commit()
        assert [s["name"] for s in self._streams(client)["items"] if s["merchant_key"] == shops["bb"]] == ["Blue Bottle"]
        # A purchase shown again on a date: the name follows it back.
        conn.execute("DELETE FROM private_shops")
        conn.execute("UPDATE transactions SET private = 1, private_source = 'you', private_until = '2026-11-01' "
                     "WHERE merchant_key = ?", (shops["bbc"],))
        privacy.reveal_due(conn, date(2026, 11, 8))
        assert conn.execute("SELECT name FROM recurring WHERE merchant_key = ?",
                            (shops["bb"],)).fetchone()[0] == "Jordan gift shop"


def test_use_the_banks_name_reaches_the_merged_shop(client, conn, shops):
    """The merge keeps the bank's name, not one you typed: taking yours back
    shows the bank's everywhere (review, Nov 8)."""
    r = client.post("/api/money/shop-names", json={"merchant_key": shops["bb"], "name": "My Coffee"})
    assert r.status_code == 200, r.text
    _merge(client, shops["bbc"], shops["bb"])
    assert _names(client)["bbc12"] == "My Coffee"
    assert client.delete("/api/money/shop-names/{}".format(r.json()["id"])).status_code == 200
    names = _names(client)
    assert names["bbc12"] == names["bb10"] == "Blue Bottle"
    assert "My Coffee" not in client.get("/api/money/activity").text


def test_undo_of_unmerge_goes_to_the_end_of_the_line(client, conn, shops):
    """Undo of an Unmerge, after the shop it was merged into was merged on:
    to that shop's end of the line, never two deep (review, Nov 8)."""
    _merge(client, shops["bbc"], shops["bb"])
    parted = client.post("/api/money/shop-merges/unmerge", json={"merchant_key": shops["bbc"]}).json()
    _merge(client, shops["bb"], shops["bread"])
    assert client.post("/api/money/shop-merges/undo", json={"before": parted["undo"]}).status_code == 200
    assert dict(conn.execute("SELECT merchant_key, into_key FROM shop_merges").fetchall()) == {
        shops["bbc"]: shops["bread"], shops["bb"]: shops["bread"]}
    assert store.shop_key(conn, shops["bbc"]) == shops["bread"]
    sheet = client.get("/api/money/shops/{}".format(shops["bread"]), params={"month": "2026-10"}).json()
    assert sheet["count"] == 6
    assert len([s for s in _shops(client) if s["key"] == shops["bread"]]) == 1


def test_undo_of_unmerge_into_its_own_partner_is_refused(client, conn, shops):
    """A shop put back into one now merged into it would be its own shop."""
    _merge(client, shops["bbc"], shops["bb"])
    parted = client.post("/api/money/shop-merges/unmerge", json={"merchant_key": shops["bbc"]}).json()
    _merge(client, shops["bb"], shops["bbc"])
    assert client.post("/api/money/shop-merges/undo", json={"before": parted["undo"]}).status_code == 400
    assert dict(conn.execute("SELECT merchant_key, into_key FROM shop_merges").fetchall()) == {
        shops["bb"]: shops["bbc"]}


def test_undo_of_unmerge_brings_shops_merged_into_it(client, conn, shops):
    """Shops merged into the one put back come along, as a merge brings them."""
    _merge(client, shops["bb"], shops["bread"])
    parted = client.post("/api/money/shop-merges/unmerge", json={"merchant_key": shops["bb"]}).json()
    _merge(client, shops["bbc"], shops["bb"])
    assert client.post("/api/money/shop-merges/undo", json={"before": parted["undo"]}).status_code == 200
    assert dict(conn.execute("SELECT merchant_key, into_key FROM shop_merges").fetchall()) == {
        shops["bbc"]: shops["bread"], shops["bb"]: shops["bread"]}
