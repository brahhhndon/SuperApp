"""The dollar ledger (AI review Nov 19, #4).

Token kinds kept apart, a price per Claude model, dollars on every ai_log
row, a daily dollar ceiling checked before every paid request, Anthropic's
spend-limit 429 named, and embeddings counted by core/budget. No network:
`httpx.post` / `_post` are replaced per test.
"""

from __future__ import annotations

import pytest

from core import ai_log, budget, llm, pricing, records


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


def claude_reply(text='["ok"]', model="claude-haiku-5-5", **usage):
    return {"model": model, "stop_reason": "end_turn", "usage": usage,
            "content": [{"type": "text", "text": text}]}


@pytest.fixture(autouse=True)
def own_records(tmp_path, monkeypatch):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    monkeypatch.delenv("AI_DAILY_DOLLAR_CAP", raising=False)
    monkeypatch.setattr(ai_log, "_pruned_on", "")
    budget.reset()
    yield
    budget.reset()


@pytest.fixture
def replies(monkeypatch):
    """Anthropic answers these bodies in turn; the requests are kept."""
    sent = []

    def install(*bodies, status_code=200):
        queue = list(bodies)

        def post(url, headers=None, json=None, timeout=None):
            sent.append(json)
            return FakeResponse(queue.pop(0) if len(queue) > 1 else queue[0], status_code)

        monkeypatch.setattr(llm.httpx, "post", post)
        return sent

    return install


# ── Token kinds kept apart ───────────────────────────────────────────────────


def test_usage_keeps_cache_reads_and_writes_apart():
    counts = llm.usage_of({"usage": {"input_tokens": 10, "output_tokens": 7,
                                     "cache_read_input_tokens": 200, "cache_creation_input_tokens": 5}})
    assert (counts.tokens_in, counts.tokens_out, counts.cache_read, counts.cache_write) == (215, 7, 200, 5)
    assert counts.uncached == 10


def test_a_row_stores_cache_writes_and_dollars(replies):
    replies(claude_reply(model="claude-sonnet-5-5", input_tokens=1000, output_tokens=500,
                         cache_read_input_tokens=10000, cache_creation_input_tokens=2000))
    with llm.logged_as("kitchen-ideas"):
        llm.call_model("p", 100, "claude", llm.LLMConfig(anthropic_api_key="k"))
    row = ai_log.recent(1)[0]
    assert (row["tokens_in"], row["cached_tokens"], row["cache_write_tokens"]) == (13000, 10000, 2000)
    # Sonnet 5.5: 1000 x $2 + 500 x $10 + 10000 x $0.10 + 2000 x $2.50, per million.
    assert row["cost_usd"] == pytest.approx((2000 + 5000 + 1000 + 5000) / 1e6)


# ── The price table ──────────────────────────────────────────────────────────


def test_opus_prices_reads_at_a_twentieth_and_writes_at_a_quarter_more():
    assert pricing.cost("claude-opus-5-5", 1_000_000, 0) == pytest.approx(4.0)
    assert pricing.cost("claude-opus-5-5", 0, 1_000_000) == pytest.approx(20.0)
    assert pricing.cost("claude-opus-5-5", 1_000_000, 0, cache_read=1_000_000) == pytest.approx(0.20)
    assert pricing.cost("claude-opus-5-5", 1_000_000, 0, cache_write=1_000_000) == pytest.approx(5.0)
    assert pricing.cost("claude-opus-5-5", 1_000_000, 0, cache_write=1_000_000,
                        cache_write_1h=1_000_000) == pytest.approx(8.0)


@pytest.mark.parametrize("model, dollars, read", [("claude-opus-5-6", 6.0, 0.20), ("claude-sonnet-5-6", 3.0, 0.10)])
def test_the_5_6_models_cost_what_5_5_does(model, dollars, read):
    """Priced as an unknown model, a million tokens in and 100K out came to $15."""
    assert pricing.cost(model, 1_000_000, 100_000) == pytest.approx(dollars)
    assert pricing.cost(model, 1_000_000, 0, cache_read=1_000_000) == pytest.approx(read)


def test_haiku_has_two_tiers_by_prompt_length_cache_included():
    assert pricing.cost("claude-haiku-5-5", 100_000, 1_000_000) == pytest.approx(0.01 + 0.50)
    # 50K uncached + 60K cache read is a 110K prompt: the upper tier, every kind.
    assert pricing.cost("claude-haiku-5-5", 110_000, 0, cache_read=60_000) == pytest.approx(
        (50_000 * 0.50 + 60_000 * 0.05) / 1e6)
    assert pricing.cost("claude-haiku-5-5", 0, 1_000_000) == pytest.approx(0.50)


