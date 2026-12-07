"""Settings' "Your changes" (GET /changes, changes.py; 2026-11-08: "Which
purchases and vendors have been marked as private? Can I mark a single
purchase private from a non-private vendor?").

Every change, grouped and counted. Privacy is checked the way the lists it
comes from check it: a private shop named only behind Face ID; a private
purchase by its label; a rename, rule or merge for a shop kept private only
counted; the partner's accounts listed for him in the app, labeled.
"""

from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import db, merges, names, passkeys, recurring, sorting, splits, store, tags
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

# What must never show while Face ID is closed: the private list's shop, and
# the shop of the one purchase private on its own, with the names given them.
LOCKED_SECRETS = ("catbird", "tiffany", "sparkle")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def world(conn):
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    theirs = add_account(conn, add_login(conn, "Chase"), "hers", "credit", "credit card", name="Sapphire",
                         owner="partner")
    ids = insert(conn,
                 plaid_tx(card, 186.0, "2026-10-28", merchant="Catbird", tx_id="ring"),
                 plaid_tx(card, 90.0, "2026-09-28", merchant="Catbird", tx_id="ring2"),
                 plaid_tx(card, 420.0, "2026-10-20", merchant="Tiffany", tx_id="gift"),
                 plaid_tx(card, 60.0, "2026-10-02", merchant="Tiffany", tx_id="tiffany-ordinary"),
                 plaid_tx(card, 42.0, "2026-10-25", merchant="Trader Joes", tx_id="tj"),
                 plaid_tx(card, 12.0, "2026-10-24", merchant="Joes Pizza", tx_id="pizza"),
                 plaid_tx(card, 6.5, "2026-10-03", merchant="Blue Bottle", tx_id="bb"),
                 plaid_tx(card, 7.0, "2026-10-12", merchant="Blue Bottle Coffee Inc", tx_id="bbc"),
                 plaid_tx(theirs, 30.0, "2026-10-22", merchant="Sephora", tx_id="theirs"))
    sorting.sort_new(conn, ids, claude=False)
    key = lambda tx: store.transaction(conn, tx)["merchant_key"]  # noqa: E731
    # Named before they were private (the routes refuse a private one's).
    conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES (?, 'Sparkle Jewelers')", (key("ring"),))
    conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES (?, 'Trader Joe’s')", (key("tj"),))
    # Catbird: every purchase private (the private list), with a rule.
    conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES (?, 'Christmas present')", (key("ring"),))
    conn.execute("UPDATE transactions SET private = 1, private_source = 'shop', private_label = 'Christmas present' "
                 "WHERE merchant_key = ?", (key("ring"),))
    sorting.make_rule(conn, key("ring"), "gifts", label="Catbird")
    # Tiffany: one purchase private on its own; the shop is otherwise ordinary.
    conn.execute("UPDATE transactions SET private = 1, private_source = 'you', private_label = 'Anniversary', "
                 "note = 'tiffany heart', private_until = '2026-12-25' WHERE id = 'gift'")
    tags.set_for(conn, "gift", ["tiffany-gift"])
    # Ordinary changes: a name of its own, a hand sort, a note, a tag, a split, a merge, a rule.
    conn.execute("UPDATE transactions SET own_name = 'Party food' WHERE id = 'pizza'")
    conn.execute("UPDATE transactions SET category = 'groceries', category_source = 'you' WHERE id = 'tj'")
    conn.execute("UPDATE transactions SET kind = 'transfer', kind_source = 'you' WHERE id = 'bb'")
    conn.execute("UPDATE transactions SET note = 'for the office' WHERE id = 'tj'")
    tags.set_for(conn, "tj", ["work"])
    splits.set_lines(conn, "tj", [{"amount": 30, "category": "groceries"}, {"amount": 12, "category": "home"}])
    merges.merge(conn, key("bbc"), key("bb"))
    sorting.make_rule(conn, key("tj"), "groceries", label="Trader Joes")
    # The partner's purchase, noted.
    conn.execute("UPDATE transactions SET note = 'birthday dinner' WHERE id = 'theirs'")
    conn.commit()
    return {"key": key}


