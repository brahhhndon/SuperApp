"""How each Claude request is built (AI model review, Nov 19 2026, items 3, 7, 8, 14).

The API version, structured outputs, refusals, thinking off for classification,
and effort plus thinking room on a direct Claude call. No network: `httpx.post`
is replaced per test, and every request body is read as it would be sent.
"""

from __future__ import annotations

import json

import pytest

from core import llm


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}

    def json(self):
        return self._payload


def claude_reply(text, **extra):
    return {"content": [{"type": "text", "text": text}], "stop_reason": "end_turn", **extra}


@pytest.fixture
def sent(monkeypatch):
    """Every request, and the replies to give, in order (the last repeats)."""
    class Calls(list):
        replies = [claude_reply("[]")]

    calls = Calls()
    replies = calls.replies

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers or {}, "json": json or {}})
        return FakeResponse(replies[min(len(calls), len(replies)) - 1])

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    return calls


KEY = llm.LLMConfig(anthropic_api_key="a-key")
ITEM = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"],
        "additionalProperties": False}


def _every_kind_of_request(sent):
    """One of each Claude request the app makes, through its own functions."""
    llm.call_claude("p", 100, KEY)
    llm.call_claude("p", 100, KEY, schema=ITEM, thinking=False, effort="low")
    llm.call_personal("p", 100, KEY)
    llm.call_personal("p", 100, KEY, schema=ITEM, thinking=False)
    llm.call_model("p", 100, "claude", KEY, effort="medium")
    sent.replies[:] = [{"stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": "t", "name": "answer", "input": {"summary": "ok"}}]}]
    llm.call_claude_tools("s", "q", [{"name": "answer", "input_schema": ITEM}], lambda n, a: {}, "answer", KEY,
                          history=[{"role": "user", "content": "q0"}, {"role": "assistant", "content": "a0"}],
                          cache=True)
    sent.replies[:] = [claude_reply('{"findings": []}')]
    llm.call_claude_json("s", "p", {"type": "object", "properties": {}, "additionalProperties": False}, KEY)
    return sent


class TestTheApiVersion:
    def test_every_claude_request_sends_2026_10_21(self, sent):
        calls = _every_kind_of_request(sent)
        assert len(calls) == 7
        assert {c["headers"]["anthropic-version"] for c in calls} == {"2026-10-21"}

    def test_nothing_that_version_rejects_is_sent(self, sent):
        """2026-10-21 rejects temperature, top_p and top_k on every model; the
        5.5 models reject assistant prefill and (Opus, Sonnet) forced tool_choice."""
        for call in _every_kind_of_request(sent):
            body = call["json"]
            assert not {"temperature", "top_p", "top_k"} & set(body), body
            assert body.get("tool_choice", {"type": "auto"}).get("type") in ("auto", "none")
            assert body["messages"][-1]["role"] == "user", "an assistant turn last is prefill"
            assert "budget_tokens" not in json.dumps(body.get("thinking") or {})


class TestStructuredOutputs:
    def test_a_schema_is_sent_as_output_config_format_and_unwrapped(self, sent):
        sent.replies[:] = [claude_reply('{"items": [{"a": "x"}]}')]
        assert llm.call_claude("p", 100, KEY, schema=ITEM, effort="low") == [{"a": "x"}]
        out = sent[0]["json"]["output_config"]
        assert out["effort"] == "low"
        assert out["format"] == {"type": "json_schema", "schema": llm.array_schema(ITEM)}
        assert out["format"]["schema"]["properties"]["items"]["items"] == ITEM

    def test_without_a_schema_nothing_is_constrained(self, sent):
        llm.call_claude("p", 100, KEY, effort="low")
        assert sent[0]["json"]["output_config"] == {"effort": "low"}

    def test_a_reply_cut_off_mid_array_is_still_read_by_the_fallback(self, sent):
        sent.replies[:] = [claude_reply('{"items": [{"a": "x"}, {"a": "y"}, {"a": "z', stop_reason="max_tokens")]
        assert llm.call_claude("p", 100, KEY, schema=ITEM) == [{"a": "x"}, {"a": "y"}]

    def test_call_personal_passes_its_schema_through(self, sent):
        sent.replies[:] = [claude_reply('{"items": []}')]
        assert llm.call_personal("p", 100, KEY, schema=ITEM) == (llm.PERSONAL_MODEL, [])
        assert sent[0]["json"]["output_config"]["format"]["schema"] == llm.array_schema(ITEM)

    def test_the_wrapper_is_strict_valid(self):
        assert llm.strict_schema_problems([llm.array_schema(ITEM)]) == []


