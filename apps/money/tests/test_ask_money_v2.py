"""Ask Money v2 (roadmap X14): follow-ups in a thread, the screen a question
was asked from, proposals that are previews and never changes, "What was
sent", charts from a tool's own numbers, and a token-counted ai_log row per
question. Claude is a script here: no live calls."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, db, privacy, sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

TODAY = date(2026, 11, 5)
SHOPPING = dict(primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
ALL = {"start": "2026-01-01", "end": "2026-12-31"}


class AsHer:
    def __enter__(self):
        self.token = access.set_viewer(access.PARTNER)

    def __exit__(self, *exc):
        access.reset_viewer(self.token)


@pytest.fixture
def world(conn):
    """His card: Blue Bottle (coffee, filed under Shopping by hand of the bank), Blue Apron, Uniqlo, and
    Catbird kept private. A joint checking (Claude off by default). Her own card: Her Bakery."""
    login = add_login(conn, "American Express")
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex Gold")
    chk = add_account(conn, login, "chk", "depository", "checking", name="Everyday checking")
    joint = add_account(conn, login, "joint", "depository", "checking", joint=1, owner="both", name="Joint checking")
    hers = add_login(conn, "Capital One")
    conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (hers,))
    her_card = add_account(conn, hers, "her-card", "credit", "credit card", name="Her card")
    ids = insert(conn,
                 *[plaid_tx(card, 6.5, "2026-10-{:02d}".format(d), merchant="Blue Bottle", **SHOPPING)
                   for d in (2, 9, 16)],
                 plaid_tx(card, 70.0, "2026-10-05", merchant="Blue Apron", **SHOPPING),
                 plaid_tx(card, 120.0, "2026-10-03", merchant="Uniqlo", **SHOPPING),
                 plaid_tx(card, 186.0, "2026-10-12", merchant="Catbird", **SHOPPING),
                 plaid_tx(joint, 75.0, "2026-10-14", merchant="Sam Gift Shop", **SHOPPING),
                 plaid_tx(her_card, 30.0, "2026-10-21", merchant="Her Bakery", **SHOPPING),
                 plaid_tx(card, 12.0, "2026-10-22", merchant="Her Bakery", **SHOPPING),
                 plaid_tx(chk, -3000.0, "2026-09-30", merchant="Payroll", primary="INCOME",
                          detailed="INCOME_WAGES"))
    sorting.sort_new(conn, ids, claude=False)
    privacy.make_private(conn, ids[5], "A present")
    conn.commit()
    return {"card": card, "joint": joint, "her_card": her_card, "ids": ids}


def _job():
    return {"proposals": []}


def _done(job_id):
    import time
    for _ in range(300):
        found = agent.job(job_id)
        if found and found["status"] != "working":
            return found
        time.sleep(0.01)
    raise AssertionError("never finished")


@pytest.fixture(autouse=True)
def fresh_jobs():
    agent._jobs.clear()
    yield
    agent._jobs.clear()


# ── Proposals ──────────────────────────────────────────────────────────────────

class TestProposeCategory:
    def test_a_proposal_is_a_preview_and_changes_nothing(self, conn, world):
        before = conn.execute("SELECT id, category FROM transactions ORDER BY id").fetchall()
        job = _job()
        out = agent.t_propose_category(conn, {"shop": "blue bottle", "category": "coffee", **ALL}, TODAY, job)
        assert out["proposal"] == "p1" and out["count"] == 3 and "Nothing has changed" in out["note"]
        p = job["proposals"][0]
        assert p["kind"] == "category" and p["category"] == "coffee" and len(p["ids"]) == 3
        assert p["title"] == "Move 3 purchases to Coffee" and p["total"] == 19.5
        assert [tuple(r) for r in conn.execute("SELECT id, category FROM transactions ORDER BY id")] == \
            [tuple(r) for r in before]

    def test_never_a_private_purchase_nor_a_joint_one(self, conn, world):
        job = _job()
        agent.t_propose_category(conn, {"from_category": "shopping", "category": "gifts", **ALL}, TODAY, job)
        p = job["proposals"][0]
        seen = json.dumps(p).lower()
        assert "catbird" not in seen and "a present" not in seen and "sam gift shop" not in seen
        assert world["ids"][5] not in p["ids"] and world["ids"][6] not in p["ids"]

    def test_words_that_name_a_private_shop_are_refused(self, conn, world):
        with pytest.raises(ValueError, match="No purchases"):
            agent.t_propose_category(conn, {"shop": "catb", "category": "gifts", **ALL}, TODAY, _job())

    def test_it_needs_something_to_pick_by_and_a_real_category(self, conn, world):
        with pytest.raises(ValueError, match="Say which"):
            agent.t_propose_category(conn, {"category": "coffee"}, TODAY, _job())
        with pytest.raises(ValueError, match="category id"):
            agent.t_propose_category(conn, {"shop": "uniqlo", "category": "nope"}, TODAY, _job())

    def test_the_same_proposal_twice_is_one(self, conn, world):
        job = _job()
        args = {"shop": "uniqlo", "category": "gifts", **ALL}
        agent.t_propose_category(conn, args, TODAY, job)
        assert agent.t_propose_category(conn, args, TODAY, job)["note"] == "Already proposed."
        assert len(job["proposals"]) == 1

    def test_for_her_only_her_own_purchases(self, conn, world):
        job = _job()
        with AsHer():
            agent.t_propose_category(conn, {"shop": "bakery", "category": "eating_out", **ALL}, TODAY, job)
        assert job["proposals"][0]["ids"] == [world["ids"][7]]

    def test_for_him_never_her_own_purchases(self, conn, world):
        job = _job()
        agent.t_propose_category(conn, {"shop": "bakery", "category": "eating_out", **ALL}, TODAY, job)
        assert job["proposals"][0]["ids"] == [world["ids"][8]]


class TestProposeRule:
    def test_one_shop_and_what_it_would_move(self, conn, world):
        job = _job()
        out = agent.t_propose_rule(conn, {"shop": "blue bottle", "category": "coffee"}, TODAY, job)
        p = job["proposals"][0]
        assert out["title"] == "Always put Blue Bottle in Coffee" and p["count"] == 3
        assert p["transaction_id"] in world["ids"][:3]
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0

    def test_words_two_shops_share_ask_for_one(self, conn, world):
        with pytest.raises(ValueError, match="Blue Apron, Blue Bottle"):
            agent.t_propose_rule(conn, {"shop": "blue", "category": "coffee"}, TODAY, _job())

    def test_never_a_rule_whose_words_name_a_private_shop(self, conn, world):
        """The X8 rule: 'cat' matches Catbird, kept private, so nothing is offered for it."""
        for words in ("catbird", "cat", "a present"):
            with pytest.raises(ValueError, match="No shop Money can offer"):
                agent.t_propose_rule(conn, {"shop": words, "category": "gifts"}, TODAY, _job())

    def test_a_shop_on_the_private_list_is_not_offered(self, conn, world):
        conn.execute("INSERT INTO private_shops (merchant_key) SELECT merchant_key FROM transactions "
                     "WHERE merchant_name = 'Uniqlo' LIMIT 1")
        with pytest.raises(ValueError, match="No shop"):
            agent.t_propose_rule(conn, {"shop": "uniqlo", "category": "gifts"}, TODAY, _job())

    def test_for_her_the_rule_counts_only_hers(self, conn, world):
        job = _job()
        with AsHer():
            agent.t_propose_rule(conn, {"shop": "her bakery", "category": "eating_out"}, TODAY, job)
        p = job["proposals"][0]
        assert p["ids"] == [world["ids"][7]] and p["transaction_id"] == world["ids"][7]


class TestApprovedThroughTheRoutesEveryScreenUses:
    @pytest.fixture
    def client(self):
        app = FastAPI()
        app.include_router(api_router, prefix="/api/money")
        return TestClient(app)

    def test_a_rule_proposal_previews_and_saves_by_the_rules_routes(self, client, conn, world):
        job = _job()
        agent.t_propose_rule(conn, {"shop": "blue bottle", "category": "coffee"}, TODAY, job)
        p = job["proposals"][0]
        preview = client.post("/api/money/rules/preview", json={"transaction_id": p["transaction_id"],
                                                                 "category": p["category"]}).json()
        assert {t["id"] for t in preview["items"]} == set(p["ids"])
        made = client.post("/api/money/rules", json={"transaction_id": p["transaction_id"], "category": "coffee",
                                                     "only": p["ids"]})
        assert made.status_code == 200 and made.json()["changed"] == 3

    def test_a_category_proposal_previews_and_moves_by_the_batch_routes(self, client, conn, world):
        job = _job()
        agent.t_propose_category(conn, {"shop": "uniqlo", "category": "gifts", **ALL}, TODAY, job)
        ids = job["proposals"][0]["ids"]
        assert client.post("/api/money/transactions/batch/preview", json={"ids": ids}).json()["count"] == 1
        moved = client.post("/api/money/transactions/batch", json={"action": "category", "ids": ids,
                                                                   "category": "gifts"}).json()
        assert moved["changed"] == 1 and moved["undo"]
        assert client.post("/api/money/transactions/batch/undo", json={"undo": moved["undo"]}).status_code == 200


# ── The screen a question was asked from ─────────────────────────────────────

def _key(conn, shop):
    return conn.execute("SELECT merchant_key FROM transactions WHERE merchant_name = ? LIMIT 1", (shop,)).fetchone()[0]


class TestContext:
    def test_a_category_a_month_and_a_shop(self, conn, world):
        out = agent.clean_context(conn, {"category": "shopping", "month": "2026-10", "shop_key": _key(conn, "Uniqlo")})
        assert out["words"] == ("Asked from the screen for the Shopping category (id shopping), October 2026, "
                                "the shop Uniqlo.")

    def test_a_private_shop_or_his_for_her_sends_nothing(self, conn, world):
        assert agent.clean_context(conn, {"shop_key": _key(conn, "Catbird")}) is None
        with AsHer():
            assert agent.clean_context(conn, {"shop_key": _key(conn, "Uniqlo")}) is None
        assert agent.clean_context(conn, {"category": "nope", "month": "soon"}) is None
        assert agent.clean_context(conn, "shopping") is None

    def test_it_goes_with_the_question(self, conn, world):
        seen = {}

        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            seen["q"] = question
            return {"summary": "Mostly Uniqlo."}

        job = agent.ask("What's this?", TODAY, call=call, background=False,
                        context={"category": "shopping", "month": "2026-10"})
        assert seen["q"].startswith("Asked from the screen for the Shopping category") and seen["q"].endswith(
            "What's this?")
        assert job["context"].startswith("Asked from the screen")


# ── Follow-ups ─────────────────────────────────────────────────────────────────

class TestThread:
    def test_a_follow_up_carries_the_earlier_turns(self, conn, world):
        seen = []

        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            seen.append(more.get("history"))
            return {"summary": "Answer {}.".format(len(seen)), "figures": [{"label": "October", "amount": 120}]}

        first = agent.ask("What did I spend in October?", TODAY, call=call, background=False)
        second = agent.ask("And September?", TODAY, call=call, background=False, thread=first["id"])
        third = agent.ask("Which was more?", TODAY, call=call, background=False, thread=second["id"])
        assert seen[0] is None
        assert seen[1] == [{"role": "user", "content": "What did I spend in October?"},
                           {"role": "assistant", "content": "Answer 1.\nOctober: $120.00"}]
        assert [m["content"] for m in seen[2]][::2] == ["What did I spend in October?", "And September?"]
        assert (first["turn"], second["turn"], third["turn"]) == (1, 2, 3) and not third["fresh"]

    def test_the_thread_is_kept_to_the_last_few(self, conn, world):
        seen = []

        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            seen.append(more.get("history") or [])
            return {"summary": "ok"}

        last = None
        for n in range(agent.THREAD_MOST + 3):
            last = agent.ask("Question {}".format(n), TODAY, call=call, background=False,
                             thread=last["id"] if last else None)
        assert len(seen[-1]) == 2 * agent.THREAD_MOST

    def test_an_expired_or_someone_elses_thread_starts_afresh(self, conn, world):
        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            assert "history" not in more
            return {"summary": "ok"}

        assert agent.ask("Hi", TODAY, call=call, background=False, thread="gone")["fresh"] is True
        his = agent.ask("Mine", TODAY, call=call, background=False)
        with AsHer():
            hers = agent.ask("Hers", TODAY, call=call, background=False, thread=his["id"])
        assert hers["fresh"] is True and hers["turn"] == 1

    def test_the_route_takes_the_thread_and_the_screen_in_the_body(self, conn, world, monkeypatch):
        got = {}
        monkeypatch.setattr(agent, "ask", lambda q, **k: got.update(q=q, **k) or {"id": "j"})
        app = FastAPI()
        app.include_router(api_router, prefix="/api/money")
        TestClient(app).post("/api/money/ask", json={"question": "And here?", "thread": "j0",
                                                     "context": {"category": "shopping"}})
        assert got == {"q": "And here?", "thread": "j0", "context": {"category": "shopping"}}

    def test_the_real_loop_sends_history_before_the_question_and_caches(self, monkeypatch):
        from core import llm

        sent = []

        def post(url, headers, payload, timeout=None):
            sent.append(json.loads(json.dumps(payload)))
            return httpx.Response(200, json={"stop_reason": "tool_use", "content": [
                {"type": "tool_use", "id": "a", "name": "answer", "input": {"summary": "ok"}}]})

        monkeypatch.setattr(llm, "_post", post)
        history = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}]
        llm.call_claude_tools("s", "q2", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"),
                              history=history, cache=True)
        assert sent[0]["messages"] == history + [{"role": "user", "content": "q2"}]
        assert sent[0]["cache_control"] == {"type": "ephemeral"}
        llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"))
        assert "cache_control" not in sent[1]


# ── What was sent, charts, the log ────────────────────────────────────────────

class TestWhatWasSentAndCharts:
    def test_every_tool_and_its_data_as_the_model_read_it(self, conn, world):
        returned = {}

        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            returned["spending"] = run_tool("spending_by_category", {"start": "2026-10-01", "end": "2026-10-31"})
            try:
                run_tool("find_purchases", {"start": "last week"})
            except ValueError:
                pass
            return {"summary": "ok"}

        job = agent.ask("Where did October go?", TODAY, call=call, background=False)
        sent = job["sent"]
        assert sent[0] == {"kind": "question", "label": "Your question", "data": "Where did October go?"}
        assert sent[1]["label"] == "Spending by category, 2026-10-01 to 2026-10-31"
        assert json.loads(sent[1]["data"]) == json.loads(json.dumps(returned["spending"]))
        assert "date like" in sent[2]["data"]
        everything = json.dumps(sent).lower()
        for never in ("catbird", "a present", "amex gold", "american express", "her bakery", "sam gift shop"):
            assert never not in everything, never

    def test_a_chart_is_drawn_from_the_tools_numbers_never_the_models(self, conn, world):
        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            run_tool("cash_flow", {"months": 3})
            return {"summary": "ok", "chart": "cash_flow", "figures": [{"label": "x", "amount": 999999}]}

        job = agent.ask("How's cash flow?", TODAY, call=call, background=False)
        chart = job["charts"][0]
        assert chart["labels"] == ["2026-09", "2026-10", "2026-11"] and chart["partial_last"] is True
        assert chart["series"][0] == {"name": "Came in", "values": [3000.0, 0.0, 0.0]}
        assert 999999 not in chart["series"][1]["values"]

    def test_no_chart_for_a_tool_that_did_not_run_or_a_made_up_one(self, conn, world):
        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            return {"summary": "ok", "chart": "top_shops"}

        assert agent.ask("?", TODAY, call=call, background=False)["charts"] == []
        assert agent.clean_answer({"summary": "x", "chart": "<svg>"})["chart"] is None

    def test_proposals_reach_the_screen_with_the_answer(self, conn, world):
        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            run_tool("propose_rule", {"shop": "blue bottle", "category": "coffee"})
            return {"summary": "I drafted a rule for Blue Bottle."}

        job = agent.ask("Blue Bottle is coffee, fix it", TODAY, call=call, background=False)
        assert [p["title"] for p in job["proposals"]] == ["Always put Blue Bottle in Coffee"]
        assert agent.job(job["id"])["proposals"] == job["proposals"]

    def test_her_question_in_the_background_proposes_only_hers(self, conn, world):
        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            run_tool("propose_category", {"shop": "bakery", "category": "eating_out", **ALL})
            return {"summary": "ok"}

        with AsHer():
            job = agent.ask("Bakery is eating out", TODAY, call=call)
            done = _done(job["id"])
        assert done["proposals"][0]["ids"] == [world["ids"][7]]
        assert agent.job(job["id"]) is None


class TestTheLog:
    def test_each_question_and_follow_up_is_a_row_with_its_tokens(self, conn, world, monkeypatch, tmp_path):
        from core import budget, llm

        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr(budget, "within_budget", lambda *a, **k: True)
        bodies = []
        replies = iter([
            {"stop_reason": "tool_use", "usage": {"input_tokens": 3000, "output_tokens": 200},
             "content": [{"type": "tool_use", "id": "a", "name": "cash_flow", "input": {"months": 2}}]},
            {"stop_reason": "tool_use", "usage": {"input_tokens": 400, "output_tokens": 150,
                                                  "cache_read_input_tokens": 3000},
             "content": [{"type": "tool_use", "id": "b", "name": "answer", "input": {"summary": "Fine."}}]},
            {"stop_reason": "tool_use", "usage": {"input_tokens": 3500, "output_tokens": 100},
             "content": [{"type": "tool_use", "id": "c", "name": "answer", "input": {"summary": "Same."}}]},
        ])

        def post(url, headers, payload, timeout=None):
            bodies.append(json.loads(json.dumps(payload)))
            return httpx.Response(200, json=next(replies))

        monkeypatch.setattr(llm, "_post", post)
        first = agent.ask("Cash flow?", TODAY, background=False)
        agent.ask("And now?", TODAY, background=False, thread=first["id"])
        from core import mirror

        db_ = mirror.connect()
        try:
            by_prompt = {r[0]: dict(zip(("prompt", "feature", "tokens_in", "tokens_out", "cached_tokens"), r))
                         for r in db_.execute("SELECT prompt, feature, tokens_in, tokens_out, cached_tokens "
                                              "FROM ai_log")}
        finally:
            db_.close()
        assert len(by_prompt) == 2
        assert (by_prompt["Cash flow?"]["tokens_in"], by_prompt["Cash flow?"]["tokens_out"],
                by_prompt["Cash flow?"]["cached_tokens"]) == (6400, 350, 3000)
        follow = by_prompt["And now? [follow-up to 1 earlier]"]
        assert (follow["tokens_in"], follow["tokens_out"], follow["feature"]) == (3500, 100, "money-ask")
        assert bodies[2]["messages"][0] == {"role": "user", "content": "Cash flow?"}
        assert all(b["cache_control"] == {"type": "ephemeral"} for b in bodies)
        assert {t["name"] for t in bodies[0]["tools"]} >= {"propose_rule", "propose_category", "answer"}


class TestRenamedForHer:
    """A purchase he renamed on one of her accounts (the owner, 2026-11-15: "The original name should be
    hidden"): her Ask Money never sends Claude the bank's words for it, so no answer can say them back,
    and a name he typed still never goes to Claude (names.py)."""

    @pytest.fixture
    def renamed(self, conn, world):
        [one, shop] = insert(conn, plaid_tx(world["her_card"], 44.0, "2026-10-25", merchant="Quexlimart", **SHOPPING),
                             plaid_tx(world["her_card"], 18.0, "2026-10-26", merchant="Zorblaxco", **SHOPPING))
        sorting.sort_new(conn, [one, shop], claude=False)
        from apps.money import names
        names.rename(conn, one, "Typedpurchasename", "this")
        names.rename(conn, shop, "Typedshopname", "shop")
        conn.commit()
        return conn

    def test_her_tools_send_neither_the_bank_words_nor_his_name(self, renamed):
        with AsHer():
            sent = json.dumps([agent.t_purchases(renamed, dict(ALL), TODAY), agent.t_top_shops(renamed, dict(ALL), TODAY),
                               agent.t_purchases(renamed, dict(ALL, shop="quexli"), TODAY),
                               agent.t_purchases(renamed, dict(ALL, shop="zorbl"), TODAY)]).lower()
        for word in ("quexlimart", "zorblaxco", "typedpurchasename", "typedshopname"):
            assert word not in sent, word
        assert agent.RENAMED_SHOP.lower() in sent and "her bakery" in sent

    def test_his_tools_still_read_the_bank_words(self, conn, world):
        [mine] = insert(conn, plaid_tx(world["card"], 44.0, "2026-10-25", merchant="Quexlimart", **SHOPPING))
        sorting.sort_new(conn, [mine], claude=False)
        from apps.money import names
        names.rename(conn, mine, "Typedpurchasename", "this")
        conn.commit()
        sent = json.dumps(agent.t_purchases(conn, dict(ALL), TODAY)).lower()
        assert "quexlimart" in sent and "typedpurchasename" not in sent
