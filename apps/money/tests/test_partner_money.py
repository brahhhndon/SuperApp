"""Money, for the owner's partner (2026-11-11, Jordan access PR 2).

She sees every account and every purchase, but a private purchase is "A private
purchase" and its amount to her: not its shop, label, note, tags, place, name
or anything the bank said, and none of her edits reach one. These tests hold
that on every route the gate lets her call (the gate's own list is in
server/tests/test_partner_access.py):

  * a sweep asks every route she may call, with a private purchase's shop, the
    label he gave it, its note, its tag and a private rule in the data, and
    none of those words may appear in any answer;
  * the owner's own answers are untouched (his label still shows);
  * what she may change, and what she may not;
  * her own connection: a bank she links is hers, its accounts are hers, and
    she can disconnect only that one.
"""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from apps.money import db, store, tags
from apps.money.routes import api_router
from apps.money.tests.conftest import add_login
from apps.money.tests.test_privacy_and_routes import SECRETS as SHOP_SECRETS
from apps.money.tests.test_privacy_and_routes import world  # noqa: F401  (the fixture: one private purchase at a shop)
from core import access

LABEL = "christmas present"
TAG = "ringsize-surprise"
SECRETS = SHOP_SECRETS + (LABEL, TAG)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def partner():
    """Everything the test does is answered as the partner, the way the gate sets it."""
    token = access.set_viewer(access.PARTNER)
    yield
    access.reset_viewer(token)


@pytest.fixture
def surprise(conn, world):  # noqa: F811
    """The shared world, with a tag only the private purchase carries."""
    tags.set_for(conn, world["secret"], ["gift", "tax-deductible", TAG])
    conn.commit()
    return world


def _fill(path, world):
    return ("/api/money" + path).replace("{tx_id}", world["secret"]).replace("{security_id}", world["security"]) \
        .replace("{account_id}", "amex").replace("{tag_id}", "1").replace("{login_id}", "1")


def _reads(world):
    """Every route she may read (a GET, or a POST that only reads), filled in."""
    paths = []
    for route in api_router.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in route.methods - {"HEAD", "OPTIONS"}:
            path = "/api/money" + route.path
            if method == "GET" and access.partner_allows("GET", path.replace("{", "x").replace("}", "")):
                filled = _fill(route.path, world)
                if "{" in filled:
                    continue          # a sheet that needs an id the world does not have: its own tests below
                paths.append(filled)
    return sorted(set(paths))


class TestNothingPrivateReachesHer:
    def test_no_route_she_may_read_says_a_private_thing(self, client, partner, surprise):
        paths = _reads(surprise)
        assert len(paths) >= 35, paths
        for path in paths:
            response = client.get(path)
            assert response.status_code in (200, 404, 400), (path, response.status_code, response.text[:200])
            text = response.text.lower()
            for secret in SECRETS:
                assert secret not in text, "{} says {!r} to the partner".format(path, secret)

    @pytest.mark.parametrize("words", ["catbird", "christmas", "present", "ring", "sparkle", "ringsize"])
    def test_a_search_never_finds_it_by_a_word_of_it(self, client, partner, surprise, words):
        # A guess at the label or the shop would, if it found the purchase, confirm the guess.
        answer = client.post("/api/money/search", json={"q": words}).json()
        assert all(not item["private"] for item in answer["items"]), words
        for secret in SECRETS:
            assert secret not in json.dumps(answer).lower()

    def test_search_still_finds_it_by_its_amount(self, client, partner, surprise):
        answer = client.post("/api/money/search", json={"q": "186.00"}).json()
        private = [i for i in answer["items"] if i["private"]]
        assert private and all(i["name"] == "A private purchase" and i["private_label"] == "A private purchase"
                               for i in private)

    def test_a_private_purchase_is_a_private_purchase_and_its_amount(self, client, partner, surprise):
        row = client.get("/api/money/transactions/" + surprise["secret"]).json()
        assert row["private"] is True
        assert row["name"] == "A private purchase" and row["private_label"] == "A private purchase"
        assert row["amount"] == 186.0
        for field in ("merchant_name", "note", "logo_url", "website", "private_until", "private_source"):
            assert row.get(field) in (None, ""), field

    def test_its_tags_are_not_hers_and_a_tag_only_it_has_is_not_listed(self, client, partner, surprise):
        assert client.get("/api/money/transactions/{}/tags".format(surprise["secret"])).json()["tags"] == []
        listed = {t["name"] for t in client.get("/api/money/tags").json()["items"]}
        assert TAG not in listed and "gift" not in listed and "tax-deductible" not in listed

    def test_tag_totals_in_activity_leave_out_what_is_tagged_on_a_private_purchase(self, client, partner, surprise):
        answer = client.get("/api/money/activity", params={"limit": 200}).json()
        assert all(t["name"] != TAG for t in answer["summary"].get("tags", []))

    def test_a_private_purchase_has_no_split_rule_or_repeats_for_her(self, client, partner, surprise):
        sid = surprise["secret"]
        assert client.get("/api/money/transactions/{}/split".format(sid)).json()["lines"] == []
        assert client.get("/api/money/transactions/{}/rule".format(sid)).json() == {"rule": None}
        repeats = client.get("/api/money/transactions/{}/repeats".format(sid)).json()
        assert repeats["stream"] is None and repeats["others"] == []

    def test_the_rules_list_names_no_private_rule_by_its_label(self, client, partner, surprise):
        answer = client.get("/api/money/rules").json()
        for item in answer["items"]:
            if item["private"]:
                assert item["label"] == "A private purchase" and item["private_label"] in ("", "A private purchase", None)
                assert item["merchant_key"] is None


