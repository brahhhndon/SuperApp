"""Ask Money and the subscription audit (agent.py), and the tool loop they run
on (core.llm.call_claude_tools), with Claude's API replaced by a script."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, db, privacy, recurring, signals, sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 5)
SHOPPING = dict(primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
NETFLIX = dict(merchant="Netflix", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")
HULU = dict(merchant="Hulu", primary="ENTERTAINMENT", detailed="ENTERTAINMENT_TV_AND_MOVIES")


@pytest.fixture
def world(conn):
    login = add_login(conn, "American Express")
    card = add_account(conn, login, "amex", "credit", "credit card", name="Amex Gold", current=900)
    joint_login = add_login(conn, "Capital One")
    joint = add_account(conn, joint_login, "joint", "depository", "checking", joint=1, name="Joint checking")
    ids = insert(conn,
                 plaid_tx(card, 120.0, "2026-10-03", merchant="Uniqlo", **SHOPPING),
                 plaid_tx(card, 186.0, "2026-10-12", merchant="Catbird", **SHOPPING),
                 plaid_tx(joint, 75.0, "2026-10-14", merchant="Sam Gift Shop", **SHOPPING),
                 *[plaid_tx(card, 15.49, "2026-{:02d}-07".format(m), **NETFLIX) for m in (7, 8, 9, 10)],
                 *[plaid_tx(card, 17.99, "2026-{:02d}-09".format(m), **HULU) for m in (7, 8, 9, 10)])
    sorting.sort_new(conn, ids, claude=False)
    privacy.make_private(conn, ids[1], "A present")
    recurring.detect(conn, TODAY)
    conn.commit()
    return {"card": card, "joint": joint}


def _run(conn, name, args=None):
    return agent.TOOLS[name]["run"](conn, args or {"start": "2026-01-01", "end": "2026-12-31"}, TODAY)


class TestWhatClaudeSees:
    def test_no_private_purchase_no_joint_purchase_no_account_detail(self, conn, world):
        seen = json.dumps([_run(conn, name) for name in agent.READING]).lower()
        assert "uniqloo" not in seen and "uniqlo" in seen
        for never in ("catbird", "a present", "partner", "amex gold", "american express", "joint checking", "0000"):
            assert never not in seen, never
        assert '"account": "card"' in seen

    def test_the_joint_account_only_when_the_setting_says(self, conn, world):
        db.set_setting(conn, "claude_joint", "on")
        assert "sam gift shop" in json.dumps(_run(conn, "find_purchases")).lower()

    def test_totals_add_up_without_the_private_purchase(self, conn, world):
        spent = _run(conn, "spending_by_category")
        assert spent["total"] == round(120 + 4 * 15.49 + 4 * 17.99, 2)

    def test_bad_arguments_say_what_to_send(self, conn, world):
        with pytest.raises(ValueError, match="date like"):
            agent.TOOLS["find_purchases"]["run"](conn, {"start": "last week"}, TODAY)
        with pytest.raises(ValueError, match="before start"):
            agent.TOOLS["top_shops"]["run"](conn, {"start": "2026-10-10", "end": "2026-10-01"}, TODAY)

    def test_a_shop_word_is_matched_literally(self, conn, world):
        assert _run(conn, "find_purchases", {"start": "2026-01-01", "shop": "%"})["purchases"] == []


def _scripted(*replies):
    """core.llm._post answering with each reply in turn, keeping each request."""
    sent = []

    def post(url, headers, payload, timeout=None):
        sent.append({"headers": headers, "body": json.loads(json.dumps(payload))})
        return httpx.Response(200, json=replies[len(sent) - 1])

    return post, sent


class TestTheToolLoop:
    def test_runs_tools_passes_thinking_back_and_returns_the_answer(self, monkeypatch):
        from core import llm

        thinking = {"type": "thinking", "thinking": "", "signature": "sig-1"}
        post, sent = _scripted(
            {"stop_reason": "tool_use", "content": [
                thinking,
                {"type": "tool_use", "id": "a", "name": "one", "input": {"x": 1}},
                {"type": "tool_use", "id": "b", "name": "two", "input": {}}]},
            {"stop_reason": "tool_use", "content": [
                {"type": "tool_use", "id": "c", "name": "answer", "input": {"summary": "Done."}}]},
        )
        monkeypatch.setattr(llm, "_post", post)
        ran, steps = [], []

        def run_tool(name, args):
            ran.append(name)
            if name == "two":
                raise ValueError("no such month")
            return {"ok": name}

        out = llm.call_claude_tools("sys", "q?", [{"name": "one"}], run_tool, "answer",
                                    llm.LLMConfig(anthropic_api_key="k"), on_step=lambda n, a: steps.append(n))
        assert out == {"summary": "Done."} and ran == ["one", "two"] and steps == ["one", "two"]
        first, second = sent[0]["body"], sent[1]["body"]
        assert first["fallbacks"] == "default" and sent[0]["headers"]["anthropic-beta"] == llm.FALLBACK_BETA
        assert first["model"] == llm.AGENT_MODEL == "claude-opus-5-5"
        assert first["output_config"] == {"effort": "low"}
        # The thinking block goes back unchanged, and both results in one message.
        assert second["messages"][1]["content"][0] == thinking
        results = second["messages"][2]["content"]
        assert [r["tool_use_id"] for r in results] == ["a", "b"]
        assert results[1]["is_error"] is True and "no such month" in results[1]["content"]

    def test_the_effort_setting_reaches_both_agents_and_a_caller_can_still_name_one(self, monkeypatch):
        from core import llm

        key = llm.LLMConfig(anthropic_api_key="k")
        done = {"stop_reason": "end_turn", "content": [{"type": "text", "text": "{}"}]}
        post, sent = _scripted(done, done, done)
        monkeypatch.setattr(llm, "_post", post)
        monkeypatch.setattr(llm, "AGENT_EFFORT", "medium")
        llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", key)
        llm.call_claude_json("s", "q", {"type": "object"}, key)
        llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", key, effort="high")
        assert [s["body"]["output_config"]["effort"] for s in sent] == ["medium", "medium", "high"]

    @pytest.mark.parametrize("value, used", [(None, "low"), ("", "low"), (" Medium ", "medium"), ("lots", "low")])
    def test_the_effort_setting_is_read_from_the_environment(self, monkeypatch, value, used):
        from core import llm

        if value is None:
            monkeypatch.delenv("MONEY_AGENT_EFFORT", raising=False)
        else:
            monkeypatch.setenv("MONEY_AGENT_EFFORT", value)
        assert llm._effort("MONEY_AGENT_EFFORT", "low") == used

    def test_a_refusal_is_said(self, monkeypatch):
        from core import llm

        post, _ = _scripted({"stop_reason": "refusal", "content": []})
        monkeypatch.setattr(llm, "_post", post)
        with pytest.raises(llm.ProviderError, match="declined"):
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"))

    def test_prose_instead_of_the_answer_tool_is_kept(self, monkeypatch):
        from core import llm

        post, _ = _scripted({"stop_reason": "end_turn", "content": [{"type": "text", "text": "About $400."}]})
        monkeypatch.setattr(llm, "_post", post)
        assert llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer",
                                     llm.LLMConfig(anthropic_api_key="k")) == {"summary": "About $400."}

    def test_it_stops_after_max_turns(self, monkeypatch):
        from core import llm

        loop = {"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "a", "name": "one", "input": {}}]}
        post, sent = _scripted(*[loop] * 3)
        monkeypatch.setattr(llm, "_post", post)
        with pytest.raises(llm.ProviderError, match="3 steps"):
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"),
                                  max_turns=3)
        assert len(sent) == 3

    def test_no_key_no_call(self):
        from core import llm

        with pytest.raises(llm.ProviderError, match="ANTHROPIC_API_KEY"):
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig())


class TestAskMoney:
    def test_an_answer_is_cleaned_to_its_shape(self):
        out = agent.clean_answer({"summary": "You spent $410.", "figures": [{"label": "Eating out", "amount": "410"},
                                                                          {"label": "", "amount": 3}, "junk"],
                                  "rows": [{"label": "Sweetgreen", "amount": 82.5, "html": "<b>x</b>"}],
                                  "script": "alert(1)"})
        assert out == {"summary": "You spent $410.", "figures": [{"label": "Eating out", "amount": 410.0, "activity": None}],
                       "rows": [{"label": "Sweetgreen", "detail": None, "amount": 82.5, "activity": None}], "caveat": None,
                       "chart": None}

    def test_steps_are_named_and_the_job_finishes(self, conn, world):
        def call(system, question, tools, run_tool, finish, config, on_step=None):
            on_step("spending_by_category", {})
            on_step("spending_by_category", {})
            on_step("top_shops", {})
            total = run_tool("spending_by_category", {"start": "2026-10-01", "end": "2026-10-31"})["total"]
            return {"summary": "October: ${:.2f}.".format(total), "figures": [{"label": "October", "amount": total}]}

        job = agent.ask("What did I spend in October?", today=TODAY, call=call, background=False)
        assert job["status"] == "done"
        assert job["steps"] == ["Adding up spending by category", "Finding where the money went"]
        assert job["answer"]["figures"] == [{"label": "October", "amount": round(120 + 15.49 + 17.99, 2), "activity": None}]
        assert agent.job(job["id"]) == job

    def test_a_failure_is_said_not_raised(self, conn, world):
        def call(*a, **k):
            from core import llm

            raise llm.ProviderError("Anthropic is down")

        job = agent.ask("Anything?", today=TODAY, call=call, background=False)
        assert job["status"] == "failed" and "Anthropic is down" in job["error"]

    @pytest.mark.parametrize("q", ["", "   ", "x" * 501])
    def test_a_question_must_be_a_question(self, q):
        with pytest.raises(ValueError):
            agent.ask(q, background=False)


def _audit_reply(*findings):
    return lambda system, prompt, schema, config: {"findings": list(findings)}


class TestAudit:
    def _ids(self, conn):
        return {r["name"]: r["id"] for r in agent.recurring_for_claude(conn)}

    def test_findings_must_name_real_subscriptions(self, conn, world):
        ids = self._ids(conn)
        out = agent.audit(conn, TODAY, call=_audit_reply(
            {"kind": "overlap", "title": "Two streaming services", "why": "Netflix $15.49 and Hulu $17.99.",
             "ids": [ids["Netflix"], ids["Hulu"]], "monthly_saving": 15.49},
            {"kind": "forgotten", "title": "Made up", "why": "x", "ids": [99999], "monthly_saving": None},
            {"kind": "nonsense", "title": "Bad kind", "why": "x", "ids": [ids["Hulu"]], "monthly_saving": None}))
        assert [f["title"] for f in out["findings"]] == ["Two streaming services"]
        assert out["findings"][0]["names"] == ["Netflix", "Hulu"] and out["month"] == "2026-11"

    def test_what_is_sent_leaves_out_private_and_joint(self, conn, world):
        sent = {}

        def call(system, prompt, schema, config):
            sent["prompt"] = prompt.lower()
            return {"findings": []}

        agent.audit(conn, TODAY, call=call)
        assert "netflix" in sent["prompt"]
        for never in ("catbird", "partner", "amex gold", "american express"):
            assert never not in sent["prompt"]

    def test_it_shows_in_needs_you_for_the_month(self, conn, world):
        ids = self._ids(conn)
        agent.audit(conn, TODAY, call=_audit_reply(
            {"kind": "price_rise", "title": "Hulu costs more", "why": "Up to $17.99.", "ids": [ids["Hulu"]],
             "monthly_saving": None}))
        titles = [i["title"] for i in signals.items(conn, TODAY)]
        assert "Subscriptions: Hulu costs more" in titles
        assert "Subscriptions: Hulu costs more" not in [i["title"] for i in signals.items(conn, date(2026, 12, 2))]

    def test_a_subscription_made_private_later_is_no_longer_named(self, conn, world):
        ids = self._ids(conn)
        agent.audit(conn, TODAY, call=_audit_reply(
            {"kind": "price_rise", "title": "Hulu costs more", "why": "x", "ids": [ids["Hulu"]],
             "monthly_saving": None}))
        hulu = conn.execute("SELECT id FROM transactions WHERE merchant_name = 'Hulu' LIMIT 1").fetchone()[0]
        privacy.make_private(conn, hulu, "")
        assert agent.latest_audit(conn)["findings"] == []

    def test_nothing_to_review_asks_nobody(self, conn):
        def call(*a, **k):
            raise AssertionError("asked Claude about nothing")

        assert agent.audit(conn, TODAY, call=call)["findings"] == []


class TestRoutes:
    @pytest.fixture
    def client(self):
        app = FastAPI()
        app.include_router(api_router, prefix="/api/money")
        return TestClient(app)

    def test_ask_takes_its_words_in_the_body_and_answers_by_job(self, client, world, monkeypatch):
        monkeypatch.setattr(agent, "ask", lambda q, **k: {"id": "j1", "status": "working", "steps": [],
                                                          "answer": None, "error": None, "q": q})
        r = client.post("/api/money/ask", json={"question": "What did I spend?"})
        assert r.status_code == 200 and r.json()["q"] == "What did I spend?"
        assert client.post("/api/money/ask", json={"question": 5}).status_code == 400
        assert client.get("/api/money/ask/nope").status_code == 404

    def test_check_again(self, client, world, monkeypatch):
        monkeypatch.setattr(agent, "audit", lambda conn, today: {"month": "2026-11", "findings": [], "created_at": "x"})
        assert client.post("/api/money/audit").json()["month"] == "2026-11"
        assert client.get("/api/money/audit").status_code == 200


class TestTheLogCarriesTokens:
    """#32: Ask Money's row in ai_log is the sum of every turn's usage."""

    def test_every_turn_of_the_loop_is_counted(self, monkeypatch, tmp_path):
        from core import ai_log, llm

        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
        post, _sent = _scripted(
            {"stop_reason": "tool_use", "usage": {"input_tokens": 100, "output_tokens": 20,
                                                  "cache_read_input_tokens": 900},
             "content": [{"type": "tool_use", "id": "a", "name": "one", "input": {}}]},
            {"stop_reason": "tool_use", "usage": {"input_tokens": 50, "output_tokens": 30},
             "content": [{"type": "tool_use", "id": "b", "name": "answer", "input": {"summary": "Done."}}]},
        )
        monkeypatch.setattr(llm, "_post", post)
        started = 0.0
        with llm.measuring() as usage:
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"))
        agent._log("q", "Done.", started, "ok", usage)
        row = ai_log.recent(1)[0]
        assert (row["feature"], row["tokens_in"], row["tokens_out"], row["cached_tokens"]) == (
            "money-ask", 1050, 50, 900)

    def test_the_row_carries_cache_writes_and_dollars(self, monkeypatch, tmp_path):
        """The dollar ledger (AI review Nov 19, #4): Opus 5.5 prices a cache
        read at 0.05x input and a five-minute write at 1.25x."""
        from core import ai_log, llm

        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
        post, _sent = _scripted(
            {"model": "claude-opus-5-5", "stop_reason": "tool_use",
             "usage": {"input_tokens": 1000, "output_tokens": 100, "cache_creation_input_tokens": 4000},
             "content": [{"type": "tool_use", "id": "b", "name": "answer", "input": {"summary": "Done."}}]},
        )
        monkeypatch.setattr(llm, "_post", post)
        with llm.measuring() as usage:
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"))
        agent._log("q", "Done.", 0.0, "ok", usage)
        row = ai_log.recent(1)[0]
        assert row["cache_write_tokens"] == 4000
        assert row["cost_usd"] == pytest.approx((1000 * 4 + 100 * 20 + 4000 * 5) / 1e6)