def test_free_providers_cost_nothing_and_labels_are_read():
    assert pricing.cost("groq:openai/gpt-oss-120b", 10_000, 10_000) == 0.0
    assert pricing.cost("ollama:gpt-oss:120b", 10_000, 10_000) == 0.0
    assert pricing.cost("gemini-embedding-2", 10_000) == 0.0
    assert pricing.cost("claude:claude-sonnet-5-5", 1_000_000, 0) == pytest.approx(2.0)


def test_an_unknown_claude_is_priced_as_the_dearest_rather_than_free():
    assert pricing.cost("claude-something-6", 1_000_000, 0) == pytest.approx(10.0)


def test_unknown_is_at_least_the_dearest_known_model():
    """Second review Nov 20, #4: unknown was priced as Opus 5.5 ($4/$20), below Opus 5 and Fable."""
    dearest = max(pricing.PRICES.values(), key=lambda p: (p[1], p[0]))
    assert pricing.PRICES[pricing.UNKNOWN_CLAUDE][:2] == dearest[:2]


@pytest.mark.parametrize("model, out", [("claude-opus-5", 25.0), ("claude-opus-4-8", 25.0),
                                        ("claude-sonnet-5", 10.0), ("claude-fable-5-1", 50.0),
                                        ("claude-fable-5-2", 40.0), ("claude-opus-5-7", 50.0)])
def test_a_refusal_fallback_is_priced_as_its_own_model(model, out):
    body = {"model": model, "usage": {"input_tokens": 0, "output_tokens": 1_000_000}}
    assert pricing.cost_of_response(body, fallback_model="claude-opus-5-5") == pytest.approx(out)


@pytest.mark.parametrize("model, per_million", [("claude-fable-5-1", 0.25), ("claude-mythos-5-1", 0.25),
                                                ("claude-fable-5", 1.0), ("claude-fable-5-2", 0.20)])
def test_cache_reads_are_priced_as_anthropic_states(model, per_million):
    """Anthropic's model table: Fable/Mythos 5.1 cache reads $0.25, Fable 5 $1, Fable 5.2 $0.20 (Nov 21)."""
    body = {"model": model, "usage": {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 1_000_000}}
    assert pricing.cost_of_response(body) == pytest.approx(per_million)


def test_a_fallback_is_priced_as_the_model_that_answered():
    body = {"model": "claude-opus-5-5", "usage": {"input_tokens": 1_000_000, "output_tokens": 0}}
    assert pricing.cost_of_response(body, fallback_model="claude-haiku-5-5") == pytest.approx(4.0)


# ── Dollars on /ai-log ───────────────────────────────────────────────────────


def test_a_row_logged_before_the_ledger_is_priced_from_its_tokens():
    ai_log.record("old", "claude-haiku-5-5", "p", "r", 1, "ok", tokens_in=100_000, tokens_out=0)
    conn = records.connect()
    try:
        conn.execute("UPDATE ai_log SET cost_usd = NULL")
        conn.commit()
    finally:
        conn.close()
    assert ai_log.recent(1)[0]["cost_usd"] == pytest.approx(0.01)


def test_dollars_per_day_and_per_feature():
    ai_log.record("money-ask", "claude-opus-5-5", "p", "r", 1, "ok", tokens_out=100_000)   # $2
    ai_log.record("city", "groq:openai/gpt-oss-120b", "p", "r", 1, "ok", tokens_out=100_000)
    days = ai_log.daily(7)
    assert len(days) == 7
    assert (days[0]["calls"], days[0]["paid_calls"]) == (2, 1)
    assert days[0]["cost_usd"] == pytest.approx(2.0)
    by_feature = {s["feature"]: s["cost_usd"] for s in ai_log.summary()}
    assert by_feature == {"money-ask": pytest.approx(2.0), "city": 0.0}
    assert ai_log.spent_today() == pytest.approx(2.0)


# ── The daily ceiling ────────────────────────────────────────────────────────


def test_the_cap_defaults_to_three_dollars_and_can_be_set_or_turned_off():
    assert budget.daily_dollar_cap({}) == 3.0
    assert budget.daily_dollar_cap({"AI_DAILY_DOLLAR_CAP": "$5"}) == 5.0
    assert budget.daily_dollar_cap({"AI_DAILY_DOLLAR_CAP": "off"}) is None
    assert budget.daily_dollar_cap({"AI_DAILY_DOLLAR_CAP": "lots"}) == 3.0


def test_a_personal_call_past_the_cap_is_refused_unsent_and_logged_why(replies):
    ai_log.record("money-ask", "claude-opus-5-5", "p", "r", 1, "ok", tokens_out=150_000)   # $3.00
    sent = replies(claude_reply(input_tokens=10, output_tokens=5))
    with pytest.raises(llm.ProviderError) as caught:
        llm.call_personal("p", 10, llm.LLMConfig(anthropic_api_key="k"), feature="gist")
    assert "daily cap of $3.00" in str(caught.value) and "AI_DAILY_DOLLAR_CAP" in str(caught.value)
    assert sent == []
    row = ai_log.recent(5, feature="gist")[0]
    assert row["outcome"] == "refused"