def _private_dicts(node):
    """Every dict in an answer that is a private purchase (or a private rule)."""
    if isinstance(node, dict):
        if node.get("private") and any(k in node for k in ("category", "category_name")):
            yield node
        for value in node.values():
            yield from _private_dicts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _private_dicts(value)


CATEGORY_FIELDS = ("category", "category_name", "category_source", "parent_name")


class TestItsCategoryIsNotHersToRead:
    """A private purchase's amount stays in every total; what it is filed under is not hers
    (2026-11-11), so no row carries it and no category filter or list can find it."""

    def test_no_private_row_in_any_answer_carries_a_category(self, client, partner, surprise):
        seen = 0
        for suffix in ("", "?month=2026-10&today=2026-10-31", "?month=2026-10&today=2026-10-31&category=gifts"):
            for path in _reads(surprise):
                answer = client.get(path + suffix)
                if answer.status_code != 200:
                    continue
                for node in _private_dicts(answer.json()):
                    seen += 1
                    for field in CATEGORY_FIELDS:
                        assert node.get(field) in (None, ""), "{} says {}={!r} of a private row".format(path, field, node.get(field))
        assert seen >= 5, "the sweep never met a private row"

    def test_a_private_row_says_its_category_is_hidden_not_that_it_is_unsorted(self, client, partner, surprise):
        row = client.get("/api/money/transactions/" + surprise["secret"]).json()
        assert row["category"] is None and row["category_name"] is None
        assert row["category_hidden"] is True and not row["guess"]
        assert row["amount"] == 186.0

    def test_a_categorys_activity_list_has_no_private_ones_and_its_total_agrees_with_it(self, client, conn, surprise):
        mine = client.get("/api/money/activity", params={"category": "gifts", "limit": 200}).json()
        assert mine["items"] and any(i["private"] for i in mine["items"]) and "private_omitted" not in mine["summary"]
        token = access.set_viewer(access.PARTNER)
        try:
            hers = client.get("/api/money/activity", params={"category": "gifts", "limit": 200}).json()
        finally:
            access.reset_viewer(token)
        assert not any(i["private"] for i in hers["items"])
        assert len(hers["items"]) < len(mine["items"])
        assert "private_omitted" not in hers["summary"], "no count of what was left out: it would give the category away"
        assert hers["summary"]["count"] == len(hers["items"])
        assert hers["summary"]["spent"] == pytest.approx(sum(i["amount"] for i in hers["items"]))

    def test_a_list_without_a_category_filter_says_nothing_of_omitting(self, client, partner, surprise):
        answer = client.get("/api/money/activity", params={"limit": 200}).json()
        assert "private_omitted" not in answer["summary"]
        assert any(i["private"] for i in answer["items"])            # in the whole list, by amount

    def test_the_sheet_behind_a_category_has_no_private_purchase_and_its_total_agrees_with_its_list(self, client, surprise):
        params = {"category": "gifts", "month": "2026-10", "today": "2026-10-31", "limit": 100}
        mine = client.get("/api/money/spending/category/purchases", params=params).json()
        token = access.set_viewer(access.PARTNER)
        try:
            hers = client.get("/api/money/spending/category/purchases", params=params).json()
        finally:
            access.reset_viewer(token)
        assert hers["count"] < mine["count"] and not any(i["private"] for i in hers["items"])
        assert hers["spent"] == pytest.approx(sum(i["amount"] for i in hers["items"]))
        assert hers["spent"] < mine["spent"], "the private amounts are in his category, not hers"
        assert "private_omitted" not in hers and "private_omitted" not in mine

    def test_a_search_by_a_categorys_name_never_finds_a_private_purchase(self, client, partner, surprise):
        answer = client.post("/api/money/search", json={"q": "gifts"}).json()
        assert not any(i["private"] for i in answer["items"])

    def test_inside_a_category_there_is_no_private_purchases_row(self, client, surprise):
        params = {"category": "gifts", "month": "2026-10", "today": "2026-10-31"}
        mine = client.get("/api/money/spending/category", params=params).json()
        assert any(s["private"] for s in mine["shops"])
        token = access.set_viewer(access.PARTNER)
        try:
            hers = client.get("/api/money/spending/category", params=params).json()
            overall = client.get("/api/money/spending/shops", params={"month": "2026-10", "today": "2026-10-31"}).json()
        finally:
            access.reset_viewer(token)
        assert not any(s["private"] for s in hers["shops"])
        assert hers["history"][-1]["spent"] < mine["history"][-1]["spent"], "her category's own bar holds no private purchase"
        assert any(s["private"] for s in overall["items"]), "the month's top shops still fold them, by amount"

    def test_category_free_totals_are_exactly_what_they_are_for_him(self, client, surprise):
        """Everything that is not keyed by a category (the month's total, a day, Who paid, balances) is the
        same for her as for him; what IS keyed by a category differs by the private purchases, and is tested
        one route at a time above and in test_partner_category_leak. Safe to spend, what is coming up out of
        it, and the settings are each person's own since 2026-11-14 (test_partner_safe_to_spend.py)."""
        def strip(x):
            if isinstance(x, dict):
                return {k: strip(v) for k, v in x.items() if k != "private"}
            return [strip(v) for v in x] if isinstance(x, list) else x

        def free(path, doc):
            if path.startswith("/api/money/spending?"):
                return {k: doc[k] for k in ("total", "history", "usual", "current")}
            if path.startswith("/api/money/spending/flow"):
                return {k: doc[k] for k in ("income", "spending", "bought", "refunds", "saving", "left", "from_before")}
            if path.startswith("/api/money/who-paid"):
                return {o: (v["spent"], v["count"]) for o, v in doc["owners"].items()}
            if path == "/api/money/overview":
                # The month card and the pace line are keyed by category or built from it (tested above).
                # Connections are each person's own, as GET /status lists them (Neon review, Nov 22).
                # When an account was read goes by whose sign-in it is (test_freshness.py).
                doc = dict(doc, accounts=[{k: v for k, v in a.items() if k not in ("balance_at", "synced_at")}
                                          for a in doc["accounts"]])
                return strip({k: v for k, v in doc.items()
                              if k not in ("month", "pace", "new", "safe", "coming", "settings", "logins")})
            return strip(doc)

        keep = ("/api/money/spending?month=2026-10&today=2026-10-31", "/api/money/spending/flow?month=2026-10&today=2026-10-31",
                "/api/money/spending/days?month=2026-10&today=2026-10-31", "/api/money/who-paid?month=2026-10&today=2026-10-31",
                "/api/money/overview", "/api/money/net-worth", "/api/money/left-to-spend")
        mine = {p: client.get(p).json() for p in keep}
        token = access.set_viewer(access.PARTNER)
        try:
            hers = {p: client.get(p).json() for p in keep}
        finally:
            access.reset_viewer(token)
        for path in keep:
            assert free(path, hers[path]) == free(path, mine[path]), path

    def test_a_category_row_in_spending_does_not_count_its_private_purchases(self, client, surprise):
        path = "/api/money/spending?month=2026-10&today=2026-10-31"
        assert any(c.get("private") for c in client.get(path).json()["categories"])
        token = access.set_viewer(access.PARTNER)
        try:
            assert not any(c.get("private") for c in client.get(path).json()["categories"])
        finally:
            access.reset_viewer(token)

    def test_the_rules_list_has_no_category_on_a_private_rule(self, client, partner, surprise):
        for item in client.get("/api/money/rules").json()["items"]:
            if item["private"]:
                assert item["category"] is None and item["category_name"] is None

    def test_he_still_sees_the_category_of_his_own_private_purchase(self, client, surprise):
        row = client.get("/api/money/transactions/" + surprise["secret"]).json()
        assert row["category"] == "gifts" and "category_hidden" not in row


