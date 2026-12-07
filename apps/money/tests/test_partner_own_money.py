"""The partner's own Money (2026-11-14): her Safe to spend from her own connections with her own cushion,
her own reconnect alerts, her edits to the shared sorting named as hers, her own goals and trips, and Ask
Money on her own accounts. His stays as it was. Also "Paid from" in Safe to spend (review, Nov 13, #25)."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, changes, db, goals, insights, recurring, safe, signals, sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

TODAY = date(2026, 11, 1)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


class AsHer:
    """Run the block as the partner, as the gate would for her request."""

    def __enter__(self):
        self.token = access.set_viewer(access.PARTNER)

    def __exit__(self, *exc):
        access.reset_viewer(self.token)


def her_login(conn, name="Capital One", item_id=None) -> int:
    login = add_login(conn, name, item_id=item_id)
    conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (login,))
    conn.commit()
    return login


def statement(conn, card, balance, due, issued="2026-10-10"):
    conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES (?,?,?,?)",
                 (card, issued, balance, due))
    conn.commit()


@pytest.fixture
def world(conn):
    """His bank (his checking and a joint checking, his Amex), and her own Capital One connection:
    her checking and her card, both hers because she linked them (store.upsert_accounts)."""
    his = add_login(conn, "Coastal")
    add_account(conn, his, "his-chk", "depository", "checking", current=6000, available=6000, name="Coastal checking")
    add_account(conn, his, "joint-chk", "depository", "checking", current=1000, available=1000,
                name="Joint checking", owner="both", joint=1)
    add_account(conn, his, "amex", "credit", "credit card", current=400, name="Amex")
    hers = her_login(conn)
    add_account(conn, hers, "her-chk", "depository", "checking", current=2500, available=2400, name="Her checking")
    add_account(conn, hers, "her-card", "credit", "credit card", current=300, name="Capital One card")
    return {"his": his, "hers": hers}


# ── 1. Her Safe to spend ────────────────────────────────────────────────────────

class TestHerSafeToSpend:
    def test_her_accounts_are_on_her_connection(self, conn, world):
        owners = dict(conn.execute("SELECT id, owner FROM accounts").fetchall())
        assert owners["her-chk"] == owners["her-card"] == "partner"

    def test_hers_is_her_checking_less_her_card_and_never_his_balances(self, conn, world):
        statement(conn, "amex", 400, "2026-11-05")
        statement(conn, "her-card", 300, "2026-11-06")
        with AsHer():
            s = safe.compute(conn, TODAY)
        assert s["whose"] == "partner"
        assert [c["name"] for c in s["checking"]] == ["Her checking"]
        assert s["checking_total"] == 2400.0
        assert [(x["name"], x["amount"]) for x in s["leaving"]] == [("Capital One card statement", 300.0)]
        text = repr(s)
        assert "Coastal" not in text and "Joint" not in text and "Amex" not in text and "6000" not in text

    def test_his_is_unchanged_by_hers(self, conn, world):
        statement(conn, "amex", 400, "2026-11-05")
        statement(conn, "her-card", 300, "2026-11-06")
        s = safe.compute(conn, TODAY)
        assert s["whose"] == "me"
        assert sorted(c["name"] for c in s["checking"]) == ["Coastal checking", "Joint checking"]
        assert [x["name"] for x in s["leaving"]] == ["Amex statement"]
        assert s["cushion"] == 500.0 and s["safe"] == round(7000 - 400 - 500, 2)

    def test_she_sets_her_own_cushion_and_it_is_not_his(self, client, conn, world):
        with AsHer():
            r = client.patch("/api/money/settings", json={"cushion": "250"})
            assert r.status_code == 200, r.text
            assert r.json()["cushion"] == "250"
            mine = client.get("/api/money/safe").json()
            assert client.get("/api/money/settings").json()["cushion"] == "250"
        assert mine["cushion"] == 250.0 and mine["safe"] == 2400.0 - 250.0
        assert db.setting(conn, "cushion") == "500"                       # his own, as it was
        assert client.get("/api/money/safe").json()["cushion"] == 500.0

    def test_she_pins_her_own_payday(self, client, conn, world):
        with AsHer():
            assert client.patch("/api/money/settings", json={"payday": "2026-11-20"}).status_code == 200
            # As of TODAY: read on the real clock, a pinned Nov 20 payday was in the past from Nov 20 on.
            assert client.get("/api/money/safe?today={}".format(TODAY)).json()["payday"]["date"] == "2026-11-20"
        assert client.get("/api/money/safe?today={}".format(TODAY)).json()["payday"]["how"] != "set"

    def test_she_changes_none_of_his_settings(self, client, conn, world):
        with AsHer():
            for body in ({"face_id": "off"}, {"claude_joint": "on"}, {"cushion": "1", "split_shared": "on"}):
                assert client.patch("/api/money/settings", json=body).status_code == 403, body
        assert db.setting(conn, "face_id") == "on" and db.setting(conn, "partner_cushion") == "0"

    def test_he_cannot_write_hers(self, client, conn, world):
        assert client.patch("/api/money/settings", json={"partner_cushion": "9"}).status_code == 403

    def test_the_overview_carries_her_settings_and_her_number(self, client, conn, world):
        with AsHer():
            o = client.get("/api/money/overview").json()
        assert set(o["settings"]) <= {"partner_name", "split_shared", "cushion", "payday"}
        assert o["safe"]["checking_total"] == 2400.0

    def test_her_paycheck_is_her_payday_and_never_his(self, conn, world):
        pays = [plaid_tx("her-chk", -2000, d, merchant="Her Employer", primary="INCOME", detailed="INCOME_SALARY")
                for d in ("2026-08-21", "2026-09-04", "2026-09-18", "2026-10-02", "2026-10-16", "2026-10-30")]
        sorting.sort_new(conn, insert(conn, *pays), claude=False)
        recurring.detect(conn, TODAY)
        conn.commit()
        with AsHer():
            hers = safe.compute(conn, TODAY)["payday"]
        assert hers["how"] == "found" and hers["date"] == "2026-11-13"
        assert safe.compute(conn, TODAY)["payday"]["how"] == "month_end"

    def test_her_forecast_is_her_checking(self, conn, world):
        with AsHer():
            f = insights.forecast(conn, TODAY, now=datetime(2026, 11, 1, tzinfo=timezone.utc))
        assert f["start"] == 2400.0 and f["cushion"] == 0.0


class TestPaidFrom:
    """Review, Nov 13, #25: Safe to spend ignored which account pays each card."""

    def test_a_card_paid_from_a_bank_money_does_not_see_leaves_his_checking_alone(self, conn, world):
        statement(conn, "amex", 400, "2026-11-05")
        conn.execute("UPDATE accounts SET paid_from_name = 'Charles Schwab' WHERE id = 'amex'")
        assert safe.leaving(conn, TODAY, date(2026, 11, 30)) == []

    def test_a_card_paid_from_her_checking_is_hers_and_not_his(self, conn, world):
        statement(conn, "amex", 400, "2026-11-05")
        conn.execute("UPDATE accounts SET paid_from = 'her-chk' WHERE id = 'amex'")
        assert safe.leaving(conn, TODAY, date(2026, 11, 30)) == []
        with AsHer():
            assert [x["account_id"] for x in safe.leaving(conn, TODAY, date(2026, 11, 30))] == ["amex"]

    def test_her_card_paid_from_his_checking_is_his(self, conn, world):
        statement(conn, "her-card", 300, "2026-11-06")
        conn.execute("UPDATE accounts SET paid_from = 'his-chk' WHERE id = 'her-card'")
        assert [x["account_id"] for x in safe.leaving(conn, TODAY, date(2026, 11, 30))] == ["her-card"]
        with AsHer():
            assert safe.leaving(conn, TODAY, date(2026, 11, 30)) == []

    def test_a_paid_from_that_is_hidden_does_not_decide(self, conn, world):
        statement(conn, "amex", 400, "2026-11-05")
        conn.execute("UPDATE accounts SET paid_from = 'her-chk' WHERE id = 'amex'")
        conn.execute("UPDATE accounts SET hidden = 1 WHERE id = 'her-chk'")
        assert [x["account_id"] for x in safe.leaving(conn, TODAY, date(2026, 11, 30))] == ["amex"]


