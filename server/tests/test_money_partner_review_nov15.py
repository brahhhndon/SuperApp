"""Money's partner fixes from the Nov 15 review, through the real gate (the partner's Access token,
the tunnel, core/access.py's rules and the route's own checks).

  1. Paid from: she notes it only on a card of hers or a joint one, and only names an account of hers
     or a joint one. His card's Paid from decides whether its statement leaves his Safe to spend
     (safe.card_counts), so pointing it at her checking would take it out of his and show her his
     statement.
  3. Renames (the owner, 2026-11-15: "Renames shouldn't be hidden - they should show the new name.
     The original name should be hidden."): a purchase or a shop he renamed reads by his new name to
     her, and the bank's words for it (its name, merchant, original description, a key or website
     made from them) never reach her: in no answer, and never as a search that finds the row.
"""
import base64
import json
import re

import pytest
from server.tests.test_partner_access import (  # noqa: F401
    env, app, gate, partner, owner, tunnel, refused, TestClient, OUTSIDE_IP, WRITE_HEADER, _gated_routes)

from core import access


@pytest.fixture
def accounts(env, app, monkeypatch):
    from apps.money import db as money_db
    from apps.money.tests.conftest import add_account, add_login
    monkeypatch.setenv("MONEY_TOKEN_KEY", base64.urlsafe_b64encode(b"k" * 32).decode())
    conn = money_db.connect()
    ids = ("pf-his-chk", "pf-joint-chk", "pf-amex", "pf-joint-card", "pf-her-chk", "pf-her-card")
    try:
        his = add_login(conn, "Coastal", item_id="pf-his")
        add_account(conn, his, "pf-his-chk", "depository", "checking", name="His checking")
        add_account(conn, his, "pf-joint-chk", "depository", "checking", name="Joint checking", owner="both", joint=1)
        add_account(conn, his, "pf-amex", "credit", "credit card", name="His Amex")
        add_account(conn, his, "pf-joint-card", "credit", "credit card", name="Joint card", owner="both", joint=1)
        hers = add_login(conn, "Capital One", item_id="pf-hers")
        conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (hers,))
        add_account(conn, hers, "pf-her-chk", "depository", "checking", name="Her checking")
        add_account(conn, hers, "pf-her-card", "credit", "credit card", name="Her card")
        conn.commit()
        yield conn
    finally:
        conn.execute("DELETE FROM accounts WHERE id IN ({})".format(",".join("?" * len(ids))), ids)
        conn.execute("DELETE FROM logins WHERE item_id IN ('pf-his', 'pf-hers')")
        conn.commit()
        conn.close()


def _paid_from(conn, card):
    return conn.execute("SELECT paid_from FROM accounts WHERE id = ?", (card,)).fetchone()[0]


class TestPaidFromIsHersOnlyOnHerCards:
    def test_she_cannot_point_his_card_at_her_checking(self, partner, accounts):
        r = partner.patch("/api/money/accounts/pf-amex", json={"paid_from": "pf-her-chk"})
        assert r.status_code == 403, r.text
        assert _paid_from(accounts, "pf-amex") is None

    def test_she_cannot_note_a_bank_by_name_on_his_card(self, partner, accounts):
        r = partner.patch("/api/money/accounts/pf-amex", json={"paid_from_name": "Navy Federal"})
        assert r.status_code == 403, r.text

    def test_she_cannot_name_his_checking_on_her_card(self, partner, accounts):
        r = partner.patch("/api/money/accounts/pf-her-card", json={"paid_from": "pf-his-chk"})
        assert r.status_code == 403, r.text
        assert _paid_from(accounts, "pf-her-card") is None

    def test_his_safe_to_spend_keeps_his_card(self, partner, owner, accounts):
        from apps.money import safe
        accounts.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES "
                         "('pf-amex', '2026-10-10', 4321, '2026-11-20')")
        accounts.commit()
        try:
            partner.patch("/api/money/accounts/pf-amex", json={"paid_from": "pf-her-chk"})
            from datetime import date
            his = safe.leaving(accounts, date(2026, 11, 15), date(2026, 11, 30), partner=False)
            assert any(x.get("account_id") == "pf-amex" for x in his)
        finally:
            accounts.execute("DELETE FROM statements WHERE account_id = 'pf-amex'")
            accounts.commit()

    def test_her_card_and_a_joint_card_are_hers_to_note(self, partner, accounts):
        r = partner.patch("/api/money/accounts/pf-her-card", json={"paid_from": "pf-her-chk"})
        assert r.status_code == 200, r.text
        assert partner.patch("/api/money/accounts/pf-joint-card", json={"paid_from": "pf-joint-chk"}).status_code == 200
        assert partner.patch("/api/money/accounts/pf-her-card", json={"paid_from_name": "Ally"}).status_code == 200
        assert _paid_from(accounts, "pf-joint-card") == "pf-joint-chk"

    def test_an_account_that_is_not_there_is_a_404(self, partner, accounts):
        assert partner.patch("/api/money/accounts/pf-nope", json={"paid_from": "pf-her-chk"}).status_code == 404

    def test_he_still_notes_any_card(self, owner, accounts):
        assert owner.patch("/api/money/accounts/pf-amex", json={"paid_from": "pf-her-chk"}).status_code == 200
        assert owner.patch("/api/money/accounts/pf-her-card", json={"paid_from": "pf-his-chk"}).status_code == 200