class TestTheRoutesThatAskForMore:
    def test_every_read_on_the_private_purchases_month_and_category(self, client, partner, surprise):
        """The sweep asks each route for its default, this month; a chart that defaults to the
        month would pass without meeting the purchase. So again on October, in its category."""
        for path in _reads(surprise):
            response = client.get(path + ("&" if "?" in path else "?") + "month=2026-10&today=2026-10-31&category=gifts")
            assert response.status_code in (200, 404, 400), (path, response.status_code)
            text = response.text.lower()
            for secret in SECRETS:
                assert secret not in text, "{} says {!r} to her".format(path, secret)

    def test_the_same_with_it_filed_under_a_bill_type(self, client, partner, conn, surprise):
        conn.execute("UPDATE transactions SET category = 'phone' WHERE private = 1")
        conn.commit()
        for category in ("bills", "phone"):
            for path in _reads(surprise):
                response = client.get(path + ("&" if "?" in path else "?") + "month=2026-10&today=2026-10-31&category=" + category)
                assert response.status_code in (200, 404, 400), (path, response.status_code)
                text = response.text.lower()
                for secret in SECRETS:
                    assert secret not in text, "{} says {!r} to her".format(path, secret)

    def test_the_private_shops_sheet_and_its_streams_sheet_are_not_there_for_her(self, client, partner, conn, surprise):
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (surprise["secret"],)).fetchone()[0]
        for path in ("/api/money/shops/{}".format(key), "/api/money/recurring/{}".format(surprise["stream"])):
            response = client.get(path)
            assert response.status_code == 404, path
            assert not any(secret in response.text.lower() for secret in SECRETS)
        public = conn.execute("SELECT merchant_key FROM transactions WHERE id = 'coffee'").fetchone()[0]
        assert client.get("/api/money/shops/{}".format(public)).status_code == 200

    def test_a_shop_search_and_a_rule_preview_name_no_private_shop(self, client, partner, conn, surprise):
        found = client.post("/api/money/shops/find", json={"q": "catbird"})
        assert found.status_code in (200, 404) and not any(x in found.text.lower() for x in SECRETS)
        assert client.post("/api/money/rules/preview", json={"transaction_id": surprise["secret"],
                                                             "category": "gifts"}).status_code == 403
        ordinary = client.post("/api/money/rules/preview", json={"transaction_id": "coffee", "category": "coffee"})
        assert not any(x in ordinary.text.lower() for x in SECRETS)

    def test_a_selection_preview_and_a_shop_tag_never_reach_the_private_shop(self, client, partner, conn, surprise):
        assert client.post("/api/money/transactions/batch/preview", json={"ids": [surprise["secret"]]}).status_code == 400
        match = client.post("/api/money/transactions/batch/preview", json={"match": {"q": "186.00"}})
        assert not any(x in match.text.lower() for x in SECRETS)
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (surprise["secret"],)).fetchone()[0]
        assert client.post("/api/money/shops/tag", json={"shop": key, "tag": "x"}).status_code == 404

    def test_the_owner_export_is_closed_to_her_by_the_gate(self):
        assert not access.partner_allows("POST", "/api/money/activity/export")
        assert not access.partner_allows("GET", "/api/money/activity/export")