class TestRefusals:
    """HTTP 200 with stop_reason "refusal": Haiku has no server-side fallback,
    so this is final, and it must not be read as malformed JSON."""

    def test_call_claude_raises_a_refusal_before_parsing(self, sent):
        sent.replies[:] = [{"stop_reason": "refusal", "stop_details": {"category": "cyber"},
                            "content": [{"type": "text", "text": "I can't help with that."}]}]
        with pytest.raises(llm.ClaudeRefusal, match="declined.*cyber") as caught:
            llm.call_claude("p", 100, KEY, schema=ITEM)
        assert isinstance(caught.value, llm.ProviderError) and caught.value.category == "cyber"

    def test_the_tools_and_json_paths_raise_the_same_type(self, sent):
        sent.replies[:] = [{"stop_reason": "refusal", "content": []}]
        with pytest.raises(llm.ClaudeRefusal):
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", KEY)
        with pytest.raises(llm.ClaudeRefusal):
            llm.call_claude_json("s", "p", {}, KEY)

    def test_ai_log_records_a_refusal_as_refused(self, sent, tmp_path, monkeypatch):
        from core import ai_log

        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
        sent.replies[:] = [{"stop_reason": "refusal", "content": [{"type": "text", "text": "No."}]}]
        with pytest.raises(llm.ClaudeRefusal):
            llm.call_personal("p", 10, KEY, feature="mail")
        sent.replies[:] = [claude_reply("not json")]
        with pytest.raises(llm.ProviderError):
            llm.call_personal("p", 10, KEY, feature="gist")
        got = {(r["feature"], r["outcome"]) for r in ai_log.recent()}
        assert got == {("mail", "refused"), ("gist", "error")}


BROKEN = "schema_enforcement_failed"


class TestAnswersThatFailTheirSchema:
    """Opus 5.6 and Sonnet 5.6 can end a request with a schema or a strict tool
    as HTTP 200, `stop_reason: "schema_enforcement_failed"`. The response is to
    be discarded whole; sending the request again can succeed."""

    TOOLS = [{"name": "answer", "input_schema": ITEM}, {"name": "look", "input_schema": ITEM}]

    @staticmethod
    def _call(name, stop="tool_use", **given):
        return {"stop_reason": stop, "content": [{"type": "tool_use", "id": "t", "name": name, "input": given}]}

    def test_a_list_is_asked_for_once_more_and_the_first_answer_is_dropped(self, sent):
        sent.replies[:] = [claude_reply('{"items": [{"a": "half"}, {"a": "wro', stop_reason=BROKEN),
                           claude_reply('{"items": [{"a": "whole"}]}')]
        assert llm.call_claude("p", 100, KEY, schema=ITEM) == [{"a": "whole"}]
        assert len(sent) == 2 and sent[0]["json"] == sent[1]["json"]

    def test_failing_twice_is_an_error_and_not_a_half_read_list(self, sent):
        sent.replies[:] = [claude_reply('{"items": [{"a": "half"}, {"a": "wro', stop_reason=BROKEN)]
        with pytest.raises(llm.ClaudeSchemaFailure) as caught:
            llm.call_claude("p", 100, KEY, schema=ITEM)
        assert isinstance(caught.value, llm.ProviderError) and len(sent) == 2

    def test_the_json_path_does_the_same(self, sent):
        sent.replies[:] = [claude_reply('{"findings": []}', stop_reason=BROKEN), claude_reply('{"findings": [1]}')]
        assert llm.call_claude_json("s", "p", {}, KEY) == {"findings": [1]}
        sent.clear()
        sent.replies[:] = [claude_reply('{"findings": []}', stop_reason=BROKEN)]
        with pytest.raises(llm.ClaudeSchemaFailure):
            llm.call_claude_json("s", "p", {}, KEY)
        assert len(sent) == 2

    def test_a_broken_final_answer_is_not_returned(self, sent):
        sent.replies[:] = [self._call("answer", BROKEN, a="half"), self._call("answer", a="whole")]
        assert llm.call_claude_tools("s", "q", self.TOOLS, lambda n, a: {}, "answer", KEY) == {"a": "whole"}
        assert sent[1]["json"]["messages"] == [{"role": "user", "content": "q"}], "nothing of it is sent back"

    def test_a_broken_tool_call_never_runs(self, sent):
        ran = []
        sent.replies[:] = [self._call("look", BROKEN, a="half")]
        with pytest.raises(llm.ClaudeSchemaFailure):
            llm.call_claude_tools("s", "q", self.TOOLS, lambda n, a: ran.append(a), "answer", KEY)
        assert ran == [] and len(sent) == 2

    def test_asking_again_counts_against_the_hourly_limit(self, sent):
        sent.replies[:] = [self._call("answer", BROKEN, a="half"), self._call("answer", a="whole")]
        allowed = iter([True, False])
        with pytest.raises(llm.ProviderError, match="hourly limit"):
            llm.call_claude_tools("s", "q", self.TOOLS, lambda n, a: {}, "answer", KEY, budget=lambda: next(allowed))
        assert len(sent) == 1

    @pytest.mark.parametrize("name", ["answer", "look"])
    def test_a_call_cut_off_at_max_tokens_is_not_used_either(self, sent, name):
        ran = []
        sent.replies[:] = [self._call(name, "max_tokens", a="half")]
        with pytest.raises(llm.ProviderError, match="cut off"):
            llm.call_claude_tools("s", "q", self.TOOLS, lambda n, a: ran.append(a), "answer", KEY)
        assert ran == []