# ── 2. Her own alerts ──────────────────────────────────────────────────────────

class TestHerAlerts:
    def test_her_reconnect_is_on_her_list_and_not_his(self, conn, world):
        conn.execute("UPDATE logins SET status = 'reconnect' WHERE id IN (?, ?)", (world["his"], world["hers"]))
        conn.commit()
        mine = [i["id"] for i in signals.items(conn, TODAY) if ":reconnect:" in ":" + i["id"]]
        with AsHer():
            hers = [i["id"] for i in signals.items(conn, TODAY)]
        assert mine == ["money:reconnect:{}".format(world["his"])]
        assert "money:reconnect:{}".format(world["hers"]) in hers
        assert "money:reconnect:{}".format(world["his"]) not in hers

    def test_her_list_is_only_her_own(self, conn, world):
        statement(conn, "amex", 400, "2026-11-02")
        statement(conn, "her-card", 300, "2026-11-02")
        with AsHer():
            hers = signals.items(conn, TODAY)
        assert [i["id"] for i in hers if "card-due" in i["id"]] == ["money:card-due:her-card:2026-10-10"]
        # The bell's "I paid it" is his: her item has only Open.
        assert all(len(i["actions"]) == 1 for i in hers)
        assert [i["id"] for i in signals.items(conn, TODAY) if "card-due" in i["id"]] == ["money:card-due:amex:2026-10-10"]

    def test_her_shortfall_is_hers_apart_from_his(self, conn, world):
        conn.execute("UPDATE accounts SET available = 100 WHERE id = 'her-chk'")
        statement(conn, "her-card", 300, "2026-11-06")
        with AsHer():
            [item] = [i for i in signals.items(conn, TODAY) if ":short:" in i["id"]]
        assert item["id"].endswith(":partner") and item["id"].startswith("money:short:2026-")