def _changes(client, token=None):
    headers = {passkeys.HEADER: token} if token else {}
    response = client.get("/api/money/changes", headers=headers, params={"today": "2026-11-08"})
    assert response.status_code == 200, response.text
    return response.json()


def _group(body, group_id):
    return next(g for g in body["groups"] if g["id"] == group_id)


def _part(body, group_id, part_id):
    return next((p for p in _group(body, group_id)["parts"] if p["id"] == part_id), None)


class TestPrivate:
    def test_locked_counts_the_shops_and_lists_the_purchase_by_its_label(self, client, world):
        body = _changes(client)
        assert body["locked"] is True
        shops = _part(body, "private", "shops")
        assert shops["title"] == "Every purchase from this shop"
        assert shops["count"] == 1 and shops["items"] == []
        alone = _part(body, "private", "purchases")
        assert alone["title"] == "Just this purchase"
        assert alone["count"] == 1
        [item] = alone["items"]
        assert item["id"] == "gift" and item["title"] == "Anniversary" and item["private"] is True
        assert item["until"] == "2026-12-25" and item["amount"] == 420.0
        assert "shop" not in item
        text = client.get("/api/money/changes").text.lower()
        for secret in LOCKED_SECRETS + ("heart", "tiffany-gift"):
            assert secret not in text, secret

    def test_face_id_opens_the_names(self, client, conn, world):
        token = passkeys.grant(conn)["token"]
        conn.commit()
        body = _changes(client, token)
        assert body["locked"] is False
        [shop] = _part(body, "private", "shops")["items"]
        assert shop["shop"] == "Catbird" and shop["label"] == "Christmas present" and shop["count"] == 2
        [item] = _part(body, "private", "purchases")["items"]
        assert item["shop"] == "Tiffany" and item["title"] == "Anniversary"

    def test_a_stale_unlock_stays_locked(self, client, conn, world):
        body = _changes(client, "not-a-token")
        assert body["locked"] is True and _part(body, "private", "shops")["items"] == []

    def test_face_id_off_is_open_as_the_private_list_is(self, client, conn, world):
        db.set_setting(conn, "face_id", "off")
        conn.commit()
        assert _changes(client)["locked"] is False
        assert client.get("/api/money/private-shops").json()["locked"] is False

    def test_a_private_rule_counts_as_every_purchase_from_its_shop(self, client, conn, world):
        sorting.make_rule(conn, world["key"]("tj"), "groceries", label="Trader Joes", private=True,
                          private_label="Groceries run")
        conn.commit()
        body = _changes(client)
        assert _part(body, "private", "shops")["count"] == 2
        assert "trader" not in json.dumps(_group(body, "private")).lower()
        # Its rule and its name are now a private shop's: counted, not listed.
        assert _part(body, "sorting", "rules")["items"] == []
        assert _part(body, "names", "shops")["items"] == []


class TestKeptPrivateShopsAreNeverNamedElsewhere:
    def test_its_rename_rule_and_merge_are_counted_not_listed(self, client, conn, world):
        # A merge made while it was ordinary, then the shop turned private.
        conn.execute("INSERT INTO shop_merges (merchant_key, into_key, name) VALUES (?, ?, 'Trader Joe’s')",
                     ("n:catbird-old", world["key"]("ring")))
        conn.commit()
        body = _changes(client)
        renamed = _part(body, "names", "shops")
        assert [s["title"] for s in renamed["items"]] == ["Trader Joe’s"]
        assert renamed["hidden"] == 1
        rules = _part(body, "sorting", "rules")
        assert [r["title"] for r in rules["items"]] == ["Trader Joe’s"]
        assert rules["hidden"] == 1
        merged = _part(body, "names", "merges")
        assert [m["title"] for m in merged["items"]] == ["Blue Bottle Coffee Inc"]
        assert merged["hidden"] == 1
        everything = client.get("/api/money/changes").text.lower()
        for secret in LOCKED_SECRETS:
            assert secret not in everything, secret

    def test_words_that_would_match_a_private_purchase_are_counted(self, client, conn, world):
        conn.execute("INSERT INTO name_rules (pattern, category) VALUES ('CATB', 'gifts')")
        conn.execute("INSERT INTO name_rules (pattern, category) VALUES ('PIZZA', 'eating_out')")
        conn.commit()
        part = _part(_changes(client), "sorting", "name_rules")
        assert [r["title"] for r in part["items"]] == ["Names containing “PIZZA”"]
        assert part["hidden"] == 1

    def test_a_private_streams_decision_is_counted(self, client, conn, world):
        recurring.mark(conn, store.transaction(conn, "ring"), "monthly", "subscription", date(2026, 10, 31))
        conn.commit()
        part = _part(_changes(client), "sorting", "recurring")
        assert part["items"] == [] and part["hidden"] == 1


