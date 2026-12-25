"""evals/ask_money.py, the Opus-against-Sonnet eval for Ask Money (AI model
review, Nov 19, item 9). The eval makes live calls and is run by hand; here it
runs with stand-in models, so the instrument itself is known to work: the seed
gives every question a real figure, the answer key is added up from the seeded
purchases and the tools agree with it, and the grader tells a right answer from a wrong one."""

from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from apps.money import agent, db

PATH = Path(__file__).resolve().parents[3] / "evals" / "ask_money.py"


@pytest.fixture
def ev():
    spec = importlib.util.spec_from_file_location("ask_money_eval", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _questions(ev):
    return json.loads(ev.QUESTIONS.read_text())


def _stand_in(ev, offset=0.0):
    """A model that answers each question by running the tool its key names."""
    specs = {q["q"]: q["expect"] for q in _questions(ev)["questions"]}

    def figure(spec, run_tool):
        if "minus" in spec:
            a, b = spec["minus"]
            return figure(a, run_tool) - figure(b, run_tool)
        if "plus" in spec:
            return sum(figure(s, run_tool) for s in spec["plus"])
        return float(ev.pick(run_tool(spec["tool"], dict(spec["args"])), spec["pick"]))

    def call_for(model, effort):
        def call(system, question, tools, run_tool, finish, config, on_step=None, **more):
            amount = round(figure(specs[question], run_tool) + offset, 2)
            return {"summary": "It was ${:,.2f}.".format(amount), "figures": [{"label": "x", "amount": amount}],
                    "rows": [], "caveat": "", "chart": "none"}
        return call

    return call_for


def test_every_question_has_a_real_figure_and_the_tools_agree_with_it(ev):
    spec = _questions(ev)
    assert len(spec["questions"]) == 23
    today = date.fromisoformat(spec["today"])
    ev.seed(today)
    conn = db.connect()
    try:
        tools = [ev.expected(conn, q["expect"], today) for q in spec["questions"]]
    finally:
        conn.close()
    keys = [ev.seeded(q["key"]) for q in spec["questions"]]
    assert [(q["q"], k) for q, k in zip(spec["questions"], keys)] == \
        [(q["q"], pytest.approx(t)) for q, t in zip(spec["questions"], tools)]
    assert all(k != 0 for k in keys), list(zip(keys, [q["q"] for q in spec["questions"]]))
    assert len(set(keys)) >= 17, "the seed should tell most questions apart"


def test_a_model_that_reads_the_tools_scores_them_all(ev):
    lines = []
    out = ev.run([("stand-in", "low")], call_for=_stand_in(ev), out=lines.append)
    assert out["stand-in:low"]["correct"] == 23, "\n".join(lines)


def test_a_model_that_is_off_by_ten_dollars_scores_none(ev):
    out = ev.run([("stand-in", "low")], call_for=_stand_in(ev, offset=10.0), out=lambda line: None)
    assert out["stand-in:low"]["correct"] == 0


def test_numbers_are_read_from_figures_and_words(ev):
    answer = {"summary": "You spent $1,299.00 at the Apple Store.", "figures": [], "rows": []}
    assert ev.correct(answer, 1299.0) and not ev.correct(answer, 1300.0)
    assert ev.correct({"summary": "", "figures": [{"amount": 411.7}]}, 411.89)


def test_a_right_number_under_a_wrong_headline_is_wrong(ev):
    answer = {"summary": "You spent $9,999.00.", "figures": [{"label": "Spent", "amount": 9999}],
              "rows": [{"label": "Uber", "amount": 412.10, "detail": "412.10"}]}
    assert not ev.correct(answer, 412.10)


def test_dollars_come_from_the_apps_own_price_table(ev, monkeypatch):
    """The eval kept its own table and priced a model it lacked as Opus 5.5."""
    from core import llm, pricing

    million = {"input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000, "output_tokens": 1_000_000}
    small = {"input_tokens": 60_000, "output_tokens": 0}
    replies = [{"model": "claude-sonnet-5-6", "usage": million}, {"usage": small}, {"usage": small}]
    monkeypatch.setattr(llm, "_claude_request", lambda body, config: replies.pop(0))
    tally = {"input": 0, "write": 0, "read": 0, "output": 0, "requests": 0, "dollars": 0.0}
    request = ev._counting(tally, "claude-haiku-5-5")
    request({}, None)
    assert tally["dollars"] == pytest.approx(2.00 + 0.10 + 10.00)
    request({}, None), request({}, None)
    # Two 60K prompts are each under Haiku's 100K step, though together they pass it.
    assert tally["dollars"] == pytest.approx(12.10 + 2 * pricing.cost("claude-haiku-5-5", 60_000))
    assert tally["requests"] == 3 and not hasattr(ev, "PRICES")


def test_the_live_call_is_ask_moneys_own_loop_with_caching(ev):
    from core import llm

    call = ev.live_call("claude-sonnet-5-5", "medium")
    assert call.func is llm.call_claude_tools
    assert call.keywords == {"model": "claude-sonnet-5-5", "effort": "medium", "cache": True}
    assert agent.tool_specs()  # the tools it will send are the app's own
