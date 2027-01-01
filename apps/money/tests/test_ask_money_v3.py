"""Ask Money v3 (2026-12-07): balances, Safe to spend, Left to spend, debts, investments and goals, and
the purchases behind a number.

The same line as the purchases: only the asker's own accounts, and joint ones with "Let Claude see joint
accounts" on; accounts by role, never a name, mask or bank; and a screen whose sum would carry an account
Claude may not see is not sent at all. A link to the purchases never shows more than Claude saw.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from apps.money import agent, db, insights, privacy, sorting
from apps.money.tests.conftest import add_account, add_holding, add_login, insert, plaid_tx
from core import access

TODAY = date(2026, 11, 20)
SHOPPING = {"primary": "GENERAL_MERCHANDISE", "detailed": "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"}


@pytest.fixture
def as_partner():
    tokens = []

    def go():
        tokens.append(access.set_viewer(access.PARTNER))
    yield go
    for t in reversed(tokens):
        access.reset_viewer(t)


@pytest.fixture
def world(conn):
    bank = add_login(conn, "First Example Bank")
    checking = add_account(conn, bank, "chk", "depository", "checking", current=3000, available=2900,
                           name="Everyday Checking", mask="7351")
    card = add_account(conn, bank, "amex", "credit", "credit card", current=900, name="Gold Card",
                       credit_limit=5000, mask="7352")
    conn.execute("INSERT INTO statements (account_id, issued, balance, due, minimum, interest, apr) "
                 "VALUES (?, '2026-10-25', 850, '2026-11-22', 40, 20.5, 24.99)", (card,))
    conn.execute("INSERT INTO statements (account_id, issued, balance, due, minimum, interest, apr) "
                 "VALUES (?, '2025-12-25', 700, '2026-01-22', 35, 15.25, 24.99)", (card,))
    joint_login = add_login(conn, "Shared Credit Union")
    joint = add_account(conn, joint_login, "joint", "depository", "checking", current=5000, name="Joint Checking",
                        joint=1, owner="both", mask="7353")
    hers_login = add_login(conn, "Her Own Bank")
    conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (hers_login,))
    hers = add_account(conn, hers_login, "hers", "depository", "savings", current=7000, name="Her Savings",
                       owner="partner", mask="7354")
    ids = insert(conn,
                 plaid_tx(card, 120.0, "2026-10-03", merchant="Uniqlo", **SHOPPING),
                 plaid_tx(card, 80.0, "2026-11-03", merchant="Uniqlo", **SHOPPING),
                 plaid_tx(card, 60.0, "2026-11-04", merchant="Uniqlo Kids", **SHOPPING),
                 plaid_tx(card, 186.0, "2026-10-12", merchant="Catbird", **SHOPPING),
                 plaid_tx(joint, 75.0, "2026-10-14", merchant="Joint Gift Shop", **SHOPPING))
    sorting.sort_new(conn, ids, claude=False)
    privacy.make_private(conn, ids[3], "A present")
    conn.execute("INSERT INTO goals (name, target, due, account_id, plan_from, plan_start, owner) "
                 "VALUES ('Spring trip', 3000, '2027-03-01', NULL, '2026-10-01', 0, 'me')")
    conn.execute("INSERT INTO goals (name, target, due, account_id, plan_from, plan_start, owner) "
                 "VALUES ('House fund', 20000, NULL, 'joint', '2026-10-01', 0, 'me')")
    conn.execute("INSERT INTO goals (name, target, due, account_id, plan_from, plan_start, owner) "
                 "VALUES ('Her goal', 1000, NULL, NULL, '2026-10-01', 0, 'partner')")
    conn.commit()
    return {"checking": checking, "card": card, "joint": joint, "hers": hers, "ids": ids}


def run(conn, name):
    return agent.TOOLS[name]["run"](conn, {}, TODAY)


NEW = ("accounts", "safe_to_spend", "left_to_spend", "debts", "investments", "goals")
NEVER = ("everyday checking", "gold card", "first example bank", "joint checking", "shared credit union",
         "her savings", "her own bank", "catbird", "a present", "7351", "7352", "7353", "7354")


class TestWhatTheNewToolsSend:
    def test_no_name_bank_mask_or_private_shop(self, conn, world):
        add_holding(conn)
        seen = json.dumps([run(conn, name) for name in NEW]).lower()
        for never in NEVER:
            assert never not in seen, never

    def test_balances_are_the_askers_own_by_role(self, conn, world):
        out = run(conn, "accounts")
        assert [a["account"] for a in out["accounts"]] == ["card", "checking"]
        assert (out["cash"], out["owed"], out["net_worth"]) == (3000.0, 900.0, 2100.0)
        card = out["accounts"][0]
        assert card["limit"] == 5000.0 and card["share_of_limit_used"] == 0.18

    def test_joint_balances_only_with_the_setting(self, conn, world):
        db.set_setting(conn, "claude_joint", "on")
        out = run(conn, "accounts")
        assert [a["account"] for a in out["accounts"]] == ["card", "checking 1", "checking 2"]
        assert any(a.get("joint") for a in out["accounts"]) and out["cash"] == 8000.0

    def test_the_partner_sees_only_her_own(self, conn, world, as_partner):
        as_partner()
        out = run(conn, "accounts")
        assert out["accounts"] == [{"account": "savings", "type": "savings", "balance": 7000.0, "available": None,
                                    "as_of": out["accounts"][0]["as_of"]}]
        assert out["net_worth"] == 7000.0
        assert [g["name"] for g in run(conn, "goals")["goals"]] == ["Her goal"]


class TestScreensThatCountAHiddenAccount:
    def test_safe_and_left_are_withheld_while_joint_is_unseen(self, conn, world):
        for name in ("safe_to_spend", "left_to_spend"):
            out = run(conn, name)
            assert set(out) == {"unavailable"} and "joint" in out["unavailable"], name

    def test_with_the_setting_they_answer_without_names(self, conn, world):
        db.set_setting(conn, "claude_joint", "on")
        safe = run(conn, "safe_to_spend")
        assert safe["checking_total"] == 7900.0
        assert [x["name"] for x in safe["leaving_before_payday"]] == ["card statement"]
        assert safe["leaving_total"] == 850.0
        left = run(conn, "left_to_spend")
        assert "left_to_spend" in left and "per_day" not in left

    def test_left_to_spend_is_never_the_partners(self, conn, world, as_partner):
        db.set_setting(conn, "claude_joint", "on")
        as_partner()
        assert "owner's accounts" in run(conn, "left_to_spend")["unavailable"]


class TestDebtsInvestmentsGoals:
    def test_a_cards_rate_and_the_interest_it_cost(self, conn, world):
        (card,) = run(conn, "debts")["debts"]
        assert (card["account"], card["apr_percent"], card["minimum_payment"]) == ("card", 24.99, 40.0)
        assert card["interest_charged_this_year"] == 20.5
        assert card["interest_charged_last_12_months"] == 35.75

    def test_holdings_with_their_gain(self, conn, world):
        add_holding(conn)
        (h,) = run(conn, "investments")["holdings"]
        assert (h["ticker"], h["value"], h["cost_basis"], h["gain"]) == ("AAPL", 2000.0, 1500.0, 500.0)

    def test_a_holding_with_a_cost_of_zero_has_no_gain(self, conn, world):
        """A transfer in arrives with a cost of 0: missing, as Investments reads it, not all profit."""
        add_holding(conn)
        conn.execute("UPDATE holdings SET cost_basis = 0")
        out = run(conn, "investments")
        (h,) = out["holdings"]
        assert (h["value"], h["cost_basis"], h["gain"]) == (2000.0, None, None)
        assert out["total_value"] == 2000.0

    def test_a_goal_on_an_unseen_account_keeps_its_amounts(self, conn, world):
        goals = {g["name"]: g for g in run(conn, "goals")["goals"]}
        assert set(goals) == {"Spring trip", "House fund"}
        assert "has" in goals["Spring trip"] and goals["Spring trip"]["funded_by"].startswith("amounts")
        assert "has" not in goals["House fund"] and "may not see" in goals["House fund"]["note"]


def test_a_trip_counts_what_was_bought_on_it_as_the_trip_screen_does(conn, world):
    """By the day bought: dinner on the last night posts after the trip, and a purchase from the day before
    posts during it."""
    conn.execute("INSERT INTO trips (name, start, end, source) VALUES ('Lake weekend', '2026-09-04', '2026-09-07', 'you')")
    insert(conn,
           dict(plaid_tx(world["card"], 90.0, "2026-09-09", merchant="Lake Diner"), authorized_date="2026-09-07"),
           dict(plaid_tx(world["card"], 40.0, "2026-09-04", merchant="Uniqlo", **SHOPPING), authorized_date="2026-09-03"),
           plaid_tx(world["card"], 10.0, "2026-09-05", merchant="Lake Market"))
    (trip,) = run(conn, "trips")["trips"]
    assert (trip["spent_during"], trip["purchases_during"]) == (100.0, 2)
    (shown,) = insights.trips(conn)["items"]
    assert (shown["during"], shown["during_count"]) == (100.0, 2)


def look(**kw):
    return {"kind": "spending", "start": "", "end": "", "category": "", "shop": "", **kw}


class TestThePurchasesBehindANumber:
    def test_dates_category_and_one_shop(self, conn, world):
        cat = conn.execute("SELECT category FROM transactions WHERE id = ?", (world["ids"][0],)).fetchone()[0]
        out = agent.activity_link(conn, look(start="2026-11-01", end="2026-11-30", category=cat, shop="uniqlo kids"),
                                  TODAY)
        assert out == {"from": "2026-11-01", "to": "2026-11-30", "category": cat,
                       "shop": out["shop"], "shopname": "Uniqlo Kids", "show": "spending", "whose": "me"}

    def test_words_that_match_two_shops_link_no_shop(self, conn, world):
        assert agent.activity_link(conn, look(shop="uniqlo"), TODAY) is None

    def test_never_a_private_shop(self, conn, world):
        assert agent.activity_link(conn, look(shop="catbird"), TODAY) is None

    def test_what_isnt_a_sum_of_purchases_links_nothing(self, conn, world):
        assert agent.activity_link(conn, look(kind="none", start="2026-11-01"), TODAY) is None
        assert agent.activity_link(conn, look(), TODAY) is None
        assert agent.activity_link(conn, look(category="no-such-category"), TODAY) is None
        assert agent.activity_link(conn, look(start="2026-11-30", end="2026-11-01"), TODAY) is None
        assert agent.activity_link(conn, look(start="November"), TODAY) is None
        assert agent.activity_link(conn, "junk", TODAY) is None

    def test_joint_accounts_join_the_list_only_with_the_setting(self, conn, world):
        assert agent.activity_link(conn, look(start="2026-10-01"), TODAY)["whose"] == "me"
        db.set_setting(conn, "claude_joint", "on")
        assert "whose" not in agent.activity_link(conn, look(start="2026-10-01"), TODAY)

    def test_the_partners_link_is_her_own_accounts(self, conn, world, as_partner):
        as_partner()
        assert agent.activity_link(conn, look(start="2026-10-01"), TODAY)["whose"] == "partner"

    def test_an_answer_carries_its_links(self, conn, world):
        out = agent.clean_answer({"summary": "S.", "figures": [
            {"label": "November", "amount": 140, "purchases": look(start="2026-11-01", end="2026-11-30")},
            {"label": "Card balance", "amount": 900, "purchases": look(kind="none")}]}, conn, TODAY)
        assert out["figures"][0]["activity"]["from"] == "2026-11-01"
        assert out["figures"][1]["activity"] is None


class TestThePrompt:
    def test_it_explains_terms_and_asks_for_the_purchases(self):
        prompt = agent.system_prompt(TODAY)
        assert "APR" in prompt and "explain it in a few plain words" in prompt
        assert "`purchases`" in prompt and "unavailable" in prompt

    def test_every_new_tool_is_a_strict_read(self):
        specs = {s["name"]: s for s in agent.tool_specs()}
        for name in NEW:
            assert name in agent.READING and specs[name]["strict"] is True