class TestEverythingElse:
    def test_names_sorting_notes_and_tags(self, client, world):
        body = _changes(client)
        [own] = _part(body, "names", "purchases")["items"]
        assert own["title"] == "Party food" and own["sub"] == "Shop: Joes Pizza"
        assert [t["id"] for t in _part(body, "sorting", "by_hand")["items"]] == ["tj"]
        [kind] = _part(body, "sorting", "kinds")["items"]
        assert kind["id"] == "bb" and kind["sub"] == "Transfer"
        [split] = _part(body, "notes", "splits")["items"]
        assert split["id"] == "tj" and split["sub"] == "In 2 parts"
        notes = {n["id"]: n["sub"] for n in _part(body, "notes", "notes")["items"]}
        assert notes == {"tj": "for the office", "gift": "A note, kept private", "theirs": "birthday dinner"}
        tagged = {t["id"]: t["sub"] for t in _part(body, "notes", "tags")["items"]}
        assert tagged == {"tj": "work", "gift": "Tags kept private"}
        assert body["count"] == sum(g["count"] for g in body["groups"])

    def test_the_partners_purchase_is_listed_for_him_with_its_account_labeled(self, client, conn, world):
        body = _changes(client)
        theirs = next(n for n in _part(body, "notes", "notes")["items"] if n["id"] == "theirs")
        assert theirs["title"] == "Sephora"
        assert theirs["account"] == "Sapphire ••0000 · {}'s".format(db.partner_name(conn))

    def test_recurring_decisions_and_other_changes(self, client, conn, world):
        recurring.mark(conn, store.transaction(conn, "tj"), "monthly", "subscription", date(2026, 10, 31))
        stream = conn.execute("SELECT id FROM recurring WHERE source = 'you'").fetchone()[0]
        recurring.answer(conn, stream, "not_one")
        conn.execute("UPDATE accounts SET hidden = 1 WHERE id = 'amex'")
        conn.execute("UPDATE categories SET hidden = 1 WHERE id = 'coffee'")
        conn.execute("UPDATE categories SET target = 600 WHERE id = 'groceries'")
        conn.execute("INSERT INTO dismissed (item_id, until, at) VALUES ('dup:x', NULL, '2026-11-01')")
        conn.execute("INSERT INTO dismissed (item_id, until, at) VALUES ('old', '2026-11-01', '2026-10-01')")
        conn.commit()
        body = _changes(client)
        [s] = _part(body, "sorting", "recurring")["items"]
        assert s["id"] == stream and s["sub"] == "Not recurring"
        assert [a["id"] for a in _part(body, "other", "accounts")["items"]] == ["amex"]
        assert [c["title"] for c in _part(body, "other", "categories")["items"]] == ["Eating out › Coffee"]
        assert [t["title"] for t in _part(body, "other", "targets")["items"]] == ["Groceries"]
        dismissed = _part(body, "other", "dismissed")
        assert dismissed["count"] == 1 and dismissed["items"] == []

    def test_an_empty_part_is_left_out_and_a_group_says_zero(self, client, conn):
        body = _changes(client)
        assert [g["id"] for g in body["groups"]] == ["private", "names", "sorting", "notes", "other"]
        assert all(g["count"] == 0 and g["parts"] == [] for g in body["groups"])
        assert body["count"] == 0