def test_under_the_cap_the_call_goes_ahead(replies, monkeypatch):
    monkeypatch.setenv("AI_DAILY_DOLLAR_CAP", "10")
    ai_log.record("money-ask", "claude-opus-5-5", "p", "r", 1, "ok", tokens_out=150_000)
    sent = replies(claude_reply(input_tokens=10, output_tokens=5))
    llm.call_personal("p", 10, llm.LLMConfig(anthropic_api_key="k"), feature="gist")
    assert len(sent) == 1


def test_a_tool_loop_counts_what_it_has_already_spent(replies, monkeypatch):
    """Ask Money logs one row after up to eight Opus requests, so the cap adds
    the loop's own spend so far, not only what ai_log holds."""
    monkeypatch.setenv("AI_DAILY_DOLLAR_CAP", "1")
    turn = {"model": "claude-opus-5-5", "stop_reason": "tool_use",
            "usage": {"input_tokens": 0, "output_tokens": 60_000},                     # $1.20
            "content": [{"type": "tool_use", "id": "a", "name": "look", "input": {}}]}
    sent = replies(turn)
    with llm.measuring():
        with pytest.raises(llm.SpendCapReached):
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"))
    assert len(sent) == 1


def test_an_answer_that_failed_its_schema_is_not_asked_again_past_the_cap(replies, monkeypatch):
    """The first try is billed too, and it can be what reaches the cap."""
    monkeypatch.setenv("AI_DAILY_DOLLAR_CAP", "1")
    failed = {**claude_reply(model="claude-opus-5-5", input_tokens=0, output_tokens=60_000),      # $1.20
              "stop_reason": "schema_enforcement_failed"}
    sent = replies(failed)
    with llm.measuring():
        with pytest.raises(llm.SpendCapReached):
            llm.call_claude("p", 10, llm.LLMConfig(anthropic_api_key="k"), schema={"type": "object"})
    assert len(sent) == 1

def test_json_calls_are_capped_too(replies):
    ai_log.record("money-ask", "claude-opus-5-5", "p", "r", 1, "ok", tokens_out=200_000)
    sent = replies({"stop_reason": "end_turn", "content": [{"type": "text", "text": "{}"}]})
    with pytest.raises(llm.SpendCapReached):
        llm.call_claude_json("s", "p", {"type": "object"}, llm.LLMConfig(anthropic_api_key="k"))
    assert sent == []


def test_free_calls_are_not_capped(monkeypatch):
    ai_log.record("money-ask", "claude-opus-5-5", "p", "r", 1, "ok", tokens_out=500_000)
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: FakeResponse(
        {"choices": [{"message": {"content": '["ok"]'}}]}))
    assert llm.call_model("p", 10, "groq", llm.LLMConfig(groq_api_key="g")) == ["ok"]


def test_turned_off_the_cap_refuses_nothing(replies, monkeypatch):
    monkeypatch.setenv("AI_DAILY_DOLLAR_CAP", "off")
    ai_log.record("money-ask", "claude-opus-5-5", "p", "r", 1, "ok", tokens_out=500_000)
    sent = replies(claude_reply(input_tokens=10, output_tokens=5))
    llm.call_personal("p", 10, llm.LLMConfig(anthropic_api_key="k"))
    assert len(sent) == 1


# ── Anthropic's own spend limit, by name ─────────────────────────────────────


def test_the_console_spend_limit_429_is_named(replies):
    replies({"type": "error", "error": {"type": "rate_limit_error", "message": "rate limited"},
             "error_code": "enforced_spend_limit_reached"}, status_code=429)
    with pytest.raises(llm.ProviderError) as caught:
        llm.call_personal("p", 10, llm.LLMConfig(anthropic_api_key="k"))
    assert caught.value.status == 429
    assert "enforced_spend_limit_reached" in str(caught.value)
    assert "spend limit" in str(caught.value)


def test_the_tools_path_names_it_too(replies):
    replies({"error": {"type": "rate_limit_error", "message": "x", "code": "enforced_spend_limit_reached"}},
            status_code=429)
    with pytest.raises(llm.ProviderError) as caught:
        llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", llm.LLMConfig(anthropic_api_key="k"))
    assert "enforced_spend_limit_reached" in str(caught.value)


def test_an_ordinary_429_is_still_an_ordinary_429(replies):
    replies({"error": {"type": "rate_limit_error", "message": "slow down"}}, status_code=429)
    with pytest.raises(llm.ProviderError) as caught:
        llm.call_personal("p", 10, llm.LLMConfig(anthropic_api_key="k"))
    assert str(caught.value) == "slow down"