class TestThinkingPerCall:
    def test_thinking_off_says_disabled_and_drops_the_thinking_room(self, sent):
        llm.call_personal("p", 300, KEY, thinking=False)
        body = sent[0]["json"]
        assert body["thinking"] == {"type": "disabled"}
        assert body["max_tokens"] == 300
        assert body["output_config"]["effort"] == "low", "disabled is allowed on Haiku only at high or below"

    @pytest.mark.parametrize("model, effort", [("claude-opus-5-5", "low"), ("claude-fable-5-2", "low"),
                                               ("claude-opus-5-6", "low"), ("claude-sonnet-5-6", "low"),
                                               ("claude-haiku-5-5", "xhigh")])
    def test_a_model_that_thinks_anyway_keeps_the_room(self, sent, monkeypatch, model, effort):
        """Second review Nov 20, #3: with thinking=False the room was dropped even when
        nothing could turn thinking off, so the thinking ate a max_tokens sized for the answer."""
        monkeypatch.setattr(llm, "PERSONAL_MODEL", model)
        llm.call_personal("p", 300, KEY, thinking=False, effort=effort)
        body = sent[0]["json"]
        assert "thinking" not in body
        assert body["max_tokens"] == 300 + llm.PERSONAL_THINKING_ROOM

    def test_sonnet_between_tools_drops_the_room(self, sent, monkeypatch):
        monkeypatch.setattr(llm, "PERSONAL_MODEL", "claude-sonnet-5-5")
        llm.call_personal("p", 300, KEY, thinking=False)
        assert sent[0]["json"]["max_tokens"] == 300

    def test_the_default_keeps_thinking_and_its_room(self, sent):
        llm.call_personal("p", 300, KEY)
        body = sent[0]["json"]
        assert "thinking" not in body
        assert body["max_tokens"] == 300 + llm.PERSONAL_THINKING_ROOM


class TestDirectClaudeCalls:
    """Recipe Box's "Claude": Sonnet 5.5 thinks at effort high by default, out of
    the same max_tokens as the answer."""

    def test_effort_is_sent_and_thinking_room_added(self, sent):
        llm.call_model("p", 2500, "claude", KEY, effort="medium")
        body = sent[0]["json"]
        assert body["model"] == llm.CLAUDE_MODEL
        assert body["output_config"] == {"effort": "medium"}
        assert body["max_tokens"] == 2500 + llm.CLAUDE_THINKING_ROOM
        assert "thinking" not in body, "Sonnet 5.5 refuses disabled"

    def test_a_free_rung_is_untouched(self, monkeypatch):
        seen = []
        monkeypatch.setitem(llm._DISPATCH, "groq", lambda p, m, c: seen.append(m) or [])
        llm.call_model("p", 100, "groq", llm.LLMConfig(groq_api_key="g"), effort="low")
        assert seen == [llm.budget_for("groq", 100)]


class TestTheStrictChecker:
    """The instrument the Ask Money test relies on: it must catch what the API
    rejects, or a clean result means nothing."""

    def test_it_catches_each_rule(self):
        open_object = {"type": "object", "properties": {"a": {"type": "string"}}}
        limited = {"type": "object", "properties": {"n": {"type": "integer", "minimum": 1}},
                   "required": ["n"], "additionalProperties": False}
        long_list = {"type": "object", "properties": {"x": {"type": "array", "maxItems": 3, "items": {}}},
                     "required": ["x"], "additionalProperties": False}
        problems = llm.strict_schema_problems([open_object, limited, long_list])
        assert any("additionalProperties" in p for p in problems)
        assert any("minimum" in p for p in problems)
        assert any("maxItems" in p for p in problems)

    def test_it_counts_unions_and_optionals_across_schemas(self):
        nullable = {"anyOf": [{"type": "string"}, {"type": "null"}]}
        unions = [{"type": "object", "properties": {"p%d" % i: nullable}, "required": ["p%d" % i],
                   "additionalProperties": False} for i in range(17)]
        assert any("union" in p for p in llm.strict_schema_problems(unions))
        optional = [{"type": "object", "properties": {"p%d" % i: {"type": "string"} for i in range(25)},
                     "additionalProperties": False}]
        assert any("optional" in p for p in llm.strict_schema_problems(optional))


