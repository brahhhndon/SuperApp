"""Goals and money set aside (roadmap X10): progress, a month needed, on track."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import goals
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login

TODAY = date(2026, 11, 8)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def savings(conn):
    login = add_login(conn, "Ally")
    acct = add_account(conn, login, "hysa", "depository", "savings", current=4000, name="High yield")
    add_account(conn, login, "chk", "depository", "checking", current=900, name="Everyday")
    add_account(conn, login, "hers", "depository", "savings", current=7000, name="Her savings", owner="partner")
    add_account(conn, login, "both", "depository", "savings", current=1500, name="Joint savings", owner="both")
    conn.commit()
    return acct


def test_a_goal_you_fund_yourself_adds_up_your_notes(conn):
    g = goals.create(conn, {"name": " Emergency  fund ", "target": 1000, "saved": 250}, TODAY)
    assert (g["name"], g["has"], g["to_go"], g["progress"]) == ("Emergency fund", 250.0, 750.0, 0.25)
    assert g["state"] == "no_date" and g["monthly"] is None
    entry = goals.note(conn, g["id"], 100, None, TODAY)
    assert entry["goal"]["has"] == 350.0
    took = goals.note(conn, g["id"], -50, "2026-11-09", TODAY)
    assert took["goal"]["has"] == 300.0
    # Undo the note: it is gone, and the total with it.
    assert goals.unnote(conn, g["id"], took["amount_id"], TODAY)["has"] == 350.0
    with pytest.raises(LookupError):
        goals.unnote(conn, g["id"], took["amount_id"], TODAY)


def test_a_month_needed_and_on_track_against_the_line_from_the_start(conn):
    # $3,000 by May 8, 2027 (181 days), from $0 today.
    g = goals.create(conn, {"name": "Japan", "target": 3000, "due": "2027-05-08"}, TODAY)
    assert g["state"] == "on_track"                      # nothing is expected on day one
    assert g["monthly"] == round(3000 / (181 / goals.MONTH_DAYS), 2)
    # A month on, the line expects 3000 * 30/181 = 497.24.
    later = date(2026, 12, 8)
    goals.note(conn, g["id"], 300, "2026-11-20", later)
    behind = goals.view(conn, goals._row(conn, g["id"]), later)
    assert behind["state"] == "behind" and behind["behind_by"] == round(3000 * 30 / 181 - 300, 2)
    assert behind["monthly"] == round(2700 / (151 / goals.MONTH_DAYS), 2)
    goals.note(conn, g["id"], 250, "2026-12-01", later)
    ahead = goals.view(conn, goals._row(conn, g["id"]), later)
    assert ahead["state"] == "on_track" and ahead["ahead_by"] == round(550 - 3000 * 30 / 181, 2)


def test_reached_and_past_its_date(conn):
    g = goals.create(conn, {"name": "Couch", "target": 800, "due": "2026-12-01", "saved": 800}, TODAY)
    assert g["state"] == "reached" and g["to_go"] == 0 and g["progress"] == 1.0
    late = goals.create(conn, {"name": "Bike", "target": 500, "due": "2026-11-01", "saved": 100}, TODAY)
    assert late["state"] == "past" and late["to_go"] == 400.0 and late["monthly"] is None


def test_a_linked_account_funds_it_with_its_balance_and_nothing_else(conn, savings):
    g = goals.create(conn, {"name": "House", "target": 20000, "due": "2028-11-08", "account_id": savings,
                            "saved": 999}, TODAY)
    assert g["has"] == 4000.0 and g["account"]["name"] == "High yield" and g["amounts"] == []
    # The plan starts from the balance it had: still on track today.
    assert g["state"] == "on_track"
    conn.execute("UPDATE accounts SET current = 4500 WHERE id = ?", (savings,))
    assert goals.every(conn, TODAY)["items"][0]["has"] == 4500.0
    with pytest.raises(ValueError):
        goals.note(conn, g["id"], 50, None, TODAY)        # its balance is what it has
    # One account funds one goal.
    with pytest.raises(ValueError):
        goals.create(conn, {"name": "Car", "target": 5000, "account_id": savings}, TODAY)


def test_only_his_and_joint_savings_can_be_linked(conn, savings):
    ids = [a["id"] for a in goals.linkable(conn)]
    assert ids == ["hysa", "both"] or sorted(ids) == ["both", "hysa"]
    for bad in ("hers", "chk", "nope"):
        with pytest.raises(ValueError):
            goals.create(conn, {"name": "X", "target": 10, "account_id": bad}, TODAY)


def test_an_edit_restarts_the_plan_and_undo_puts_it_back(conn):
    g = goals.create(conn, {"name": "Japan", "target": 3000, "due": "2027-05-08"}, date(2026, 10, 8))
    goals.note(conn, g["id"], 100, None, TODAY)
    before = goals.view(conn, goals._row(conn, g["id"]), TODAY)
    assert before["state"] == "behind"
    changed = goals.edit(conn, g["id"], {"target": 2000, "name": "Japan trip"}, TODAY)
    assert changed["goal"]["target"] == 2000.0 and changed["goal"]["state"] == "on_track"
    row = goals._row(conn, g["id"])
    assert (row["plan_from"], row["plan_start"]) == ("2026-11-08", 100.0)
    # A name alone doesn't move the plan.
    goals.edit(conn, g["id"], {"name": "Tokyo"}, date(2026, 11, 20))
    assert goals._row(conn, g["id"])["plan_from"] == "2026-11-08"
    back = goals.undo(conn, g["id"], changed["undo"], TODAY)
    assert (back["name"], back["target"], back["state"]) == ("Japan", 3000.0, "behind")


def test_remove_and_restore(conn, savings):
    g = goals.create(conn, {"name": "House", "target": 20000, "account_id": savings}, TODAY)
    goals.remove(conn, g["id"])
    assert goals.every(conn, TODAY)["items"] == []
    # Its account is free again, and back it can't take one another goal holds.
    other = goals.create(conn, {"name": "Car", "target": 5000, "account_id": savings}, TODAY)
    with pytest.raises(ValueError):
        goals.restore(conn, g["id"], TODAY)
    goals.remove(conn, other["id"])
    assert goals.restore(conn, g["id"], TODAY)["name"] == "House"


@pytest.mark.parametrize("body", [
    {"name": "", "target": 10}, {"name": "x" * 81, "target": 10}, {"name": "A", "target": 0},
    {"name": "A", "target": -5}, {"name": "A", "target": "lots"}, {"name": "A", "target": True},
    {"name": "A", "target": 10, "due": "soon"}, {"name": 5, "target": 10}, {"name": "A", "target": 1e12},
])
def test_what_it_refuses(conn, body):
    with pytest.raises(ValueError):
        goals.create(conn, body, TODAY)


def test_the_routes(client, savings):
    made = client.post("/api/money/goals?today=2026-11-08",
                       json={"name": "Japan", "target": 3000, "due": "2027-05-08", "saved": 200})
    assert made.status_code == 200, made.text
    gid = made.json()["id"]
    listed = client.get("/api/money/goals?today=2026-11-08").json()
    assert [g["name"] for g in listed["items"]] == ["Japan"]
    assert {a["id"] for a in listed["accounts"]} == {"hysa", "both"}
    noted = client.post("/api/money/goals/{}/amounts".format(gid), json={"amount": 50}).json()
    assert noted["goal"]["has"] == 250.0
    assert client.delete("/api/money/goals/{}/amounts/{}".format(gid, noted["amount_id"])).json()["has"] == 200.0
    edited = client.patch("/api/money/goals/{}".format(gid), json={"target": 4000}).json()
    assert edited["goal"]["target"] == 4000.0
    undone = client.post("/api/money/goals/{}/undo".format(gid), json={"undo": edited["undo"]}).json()
    assert undone["target"] == 3000.0
    assert client.post("/api/money/goals", json={"name": "", "target": 1}).status_code == 400
    assert client.patch("/api/money/goals/999", json={"name": "x"}).status_code == 404
    assert client.delete("/api/money/goals/{}".format(gid)).json() == {"ok": True}
    assert client.get("/api/money/goals").json()["items"] == []
    assert client.post("/api/money/goals/{}/restore".format(gid)).json()["name"] == "Japan"


def test_claude_reads_goals_only_through_the_scoped_goals_tool():
    """Ask Money v3 (2026-12-07) lets Claude read goals, but only through its one goals tool, which
    keeps to the asker's goals and drops the amounts of a goal funded by an account Claude may not
    see (test_ask_money_v3.py holds those checks). No other tool touches the goals table."""
    import inspect

    from apps.money import agent
    readers = [name for name, fn in vars(agent).items()
               if callable(fn) and name.startswith("t_") and "goals" in inspect.getsource(fn)]
    assert readers == ["t_goals"]


@pytest.mark.parametrize("change,why", [
    ("UPDATE accounts SET hidden = 1 WHERE id = 'hysa'", "hidden"),
    ("UPDATE accounts SET owner = 'partner' WHERE id = 'hysa'", "partner"),
    ("UPDATE logins SET status = 'removed'", "disconnected"),
])
def test_an_account_no_longer_linkable_reads_as_unlinked_and_a_name_edit_still_saves(conn, savings, change, why):
    """Hidden, the partner's or disconnected since it was linked: the goal
    doesn't count its balance and says why, and editing only the name (the
    sheet sends the account back as it was) still saves (review, Nov 8)."""
    g = goals.create(conn, {"name": "House", "target": 10000, "account_id": "hysa"}, TODAY)
    assert g["has"] == 4000.0 and g["account"]["id"] == "hysa" and g["unlinked"] is None
    conn.execute(change)
    seen = goals.view(conn, goals._row(conn, g["id"]), TODAY)
    assert seen["account"] is None and seen["unlinked"] == {"id": "hysa", "why": why}
    assert seen["has"] == 0.0 and seen["progress"] == 0.0
    edited = goals.edit(conn, g["id"], {"name": "A house", "target": 10000, "due": None, "account_id": "hysa"}, TODAY)
    assert edited["goal"]["name"] == "A house" and goals._row(conn, g["id"])["account_id"] == "hysa"
    # Its undo puts the name back without asking the account again.
    assert goals.undo(conn, g["id"], edited["undo"], TODAY)["name"] == "House"
    # Linking it anew is still refused.
    other = goals.create(conn, {"name": "Car", "target": 5000}, TODAY)
    with pytest.raises(ValueError):
        goals.edit(conn, other["id"], {"account_id": "hysa"}, TODAY)