def test_her_phone_hears_her_bell_and_his_hears_his(monkeypatch, tmp_path):
    from server import needs_push

    monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))         # its own store, never the repo's
    monkeypatch.setattr(needs_push.push, "configured", lambda: True)
    sent = []
    hers = {"id": "money:reconnect:7", "level": "today", "section": "money", "title": "Capital One",
            "actions": [{"label": "Open", "href": "/money#settings"}]}
    his = {"id": "money:reconnect:3", "level": "today", "section": "money", "title": "Coastal",
           "actions": [{"label": "Open", "href": "/money#settings"}]}
    conn = needs_push.push._connect()
    try:
        needs_push._tables(conn)
        for endpoint, person in (("https://push.example/his", "owner"), ("https://push.example/hers", "partner")):
            conn.execute("INSERT INTO subscriptions (endpoint, body, label, created_at, person) VALUES (?, '{}', '', ?, ?)",
                         (endpoint, "2026-01-01T00:00:00Z", person))
        conn.commit()
    finally:
        conn.close()
    noon = datetime(2026, 11, 2, 12, 0, tzinfo=needs_push.zone())
    needs_push.run(now=noon, items={"owner": [], "partner": []}, send=lambda *a, **k: {"sent": True})
    needs_push.run(now=noon, items={"owner": [his], "partner": [hers]},
                   send=lambda *a, **k: sent.append(k["endpoint"]) or {"sent": True})
    assert sorted(sent) == ["https://push.example/hers", "https://push.example/his"]
    conn = needs_push.push._connect()
    try:
        got = {(r[0], r[1]) for r in conn.execute("SELECT endpoint, item_id FROM needs_sent")}
    finally:
        conn.close()
    assert got == {("https://push.example/his", his["id"]), ("https://push.example/hers", hers["id"])}


# ── 3. Her edits, named as hers ────────────────────────────────────────────────

@pytest.fixture
def purchases(conn, world):
    ids = insert(conn, plaid_tx("amex", 6.5, "2026-10-20", merchant="Blue Bottle"),
                 plaid_tx("amex", 40.0, "2026-10-21", merchant="Trader Joes", primary="FOOD_AND_DRINK",
                          detailed="FOOD_AND_DRINK_GROCERIES"))
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    return ids