# ── Review Nov 20, M3: every way a Claude request fails is a ProviderError ──


class NotJSON(FakeResponse):
    def json(self):
        raise ValueError("Expecting value: line 1 column 1")


@pytest.mark.parametrize("failure", ["timeout", "connect", "html 502", "html 200"])
@pytest.mark.parametrize("ask", ["call_claude", "call_personal", "tools"])
def test_a_transport_or_non_json_failure_is_a_provider_error(monkeypatch, failure, ask):
    """A raw httpx error skipped mail's retries and failed the message at once."""
    import httpx

    def fake_post(url, headers=None, json=None, timeout=None):
        if failure == "timeout":
            raise httpx.ReadTimeout("The read operation timed out")
        if failure == "connect":
            raise httpx.ConnectError("connection refused")
        return NotJSON(None, 502 if failure == "html 502" else 200)

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    with pytest.raises(llm.ProviderError) as caught:
        if ask == "call_claude":
            llm.call_claude("p", 100, KEY)
        elif ask == "call_personal":
            llm.call_personal("p", 100, KEY)
        else:
            llm._claude_request({"model": "m", "max_tokens": 1, "messages": []}, KEY)
    assert caught.value.status == (502 if failure == "html 502" else None)


class TestThinkingOffPerModel:
    """thinking=False in the form each model accepts (review Nov 20): `disabled` was a 400 on Sonnet 5.5,
    Opus 5.5 and Fable, so a PERSONAL_MODEL other than Haiku broke sorting, mail and capture."""

    @pytest.mark.parametrize("model, want", [
        ("claude-haiku-5-5", {"type": "disabled"}),
        ("claude-sonnet-5-5", {"type": "between_tools"}),
        ("claude-opus-5-5", None),
        ("claude-fable-5-2", None),
        # Dec 23: both refuse `disabled` and `between_tools` at every effort.
        ("claude-opus-5-6", None),
        ("claude-sonnet-5-6", None),
        # A dated snapshot is its model; an id nobody has listed is asked for nothing.
        ("claude-haiku-5-5-20261015", {"type": "disabled"}),
        ("claude-haiku-6", None),
    ])
    def test_each_model_gets_what_it_accepts(self, sent, model, want):
        llm.call_claude("p", 300, KEY, model=model, effort="low", thinking=False)
        assert sent[0]["json"].get("thinking") == want

    def test_off_is_left_out_above_high(self, sent):
        llm.call_claude("p", 300, KEY, model="claude-haiku-5-5", effort="xhigh", thinking=False)
        assert "thinking" not in sent[0]["json"]


class TestCutOffAnswers:
    """A part is never shown as the whole (review Dec 24)."""

    def test_ask_moneys_prose_cut_mid_sentence_is_not_an_answer(self, sent):
        sent.replies[:] = [claude_reply("You spent about $1,2", stop_reason="max_tokens")]
        with pytest.raises(llm.ProviderError, match="cut off"):
            llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", KEY)
        sent.replies[:] = [claude_reply("You spent $1,200.")]
        assert llm.call_claude_tools("s", "q", [], lambda n, a: {}, "answer", KEY) == {"summary": "You spent $1,200."}

    def test_whole_raises_with_what_was_finished(self, sent):
        sent.replies[:] = [claude_reply('{"items": [{"a": "x"}, {"a": "y', stop_reason="max_tokens")]
        with pytest.raises(llm.AnswerCutOff) as caught:
            llm.call_personal("p", 100, KEY, schema=ITEM, whole=True)
        assert caught.value.items == [{"a": "x"}] and len(sent) == 1
        sent.replies[:] = [claude_reply('{"items": [{"a": "x', stop_reason="max_tokens")]
        with pytest.raises(llm.AnswerCutOff) as caught:
            llm.call_personal("p", 100, KEY, schema=ITEM, whole=True)
        assert caught.value.items == []

    def test_a_long_answer_is_waited_for(self, monkeypatch):
        waits = []

        def post(url, headers=None, json=None, timeout=None):
            waits.append(timeout)
            return FakeResponse(claude_reply("[]"))

        monkeypatch.setattr(llm.httpx, "post", post)
        llm.call_claude("p", 300, KEY, model=llm.PERSONAL_MODEL, thinking=False)
        llm.call_claude("p", 4000, KEY, model=llm.PERSONAL_MODEL, thinking=False)
        llm.call_claude("p", 60_000, KEY, model=llm.PERSONAL_MODEL, thinking=False)
        assert waits[0] == llm.REQUEST_TIMEOUT < waits[1] < waits[2] == llm.AGENT_TIMEOUT