class TestTheToolsAreStrict:
    """AI model review, Nov 19, item 9: every tool is `strict: true`, so Claude's
    input is guaranteed to match it, and the set stays inside what one request
    may carry (24 optional, 16 union-typed parameters across all of them)."""

    def test_every_tool_is_strict_and_strict_valid(self):
        from core import llm

        specs = agent.tool_specs()
        assert [s["name"] for s in specs] == list(agent.TOOLS) + ["answer"]
        assert all(s.get("strict") is True for s in specs)
        assert llm.strict_schema_problems([s["input_schema"] for s in specs]) == []
        for s in specs:
            schema = s["input_schema"]
            assert schema["required"] == list(schema["properties"]), s["name"]

    def test_the_default_values_mean_what_leaving_it_out_meant(self, conn, world):
        """Strict tools require every property, so "" and 0 now say "the default"."""
        def run(name, args):
            return agent.TOOLS[name]["run"](conn, args, TODAY)

        october = {"start": "2026-10-01", "end": "2026-10-31"}
        assert run("find_purchases", october) == run("find_purchases", {
            **october, "shop": "", "category": "", "least": None, "most": None,
            "order": "newest", "limit": 0, "only_spending": True})
        assert run("find_purchases", october)["purchases"], "October has purchases to compare"
        assert run("find_purchases", {}) == run("find_purchases", {"start": "", "end": ""})
        assert run("top_shops", {}) == run("top_shops", {"start": "", "end": "", "category": "", "limit": 0})
        assert run("spending_by_category", {}) == run("spending_by_category", {"start": "", "end": ""})
        assert run("cash_flow", {}) == run("cash_flow", {"months": 0})

    def test_an_answer_with_its_none_values_is_cleaned_to_nothing(self):
        out = agent.clean_answer({"summary": "S.", "figures": [], "rows": [{"label": "a", "detail": "", "amount": None}],
                                  "caveat": "", "chart": "none"})
        assert out == {"summary": "S.", "figures": [], "rows": [{"label": "a", "detail": None, "amount": None, "activity": None}],
                       "caveat": None, "chart": None}