class TestTheOwnersAnswersAreUnchanged:
    def test_his_label_still_shows_to_him(self, client, surprise):
        row = client.get("/api/money/transactions/" + surprise["secret"]).json()
        assert row["private_label"] == "Christmas present" and row["name"] == "Christmas present"

    def test_he_still_finds_it_by_its_label(self, client, surprise):
        answer = client.post("/api/money/search", json={"q": "christmas"}).json()
        assert any(i["private"] for i in answer["items"])

    def test_he_still_sees_his_tag(self, client, surprise):
        assert TAG in {t["name"] for t in client.get("/api/money/tags").json()["items"]}


# ── What she may change ───────────────────────────────────────────────────────

def _state(conn, tx_id):
    return dict(conn.execute("SELECT category, note, looked_at, private FROM transactions WHERE id = ?",
                             (tx_id,)).fetchone())


class TestWhatSheMayChange:
    def test_she_sorts_an_ordinary_purchase(self, client, partner, conn, surprise):
        answer = client.patch("/api/money/transactions/" + "coffee", json={"category": "gifts"})
        assert answer.status_code == 200
        assert _state(conn, "coffee")["category"] == "gifts"

    def test_no_edit_of_hers_reaches_a_private_purchase(self, client, partner, conn, surprise):
        sid = surprise["secret"]
        before = _state(conn, sid)
        assert client.patch("/api/money/transactions/" + sid, json={"category": "groceries", "note": "x"}).status_code == 403
        assert client.put("/api/money/transactions/{}/tags".format(sid), json={"names": ["x"]}).status_code == 403
        assert client.put("/api/money/transactions/{}/split".format(sid), json={"lines": []}).status_code == 403
        assert client.post("/api/money/transactions/{}/repeats".format(sid), json={"cadence": "monthly"}).status_code == 403
        assert client.delete("/api/money/transactions/{}/repeats".format(sid)).status_code == 403
        assert client.post("/api/money/rules", json={"transaction_id": sid, "category": "gifts"}).status_code == 403
        assert _state(conn, sid) == before
        assert {t[0] for t in conn.execute("SELECT g.name FROM transaction_tags tt JOIN tags g ON g.id = tt.tag_id "
                                          "WHERE tt.transaction_id = ?", (sid,))} == {"gift", "tax-deductible", TAG}

    def test_a_selection_of_hers_skips_the_private_ones(self, client, partner, conn, surprise):
        both = [surprise["secret"], "coffee"]
        answer = client.post("/api/money/transactions/batch", json={"action": "category", "ids": both, "category": "shopping"})
        assert answer.status_code == 200
        assert _state(conn, surprise["secret"])["category"] == "gifts"
        assert _state(conn, "coffee")["category"] == "shopping"
        assert client.post("/api/money/transactions/batch", json={"action": "category", "ids": [surprise["secret"]],
                                                                  "category": "shopping"}).status_code == 400
        assert _state(conn, surprise["secret"])["category"] == "gifts"

    @pytest.mark.parametrize("action,extra", [("private", {"label": "x"}), ("rename", {"name": "x"})])
    def test_she_cannot_make_anything_private_or_rename_a_shop(self, client, partner, surprise, action, extra):
        assert client.post("/api/money/transactions/batch",
                           json=dict(extra, action=action, ids=["coffee"])).status_code == 403

    def test_she_cannot_undo_one_of_his_privacy_changes(self, client, conn, surprise):
        # He makes a purchase private in a batch; its undo id is guessable.
        db.set_setting(conn, "face_id", "off")
        conn.commit()
        made = client.post("/api/money/transactions/batch",
                           json={"action": "private", "ids": ["coffee"], "label": "x"}).json()
        undo = made["undo"]
        token = access.set_viewer(access.PARTNER)
        try:
            assert client.post("/api/money/transactions/batch/undo", json={"undo": undo}).status_code == 403
        finally:
            access.reset_viewer(token)
        assert _state(conn, "coffee")["private"] == 1

    def test_accepting_looks_over_nothing_private(self, client, partner, conn, surprise):
        conn.execute("UPDATE transactions SET looked_at = NULL WHERE id IN (?, ?)", (surprise["secret"], "coffee"))
        conn.commit()
        answer = client.post("/api/money/review/accept", json={"ids": [surprise["secret"], "coffee"]}).json()
        assert answer["accepted"] == 1
        assert _state(conn, surprise["secret"])["looked_at"] is None
        client.post("/api/money/review/accept-all", json={})
        assert _state(conn, surprise["secret"])["looked_at"] is None

    def test_a_private_rule_is_not_hers_to_change_or_preview(self, client, partner, conn, surprise):
        rule = conn.execute("SELECT id FROM rules WHERE private = 1").fetchone()["id"]
        assert client.patch("/api/money/rules/{}".format(rule), json={"category": "shopping"}).status_code == 403
        assert client.delete("/api/money/rules/{}".format(rule)).status_code == 403
        assert client.post("/api/money/rules/preview", json={"rule_id": rule}).status_code == 403
        assert client.post("/api/money/rules", json={"transaction_id": "coffee", "category": "shopping",
                                                     "private": True}).status_code == 403
        assert conn.execute("SELECT private, category FROM rules WHERE id = ?", (rule,)).fetchone()[:] == (1, "gifts")

    def test_a_tag_only_a_private_purchase_has_is_no_tag_to_her(self, client, partner, conn, surprise):
        tag = conn.execute("SELECT id FROM tags WHERE name = ?", (TAG,)).fetchone()["id"]
        assert client.patch("/api/money/tags/{}".format(tag), json={"name": "other"}).status_code == 404
        assert client.delete("/api/money/tags/{}".format(tag)).status_code == 404
        assert client.delete("/api/money/tags/999").status_code == 404
        assert conn.execute("SELECT name FROM tags WHERE id = ?", (tag,)).fetchone()[0] == TAG
        client.put("/api/money/transactions/{}/tags".format("coffee"), json={"names": ["mine"]})
        own = conn.execute("SELECT id FROM tags WHERE name = 'mine'").fetchone()["id"]
        assert client.patch("/api/money/tags/{}".format(own), json={"name": "mine too"}).status_code == 200

    def test_on_an_account_only_paid_from_is_hers(self, client, partner, conn, surprise):
        for body in ({"owner": "partner"}, {"hidden": True}, {"role": "savings"}, {"joint": True},
                     {"paid_from": "chk", "owner": "me"}):
            assert client.patch("/api/money/accounts/amex", json=body).status_code == 403, body
        # His card's Paid from is his too (review, Nov 15): it decides his Safe to spend. On a joint
        # card, naming a joint account, it is hers to note.
        assert client.patch("/api/money/accounts/amex", json={"paid_from": "chk"}).status_code == 403
        conn.execute("UPDATE accounts SET owner = 'both' WHERE id IN ('amex', 'chk')")
        conn.commit()
        answer = client.patch("/api/money/accounts/amex", json={"paid_from": "chk"})
        assert answer.status_code == 200 and answer.json()["paid_from"] == "chk"
        assert conn.execute("SELECT owner, hidden FROM accounts WHERE id = 'amex'").fetchone()[:] == ("both", 0)

    def test_he_still_changes_all_of_that(self, client, conn, surprise):
        assert client.patch("/api/money/accounts/amex", json={"owner": "both"}).status_code == 200
        assert client.patch("/api/money/transactions/" + surprise["secret"], json={"category": "shopping"}).status_code == 200