# ── Embeddings count toward the budget ───────────────────────────────────────


def test_embeddings_are_counted_and_refused_past_the_limit(monkeypatch):
    sent = []

    def post(url, headers=None, json=None, timeout=None):
        sent.append(url)
        return FakeResponse({"embeddings": [{"values": [0.1]} for _ in json["requests"]]})

    monkeypatch.setattr(llm.httpx, "post", post)
    monkeypatch.setitem(budget.default().limits, llm.EMBED_BUDGET_KEY, 2)
    config = llm.LLMConfig(gemini_api_key="g")
    with llm.logged_as("meaning"):
        llm.embed(["a"], config)
        llm.embed(["b"], config)
        with pytest.raises(llm.ProviderError) as caught:
            llm.embed(["c"], config)
    assert "limit for embeddings" in str(caught.value)
    assert len(sent) == 2
    assert budget.default().usage(llm.EMBED_BUDGET_KEY)["by_feature"] == {"meaning": 2}


def test_a_parallel_callers_unlogged_spend_counts_against_the_cap(replies, monkeypatch):
    """Review Nov 20, L2: two Ask Money loops started together at $2.90 of $3 each
    saw only their own in-flight dollars, and both ran to the end."""
    import threading

    monkeypatch.setenv("AI_DAILY_DOLLAR_CAP", "1")
    other_started, other_may_end = threading.Event(), threading.Event()

    def other_loop():
        with llm.measuring() as usage:
            usage["cost_usd"] = 1.20                  # spent, not yet logged
            other_started.set()
            other_may_end.wait(5)

    thread = threading.Thread(target=other_loop)
    thread.start()
    try:
        assert other_started.wait(5)
        sent = replies(claude_reply(input_tokens=10, output_tokens=5))
        with pytest.raises(llm.SpendCapReached):
            llm.call_personal("p", 10, llm.LLMConfig(anthropic_api_key="k"), feature="gist")
        assert sent == []
    finally:
        other_may_end.set()
        thread.join(5)
    assert llm.unlogged_spend() == 0.0


def test_a_dated_snapshot_id_is_priced_as_its_model_not_as_opus():
    assert pricing.cost("claude-haiku-5-5-20261015", 0, 1_000_000) == pricing.cost("claude-haiku-5-5", 0, 1_000_000)
    assert pricing.cost("claude:claude-sonnet-5-5@20261015", 0, 1_000_000) == 10.0
    # A model the table does not know is still priced as the dearest.
    assert pricing.cost("claude-haiku-6", 0, 1_000_000) == 50.0


# ── Every attempt, and one that never answered (review Dec 24) ────────────────


def test_a_refusal_rerun_on_another_model_costs_both_attempts():
    first = {"type": "message", "model": "claude-opus-5-5", "input_tokens": 1000, "output_tokens": 2000}
    second = {"type": "fallback_message", "model": "claude-sonnet-5-5", "input_tokens": 1500, "output_tokens": 300}
    data = {"model": "claude-sonnet-5-5",
            "usage": {"input_tokens": 1500, "output_tokens": 300, "iterations": [first, second]}}
    assert pricing.cost_of_response(data) == pytest.approx(
        pricing.cost("claude-opus-5-5", 1000, 2000) + pricing.cost("claude-sonnet-5-5", 1500, 300))
    counts = llm.usage_of(data)
    assert (counts.tokens_in, counts.tokens_out) == (2500, 2300)
    # One attempt is the request itself, counted once.
    data["usage"]["iterations"] = [second]
    assert llm.usage_of(data).tokens_in == 1500
    assert pricing.cost_of_response(data) == pytest.approx(pricing.cost("claude-sonnet-5-5", 1500, 300))


def test_a_request_that_timed_out_counts_toward_the_cap(monkeypatch):
    def slow(*a, **k):
        raise llm.httpx.ReadTimeout("slow")

    monkeypatch.setattr(llm.httpx, "post", slow)
    with pytest.raises(llm.ProviderError, match="did not answer"):
        llm.call_personal("p" * 4000, 1000, llm.LLMConfig(anthropic_api_key="k"), thinking=False)
    row = ai_log.recent(1)[0]
    assert row["outcome"] == "error" and row["cost_usd"] >= pricing.cost(llm.PERSONAL_MODEL, 1000, 1000)


def test_a_request_that_never_left_costs_nothing(monkeypatch):
    def refused(*a, **k):
        raise llm.httpx.ConnectError("no route")

    monkeypatch.setattr(llm.httpx, "post", refused)
    with pytest.raises(llm.ProviderError):
        llm.call_personal("p", 1000, llm.LLMConfig(anthropic_api_key="k"))
    assert not ai_log.recent(1)[0]["cost_usd"]