class TestTheCachedPrefixIsStable:
    """Render order is tools, then system, then messages, and any byte change
    invalidates what follows. The tools and system must not change between the
    requests of one question, or between questions the same day."""

    def test_the_tools_serialize_identically_every_time(self):
        assert json.dumps(agent.tool_specs()) == json.dumps(agent.tool_specs())

    def test_the_system_prompt_carries_the_date_and_no_time(self, monkeypatch):
        import re

        text = agent.system_prompt(TODAY)
        assert text == agent.system_prompt(TODAY) and TODAY.isoformat() in text
        assert not re.search(r"\d{1,2}:\d{2}", text)

    def test_one_question_sends_the_same_prefix_on_every_turn(self, monkeypatch, conn, world):
        from core import llm

        post, sent = _scripted(
            {"stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5,
                                                  "cache_creation_input_tokens": 4000},
             "content": [{"type": "tool_use", "id": "a", "name": "categories", "input": {}}]},
            {"stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5,
                                                  "cache_read_input_tokens": 4000},
             "content": [{"type": "tool_use", "id": "b", "name": "answer", "input": {
                 "summary": "Done.", "figures": [], "rows": [], "caveat": "", "chart": "none"}}]},
        )
        monkeypatch.setattr(llm, "_post", post)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
        monkeypatch.setattr("core.budget.within_budget", lambda *a, **k: True)
        job = agent.ask("What are my categories?", today=TODAY, background=False)
        assert job["status"] == "done", job.get("error")
        first, second = (s["body"] for s in sent)
        assert json.dumps(first["tools"]) == json.dumps(second["tools"])
        assert first["system"] == second["system"]
        assert first["cache_control"] == second["cache_control"] == {"type": "ephemeral"}


class TestARefusalIsLoggedAsOne:
    def test_ask_money_logs_refused(self, conn, world, monkeypatch, tmp_path):
        from core import ai_log, llm

        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))

        def call(*a, **k):
            raise llm.ClaudeRefusal({"stop_reason": "refusal"})

        job = agent.ask("Anything?", today=TODAY, call=call, background=False)
        assert job["status"] == "failed" and "declined" in job["error"]
        assert ai_log.recent(1)[0]["outcome"] == "refused"