class TestHerEditsAreHers:
    def test_a_rule_she_makes_says_so(self, client, conn, purchases):
        with AsHer():
            made = client.post("/api/money/rules", json={"transaction_id": purchases[0], "category": "shopping"})
            assert made.status_code == 200, made.text
        rules = client.get("/api/money/rules").json()
        [rule] = [r for r in rules["items"] if r["id"] == made.json()["id"]]
        assert rule["by"] == "partner"
        listed = changes.listing(conn, True, TODAY)
        sorting_group = next(g for g in listed["groups"] if g["id"] == "sorting")
        [item] = next(p for p in sorting_group["parts"] if p["id"] == "rules")["items"]
        assert item["by"] == "partner"

    def test_his_change_after_hers_is_his(self, client, conn, purchases):
        with AsHer():
            rule_id = client.post("/api/money/rules", json={"transaction_id": purchases[0], "category": "shopping"}).json()["id"]
        assert client.patch("/api/money/rules/{}".format(rule_id), json={"category": "coffee"}).status_code == 200
        [rule] = [r for r in client.get("/api/money/rules").json()["items"] if r["id"] == rule_id]
        assert rule["by"] == "me"

    def test_a_purchase_she_sorts_by_hand_says_so(self, client, conn, purchases):
        with AsHer():
            assert client.patch("/api/money/transactions/" + purchases[1], json={"category": "shopping"}).status_code == 200
        client.patch("/api/money/transactions/" + purchases[0], json={"category": "coffee"})
        listed = changes.listing(conn, True, TODAY)
        part = next(p for g in listed["groups"] for p in g["parts"] if p["id"] == "by_hand")
        assert {i["id"]: i["by"] for i in part["items"]} == {purchases[1]: "partner", purchases[0]: "me"}

    def test_mark_all_looked_over_by_her_is_hers(self, client, conn, purchases):
        with AsHer():
            done = client.post("/api/money/review/accept-all", json={}).json()
        assert set(done["ids"]) == set(purchases)
        listed = changes.listing(conn, True, TODAY)
        part = next(p for g in listed["groups"] for p in g["parts"] if p["id"] == "looked_by_partner")
        assert part["count"] == 2 and all(i["by"] == "partner" for i in part["items"])
        assert part["title"] == "Looked over by Partner"
        edits = conn.execute("SELECT COUNT(*) FROM entry_edits WHERE kind = 'purchase' AND person = 'partner'").fetchone()[0]
        assert edits == 2

    def test_a_category_she_renames_says_so(self, client, conn, purchases):
        with AsHer():
            assert client.patch("/api/money/categories/coffee", json={"name": "Cafés", "hidden": True}).status_code == 200
        listed = changes.listing(conn, True, TODAY)
        part = next(p for g in listed["groups"] for p in g["parts"] if p["id"] == "categories")
        assert [i["by"] for i in part["items"] if i["id"] == "coffee"] == ["partner"]


# ── 4. Her own goals and trips ─────────────────────────────────────────────────

class TestHerGoals:
    @pytest.fixture
    def savings(self, conn, world):
        add_account(conn, world["his"], "his-sav", "depository", "savings", current=4000, name="His savings")
        add_account(conn, world["his"], "joint-sav", "depository", "savings", current=1500, name="Joint savings",
                    owner="both", joint=1)
        add_account(conn, world["hers"], "her-sav", "depository", "savings", current=3000, name="Her savings")

    def test_each_sees_only_their_own(self, client, savings):
        mine = client.post("/api/money/goals", json={"name": "Japan", "target": 3000}).json()
        with AsHer():
            hers = client.post("/api/money/goals", json={"name": "Her car", "target": 9000, "account_id": "her-sav"})
            assert hers.status_code == 200, hers.text
            listed = client.get("/api/money/goals").json()
        assert [g["name"] for g in listed["items"]] == ["Her car"]
        assert listed["items"][0]["has"] == 3000.0
        assert {a["id"] for a in listed["accounts"]} == {"her-sav", "joint-sav"}
        his = client.get("/api/money/goals").json()
        assert [g["name"] for g in his["items"]] == ["Japan"]
        assert {a["id"] for a in his["accounts"]} == {"his-sav", "joint-sav"}
        assert mine["name"] == "Japan"

    def test_she_edits_notes_and_removes_hers_and_never_his(self, client, savings):
        his_id = client.post("/api/money/goals", json={"name": "Japan", "target": 3000}).json()["id"]
        with AsHer():
            her_id = client.post("/api/money/goals", json={"name": "Trip fund", "target": 1000}).json()["id"]
            assert client.patch("/api/money/goals/{}".format(her_id), json={"name": "Lisbon"}).status_code == 200
            assert client.post("/api/money/goals/{}/amounts".format(her_id), json={"amount": 200}).status_code == 200
            assert client.delete("/api/money/goals/{}".format(her_id)).status_code == 200
            assert client.post("/api/money/goals/{}/restore".format(her_id)).json()["has"] == 200.0
            for method, path in (("PATCH", ""), ("DELETE", ""), ("POST", "/amounts")):
                r = client.request(method, "/api/money/goals/{}{}".format(his_id, path),
                                   json={"name": "x", "amount": 5} if method != "DELETE" else None)
                assert r.status_code == 404, (method, path, r.status_code)
        assert client.get("/api/money/goals").json()["items"][0]["name"] == "Japan"

    def test_she_cannot_fund_hers_with_his_account_nor_one_his_goal_uses(self, client, savings):
        client.post("/api/money/goals", json={"name": "Rainy day", "target": 5000, "account_id": "joint-sav"})
        with AsHer():
            assert client.post("/api/money/goals", json={"name": "x", "target": 1, "account_id": "his-sav"}).status_code == 400
            assert client.post("/api/money/goals", json={"name": "x", "target": 1, "account_id": "joint-sav"}).status_code == 400
        assert client.post("/api/money/goals", json={"name": "x", "target": 1, "account_id": "her-sav"}).status_code == 400

    def test_an_existing_goal_is_his(self, conn, savings):
        goals.create(conn, {"name": "Before", "target": 10}, TODAY)
        assert conn.execute("SELECT owner FROM goals").fetchone()[0] == "me"