# ── Her own connection ────────────────────────────────────────────────────────

def _plaid_says(monkeypatch, item, token="access-sandbox-her"):
    import httpx
    from apps.money import plaid

    monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
    monkeypatch.setenv("PLAID_SECRET", "secret")
    monkeypatch.setenv("PLAID_ENV", "sandbox")
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/item/public_token/exchange":
            return httpx.Response(200, json={"access_token": token, "item_id": item})
        if request.url.path == "/link/token/create":
            return httpx.Response(200, json={"link_token": "link-sandbox", "expiration": "2030-01-01T00:00:00Z"})
        return httpx.Response(200, json={})

    real = plaid.Client.__init__
    monkeypatch.setattr(plaid.Client, "__init__",
                        lambda self, config=None, transport=None: real(self, config, transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("apps.money.routes._first_sync", lambda: None)
    return calls


def _link(client, name="Her Bank"):
    return client.post("/api/money/link/exchange", json={"public_token": "public-sandbox", "kind": "bank",
                                                         "institution": {"institution_id": "ins_9", "name": name}})


ACCOUNTS = [{"account_id": "her-chk", "name": "Her checking", "type": "depository", "subtype": "checking",
             "balances": {"current": 100.0, "available": 100.0}}]


class TestHerConnection:
    def test_a_bank_she_links_is_hers_and_so_are_its_accounts(self, client, partner, conn, monkeypatch, world):  # noqa: F811
        _plaid_says(monkeypatch, "item-hers")
        assert _link(client).json()["ok"]
        login = conn.execute("SELECT id, owner FROM logins WHERE item_id = 'item-hers'").fetchone()
        assert login["owner"] == "partner"
        store.upsert_accounts(conn, login["id"], ACCOUNTS)
        assert conn.execute("SELECT owner, joint FROM accounts WHERE id = 'her-chk'").fetchone()[:] == ("partner", 1)

    def test_a_bank_he_links_is_his(self, client, conn, monkeypatch, world):  # noqa: F811
        _plaid_says(monkeypatch, "item-his")
        assert _link(client).json()["ok"]
        login = conn.execute("SELECT id, owner FROM logins WHERE item_id = 'item-his'").fetchone()
        assert login["owner"] == "me"
        store.upsert_accounts(conn, login["id"], ACCOUNTS)
        assert conn.execute("SELECT owner, joint FROM accounts WHERE id = 'her-chk'").fetchone()[:] == ("me", 0)

    def test_a_later_sync_never_changes_whose_an_account_is(self, conn):
        login = add_login(conn, "Hers")
        conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (login,))
        store.upsert_accounts(conn, login, ACCOUNTS)
        conn.execute("UPDATE accounts SET owner = 'both' WHERE id = 'her-chk'")           # he made it joint
        store.upsert_accounts(conn, login, ACCOUNTS)
        assert conn.execute("SELECT owner FROM accounts WHERE id = 'her-chk'").fetchone()[0] == "both"

    def test_she_cannot_replace_one_of_his_connections_by_linking_the_same_sign_in(self, client, partner, conn, monkeypatch, world):  # noqa: F811
        before = conn.execute("SELECT id, token, owner FROM logins ORDER BY id LIMIT 1").fetchone()
        conn.execute("UPDATE logins SET item_id = 'item-his' WHERE id = ?", (before["id"],))
        conn.commit()
        _plaid_says(monkeypatch, "item-his")
        assert _link(client).status_code == 403
        after = conn.execute("SELECT token, owner FROM logins WHERE id = ?", (before["id"],)).fetchone()
        assert bytes(after["token"]) == bytes(before["token"]) and after["owner"] == "me"

    def test_she_cannot_disconnect_relink_or_resign_in_to_one_of_his(self, client, partner, conn, monkeypatch, world):  # noqa: F811
        his = conn.execute("SELECT id FROM logins ORDER BY id LIMIT 1").fetchone()["id"]
        _plaid_says(monkeypatch, "item-x")
        assert client.delete("/api/money/logins/{}".format(his)).status_code == 403
        assert client.post("/api/money/logins/{}/reconnected".format(his)).status_code == 403
        assert client.post("/api/money/link/token", json={"login_id": his}).status_code == 403
        assert conn.execute("SELECT status FROM logins WHERE id = ?", (his,)).fetchone()[0] != "removed"

    def test_she_can_disconnect_and_relink_her_own(self, client, partner, conn, monkeypatch, world):  # noqa: F811
        _plaid_says(monkeypatch, "item-hers")
        _link(client)
        mine = conn.execute("SELECT id FROM logins WHERE item_id = 'item-hers'").fetchone()["id"]
        assert client.post("/api/money/link/token", json={"kind": "bank"}).status_code == 200
        assert client.post("/api/money/logins/{}/reconnected".format(mine)).status_code == 200
        assert client.delete("/api/money/logins/{}".format(mine)).status_code == 200
        assert conn.execute("SELECT status FROM logins WHERE id = ?", (mine,)).fetchone()[0] == "removed"

    def test_he_still_disconnects_hers_as_well_as_his(self, client, conn, monkeypatch, world):  # noqa: F811
        _plaid_says(monkeypatch, "item-hers")
        token = access.set_viewer(access.PARTNER)
        try:
            _link(client)
        finally:
            access.reset_viewer(token)
        mine = conn.execute("SELECT id FROM logins WHERE item_id = 'item-hers'").fetchone()["id"]
        assert client.delete("/api/money/logins/{}".format(mine)).status_code == 200

    def test_her_accounts_and_his_are_both_in_what_she_reads(self, client, partner, conn, monkeypatch, world):  # noqa: F811
        _plaid_says(monkeypatch, "item-hers")
        _link(client)
        login = conn.execute("SELECT id FROM logins WHERE item_id = 'item-hers'").fetchone()["id"]
        store.upsert_accounts(conn, login, ACCOUNTS)
        conn.commit()
        accounts = {a["id"]: a["owner"] for a in client.get("/api/money/overview").json()["accounts"]}
        assert accounts["amex"] == "me" and accounts["her-chk"] == "partner"


class TestFaceIdOffOpensNothingToHer:
    """Face ID is a lock on his phone, never a check of who is asking: with it off, every
    request that is not his still gets nothing it would not get with it on."""

    def test_a_private_rules_count_stays_closed_to_her(self, client, partner, conn, surprise):
        db.set_setting(conn, "face_id", "off")
        conn.commit()
        answer = client.get("/api/money/rules").json()
        assert all(item["covers"] is None for item in answer["items"] if item["private"])

    def test_it_is_open_to_him(self, client, conn, surprise):
        db.set_setting(conn, "face_id", "off")
        conn.commit()
        answer = client.get("/api/money/rules").json()
        assert any(item["covers"] is not None for item in answer["items"] if item["private"])

    def test_the_whole_purchase_is_closed_to_her_by_the_gate_whatever_the_setting(self):
        assert not access.partner_allows("GET", "/api/money/transactions/tx-1/unlocked")
        assert not access.partner_allows("POST", "/api/money/private-shops/stop")
        assert not access.partner_allows("POST", "/api/money/face-id/unlock")

    def test_nothing_else_she_reads_changes_with_the_setting(self, client, partner, conn, surprise):
        db.set_setting(conn, "face_id", "off")
        conn.commit()
        for path in _reads(surprise):
            text = client.get(path).text.lower()
            for secret in SECRETS:
                assert secret not in text, "{} says {!r} to her with Face ID off".format(path, secret)


class TestEachPersonsNote:
    """The owner, 2026-11-13: "She should have her own notes but we should be able to see each
    others - just for notes though, not for renamed/private" (migration 036)."""

    def test_hers_is_her_own_and_each_reads_the_other(self, client, conn, world):
        token = access.set_viewer(access.PARTNER)
        try:
            r = client.patch("/api/money/transactions/coffee", json={"note": "my oat latte"})
            assert r.status_code == 200, r.text
            assert r.json()["transaction"]["partner_note"] == "my oat latte"
        finally:
            access.reset_viewer(token)
        r = client.patch("/api/money/transactions/coffee", json={"note": "meeting with Sam"})
        tx = r.json()["transaction"]
        assert (tx["note"], tx["partner_note"]) == ("meeting with Sam", "my oat latte")
        token = access.set_viewer(access.PARTNER)
        try:
            tx = client.get("/api/money/transactions/coffee").json()
            assert (tx["note"], tx["partner_note"]) == ("meeting with Sam", "my oat latte")
            # Found by her words and his, and by "has a note".
            found = client.post("/api/money/search", json={"q": "oat latte"}).json()["items"]
            assert [t["id"] for t in found] == ["coffee"]
        finally:
            access.reset_viewer(token)
        assert [t["id"] for t in client.post("/api/money/search", json={"q": "oat latte"}).json()["items"]] == ["coffee"]

    def test_a_private_purchase_hides_both(self, client, conn, world):
        conn.execute("UPDATE transactions SET partner_note='she wrote this' WHERE id=?", (world["secret"],))
        conn.commit()
        token = access.set_viewer(access.PARTNER)
        try:
            tx = client.get("/api/money/transactions/" + world["secret"]).json()
            assert tx["note"] is None and tx["partner_note"] is None
            # And she cannot write one onto it.
            assert client.patch("/api/money/transactions/" + world["secret"], json={"note": "x"}).status_code == 403
        finally:
            access.reset_viewer(token)

    def test_a_posted_charge_keeps_her_note(self, conn):
        assert "partner_note" in store.YOURS
