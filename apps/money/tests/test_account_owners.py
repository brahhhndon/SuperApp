"""Whose each account is (migration 011): the owner's, the partner's, or both.

2026-11-06: "I would also like to be able to apply an account to
myself, the partner, or both. So that bank accounts and cards can show who they
belong to."

Three promises are held here:

  * the migration carries the old joint switch over (joint -> both), and
    `joint` stays in step with `owner` whichever one is written;
  * a partner-only account is kept from Claude, the subscription audit and the
    names in Needs you, whatever "Let Claude see joint accounts" says; a
    joint one reaches Claude only with that switch on (2026-11-06:
    "Add the switch to allow for joint accounts");
  * only the owner's and joint checking count toward Safe to spend and the
    forecast, and the partner's own card is not counted as leaving his checking.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, db, insights, recurring, safe, signals, sorting, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import migrate

TODAY = date(2026, 11, 5)
SHOPPING = dict(primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
HERS = "sam only boutique"


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


def _owner(conn, account_id):
    row = conn.execute("SELECT owner, joint FROM accounts WHERE id = ?", (account_id,)).fetchone()
    return row["owner"], row["joint"]


@pytest.fixture
def world(conn, client):
    """The owner's card and checking, a joint checking, and the partner's own checking
    and card, each set through the route Settings uses."""
    mine = add_login(conn, "American Express")
    card = add_account(conn, mine, "amex", "credit", "credit card", name="Amex Gold", current=900)
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", current=2000,
                      available=2000, name="Coastal checking")
    joint = add_account(conn, add_login(conn, "Capital One"), "joint", "depository", "checking", current=1000,
                        available=1000, name="Joint checking")
    hers_login = add_login(conn, "Ally")
    hers = add_account(conn, hers_login, "kchk", "depository", "checking", current=5000, available=5000,
                       name="Ally checking")
    her_card = add_account(conn, hers_login, "kcard", "credit", "credit card", current=300, name="Ally card")
    for acct, owner in ((joint, "both"), (hers, "partner"), (her_card, "partner")):
        assert client.patch("/api/money/accounts/{}".format(acct), json={"owner": owner}).status_code == 200
    ids = insert(conn,
                 plaid_tx(card, 120.0, "2026-10-03", merchant="Uniqlo", **SHOPPING),
                 plaid_tx(hers, 75.0, "2026-10-14", merchant="Sam Only Boutique", **SHOPPING),
                 plaid_tx(hers, 640.0, "2026-11-03", merchant="Sam Only Boutique", **SHOPPING),
                 *[plaid_tx(her_card, 11.99, "2026-{:02d}-08".format(m), merchant="Sam Only Boutique",
                            primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES") for m in (7, 8, 9, 10)])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    conn.commit()
    return {"card": card, "chk": chk, "joint": joint, "hers": hers, "her_card": her_card, "ids": ids}


class TestTheMigration:
    def test_a_joint_account_becomes_both_and_the_rest_the_owners(self, tmp_path):
        """A database as it stood at 010, with the joint switch on for one
        account, then 011 applied on top."""
        before = tmp_path / "before"
        before.mkdir()
        for name in sorted(os.listdir(db.MIGRATIONS_DIR)):
            if name.endswith(".sql") and name < "011":
                shutil.copy(os.path.join(db.MIGRATIONS_DIR, name), before / name)
        conn = sqlite3.connect(str(tmp_path / "old.db"))
        conn.row_factory = sqlite3.Row
        migrate.run(conn, str(before))
        conn.execute("INSERT INTO logins (item_id, institution_name, kind, token) VALUES ('i', 'Bank', 'bank', X'')")
        conn.execute("INSERT INTO accounts (id, login_id, name, joint) VALUES ('j', 1, 'Joint', 1), ('m', 1, 'Mine', 0)")
        conn.commit()
        assert "011_account_owners.sql" in migrate.run(conn, db.MIGRATIONS_DIR)
        owners = {r["id"]: (r["owner"], r["joint"]) for r in conn.execute("SELECT id, owner, joint FROM accounts")}
        assert owners == {"j": ("both", 1), "m": ("me", 0)}
        conn.close()

    def test_a_new_account_is_the_owners(self, conn):
        acct = add_account(conn, add_login(conn), "new")
        assert _owner(conn, acct) == ("me", 0)

    def test_owner_must_be_one_of_three(self, conn):
        acct = add_account(conn, add_login(conn), "x")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE accounts SET owner = 'roommate' WHERE id = ?", (acct,))


class TestPatch:
    def test_owner_sets_joint(self, client, conn):
        acct = add_account(conn, add_login(conn), "a")
        for owner, joint in (("partner", 1), ("both", 1), ("me", 0), ("partner", 1)):
            body = client.patch("/api/money/accounts/a", json={"owner": owner}).json()
            assert (body["owner"], body["joint"]) == (owner, joint)
            assert _owner(conn, acct) == (owner, joint)

    def test_the_old_joint_switch_still_works(self, client, conn):
        add_account(conn, add_login(conn), "a")
        assert client.patch("/api/money/accounts/a", json={"joint": True}).json()["owner"] == "both"
        assert client.patch("/api/money/accounts/a", json={"joint": False}).json()["owner"] == "me"
        client.patch("/api/money/accounts/a", json={"owner": "partner"})
        # Switching joint on for the partner's account leaves it hers.
        assert client.patch("/api/money/accounts/a", json={"joint": True}).json()["owner"] == "partner"

    def test_owner_wins_over_joint_in_one_body(self, client, conn):
        add_account(conn, add_login(conn), "a")
        body = client.patch("/api/money/accounts/a", json={"owner": "partner", "joint": False}).json()
        assert (body["owner"], body["joint"]) == ("partner", 1)

    def test_a_bad_owner_is_a_400_that_says_why(self, client, conn):
        add_account(conn, add_login(conn), "a")
        for bad in ("roommate", "", None, 1, "Partner"):
            r = client.patch("/api/money/accounts/a", json={"owner": bad})
            assert r.status_code == 400 and "me, partner, both" in r.text, bad
        assert _owner(conn, "a") == ("me", 0)

    def test_an_unknown_account_is_a_404(self, client):
        assert client.patch("/api/money/accounts/nope", json={"owner": "partner"}).status_code == 404


class TestThePartnersAccountIsKeptFromClaude:
    def _seen(self, conn):
        args = {"start": "2026-01-01", "end": "2026-12-31"}
        return json.dumps([agent.TOOLS[name]["run"](conn, args, TODAY) for name in agent.READING]).lower()

    def test_no_tool_answers_with_her_purchases(self, conn, world):
        seen = self._seen(conn)
        assert "uniqlo" in seen
        for never in (HERS, "ally", "ally checking", "ally card"):
            assert never not in seen, never

    def test_not_even_with_the_joint_switch_on(self, conn, world):
        db.set_setting(conn, "claude_joint", "on")
        seen = self._seen(conn)
        assert "uniqlo" in seen
        for never in (HERS, "ally", "ally checking", "ally card"):
            assert never not in seen, never

    def test_the_subscription_audit_never_sees_her_subscription(self, conn, world):
        assert any(r["merchant_key"] == "e:ent-sam-only-boutique"
                   for r in recurring.active(conn, "out")), "the test needs her subscription found"
        assert HERS not in json.dumps(agent.recurring_for_claude(conn)).lower()
        sent = {}

        def call(system, prompt, schema, config):
            sent["prompt"] = prompt.lower()
            return {"findings": []}

        agent.audit(conn, TODAY, call=call)
        assert HERS not in sent.get("prompt", "")
        db.set_setting(conn, "claude_joint", "on")
        assert HERS not in json.dumps(agent.recurring_for_claude(conn)).lower()

    def test_sorting_never_asks_claude_about_her_purchase(self, conn, world):
        [row] = sorting._rows(conn, [world["ids"][1]])
        assert row["account_joint"] == 1 and row["account_owner"] == "partner"
        assert sorting.may_ask_claude(conn, row) is False
        db.set_setting(conn, "claude_joint", "on")
        assert sorting.may_ask_claude(conn, row) is False

    def test_needs_you_names_her_account_not_the_shop(self, conn, world):
        items = signals.items(conn, TODAY)
        text = json.dumps(items).lower()
        assert HERS not in text
        assert any(i["title"].startswith("A charge on Ally checking") for i in items), [i["title"] for i in items]


JOINT_SHOP, JOINT_SUB = "joint grocer", "shared stream"


@pytest.fixture
def both(conn, world):
    """The world, with purchases and a subscription on the joint checking,
    and a shop the owner sorted by hand on the partner's card and on the joint one."""
    ids = insert(conn,
                 plaid_tx(world["joint"], 55.0, "2026-10-20", merchant="Joint Grocer", **SHOPPING),
                 *[plaid_tx(world["joint"], 9.99, "2026-{:02d}-12".format(m), merchant="Shared Stream",
                            primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES") for m in (7, 8, 9, 10)])
    sorting.sort_new(conn, ids, claude=False)
    recurring.detect(conn, TODAY)
    for key in ("e:ent-sam-only-boutique", "e:ent-joint-grocer"):
        sorting.record_choice(conn, key, "shopping")
    conn.commit()
    return dict(world, joint_ids=ids)


class TestTheJointSwitch:
    """Settings' "Let Claude see joint accounts": off (the default) keeps
    joint accounts from Claude as before; on lets them through on every path
    Claude reads (Ask Money's tools, the monthly subscription check, Claude's
    sorting and its examples). The partner's own stay out either way."""

    def _seen(self, conn):
        args = {"start": "2026-01-01", "end": "2026-12-31"}
        return json.dumps([agent.TOOLS[name]["run"](conn, args, TODAY) for name in agent.READING]).lower()

    def test_off_by_default(self, conn, both):
        assert db.setting(conn, "claude_joint") == "off"
        seen = self._seen(conn)
        assert "uniqlo" in seen
        for never in (JOINT_SHOP, JOINT_SUB, HERS):
            assert never not in seen, never

    def test_on_shows_joint_and_never_hers(self, conn, both):
        db.set_setting(conn, "claude_joint", "on")
        seen = self._seen(conn)
        assert JOINT_SHOP in seen and JOINT_SUB in seen
        assert HERS not in seen

    def test_ask_money_totals_follow_the_switch(self, conn, both):
        args = {"start": "2026-07-01", "end": "2026-11-05"}
        off = agent.TOOLS["spending_by_category"]["run"](conn, args, TODAY)["total"]
        db.set_setting(conn, "claude_joint", "on")
        on = agent.TOOLS["spending_by_category"]["run"](conn, args, TODAY)["total"]
        assert round(on - off, 2) == round(55.0 + 4 * 9.99, 2)

    def test_the_subscription_check(self, conn, both):
        sent = []

        def call(system, prompt, schema, config):
            sent.append(prompt.lower())
            return {"findings": []}

        names = lambda: {i["name"].lower() for i in agent.recurring_for_claude(conn)}    # noqa: E731
        assert JOINT_SUB not in names() and HERS not in names()
        agent.audit(conn, TODAY, call=call)
        # Off, the only subscriptions are joint and the partner's: nothing to ask.
        assert sent == []
        db.set_setting(conn, "claude_joint", "on")
        assert JOINT_SUB in names() and HERS not in names()
        agent.audit(conn, TODAY, call=call)
        assert len(sent) == 1 and JOINT_SUB in sent[0] and HERS not in sent[0]

    def test_claude_sorting(self, conn, both):
        [joint_row] = sorting._rows(conn, [both["joint_ids"][0]])
        [her_row] = sorting._rows(conn, [both["ids"][1]])
        assert (joint_row["account_owner"], her_row["account_owner"]) == ("both", "partner")
        assert sorting.may_ask_claude(conn, joint_row) is False
        assert sorting.may_ask_claude(conn, her_row) is False
        db.set_setting(conn, "claude_joint", "on")
        assert sorting.may_ask_claude(conn, joint_row) is True
        assert sorting.may_ask_claude(conn, her_row) is False

    def test_sorting_examples_never_name_her_shop(self, conn, both):
        for _ in range(2):
            sorting.record_choice(conn, "e:ent-uniqlo", "shopping")
        [row] = sorting._rows(conn, [both["ids"][0]])
        off = sorting.prompt_for(conn, [row]).lower()
        assert "uniqlo -> shopping" in off
        assert JOINT_SHOP not in off and HERS not in off
        db.set_setting(conn, "claude_joint", "on")
        on = sorting.prompt_for(conn, [row]).lower()
        assert "joint grocer -> shopping" in on and HERS not in on

    def test_ask_money_never_sends_her_purchases(self, conn, both):
        db.set_setting(conn, "claude_joint", "on")
        conn.commit()
        sent = []

        def call(system, question, tools, run_tool, final, config, on_step=None):
            for name in agent.READING:
                sent.append(json.dumps(run_tool(name, {"start": "2026-01-01", "end": "2026-12-31"})).lower())
            return {"summary": "ok"}

        job = agent.ask("Where did my money go?", today=TODAY, call=call, background=False)
        assert job["status"] == "done"
        assert any(JOINT_SHOP in s for s in sent)
        assert not any(HERS in s for s in sent)

    def test_the_setting_is_patched_and_must_be_on_or_off(self, client, conn):
        assert client.get("/api/money/settings").json()["claude_joint"] == "off"
        assert client.patch("/api/money/settings", json={"claude_joint": "on"}).json()["claude_joint"] == "on"
        assert db.setting(conn, "claude_joint") == "on"
        r = client.patch("/api/money/settings", json={"claude_joint": "yes"})
        assert r.status_code == 400 and "on or off" in r.text
        assert client.patch("/api/money/settings", json={"claude_joint": "off"}).json()["claude_joint"] == "off"


class TestSafeToSpend:
    def test_her_checking_does_not_count_and_joint_does(self, conn, world):
        s = safe.compute(conn, TODAY)
        assert s["checking_total"] == 3000.0
        assert sorted((x["name"], x["owner"]) for x in s["checking"]) == [
            ("Coastal checking", "me"), ("Joint checking", "both")]

    def test_her_card_statement_is_not_leaving_his_checking(self, conn, world):
        for acct in ("amex", "kcard"):
            conn.execute("INSERT INTO statements (account_id, issued, balance, due) VALUES (?, '2026-11-01', 300, "
                         "'2026-11-07')", (acct,))
        going = safe.leaving(conn, TODAY, date(2026, 11, 30))
        assert [x["account_id"] for x in going if x["source"] == "statement"] == ["amex"]
        titles = [i["title"] for i in signals.card_due(conn, TODAY)]
        assert titles == ["Amex Gold is due Sat Nov 7"]

    def test_the_forecast_starts_from_the_same_checking(self, conn, world):
        assert insights.forecast(conn, TODAY, days=10)["start"] == 3000.0

    def test_making_it_his_counts_it_again(self, client, conn, world):
        client.patch("/api/money/accounts/kchk", json={"owner": "me"})
        assert safe.compute(conn, TODAY)["checking_total"] == 8000.0


class TestScreensCarryTheOwner:
    def test_overview_cards_and_activity(self, client, conn, world):
        overview = client.get("/api/money/overview?today=2026-11-05").json()
        owners = {a["id"]: a["owner"] for a in overview["accounts"]}
        assert owners == {"amex": "me", "chk": "me", "joint": "both", "kchk": "partner", "kcard": "partner"}
        assert overview["net_worth"]["by_owner"] == {"me": 1100.0, "partner": 4700.0, "both": 1000.0}
        assert sum(overview["net_worth"]["by_owner"].values()) == overview["net_worth"]["total"]
        cards = {c["id"]: c["owner"] for c in client.get("/api/money/cards").json()["items"]}
        assert cards == {"amex": "me", "kcard": "partner"}
        rows = client.get("/api/money/activity").json()["items"]
        assert {r["account_owner"] for r in rows if r["account_id"] == "kchk"} == {"partner"}

    def test_coming_up_leaves_out_her_subscriptions(self, client, world):
        coming = client.get("/api/money/overview?today=2026-11-05").json()["coming"]
        assert not any("Sam" in (c.get("name") or "") for c in coming)

    def test_the_whose_filter(self, client, conn, world):
        everything = client.get("/api/money/activity").json()
        hers = client.get("/api/money/activity?owner=partner").json()
        mine = client.get("/api/money/activity?owner=me").json()
        assert {r["account_owner"] for r in hers["items"]} == {"partner"}
        assert hers["summary"]["count"] == 6 and mine["summary"]["count"] == 1
        assert client.get("/api/money/activity?owner=both").json()["summary"]["count"] == 0
        assert hers["summary"]["count"] + mine["summary"]["count"] == everything["summary"]["count"]
        assert client.get("/api/money/activity?owner=roommate").status_code == 422
        found = client.post("/api/money/search", json={"q": "boutique", "owner": "partner"}).json()
        assert found["summary"]["count"] == 6
        assert client.post("/api/money/search", json={"q": "boutique", "owner": "me"}).json()["summary"]["count"] == 0

    def test_mark_all_looked_over_keeps_to_the_filter(self, client, conn, world):
        conn.execute("UPDATE transactions SET looked_at = NULL")
        conn.commit()
        done = client.post("/api/money/review/accept-all", json={"owner": "me"}).json()
        assert done["accepted"] == 1
        left = views.activity(conn, review=True)["summary"]["count"]
        assert left == 6

    def test_the_purchase_sheet_has_it(self, client, world):
        tx = client.get("/api/money/transactions/{}".format(world["ids"][1]))
        assert tx.status_code == 200 and tx.json()["account_owner"] == "partner"