class TestHerTrips:
    def test_each_adds_their_own_and_the_trip_sections_are_both(self, client, conn):
        conn.execute("INSERT INTO trips (name, start, end, source) VALUES ('Mexico City', '2026-09-01', '2026-09-07', 'trip')")
        conn.execute("INSERT INTO trips (name, start, end, source, private) VALUES ('Surprise', '2026-12-01', '2026-12-03', 'trip', 1)")
        conn.commit()
        assert client.post("/api/money/trips", json={"name": "Boston", "start": "2026-06-01", "end": "2026-06-03"}).status_code == 200
        with AsHer():
            # The same day his starts: hers is hers.
            assert client.post("/api/money/trips", json={"name": "Girls trip", "start": "2026-06-01",
                                                         "end": "2026-06-04"}).status_code == 200
            hers = [t["name"] for t in client.get("/api/money/trips").json()["items"]]
        his = [t["name"] for t in client.get("/api/money/trips").json()["items"]]
        assert hers == ["Mexico City", "Girls trip"]
        assert his == ["Surprise", "Mexico City", "Boston"]

    def test_she_removes_hers_and_never_his_or_the_trip_sections(self, client, conn):
        conn.execute("INSERT INTO trips (name, start, end, source) VALUES ('Mexico City', '2026-09-01', '2026-09-07', 'trip')")
        conn.commit()
        his = client.post("/api/money/trips", json={"name": "Boston", "start": "2026-06-01", "end": "2026-06-03"}).json()
        shared = conn.execute("SELECT id FROM trips WHERE source = 'trip'").fetchone()[0]
        with AsHer():
            mine = client.post("/api/money/trips", json={"name": "Hers", "start": "2026-07-01", "end": "2026-07-02"}).json()
            assert client.delete("/api/money/trips/{}".format(his["id"])).status_code == 404
            assert client.delete("/api/money/trips/{}".format(shared)).status_code == 404
            assert client.delete("/api/money/trips/{}".format(mine["id"])).status_code == 200
        assert client.delete("/api/money/trips/{}".format(mine["id"])).status_code == 404     # hers is not his to remove
        assert {t["name"] for t in client.get("/api/money/trips").json()["items"]} == {"Mexico City", "Boston"}

    def test_the_trip_section_still_lands_on_one_row(self, conn):
        insights.TRIP_SOURCE.append(lambda: {"name": "Lisbon", "start": "2026-10-01", "end": "2026-10-05"})
        try:
            insights.remember_trip(conn, force=True)
            insights.remember_trip(conn, force=True)
        finally:
            insights.TRIP_SOURCE.pop()
        assert conn.execute("SELECT COUNT(*), MIN(owner) FROM trips WHERE source = 'trip'").fetchone()[:] == (1, "me")


