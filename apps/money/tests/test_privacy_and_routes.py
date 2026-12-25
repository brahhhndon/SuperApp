"""The privacy gate holds on every route, and the routes answer in the right shape.

`TestNoRouteNamesAPrivateShop` is the guard the Sorting and privacy tab
promised: one private purchase at Catbird, with two recurring charges (one
found, one you marked beside it: a shop can have several), a rule and a note
that name it, and every GET route Money serves is asked. The shop's
name, its logo address, its website and the note must appear in none of them.
A route added later without the gate fails here.
"""

from __future__ import annotations

import json

from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from apps.money import db, plaid, recurring, signals, sorting, splits, store, tags
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_holding, add_login, insert, plaid_tx

# "sparkle": names given to the shop and to the purchase (migration 018).
SECRETS = ("catbird", "logo.example/catbird", "catbird.example", "her ring size", "sparkle")
TODAY_ISH = "2026-10-31"


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def world(conn):
    login = add_login(conn, "American Express")
    card = add_account(conn, login, "amex", "credit", "credit card", current=900, name="Amex")
    chk_login = add_login(conn, "Coastal")
    add_account(conn, chk_login, "chk", "depository", "checking", current=6000, available=6000,
                name="Coastal checking")
    # Catbird, monthly, so the detector finds a stream. Every Catbird purchase
    # is private (as a shop on the private list would make them), and the
    # latest carries a note that names more than the shop.
    ids = insert(conn, *[plaid_tx(card, 186.0, "2026-{:02d}-28".format(m), merchant="Catbird",
                                  primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
                         for m in (7, 8, 9, 10)])
    # A second stream there, at another amount, marked by you.
    club = insert(conn, *[plaid_tx(card, 24.0, "2026-{:02d}-05".format(m), merchant="Catbird",
                                   primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
                          for m in (8, 9, 10)])
    ids += insert(conn, plaid_tx(card, 5.5, "2026-10-30", merchant="Blue Bottle", tx_id="coffee"))
    sorting.sort_new(conn, ids + club, claude=False)
    secret = ids[3]
    conn.execute("UPDATE transactions SET private=1, private_label='Christmas present', private_source='you', "
                 "category='gifts' WHERE merchant_key=(SELECT merchant_key FROM transactions WHERE id=?)", (secret,))
    conn.execute("UPDATE transactions SET note='her ring size is 6' WHERE id=?", (secret,))
    # Split (roadmap X6), one line's note naming more than the shop: every
    # total reads its lines, and none may say what the purchase doesn't.
    splits.set_lines(conn, secret, [{"amount": 150, "category": "gifts", "note": "her ring size, again"},
                                    {"amount": 36, "category": "shopping", "shared": True}])
    # Tagged (X7): GET /tags and the purchase's tags are walked like the rest.
    tags.set_for(conn, secret, ["gift", "tax-deductible"])
    sorting.make_rule(conn, store.merchant_key({"merchant_entity_id": "ent-catbird"}), "gifts",
                      label="Catbird", private=True, private_label="Christmas present")
    recurring.mark(conn, store.transaction(conn, club[-1]), "monthly", "subscription", date(2026, 10, 31))
    recurring.detect(conn, date(2026, 10, 31))
    # Named before it was private (the rename routes refuse a private one):
    # the shop, its streams and the purchase itself.
    key = store.transaction(conn, secret)["merchant_key"]
    conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES (?, 'Sparkle Jewelers')", (key,))
    conn.execute("UPDATE transactions SET own_name = 'Sparkle ring' WHERE id = ?", (secret,))
    recurring.rename_streams(conn, key)
    # Flagged as a work expense on a trip (work.py): its totals, suggestions and rule preview never name the shop.
    from apps.money import work as work_expenses

    trip = work_expenses.create_trip(conn, "Chicago", "2020-01-01", "2030-12-31", city="Chicago")["id"]
    work_expenses.flag(conn, [secret], True, trip)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM recurring WHERE name = 'Sparkle Jewelers'").fetchone()[0] == 2
    assert sorted(r[0] for r in conn.execute(
        "SELECT source FROM recurring WHERE merchant_key=(SELECT merchant_key FROM transactions WHERE id=?)",
        (secret,))) == ["found", "you"]
    return {"secret": secret, "card": card, "public": ids[0], "security": add_holding(conn), "trip": trip,
            "stream": conn.execute("SELECT id FROM recurring WHERE source = 'you'").fetchone()[0]}


def _every_tool_once(system, question, tools, run_tool, finish, config, on_step=None):
    """Ask Money with Claude replaced: every tool runs over every date, and
    none may name the private shop (agent.py's tools are what Claude sees)."""
    from apps.money import agent

    wide = {"start": "2020-01-01", "end": "2030-12-31", "months": 24, "limit": 50}
    for tool in tools:
        if tool["name"] == finish:
            continue
        if tool["name"] in agent.PROPOSING:
            # A proposal asked for by the private shop's own words, or for everything in its
            # category, is refused or leaves it out (agent.py, the X8 rule).
            for shop in list(SECRETS) + ["shop", "a"]:
                for args in ({"shop": shop}, {"shop": shop, "from_category": "shopping"}):
                    try:
                        seen = json.dumps(run_tool(tool["name"], dict(wide, category="gifts", **args))).lower()
                    except ValueError:
                        continue
                    for secret in SECRETS:
                        assert secret not in seen, "Ask Money's {} names the private shop".format(tool["name"])
            continue
        seen = json.dumps(run_tool(tool["name"], dict(wide))).lower()
        for secret in SECRETS:
            assert secret not in seen, "Ask Money's {} tool names the private shop ({})".format(tool["name"], secret)
    return {"summary": "Looked."}


def _get_paths(world):
    from apps.money import agent

    job = agent.ask("Where did my money go?", today=date(2026, 10, 31), call=_every_tool_once, background=False)
    assert job["status"] == "done", job
    out = []
    for route in api_router.routes:
        if not isinstance(route, APIRoute) or "GET" not in route.methods:
            continue
        path = route.path.replace("{tx_id}", world["secret"]).replace("{job_id}", job["id"]) \
            .replace("{security_id}", world["security"]).replace("{account_id}", "amex") \
            .replace("{trip_id}", str(world["trip"])).replace("{login_id}", "1")
        if "{stream_id}" in path or "{shop_key}" in path:
            continue                      # test_a_private_streams_sheet_refuses, ..._shops_sheet_refuses
        assert "{" not in path, "a GET route this test cannot fill in: {}".format(route.path)
        out.append("/api/money" + path)
    return out


class TestNoRouteNamesAPrivateShop:
    def test_every_get_route(self, client, world):
        paths = _get_paths(world)
        assert len(paths) >= 15
        assert "/api/money/shop-names" in paths
        # Settings' "Your changes" (changes.py): every group, Face ID closed.
        assert "/api/money/changes" in paths
        for path in paths:
            response = client.get(path)
            if path.endswith("/unlocked"):
                assert response.status_code == 423, "Face ID is on and nothing unlocked it: it must refuse"
                continue
            assert response.status_code == 200, (path, response.text)
            text = response.text.lower()
            for secret in SECRETS:
                assert secret not in text, "{} names the private shop ({})".format(path, secret)

    def test_a_private_streams_sheet_refuses(self, client, world):
        """A recurring payment's sheet (N14) for the private shop's stream is
        not there, as Recurring never lists it, and names nothing."""
        response = client.get("/api/money/recurring/{}".format(world["stream"]))
        assert response.status_code == 404
        assert not any(secret in response.text.lower() for secret in SECRETS)

    def test_a_private_shops_sheet_refuses(self, client, conn, world):
        """A shop's sheet (N15) for the private shop is not there, and names nothing."""
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (world["secret"],)).fetchone()[0]
        response = client.get("/api/money/shops/{}".format(key))
        assert response.status_code == 404
        assert not any(secret in response.text.lower() for secret in SECRETS)
        public = conn.execute("SELECT merchant_key FROM transactions WHERE id = 'coffee'").fetchone()[0]
        assert client.get("/api/money/shops/{}".format(public)).status_code == 200

    def test_every_get_route_on_the_private_shops_month(self, client, world):
        """The walk above asks each route for its default, this month, which
        has no Catbird in it; a chart that defaults to the month (Spending's
        shops, a category's year, the calendar, where it went) would pass it
        without ever seeing the shop. So again, on October and in the private
        purchases' own category. A route without these parameters ignores them."""
        for path in _get_paths(world):
            if path.endswith("/unlocked"):
                continue
            response = client.get(path + "?month=2026-10&today=2026-10-31&category=gifts")
            assert response.status_code == 200, (path, response.text)
            text = response.text.lower()
            for secret in SECRETS:
                assert secret not in text, "{} names the private shop ({})".format(path, secret)

    def test_every_get_route_with_the_private_shop_filed_under_a_bill_type(self, client, conn, world):
        """Subcategories (Nov 6) gave Bills a card, a year, shops and a
        Sankey fan of its own: with the private purchases filed under one of
        Bills' types, walk again by the parent and by the type."""
        conn.execute("UPDATE transactions SET category = 'phone' WHERE private = 1")
        conn.commit()
        for category in ("bills", "phone"):
            for path in _get_paths(world):
                if path.endswith("/unlocked"):
                    continue
                response = client.get(path + "?month=2026-10&today=2026-10-31&category=" + category)
                assert response.status_code == 200, (path, response.text)
                text = response.text.lower()
                for secret in SECRETS:
                    assert secret not in text, "{} names the private shop ({})".format(path, secret)

    def test_the_label_is_what_shows(self, client, world):
        body = client.get("/api/money/transactions/" + world["secret"]).json()
        assert body["name"] == "Christmas present" and body["private"] is True
        assert body["amount"] == 186.0 and body["logo_url"] is None and body["note"] is None

    def test_search_finds_it_by_label_never_by_shop(self, client, world):
        by_shop = client.post("/api/money/search", json={"q": "Catbird"}).json()["items"]
        assert all(i["private"] for i in by_shop) and all("catbird" not in str(i).lower() for i in by_shop)
        assert world["secret"] not in [i["id"] for i in by_shop]
        by_label = client.post("/api/money/search", json={"q": "Christmas"}).json()["items"]
        assert world["secret"] in [i["id"] for i in by_label] and all(i["private"] for i in by_label)

    def test_the_csv_export_names_it_by_its_label_only(self, client, world):
        """X15: every way the export is asked (everything, its month, its
        label, its shop's name, private only) has the label and never the
        shop, its logo, website or note."""
        asks = [{}, {"start": "2026-10-01", "end": "2026-10-31"}, {"q": "Christmas"}, {"q": "Catbird"},
                {"flag": "private"}, {"category": "gifts"}]
        for body in asks:
            answer = client.post("/api/money/activity/export", json=body)
            assert answer.status_code == 200, (body, answer.text)
            text = answer.json()["csv"].lower()
            for secret in SECRETS:
                assert secret not in text, "the export {} names the private shop ({})".format(body, secret)
        everything = client.post("/api/money/activity/export", json={}).json()["csv"]
        assert "Christmas present" in everything

    def test_search_is_never_a_get_with_the_words_in_the_address(self):
        paths = [r.path for r in api_router.routes if isinstance(r, APIRoute) and "GET" in r.methods]
        assert "/search" not in paths

    def test_with_face_id_off_unlocking_shows_everything(self, client, world, conn):
        db.set_setting(conn, "face_id", "off")
        conn.commit()
        body = client.get("/api/money/transactions/{}/unlocked".format(world["secret"])).json()
        assert body["merchant_name"] == "Catbird" and body["note"] == "her ring size is 6"

    def test_needs_you_never_raises_a_signal_about_it(self, conn, world):
        conn.execute("UPDATE transactions SET date=?, authorized_date=? WHERE id=?",
                     (TODAY_ISH, TODAY_ISH, world["secret"]))
        insert(conn, plaid_tx(world["card"], 186.0, TODAY_ISH, merchant="Catbird", tx_id="dup",
                              primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
        sorting.sort_new(conn, ["dup"], claude=False)
        assert conn.execute("SELECT private FROM transactions WHERE id='dup'").fetchone()[0] == 1, \
            "the private rule catches the new one"
        text = str(signals.items(conn, date(2026, 10, 31))).lower()
        assert "catbird" not in text and "186" not in text

    def test_a_rule_offer_never_comes_back_for_a_private_purchase(self, client, world):
        for _ in range(3):
            body = client.patch("/api/money/transactions/" + world["secret"], json={"category": "shopping"}).json()
        assert body["offer_rule"] is None


class TestRoutes:
    def test_status_says_what_is_missing_without_values(self, client, monkeypatch):
        monkeypatch.setenv("PLAID_CLIENT_ID", "abc")
        monkeypatch.setenv("PLAID_SECRET", "SECRET-VALUE")
        monkeypatch.setenv("PLAID_ENV", "nowhere")
        body = client.get("/api/money/status").json()
        assert body["plaid"]["ready"] is False and "PLAID_ENV" in body["plaid"]["problem"]
        assert body["vault"]["ready"] is True
        assert "SECRET-VALUE" not in str(body)

    def test_connecting_a_bank_stores_the_token_encrypted(self, client, conn, monkeypatch):
        monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
        monkeypatch.setenv("PLAID_SECRET", "secret")
        monkeypatch.setenv("PLAID_ENV", "sandbox")

        def handler(request):
            assert request.url.path == "/item/public_token/exchange"
            return httpx.Response(200, json={"access_token": "access-sandbox-xyz", "item_id": "item-xyz"})

        real = plaid.Client.__init__

        def mocked(self, config=None, transport=None):
            real(self, config, transport=httpx.MockTransport(handler))

        monkeypatch.setattr(plaid.Client, "__init__", mocked)
        monkeypatch.setattr("apps.money.routes._first_sync", lambda: None)
        body = client.post("/api/money/link/exchange", json={
            "public_token": "public-sandbox-1", "kind": "bank",
            "institution": {"institution_id": "ins_10", "name": "American Express"}}).json()
        assert body["ok"]
        row = conn.execute("SELECT * FROM logins WHERE item_id='item-xyz'").fetchone()
        assert row["institution_name"] == "American Express"
        assert b"access-sandbox-xyz" not in bytes(row["token"])

    def test_changing_a_category_three_times_offers_a_rule(self, client, conn):
        card = add_account(conn, add_login(conn), "amex", "credit", "credit card")
        ids = insert(conn, *[plaid_tx(card, 30, "2026-10-0{}".format(d), merchant="Uniqlo",
                                      primary="GENERAL_MERCHANDISE",
                                      detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES") for d in (1, 2, 3, 4)])
        sorting.sort_new(conn, ids, claude=False)
        conn.commit()
        offers = [client.patch("/api/money/transactions/" + i, json={"category": "gifts"}).json()["offer_rule"]
                  for i in ids[:3]]
        assert offers[:2] == [None, None]
        assert offers[2]["shop"] == "Uniqlo" and offers[2]["would_change"] == 1
        made = client.post("/api/money/rules", json={"transaction_id": ids[0], "category": "gifts"}).json()
        assert made["changed"] == 1
        assert client.get("/api/money/transactions/" + ids[3]).json()["category_source"] == "rule"

    def test_bad_input_is_a_400_that_says_why(self, client):
        assert client.patch("/api/money/settings", json={"cushion": "lots"}).status_code == 400
        assert client.patch("/api/money/settings", json={"face_id": "maybe"}).status_code == 400
        assert client.patch("/api/money/settings", json={"nonsense": 1}).status_code == 400
        assert client.post("/api/money/heads-up", json={"amount": -5}).status_code == 400
        assert client.get("/api/money/spending?month=October").status_code == 422
        assert client.get("/api/money/transactions/nope").status_code == 404

    def test_settings_round_trip(self, client):
        body = client.patch("/api/money/settings", json={"cushion": 750, "face_id": "off"}).json()
        assert body["cushion"] == "750" and body["face_id"] == "off"

    def test_a_heads_up_and_the_private_list(self, client, conn, world):
        made = client.post("/api/money/heads-up", json={"amount": 300, "days": 7, "label": "Anniversary dinner",
                                                        "account_id": world["card"]}).json()
        assert made["label"] == "Anniversary dinner"
        added = client.post("/api/money/private-shops",
                            json={"transaction_id": "coffee", "label": "Treats"}).json()
        assert added["made_private"] == 1
        locked = client.get("/api/money/private-shops").json()
        # Catbird's private rule keeps it private too: both are counted (2026-11-09).
        assert locked == {"locked": True, "count": 2, "items": []}

    def test_review_splits_guesses_from_the_sorted_and_accept_clears(self, client, conn, world):
        review = client.get("/api/money/review").json()
        assert review["need_you"] == [] and len(review["sorted"]) >= 1
        ids = [r["id"] for r in review["sorted"]]
        assert client.post("/api/money/review/accept", json={"ids": ids}).json()["accepted"] == len(ids)
        assert client.get("/api/money/review").json()["sorted"] == []

    def test_accepting_some_guesses_and_undo_puts_them_back_as_guesses(self, client, conn, world):
        # The owner's waves (2026-11-06): pick a few of Need you, accept them,
        # and Undo returns them to Need you, not to Sorted for you.
        rows = [r["id"] for r in client.get("/api/money/review").json()["sorted"]][:2]
        assert len(rows) == 2
        conn.executemany("UPDATE transactions SET guess=1 WHERE id=?", [(i,) for i in rows])
        conn.commit()
        assert {r["id"] for r in client.get("/api/money/review").json()["need_you"]} >= set(rows)
        done = client.post("/api/money/review/accept", json={"ids": rows[:1]}).json()
        assert done == {"accepted": 1, "guessed": rows[:1]}
        left = client.get("/api/money/review").json()
        assert rows[0] not in {r["id"] for r in left["need_you"] + left["sorted"]}
        assert rows[1] in {r["id"] for r in left["need_you"]}
        client.post("/api/money/review/unaccept", json={"ids": rows[:1], "guessed": done["guessed"]})
        back = client.get("/api/money/review").json()
        assert rows[0] in {r["id"] for r in back["need_you"]}
        # Accepting again what's already looked over does nothing and says so.
        client.post("/api/money/review/accept", json={"ids": rows[:1]})
        assert client.post("/api/money/review/accept", json={"ids": rows[:1]}).json() == {"accepted": 0, "guessed": []}


class TestDoubleCharges:
    def _two(self, conn, amount, times=(None, None)):
        card = add_account(conn, add_login(conn), "amex2", "credit", "credit card")
        insert(conn, plaid_tx(card, amount, "2026-10-30", merchant="Blue Bottle", tx_id="d1",
                              authorized_datetime=times[0]),
               plaid_tx(card, amount, "2026-10-30", merchant="Blue Bottle", tx_id="d2",
                        authorized_datetime=times[1]))
        sorting.sort_new(conn, ["d1", "d2"], claude=False)
        return [i for i in signals.items(conn, date(2026, 10, 31)) if "twice" in i["title"]]

    def test_two_coffees_on_one_day_without_times_are_not_a_double_charge(self, conn):
        assert self._two(conn, 5.5) == []

    def test_two_large_identical_charges_on_one_day_are(self, conn):
        assert len(self._two(conn, 84.0)) == 1

    def test_with_times_ten_minutes_decides(self, conn):
        assert len(self._two(conn, 5.5, ("2026-10-30T14:00:00Z", "2026-10-30T14:03:00Z"))) == 1

    def test_open_goes_to_those_purchases_and_not_a_mistake_settles_it(self, conn):
        # 2026-11-06: "clicking 'open' does nothing" (the link was
        # /money/activity, a path Money ignores), and nothing let him say the
        # charges were right.
        [item] = self._two(conn, 84.0)
        assert item["title"] == "Blue Bottle twice?"
        assert item["detail"] == "$84.00 twice on Fri Oct 30."
        opener, settle = item["actions"]
        assert opener["href"].startswith("/money?") and opener["href"].endswith("#activity")
        assert "from=2026-10-30" in opener["href"] and "to=2026-10-30" in opener["href"] and "shop=" in opener["href"]
        assert settle == {"label": "Not a mistake", "op": "money-looked", "id": item["id"]}
        conn.commit()   # settle opens its own connection, as the bell's action does
        assert signals.settle(item["id"], date(2026, 10, 31)) == 2
        assert [i for i in signals.items(conn, date(2026, 10, 31)) if "twice" in i["title"]] == []

    def test_three_copies_of_one_charge_are_one_item(self, conn):
        card = add_account(conn, add_login(conn), "amex3", "credit", "credit card")
        insert(conn, *[plaid_tx(card, 3.0, "2026-10-30", merchant="Uber", tx_id="u{}".format(i),
                                authorized_datetime="2026-10-30T14:0{}:00Z".format(i)) for i in range(3)])
        sorting.sort_new(conn, ["u0", "u1", "u2"], claude=False)
        found = [i for i in signals.items(conn, date(2026, 10, 31)) if i["title"].startswith("Uber")]
        assert [(i["title"], i["detail"]) for i in found] == [("Uber 3 times?", "$3.00 3 times on Fri Oct 30.")]

    def test_settle_takes_only_its_own_kinds(self):
        with pytest.raises(ValueError):
            signals.settle("money:card-due:1")
        with pytest.raises(ValueError):
            signals.settle("dining:double:a:b")


def test_every_money_item_opens_a_tab_that_exists(conn):
    """No Open may go to a path Money ignores: each is /money, a tab in the
    hash, or Activity with filters."""
    import inspect
    code = [line.split("#")[0] for line in inspect.getsource(signals).splitlines() if not line.strip().startswith("#")]
    assert not [line for line in code if '"/money/' in line]


def test_a_category_rule_from_a_private_purchase_never_lists_the_shop(client, world):
    client.post("/api/money/rules", json={"transaction_id": world["secret"], "category": "shopping"})
    text = client.get("/api/money/rules").text.lower()
    assert "catbird" not in text


def test_a_connection_that_shared_no_accounts_says_how_to_fix_it(conn):
    # Charles Schwab joined as a bank and shared nothing (2026-11-06).
    conn.execute("INSERT INTO logins (item_id, institution_name, kind, token, synced_at) "
                 "VALUES ('item-schwab', 'Charles Schwab', 'bank', x'00', '2026-11-06T10:00:00Z')")
    found = [i for i in signals.items(conn, date(2026, 11, 6)) if "shared no accounts" in i["title"]]
    assert [(i["title"], i["actions"][0]["href"]) for i in found] == [("Charles Schwab shared no accounts", "/money#settings")]
    assert "Choose accounts" in found[0]["detail"]         # the same login, not a second one (#24)