# ── 3. Renames show the new name; the bank's never reaches her ───────────────

# The bank's words for three purchases he renamed, each distinctive enough that finding one anywhere
# is a leak: a shop renamed by Plaid's entity, a shop renamed by its cleaned name (no entity, so its
# key is made from the bank's words), and one purchase renamed by itself.
ORIGINALS = ("zorblaxco", "origdescxq", "vorpquint", "quexlimart", "zorbl.example", "plimbratt")
NEW_NAMES = ("Newshopnamexy", "Thirdnamexy", "Newpurchnamexy")
PLAIN = "Blue Bottle"                     # an unrenamed shop: its bank name is hers to read


@pytest.fixture
def renamed(env, app, owner, monkeypatch):
    from apps.money import db as money_db, sorting
    from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
    monkeypatch.setenv("MONEY_TOKEN_KEY", base64.urlsafe_b64encode(b"k" * 32).decode())
    conn = money_db.connect()
    try:
        card = add_account(conn, add_login(conn, "Chase", item_id="rn-item"), "rn-card", "credit", "credit card",
                           name="Rn card")
        txs = []
        for i, day in enumerate(("2026-08-05", "2026-09-05", "2026-10-05", "2026-11-05")):
            tx = plaid_tx(card, 81.0, day, merchant="Zorblaxco", name="ZORBLAXCO*STORE 4411", entity="ent-9f3a1c",
                          tx_id="rn-shop-{}".format(i), primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
            tx["original_description"] = "ZORBLAXCO ORIGDESCXQ 4411 NY"
            tx["website"], tx["logo_url"] = "zorbl.example", "https://logo.example/zorbl.example.png"
            txs.append(tx)
        keyed = plaid_tx(card, 42.0, "2026-11-06", merchant="Vorpquint", name="VORPQUINT 88", tx_id="rn-keyed")
        keyed["merchant_entity_id"] = None
        keyed["original_description"] = "VORPQUINT 88 BROOKLYN"
        # A double charge and a large first purchase (his Needs you; hers has no purchases in it).
        twice = plaid_tx(card, 42.0, "2026-11-06", merchant="Vorpquint", name="VORPQUINT 88", tx_id="rn-keyed-2")
        twice["merchant_entity_id"] = None
        one = plaid_tx(card, 1900.0, "2026-11-07", merchant="Quexlimart", name="QUEXLIMART 12", entity="ent-77b2e0",
                       tx_id="rn-one")
        one["original_description"] = "QUEXLIMART 12 QUEENS"
        plain = plaid_tx(card, 5.0, "2026-11-08", merchant=PLAIN, tx_id="rn-plain")
        # A shop merged into the renamed one: it reads by that name, so its bank's is an original too.
        merged = plaid_tx(card, 23.0, "2026-11-09", merchant="Plimbratt", name="PLIMBRATT 5", tx_id="rn-merged")
        merged["merchant_entity_id"] = None
        # Vorpquint monthly too, so a recurring stream is keyed by the bank's words.
        for i, day in enumerate(("2026-08-06", "2026-09-06", "2026-10-06")):
            past = plaid_tx(card, 42.0, day, merchant="Vorpquint", name="VORPQUINT 88", tx_id="rn-keyed-p{}".format(i))
            past["merchant_entity_id"] = None
            txs.append(past)
        ids = insert(conn, *txs, keyed, twice, one, plain, merged)
        sorting.sort_new(conn, ids, claude=False)
        conn.commit()
        for tx_id, name, scope in (("rn-shop-3", "Newshopnamexy", "shop"), ("rn-keyed", "Thirdnamexy", "shop"),
                                   ("rn-one", "Newpurchnamexy", "this")):
            r = owner.post("/api/money/transactions/{}/name".format(tx_id), json={"name": name, "scope": scope})
            assert r.status_code == 200, r.text
        r = owner.post("/api/money/shop-merges", json={"merchant_key": "n:plimbratt", "into": "e:ent-9f3a1c"})
        assert r.status_code == 200, r.text
        # His "names containing" rule quotes the bank's words: on a renamed shop, they are the original.
        r = owner.post("/api/money/name-rules", json={"pattern": "zorblaxco", "category": "subscriptions"})
        assert r.status_code == 200, r.text
        # His shop rules on the renamed shops (a rule keeps the bank's name it was made with).
        for tx_id in ("rn-keyed", "rn-merged"):
            r = owner.post("/api/money/rules", json={"transaction_id": tx_id, "category": "groceries"})
            assert r.status_code == 200, r.text
        from datetime import date
        from apps.money import recurring
        recurring.detect(conn, date(2026, 11, 15))
        conn.commit()
        keys = dict(conn.execute("SELECT id, merchant_key FROM transactions WHERE id IN ('rn-shop-3', 'rn-keyed', "
                                 "'rn-one', 'rn-merged')").fetchall())
        streams = [r[0] for r in conn.execute("SELECT id FROM recurring")]
        assert conn.execute("SELECT COUNT(*) FROM recurring WHERE merchant_key = 'n:vorpquint'").fetchone()[0], streams
        yield {"conn": conn, "keys": keys, "streams": streams}
    finally:
        conn.execute("DELETE FROM shop_names")
        conn.execute("DELETE FROM shop_merges")
        conn.execute("DELETE FROM name_rules")
        conn.execute("DELETE FROM recurring")
        conn.execute("DELETE FROM transactions WHERE account_id = 'rn-card'")
        conn.execute("DELETE FROM accounts WHERE id = 'rn-card'")
        conn.execute("DELETE FROM logins WHERE item_id = 'rn-item'")
        conn.commit()
        conn.close()


def _fills(renamed):
    """Each partner-reachable path's parameters, every renamed thing once: the shops by the keys she is
    handed (a renamed shop's key made of the bank's words, as its alias) and by the raw ones."""
    from apps.money import privacy
    keys = renamed["keys"]
    return {
        "tx_id": ["rn-shop-3", "rn-keyed", "rn-one", "rn-shop-0", "rn-merged"],
        "shop_key": [keys["rn-shop-3"], keys["rn-keyed"], keys["rn-one"], keys["rn-merged"],
                     privacy._alias(keys["rn-keyed"]), privacy._alias(keys["rn-merged"])],
        "stream_id": renamed["streams"] or [1],
        "account_id": ["rn-card"],
    }


def _paths(app, renamed):
    fills = _fills(renamed)
    for method, path in _gated_routes(app):
        if method != "GET" or not path.startswith(("/api/money", "/api/home", "/api/brief", "/api/attention",
                                                    "/api/day", "/api/sync")):
            continue
        names = re.findall(r"\{([^}:]+)(?::[^}]*)?\}", path)
        options = [fills.get(n, ["1"]) for n in names] or [[]]
        import itertools
        for combo in itertools.product(*options) if names else [()]:
            values = iter(combo)
            p = re.sub(r"\{([^}:]+)(:[^}]*)?\}", lambda m: str(next(values)).replace("/", "%2F"), path)  # noqa: B023 — called in this turn of the loop
            if access.partner_allows(method, p.split("?")[0]):
                yield p
    # Reads that take their subject in the query.
    from apps.money import privacy
    keys = renamed["keys"]
    for q in ("category=groceries", "category=subscriptions", "category=shopping", "category=entertainment"):
        yield "/api/money/spending/category?" + q
        yield "/api/money/spending/category/purchases?" + q
        yield "/api/money/activity?" + q
    for key in (keys["rn-keyed"], privacy._alias(keys["rn-keyed"]), keys["rn-shop-3"], keys["rn-one"]):
        yield "/api/money/activity?shop=" + key.replace(":", "%3A")
    yield "/api/money/spending/shops?month=2026-08..2026-11"
    yield "/api/money/month-review?month=2026-11"
    yield "/api/money/month-review?month=2026-10"


SEARCHES = [("/api/money/search", {"q": "zorblaxco"}), ("/api/money/search", {"q": "ORIGDESCXQ"}),
            ("/api/money/search", {"q": "vorpquint"}), ("/api/money/search", {"q": "quexlimart"}),
            ("/api/money/shops/find", {"q": "zorbl"}), ("/api/money/shops/find", {"q": "vorpq"}),
            ("/api/money/shops/find", {"q": "quexli"}),
            ("/api/money/rules/preview", {"transaction_id": "rn-one"}),
            ("/api/money/rules/preview", {"transaction_id": "rn-shop-3"}),
            ("/api/money/rules/preview", {"transaction_id": "rn-keyed"}),
            ("/api/money/transactions/batch/preview", {"ids": ["rn-one", "rn-keyed", "rn-shop-3"], "action": "category",
                                                       "category": "groceries"}),
            ("/api/search", {"q": "zorblaxco"}), ("/api/search", {"q": "quexlimart"})]


class TestRenamesForHer:
    def test_the_bank_words_reach_her_nowhere(self, app, partner, renamed):
        from server import attention
        attention._cached.clear()
        leaks, seen = [], 0
        for p in _paths(app, renamed):
            r = partner.get(p)
            seen += 1
            body = r.text.lower()
            for word in ORIGINALS:
                if word in body:
                    i = body.find(word)
                    leaks.append("GET {} {} :: {}".format(p, word, r.text[max(0, i - 160):i + 80]))
        for p, body in SEARCHES:
            r = partner.post(p, json=body)
            answer = r.json()
            if isinstance(answer, dict):
                answer.pop("query", None)      # /api/search says back what she typed
            text = json.dumps(answer).lower()
            for word in ORIGINALS:
                if word in text:
                    i = text.find(word)
                    leaks.append("POST {} {} {} :: {}".format(p, body, word, r.text[max(0, i - 160):i + 80]))
        assert seen > 40
        assert renamed["conn"].execute("SELECT COUNT(*) FROM shop_merges").fetchone()[0] == 1
        assert not leaks, "\n".join(leaks)

    def test_searching_the_bank_words_finds_none_of_his_renamed_purchases(self, partner, renamed):
        for q in ("zorblaxco", "ORIGDESCXQ", "vorpquint", "quexlimart", "4411"):
            got = partner.post("/api/money/search", json={"q": q}).json()
            assert not [t["id"] for t in got.get("items", []) if t["id"].startswith("rn-")], q

    def test_she_reads_and_finds_his_new_names(self, partner, renamed):
        text = partner.get("/api/money/activity").text
        for name in NEW_NAMES:
            assert name in text, name
        assert PLAIN in text
        one = partner.get("/api/money/transactions/rn-one").json()
        assert one["name"] == one["shown_name"] == "Newpurchnamexy" and one["merchant_name"] == "Newpurchnamexy"
        assert one["original_description"] is None
        for q, want in (("Newshopnamexy", "rn-shop-3"), ("Thirdnamexy", "rn-keyed"), ("Newpurchnamexy", "rn-one")):
            got = partner.post("/api/money/search", json={"q": q}).json()
            assert want in [t["id"] for t in got.get("items", [])], q

    def test_he_still_sees_the_bank_words(self, owner, renamed):
        one = owner.get("/api/money/transactions/rn-one").json()
        assert one["merchant_name"] == "Quexlimart" and one["original_description"] == "QUEXLIMART 12 QUEENS"
        assert "rn-one" in [t["id"] for t in owner.post("/api/money/search", json={"q": "quexlimart"}).json()["items"]]

    def test_a_shop_keyed_by_the_bank_words_opens_for_her_by_the_key_she_is_given(self, partner, owner, renamed):
        shops = partner.get("/api/money/spending/shops?month=2026-11").json()["items"]
        [third] = [s for s in shops if s["name"] == "Thirdnamexy"]
        assert third["key"].startswith("h:")
        sheet = partner.get("/api/money/shops/" + third["key"])
        assert sheet.status_code == 200 and sheet.json()["name"] == "Thirdnamexy" and sheet.json()["bank_name"] is None
        got = partner.get("/api/money/activity", params={"shop": third["key"]}).json()["items"]
        assert {t["id"] for t in got} >= {"rn-keyed", "rn-keyed-2"}
        # The key made of the bank's words is no shop to her; to him it is the shop.
        assert partner.get("/api/money/shops/n:vorpquint").status_code == 404
        assert not partner.get("/api/money/activity", params={"shop": "n:vorpquint"}).json()["items"]
        assert owner.get("/api/money/shops/n:vorpquint").json()["bank_name"] == "Vorpquint"
        # A purchase renamed by itself is its own row in her shops, with no shop to open.
        [one] = [s for s in shops if s["name"] == "Newpurchnamexy"]
        assert one["key"] is None and one["spent"] == 1900.0


# ── Evening review (money-backend.md F1, F2): a private shop's recurring payment ──────────────────

@pytest.fixture
def private_stream(env, app, monkeypatch):
    """His jeweler, kept private by a private rule, with a recurring stream (detected from private
    purchases too; Recurring only hides it)."""
    from apps.money import db as money_db
    from apps.money.tests.conftest import add_account, add_login
    monkeypatch.setenv("MONEY_TOKEN_KEY", base64.urlsafe_b64encode(b"k" * 32).decode())
    conn = money_db.connect()
    try:
        login = add_login(conn, "Chase", item_id="ps-item")
        add_account(conn, login, "ps-chk", "depository", "checking", name="Ps checking")
        conn.execute("INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, "
                     "last_amount, first_date, last_date, next_date, count, status, kind, answer, source) VALUES "
                     "('n:psjeweler', 'ps-chk', 'out', 'Ps Jeweler', 'monthly', 120, 120, '2026-07-09', "
                     "'2026-11-09', '2026-12-09', 5, 'established', 'bill', 'yes', 'you')")
        conn.execute("INSERT INTO rules (merchant_key, category, label, private, private_label) VALUES "
                     "('n:psjeweler', 'gifts', '', 1, 'gift')")
        conn.commit()
        sid = conn.execute("SELECT id FROM recurring WHERE merchant_key = 'n:psjeweler'").fetchone()[0]
        yield {"conn": conn, "id": sid}
    finally:
        conn.execute("DELETE FROM recurring WHERE merchant_key = 'n:psjeweler'")
        conn.execute("DELETE FROM rules WHERE merchant_key = 'n:psjeweler'")
        conn.execute("DELETE FROM accounts WHERE id = 'ps-chk'")
        conn.execute("DELETE FROM logins WHERE item_id = 'ps-item'")
        conn.commit()
        conn.close()


class TestHisPrivateStreamThroughTheGate:
    def test_she_cannot_stop_the_shop_being_private_through_bill_undo(self, partner, private_stream):
        from apps.money import recurring
        conn, sid = private_stream["conn"], private_stream["id"]
        row = conn.execute("SELECT * FROM recurring WHERE id = ?", (sid,)).fetchone()
        stream = {f: row[f] for f in recurring.UNDO_FIELDS + ("name",)}
        for rule in (None, {"label": "", "category": "gifts", "private": False}):
            r = partner.post("/api/money/recurring/{}/bill/undo".format(sid),
                             json={"stream_id": sid, "stream": stream, "transactions": [], "rule": rule})
            assert r.status_code == 404, r.text
        assert conn.execute("SELECT private FROM rules WHERE merchant_key = 'n:psjeweler'").fetchone()[0] == 1

    def test_she_cannot_answer_it(self, partner, private_stream):
        r = partner.patch("/api/money/recurring/{}".format(private_stream["id"]), json={"answer": "cancelled"})
        assert r.status_code == 404, r.text
        assert private_stream["conn"].execute("SELECT answer FROM recurring WHERE id = ?",
                                              (private_stream["id"],)).fetchone()[0] == "yes"