# ── 5. Ask Money and Claude's guesses, for her ─────────────────────────────────

class TestHerAI:
    def test_ask_money_reads_her_accounts_only(self, conn, world):
        insert(conn, plaid_tx("amex", 90.0, "2026-10-20", merchant="His Barber"),
               plaid_tx("her-card", 30.0, "2026-10-21", merchant="Her Bakery"),
               plaid_tx("joint-chk", 15.0, "2026-10-22", merchant="Joint Grocer"))
        with AsHer():
            got = agent.t_top_shops(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY)
            assert [s["shop"] for s in got["shops"]] == ["Her Bakery"]
            db.set_setting(conn, "claude_joint", "on")
            joint = {s["shop"] for s in agent.t_top_shops(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY)["shops"]}
        assert joint == {"Her Bakery", "Joint Grocer"}
        mine = {s["shop"] for s in agent.t_top_shops(conn, {"start": "2026-10-01", "end": "2026-10-31"}, TODAY)["shops"]}
        assert "Her Bakery" not in mine and "His Barber" in mine

    def test_her_question_runs_as_her_and_only_she_reads_its_answer(self, conn, world):
        insert(conn, plaid_tx("amex", 90.0, "2026-10-20", merchant="His Barber"),
               plaid_tx("her-card", 30.0, "2026-10-21", merchant="Her Bakery"))
        seen = []

        def call(system, question, tools, run_tool, final, config, on_step=None):
            seen.append(run_tool("top_shops", {"start": "2026-10-01", "end": "2026-10-31"}))
            return {"summary": "Mostly the bakery."}

        with AsHer():
            job = agent.ask("Where did my money go?", TODAY, call=call, background=True)
            for _ in range(200):
                if agent.job(job["id"])["status"] != "working":
                    break
                import time
                time.sleep(0.01)
            assert agent.job(job["id"])["status"] == "done"
        assert [s["shop"] for s in seen[0]["shops"]] == ["Her Bakery"]
        assert agent.job(job["id"]) is None                                 # his eyes: not his question

    def test_claude_guesses_her_own_purchases_and_none_she_did_not_send(self, conn, world):
        add_account(conn, world["his"], "labeled-hers", "credit", "credit card", name="Card he marks hers", owner="partner")
        own, labeled = insert(conn, plaid_tx("her-card", 12.0, "2026-10-21", merchant="Her Bakery"),
                              plaid_tx("labeled-hers", 12.0, "2026-10-21", merchant="Other Bakery"))
        [row_own] = sorting._rows(conn, [own])
        [row_labeled] = sorting._rows(conn, [labeled])
        assert sorting.may_ask_claude(conn, row_own) is True
        assert sorting.may_ask_claude(conn, row_labeled) is False
        conn.execute("UPDATE transactions SET private = 1 WHERE id = ?", (own,))
        [row_own] = sorting._rows(conn, [own])
        assert sorting.may_ask_claude(conn, row_own) is False


def test_the_migration_keeps_every_trip_and_makes_them_his(tmp_path, monkeypatch):
    """A database at 037 with trips gets them all back at 038, each his, ids unchanged."""
    import sqlite3

    from core import migrate

    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    applied = []
    import os
    for name in sorted(os.listdir(db.MIGRATIONS_DIR)):
        if name.endswith(".sql") and name < "038":
            applied.append(name)
    monkeypatch.setattr(db, "DB_PATH", path)
    raw.close()
    old = tmp_path / "old_migrations"
    old.mkdir()
    for name in applied:
        (old / name).write_text(open(os.path.join(db.MIGRATIONS_DIR, name)).read())
    conn = db.connect()
    migrate.run(conn, str(old))
    conn.execute("INSERT INTO trips (id, name, start, end, source) VALUES (41, 'Old trip', '2025-05-01', '2025-05-04', 'you')")
    conn.execute("INSERT INTO goals (name, target, plan_from) VALUES ('Old goal', 100, '2025-01-01')")
    conn.commit()
    migrate.run(conn, db.MIGRATIONS_DIR)
    assert conn.execute("SELECT id, name, owner FROM trips").fetchall()[0][:] == (41, "Old trip", "me")
    assert conn.execute("SELECT owner FROM goals").fetchone()[0] == "me"
    conn.close()

