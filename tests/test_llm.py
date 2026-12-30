"""The shared provider layer.

Ported from dining's `tests/test_llm_providers.py`, whose coverage moved here
with the code it covers, plus the cross-check cases that only meal-prep had.
No network: `httpx.post` is replaced per test.
"""

from __future__ import annotations

import importlib
import logging

import pytest

from core import llm

# **Assert on `llm.ProviderError`, not the name imported below.**
#
# Five tests in this file call `importlib.reload(llm)`, which re-executes the
# module in the *same* namespace: the functions defined before the reload keep
# working and start raising the *new* `ProviderError`, while a name imported here
# still points at the old class. `pytest.raises(ProviderError)` then fails to
# catch an error that was raised with exactly the message it wanted, and only in
# a full run — alone, the test passes, because nothing reloaded first.
#
# Same family as this module's own rule about calling providers through the
# module rather than a bound name.
from core.llm import (
    MODEL_FAMILY,
    FREE_PROVIDERS,
    LLMConfig,
    ProviderError,
    call_free_provider,
    call_model,
    is_independent_check,
    next_unused_provider,
    parse_json_array,
    provider_label,
)


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = dict(headers or {})

    def json(self):
        return self._payload


def openai_shape(text):
    return {"choices": [{"message": {"content": text}}]}


def gemini_shape(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def claude_shape(text):
    return {"content": [{"type": "text", "text": text}]}


@pytest.fixture
def config():
    return LLMConfig(
        groq_api_key="g-key",
        gemini_api_key="gem-key",
        cerebras_api_key="c-key",
        mistral_api_key="m-key",
        anthropic_api_key="a-key",
    )


def every_key():
    """A config with a key for every provider, so no rung is left out."""
    return LLMConfig(
        groq_api_key="k", gemini_api_key="k", cerebras_api_key="k", mistral_api_key="k",
        cloudflare_account_id="acct", cloudflare_api_token="k", nvidia_api_key="k",
        opencode_api_key="k", openrouter_api_key="k", ollama_api_key="k")


@pytest.fixture
def capture(monkeypatch):
    """Records the outgoing request and returns a canned response."""
    calls = []

    def install(payload, status_code=200, response_headers=None):
        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append({"url": url, "headers": headers or {}, "json": json or {}})
            return FakeResponse(payload, status_code, response_headers)

        monkeypatch.setattr(llm.httpx, "post", fake_post)
        return calls

    install.calls = calls
    return install


# ── Parsing ──────────────────────────────────────────────────────────────────


class TestParseJsonArray:
    def test_a_clean_array(self):
        assert parse_json_array('[{"a": 1}]') == [{"a": 1}]

    def test_strips_markdown_fences(self):
        assert parse_json_array('```json\n[{"a": 1}]\n```') == [{"a": 1}]

    def test_ignores_a_preamble_sentence(self):
        assert parse_json_array('Sure! Here you go:\n[{"a": 1}]') == [{"a": 1}]

    def test_an_empty_array_is_valid(self):
        """"Found nothing" is a real answer and must not read as a failure."""
        assert parse_json_array("[]") == []

    def test_a_lone_object_is_a_one_item_array(self):
        """Date Night's research prompt asks for one object; a model that does as
        asked sends no brackets, and that answer used to be thrown away."""
        assert parse_json_array('{"is_same_restaurant": true}') == [{"is_same_restaurant": True}]
        assert parse_json_array('```json\n{"a": 1}\n```') == [{"a": 1}]

    def test_a_malformed_lone_object_still_raises(self):
        with pytest.raises(ProviderError, match="did not contain a JSON array"):
            parse_json_array('{"a": 1,,}')

    def test_raises_when_there_are_no_brackets(self):
        with pytest.raises(ProviderError, match="did not contain a JSON array"):
            parse_json_array("I'm afraid I can't help with that.")

    def test_raises_on_malformed_json_inside_brackets(self):
        with pytest.raises(ProviderError, match="not valid JSON"):
            parse_json_array("[{a: 1,,}]")

    def test_logs_the_raw_text_so_a_bad_response_is_debuggable(self, caplog):
        with caplog.at_level(logging.ERROR):
            with pytest.raises(llm.ProviderError):
                parse_json_array("no brackets here")
        assert "no brackets here" in caplog.text


# ── Requests ─────────────────────────────────────────────────────────────────


class TestRequests:
    def test_groq_parses_the_openai_shape(self, config, capture):
        capture(openai_shape('[{"name": "Foo"}]'))
        assert call_model("p", 100, "groq", config) == [{"name": "Foo"}]

    def test_groq_sends_a_bearer_token(self, config, capture):
        calls = capture(openai_shape("[]"))
        call_model("p", 100, "groq", config)
        assert calls[0]["headers"]["Authorization"] == "Bearer g-key"
        assert calls[0]["json"]["model"] == llm.GROQ_MODEL

    def test_cerebras_and_mistral_share_groq_s_shape(self, config, capture):
        calls = capture(openai_shape("[]"))
        call_model("p", 100, "cerebras", config)
        call_model("p", 100, "mistral", config)
        assert calls[0]["headers"]["Authorization"] == "Bearer c-key"
        assert calls[1]["headers"]["Authorization"] == "Bearer m-key"

    def test_gemini_key_goes_in_a_header_never_the_url(self, config, capture):
        """A ?key= parameter ends up in any log that records the URL."""
        calls = capture(gemini_shape("[]"))
        call_model("p", 100, "gemini", config)
        assert calls[0]["headers"]["x-goog-api-key"] == "gem-key"
        assert "gem-key" not in calls[0]["url"]

    def test_claude_parses_its_own_content_shape(self, config, capture):
        capture(claude_shape('[{"ok": true}]'))
        assert call_model("p", 100, "claude", config) == [{"ok": True}]

    def test_claude_sends_the_api_version_header(self, config, capture):
        calls = capture(claude_shape("[]"))
        call_model("p", 100, "claude", config)
        assert calls[0]["headers"]["anthropic-version"] == "2026-10-21"
        assert calls[0]["json"]["model"] == llm.CLAUDE_MODEL

    def test_personal_data_goes_to_the_personal_model_only(self, config, capture):
        """Career, voice, /now and personal notes: Claude Haiku, at low effort,
        with room for its thinking on top of the caller's answer budget, and
        never a free tier (docs/specs/ai.md, phase 4.9)."""
        calls = capture(claude_shape('["a"]'))
        model, reply = llm.call_personal("p", 300, config)
        assert (model, reply) == (llm.PERSONAL_MODEL, ["a"])
        assert len(calls) == 1 and calls[0]["url"] == "https://api.anthropic.com/v1/messages"
        assert calls[0]["json"]["model"] == llm.PERSONAL_MODEL == "claude-haiku-5-5"
        assert calls[0]["json"]["output_config"] == {"effort": "low"}
        assert calls[0]["json"]["max_tokens"] == 300 + llm.PERSONAL_THINKING_ROOM

    def test_personal_data_never_falls_back_to_a_free_tier(self, capture):
        calls = capture(openai_shape('["free"]'))
        free_only = LLMConfig(groq_api_key="g", mistral_api_key="m", ollama_api_key="o")
        with pytest.raises(llm.ProviderError, match="ANTHROPIC_API_KEY"):
            llm.call_personal("p", 100, free_only)
        assert calls == []

    def test_personal_data_has_its_own_hourly_guard(self, config, capture):
        calls = capture(claude_shape("[]"))
        with pytest.raises(llm.ProviderError, match="hourly limit"):
            llm.call_personal("p", 100, config, within_budget=lambda key: key != llm.PERSONAL_BUDGET_KEY)
        assert calls == []

    def test_vision_sends_the_image_inline_with_the_key_in_a_header(self, config, capture):
        calls = capture({"candidates": [{"content": {"parts": [{"text": '[{"original": "x"}]'}]}}]})
        model, reply, cut = llm.call_gemini_vision("read it", b"img", "image/jpeg", 100, config)
        assert (model, reply, cut) == (llm.VISION_MODEL, [{"original": "x"}], False)
        part = calls[0]["json"]["contents"][0]["parts"][0]["inline_data"]
        assert part == {"mime_type": "image/jpeg", "data": "aW1n"}
        assert calls[0]["headers"]["x-goog-api-key"] == "gem-key" and "gem-key" not in calls[0]["url"]

    def test_vision_falls_back_when_the_daily_free_limit_is_spent(self, config, monkeypatch):
        """3.8 Flash allows 20 free requests a day; then the everyday model reads it."""
        seen = []

        def post(url, headers=None, json=None, timeout=None):
            seen.append(url)
            if llm.VISION_MODEL in url:
                return FakeResponse({"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}}, 429)
            return FakeResponse({"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})

        monkeypatch.setattr(llm.httpx, "post", post)
        model, _, _ = llm.call_gemini_vision("p", b"i", "image/png", 10, config)
        assert model == llm.GEMINI_MODEL and len(seen) == 2

    def test_embeddings_one_content_per_text_batched_with_the_key_in_a_header(self, config, monkeypatch):
        """gemini-embedding-2 averages the parts of one Content into one
        vector, so each text is its own request inside the batch."""
        seen = []

        def post(url, headers=None, json=None, timeout=None):
            seen.append((url, headers, json))
            return FakeResponse({"embeddings": [{"values": [0.1] * 3} for _ in json["requests"]]})

        monkeypatch.setattr(llm.httpx, "post", post)
        vectors = llm.embed(["text {}".format(i) for i in range(150)], config)
        assert len(vectors) == 150 and [len(j["requests"]) for _, _, j in seen] == [100, 50]
        url, headers, body = seen[0]
        assert url.endswith("/models/gemini-embedding-2:batchEmbedContents")
        assert headers["x-goog-api-key"] == "gem-key" and "gem-key" not in url
        first = body["requests"][0]
        assert first["content"] == {"parts": [{"text": "text 0"}]} and first["outputDimensionality"] == 768

    def test_embeddings_say_what_went_wrong(self, config, monkeypatch):
        monkeypatch.setattr(llm.httpx, "post", lambda url, headers=None, json=None, timeout=None: FakeResponse(
            {"error": {"message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}}, 429))
        with pytest.raises(ProviderError) as caught:
            llm.embed(["x"], config)
        assert caught.value.status == 429

    def test_the_on_server_embedder_is_asked_instead_of_gemini(self, config, monkeypatch):
        """LOCAL_EMBED_URL set: llama.cpp's /v1/embeddings, in batches of 32,
        with no key and no budget, and never Gemini, even with a Gemini key."""
        seen = []

        def post(url, headers=None, json=None, timeout=None):
            seen.append((url, headers, json))
            # Answered out of order on purpose: `index` is what places a vector.
            return FakeResponse({"data": [{"index": i, "embedding": [float(i)] * 768}
                                          for i in reversed(range(len(json["input"])))]})

        monkeypatch.setattr(llm.httpx, "post", post)
        monkeypatch.setattr("core.budget.within_budget", lambda *a, **k: pytest.fail("the embedder has no budget"))
        local = LLMConfig(gemini_api_key="gem-key", local_embed_url="http://embedder:8080")
        assert llm.embed_backend(local) == "local"
        vectors = llm.embed(["text {}".format(i) for i in range(40)], local)
        assert [len(j["input"]) for _, _, j in seen] == [32, 8]
        assert [v[0] for v in vectors[:3]] == [0.0, 1.0, 2.0] and vectors[32][0] == 0.0
        url, headers, body = seen[0]
        assert url == "http://embedder:8080/v1/embeddings" and "gem-key" not in str(headers)
        assert body["input"][0] == "text 0" and body["model"] == llm.LOCAL_EMBED_MODEL

    def test_which_embedder(self):
        assert llm.embed_backend(LLMConfig()) is None
        assert llm.embed_backend(LLMConfig(gemini_api_key="g")) == "gemini"
        assert llm.embed_backend(LLMConfig.from_env({"LOCAL_EMBED_URL": " http://embedder:8080/ "})) == "local"
        assert LLMConfig.from_env({"LOCAL_EMBED_URL": "http://embedder:8080/"}).local_embed_url == "http://embedder:8080"

    def test_a_down_or_wrong_embedder_says_so(self, monkeypatch):
        local = LLMConfig(gemini_api_key="g", local_embed_url="http://embedder:8080")

        def refused(url, headers=None, json=None, timeout=None):
            if "googleapis" in url:
                pytest.fail("Gemini must never stand in for the on-server embedder")
            raise llm.httpx.ConnectError("connection refused")

        monkeypatch.setattr(llm.httpx, "post", refused)
        with pytest.raises(ProviderError, match="on-server embedder isn't answering"):
            llm.embed(["x"], local)
        monkeypatch.setattr(llm.httpx, "post", lambda url, headers=None, json=None, timeout=None: FakeResponse(
            {"data": [{"index": 0, "embedding": [0.1] * 384}]}))
        with pytest.raises(ProviderError, match="vector"):
            llm.embed(["x"], local)
        monkeypatch.setattr(llm.httpx, "post", lambda url, headers=None, json=None, timeout=None: FakeResponse(
            {"error": {"message": "input is too large to process"}}, 500))
        with pytest.raises(ProviderError, match="too large") as caught:
            llm.embed(["x"], local)
        assert caught.value.status == 500

    def test_the_writing_model_is_sonnet_5_5(self):
        assert llm.CLAUDE_MODEL == "claude-sonnet-5-5"

    def test_an_unknown_provider_falls_back_to_groq(self, config, capture):
        calls = capture(openai_shape("[]"))
        call_model("p", 100, "nonsense", config)
        assert "groq.com" in calls[0]["url"]

    @pytest.mark.parametrize("provider", list(FREE_PROVIDERS) + ["claude"])
    def test_a_missing_key_fails_clearly(self, provider, capture):
        capture(openai_shape("[]"))
        with pytest.raises(ProviderError, match="not configured"):
            call_model("p", 100, provider, LLMConfig())

    def test_an_api_error_surfaces_the_provider_s_message(self, config, capture):
        capture({"error": {"message": "model decommissioned"}}, status_code=400)
        with pytest.raises(ProviderError, match="model decommissioned"):
            call_model("p", 100, "groq", config)

    def test_an_api_error_without_a_message_still_names_the_provider(self, config, capture):
        capture({}, status_code=503)
        with pytest.raises(ProviderError, match="Groq API error"):
            call_model("p", 100, "groq", config)


# ── Failover ─────────────────────────────────────────────────────────────────


class TestFailover:
    def test_one_success_stops_the_search(self, config, monkeypatch):
        tried = []

        def fake(prompt, max_tokens, provider, cfg):
            tried.append(provider)
            return [{"ok": provider}]

        monkeypatch.setattr(llm, "call_model", fake)
        provider, items = call_free_provider("p", 100, config)
        assert len(tried) == 1 and items == [{"ok": provider}]

    def test_falls_back_past_a_failing_provider(self, config, monkeypatch):
        tried = []

        def fake(prompt, max_tokens, provider, cfg):
            tried.append(provider)
            if len(tried) == 1:
                raise ProviderError("down")
            return []

        monkeypatch.setattr(llm, "call_model", fake)
        call_free_provider("p", 100, config)
        assert len(tried) == 2

    def test_the_reported_provider_is_the_one_that_answered(self, config, monkeypatch):
        def fake(prompt, max_tokens, provider, cfg):
            if provider != "mistral":
                raise ProviderError("down")
            return []

        monkeypatch.setattr(llm, "call_model", fake)
        assert call_free_provider("p", 100, config)[0] == "mistral"

    def test_total_failure_carries_every_reason(self, config, monkeypatch):
        def fake(prompt, max_tokens, provider, cfg):
            raise ProviderError("{} exploded".format(provider))

        monkeypatch.setattr(llm, "call_model", fake)
        with pytest.raises(llm.ProviderError) as excinfo:
            call_free_provider("p", 100, every_key())
        for provider in FREE_PROVIDERS:
            assert "{} exploded".format(provider) in str(excinfo.value)

    def test_a_budgeted_out_provider_is_skipped_not_called(self, config, monkeypatch):
        tried = []

        def fake(prompt, max_tokens, provider, cfg):
            tried.append(provider)
            return []

        monkeypatch.setattr(llm, "call_model", fake)
        call_free_provider("p", 100, config, within_budget=lambda p: p == "gemini")
        assert tried == ["gemini"]

    def test_everything_budgeted_out_says_so(self, config, monkeypatch):
        monkeypatch.setattr(llm, "call_model", lambda *a: [])
        with pytest.raises(ProviderError, match="rate limit reached"):
            call_free_provider("p", 100, config, within_budget=lambda p: False)

    def test_the_order_is_not_fixed(self, config, monkeypatch):
        """Random order spreads load instead of always hitting the same one."""
        seen = set()

        def fake(prompt, max_tokens, provider, cfg):
            seen.add(provider)
            raise ProviderError("nope")

        monkeypatch.setattr(llm, "call_model", fake)
        firsts = set()
        for _ in range(40):
            seen.clear()
            try:
                call_free_provider("p", 100, config)
            except ProviderError as exc:
                firsts.add(str(exc).split(":")[0].split("— ")[-1])
        assert len(firsts) > 1


# ── Cross-checking ───────────────────────────────────────────────────────────


class TestCrossCheck:
    def test_prefers_a_different_model_family(self, config):
        """Groq and Cerebras are the same model under two IDs, so after Groq the
        pick must not be Cerebras."""
        assert next_unused_provider(["groq"]) != "cerebras"

    def test_a_new_family_is_preferred_over_a_repeat(self):
        """Adding providers buys diversity, not just quota.

        After Groq, Gemini and Mistral the only same-family option left is
        Cerebras — but Cloudflare, GitHub and OpenRouter bring families nobody
        has used yet, and a genuine second opinion beats a fourth call to a
        model already consulted."""
        picked = next_unused_provider(["groq", "gemini", "mistral"])
        assert picked != "cerebras"
        assert MODEL_FAMILY[picked] not in {
            MODEL_FAMILY["groq"], MODEL_FAMILY["gemini"], MODEL_FAMILY["mistral"],
        }

    def test_falls_back_to_same_family_once_diversity_runs_out(self):
        """Derived from the family map rather than a hand-written list, so it
        keeps meaning the same thing as providers come and go — GitHub Models
        arrived and was retired inside a day."""
        exhausted = []
        seen_families = set()
        for provider in FREE_PROVIDERS:
            if MODEL_FAMILY[provider] not in seen_families:
                seen_families.add(MODEL_FAMILY[provider])
                exhausted.append(provider)
        picked = next_unused_provider(exhausted)
        assert picked is not None
        assert MODEL_FAMILY[picked] in seen_families

    def test_providers_sharing_a_family_are_not_offered_as_checks_on_each_other(self):
        """Groq and Cerebras are the same model under two ids. Whichever pairs
        share a family, the picker must prefer a different one."""
        for provider in FREE_PROVIDERS:
            picked = next_unused_provider([provider])
            if picked is not None:
                assert MODEL_FAMILY[picked] != MODEL_FAMILY[provider], provider

    def test_returns_none_when_everyone_has_had_a_turn(self):
        assert next_unused_provider(list(FREE_PROVIDERS)) is None

    def test_no_history_returns_something_usable(self):
        assert next_unused_provider([]) in FREE_PROVIDERS
        assert next_unused_provider() in FREE_PROVIDERS

    def test_an_unknown_prior_provider_does_not_crash_the_picker(self):
        assert next_unused_provider(["some-retired-provider"]) in FREE_PROVIDERS

    def test_groq_and_cerebras_are_not_an_independent_check(self):
        assert is_independent_check("groq", "cerebras") is False
        assert is_independent_check("cerebras", "groq") is False

    def test_different_families_are_independent(self):
        assert is_independent_check("groq", "gemini") is True
        assert is_independent_check("gemini", "mistral") is True


# ── Config ───────────────────────────────────────────────────────────────────


class TestConfig:
    def test_reads_the_five_keys_from_the_environment(self):
        cfg = LLMConfig.from_env(
            {
                "GROQ_API_KEY": "g",
                "GEMINI_API_KEY": "gem",
                "CEREBRAS_API_KEY": "c",
                "MISTRAL_API_KEY": " m ",
                "ANTHROPIC_API_KEY": "a",
            }
        )
        assert cfg.key_for("groq") == "g"
        assert cfg.key_for("mistral") == "m"
        assert cfg.key_for("claude") == "a"

    def test_configured_providers_lists_only_those_with_keys(self):
        cfg = LLMConfig(groq_api_key="g", mistral_api_key="m")
        assert cfg.configured_providers() == ("groq", "mistral")

    def test_an_empty_environment_configures_nothing(self):
        assert LLMConfig.from_env({}).configured_providers() == ()

    def test_labels_are_human_readable(self):
        assert provider_label("groq") == "Groq"
        assert provider_label("claude") == "Claude"

    def test_an_unknown_label_falls_back_to_the_name(self):
        assert provider_label("newthing") == "newthing"


# ── Guard rails ──────────────────────────────────────────────────────────────


class TestInvariants:
    def test_every_free_provider_has_a_family(self):
        """The picker silently degrades to 'not yet tried' for a provider with
        no family, which would quietly undo the diversity preference."""
        for provider in FREE_PROVIDERS:
            assert provider in llm.MODEL_FAMILY

    def test_every_free_provider_can_be_dispatched(self):
        for provider in FREE_PROVIDERS:
            assert provider in llm._DISPATCH

    def test_claude_is_not_in_the_free_list(self):
        """It is the one that costs money; a stray addition here would spend it
        automatically on every fallback."""
        assert "claude" not in FREE_PROVIDERS


# ── The providers added after the merge ──────────────────────────────────────


class TestCloudflareNeedsBothHalves:
    """The account id is in the URL, not a header.

    A token without it builds a request to `/accounts//ai/...`, which Cloudflare
    answers with a 404 — indistinguishable from a retired model, and the thing
    you would waste an afternoon on. So the pair counts as configured only when
    both are present, and the provider stays out of the ladder otherwise.
    """

    def test_a_token_alone_is_not_configured(self):
        config = LLMConfig(cloudflare_api_token="t", cloudflare_account_id="")
        assert config.key_for("cloudflare") == ""
        assert "cloudflare" not in config.configured_providers()

    def test_an_account_id_alone_is_not_configured(self):
        config = LLMConfig(cloudflare_api_token="", cloudflare_account_id="abc123")
        assert config.key_for("cloudflare") == ""
        assert "cloudflare" not in config.configured_providers()

    def test_both_together_are(self):
        config = LLMConfig(cloudflare_api_token="t", cloudflare_account_id="abc123")
        assert config.key_for("cloudflare") == "t"
        assert "cloudflare" in config.configured_providers()

    def test_the_account_id_reaches_the_url(self, monkeypatch):
        seen = {}

        def fake(label, url, key, model, prompt, max_tokens, timeout=None):
            seen["url"], seen["timeout"] = url, timeout
            return []

        monkeypatch.setattr(llm, "_call_openai_compatible", fake)
        llm.call_cloudflare(
            "p", 100, LLMConfig(cloudflare_api_token="t", cloudflare_account_id="acc-42")
        )
        assert "/accounts/acc-42/ai/v1/chat/completions" in seen["url"]
        # Neon review Nov 22 #29: the one rung left at the 30s default while the ladder
        # budgets 75s for it (its Qwen model reasons).
        assert seen["timeout"] == llm.timeout_for("cloudflare")

    def test_a_missing_account_id_raises_rather_than_calling(self, monkeypatch):
        monkeypatch.setattr(
            llm, "_call_openai_compatible",
            lambda *a, **k: pytest.fail("should not have been called"),
        )
        with pytest.raises(ProviderError, match="CLOUDFLARE_ACCOUNT_ID"):
            llm.call_cloudflare("p", 100, LLMConfig(cloudflare_api_token="t"))


class TestRetiredProvidersAreGone:
    def test_github_models_is_not_in_the_pool(self):
        """Added and removed the same day: it answers 410
        `github_models_retirement_brownout`, which is a scheduled shutdown
        rather than an outage. A provider being switched off is not capacity,
        and leaving it in costs a wasted call on every failover."""
        assert "github" not in FREE_PROVIDERS
        assert "github" not in llm._DISPATCH
        assert not hasattr(llm, "call_github")


class TestTheNewProvidersAreWiredThrough:
    @pytest.mark.parametrize("provider", ["cloudflare", "nvidia"])
    def test_each_is_in_the_free_pool_and_dispatchable(self, provider):
        assert provider in FREE_PROVIDERS
        assert provider in llm._DISPATCH
        assert provider in MODEL_FAMILY
        assert provider_label(provider) != provider   # has a human name

    def test_an_unset_provider_is_skipped_rather_than_failing(self):
        """Every one of these is optional. A blank key must leave the provider
        out of the pool, not in it returning errors."""
        config = LLMConfig(groq_api_key="g")
        assert config.configured_providers() == ("groq",)

    def test_openrouter_keeps_the_free_suffix(self):
        """`:free` is load-bearing. The same id without it bills a paid
        account, and nothing in the response would say so.

        Which models carry the suffix changes — llama-3.3-70b stopped being
        free and OpenRouter answered 404 with the paid slug in the message.
        `scripts/check-llm-keys.sh` lists what is free today when that happens,
        so the fix is a lookup rather than a guess."""
        assert llm.OPENROUTER_MODEL.endswith(":free")

    @pytest.mark.parametrize("provider,fragment", [
        ("openrouter", "openrouter.ai"),
    ])
    def test_each_calls_its_own_endpoint(self, provider, fragment, monkeypatch):
        seen = {}
        monkeypatch.setattr(
            llm, "_call_openai_compatible",
            lambda label, url, key, model, prompt, mt, timeout=None: (
                seen.update(url=url, timeout=timeout) or []),
        )
        config = LLMConfig(openrouter_api_key="t")
        llm._DISPATCH[provider]("p", 100, config)
        assert fragment in seen["url"]


class TestModelIdsAreSettings:
    """Model ids come from the environment, so a retirement is a .env edit.

    Three of them went stale in a single afternoon — GitHub Models retired
    outright, and two OpenRouter slugs stopped being free between commits.
    That is a vendor's release schedule, not a code change, and it should not
    need a rebuild.
    """

    def test_every_free_provider_has_an_override(self, monkeypatch):
        # scripts/check-llm-keys.sh derives the variable it tells you to set
        # as PROVIDER_MODEL. If that derivation ever stops matching what
        # core/llm.py reads, the probe sends people to edit a name nothing
        # consults, which is worse than saying nothing.
        for provider in llm.FREE_PROVIDERS:
            env_var = provider.upper() + "_MODEL"
            monkeypatch.setenv(env_var, "sentinel/" + provider)
            reloaded = importlib.reload(llm)
            resolved = {
                "groq": reloaded.GROQ_MODEL, "gemini": reloaded.GEMINI_MODEL,
                "cerebras": reloaded.CEREBRAS_MODEL, "mistral": reloaded.MISTRAL_MODEL,
                "cloudflare": reloaded.CLOUDFLARE_MODEL,
                "openrouter": reloaded.OPENROUTER_MODEL,
                "nvidia": reloaded.NVIDIA_MODEL,
                "opencode": reloaded.OPENCODE_MODEL,
                "ollama": reloaded.OLLAMA_MODEL,
            }[provider]
            assert resolved == "sentinel/" + provider, (
                "%s does not honor %s" % (provider, env_var))
            monkeypatch.delenv(env_var)
        importlib.reload(llm)

    def test_blank_override_falls_back_to_the_default(self, monkeypatch):
        # An operator clearing a line in .env leaves GROQ_MODEL="" set, not
        # absent. Empty must mean "use the default", or clearing the override
        # asks the provider for a model named "".
        monkeypatch.setenv("GROQ_MODEL", "   ")
        reloaded = importlib.reload(llm)
        assert reloaded.GROQ_MODEL == "openai/gpt-oss-120b"
        monkeypatch.delenv("GROQ_MODEL")
        importlib.reload(llm)


class TestProviderErrorCarriesStatus:
    def test_status_survives_a_vendor_supplied_message(self):
        # _error_message relays the vendor's own sentence and drops the code,
        # so anything classifying failures has to read .status. OpenRouter's
        # real 404 said "This model is unavailable for free" and contained no
        # digits at all — the probe's 404 branch sat dead because of it.
        data = {"error": {"message": "This model is unavailable for free."}}
        err = llm.ProviderError(llm._error_message(data, "OpenRouter", 404), 404)
        assert "404" not in str(err)
        assert err.status == 404

    def test_status_defaults_to_none_for_locally_raised_errors(self):
        assert llm.ProviderError("GROQ_API_KEY is not configured").status is None


class TestTheLadderGivesUpBeforeTheProxyDoes:
    """Nine providers at up to 75 seconds each is over ten minutes of patience
    on behalf of someone waiting at a screen — and every caller of this sits
    behind Cloudflare, which abandons the request at 100 seconds. Past that,
    the remaining rungs cannot deliver an answer to anyone; they can only spend
    free-tier calls turning a slow failure into an invisible one."""

    def test_it_stops_once_the_deadline_has_passed(self, monkeypatch):
        tried = []
        clock = {"now": 0.0}

        def slow(prompt, max_tokens, provider, config):
            tried.append(provider)
            clock["now"] += 40.0          # each rung burns 40 seconds
            raise llm.ProviderError("timed out")

        monkeypatch.setattr(llm, "call_model", slow)
        monkeypatch.setattr(llm.time, "monotonic", lambda: clock["now"])

        with pytest.raises(llm.ProviderError) as caught:
            llm.call_free_provider("p", 100, every_key())

        # Three rungs at 40s: the third starts at 80s, which is already past
        # the deadline, so only two are attempted.
        assert len(tried) == 2, tried
        assert "untried" in str(caught.value)

    def test_it_says_how_many_it_did_not_try(self, monkeypatch):
        clock = {"now": 0.0}

        def slow(prompt, max_tokens, provider, config):
            clock["now"] += 100.0
            raise llm.ProviderError("timed out")

        monkeypatch.setattr(llm, "call_model", slow)
        monkeypatch.setattr(llm.time, "monotonic", lambda: clock["now"])
        with pytest.raises(llm.ProviderError) as caught:
            llm.call_free_provider("p", 100, every_key())
        said = str(caught.value)
        assert "stopped after" in said
        # An honest count, so a report of "everything failed" cannot hide that
        # most of the ladder was never asked.
        assert "provider(s) untried" in said

    def test_a_fast_ladder_is_not_cut_short(self, monkeypatch):
        """The deadline must not shorten the ordinary case. Nothing here is
        slow, so every rung is available and the first one answers."""
        monkeypatch.setattr(llm, "call_model",
                            lambda prompt, mt, provider, config: ["ok"])
        provider, items = llm.call_free_provider("p", 100, every_key())
        assert items == ["ok"]
        assert provider in llm.FREE_PROVIDERS

    @pytest.mark.parametrize("ask,key", [
        (llm.call_nvidia, "nvidia_api_key"), (llm.call_gemini, "gemini_api_key")])
    def test_a_provider_that_keeps_sending_is_cut_off_on_time(self, monkeypatch, ask, key):
        """httpx's timeout is per read, so a provider sending a byte now and
        then never reached it: one held the ladder for 78 seconds (Dec 30). The
        limit is on the clock, whatever the connection is doing."""
        import threading
        import time

        release = threading.Event()
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: release.wait(20))
        token = llm._RUNG_CAP.set(0.05)
        started = time.monotonic()
        try:
            with pytest.raises(llm.httpx.ReadTimeout, match="no complete answer within"):
                ask("p", 100, llm.LLMConfig(**{key: "k"}))
            assert time.monotonic() - started < 5
        finally:
            llm._RUNG_CAP.reset(token)
            release.set()

    def test_an_error_on_the_request_reaches_the_caller_as_it_was(self, monkeypatch):
        def refused(*args, **kwargs):
            raise llm.httpx.ConnectError("no route to host")

        monkeypatch.setattr(llm.httpx, "post", refused)
        with pytest.raises(llm.httpx.ConnectError, match="no route"):
            llm.call_groq("p", 100, llm.LLMConfig(groq_api_key="k"))


class TestTheLadderAsksOnlyWhoCanAnswer:
    """Dec 30: OpenCode was asked 208 times in a month with no key, and Groq
    was sent 17,000-token batches its free tier always refuses."""

    def _asked(self, monkeypatch, prompt, config, **more):
        tried = []

        def fails(prompt, max_tokens, provider, cfg):
            tried.append(provider)
            raise llm.ProviderError("no")

        monkeypatch.setattr(llm, "call_model", fails)
        with pytest.raises(llm.ProviderError) as caught:
            llm.call_free_provider(prompt, 100, config, **more)
        return tried, str(caught.value)

    def test_a_provider_without_a_key_is_never_asked(self, monkeypatch):
        tried, said = self._asked(monkeypatch, "p", llm.LLMConfig(groq_api_key="k", cloudflare_api_token="k"))
        assert tried == ["groq"]              # Cloudflare has no account id
        assert "opencode" not in said and "cloudflare" not in said

    def test_no_key_at_all_says_so(self, monkeypatch):
        tried, said = self._asked(monkeypatch, "p", llm.LLMConfig())
        assert tried == [] and "has a key" in said

    def test_a_long_prompt_skips_groq_and_spends_none_of_its_budget(self, monkeypatch):
        charged = []
        tried, said = self._asked(
            monkeypatch, "word" * 17_000, llm.LLMConfig(groq_api_key="k", mistral_api_key="k"),
            within_budget=lambda provider: charged.append(provider) or True)
        assert tried == charged == ["mistral"]
        assert "groq: skipped, about 17,000 tokens is too long" in said

    def test_a_short_prompt_still_goes_to_groq(self, monkeypatch):
        tried, _said = self._asked(monkeypatch, "word" * 5_000, llm.LLMConfig(groq_api_key="k"))
        assert tried == ["groq"]

    def test_the_two_dropped_providers_are_not_asked_even_with_a_key(self, monkeypatch):
        tried, _said = self._asked(monkeypatch, "p", every_key())
        assert not {"openrouter", "ollama"} & set(tried)

    def test_three_providers_get_a_turn_when_two_hang(self, monkeypatch):
        clock = {"now": 0.0}
        tried = []

        def hangs(prompt, max_tokens, provider, cfg):
            tried.append(provider)
            clock["now"] += llm.timeout_for(provider)
            raise llm.ProviderError("timed out")

        monkeypatch.setattr(llm, "call_model", hangs)
        monkeypatch.setattr(llm.time, "monotonic", lambda: clock["now"])
        monkeypatch.setattr(llm, "timeout_for", lambda provider: llm._RUNG_CAP.get())
        with pytest.raises(llm.ProviderError):
            llm.call_free_provider("p", 100, every_key())
        assert len(tried) == 3 and clock["now"] <= llm.FAILOVER_DEADLINE


class TestGemmaOnCloudflare:
    def test_it_is_told_not_to_think_and_given_time(self, capture):
        calls = capture(openai_shape('["ok"]'))
        llm.call_cloudflare("p", 100, every_key())
        assert calls[0]["json"]["model"] == "@cf/google/gemma-4-26b-a4b-it"
        assert calls[0]["json"]["chat_template_kwargs"] == {"enable_thinking": False}
        assert llm.timeout_for("cloudflare") == llm.REASONING_TIMEOUT
        assert llm.budget_for("cloudflare", 100) == 100      # no thinking to make room for

    def test_another_model_is_sent_nothing_extra(self, capture, monkeypatch):
        monkeypatch.setattr(llm, "CLOUDFLARE_MODEL", "@cf/qwen/qwen3.8-27b")
        calls = capture(openai_shape('["ok"]'))
        llm.call_cloudflare("p", 100, every_key())
        assert set(calls[0]["json"]) == {"model", "max_tokens", "messages"}


class TestTheNewsFallback:
    """Claude Haiku, for public news no free provider would read."""

    SCHEMA = {"type": "object", "properties": {"name": {"type": "string"}},
              "required": ["name"], "additionalProperties": False}

    @pytest.fixture(autouse=True)
    def _records(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))

    def _reply(self):
        return {"model": llm.NEWS_MODEL, "stop_reason": "end_turn",
                "usage": {"input_tokens": 10_000, "output_tokens": 1_000},
                "content": [{"type": "text", "text": '{"items": [{"name": "Larkspur Lantern"}]}'}]}

    def test_it_asks_haiku_in_the_fixed_format_without_thinking(self, capture, config):
        calls = capture(self._reply())
        model, items = llm.call_news_fallback("p", 4000, config, self.SCHEMA)
        body = calls[0]["json"]
        assert (model, items) == ("claude-haiku-5-5", [{"name": "Larkspur Lantern"}])
        assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 4000
        assert body["thinking"] == {"type": "disabled"}
        assert body["output_config"]["format"]["schema"] == llm.array_schema(self.SCHEMA)

    def test_a_judgment_may_think_and_gets_room_for_it(self, capture, config):
        calls = capture(self._reply())
        llm.call_news_fallback("p", 4000, config, self.SCHEMA, thinking=True)
        assert "thinking" not in calls[0]["json"]
        assert calls[0]["json"]["max_tokens"] == 4000 + llm.PERSONAL_THINKING_ROOM

    def test_its_cost_is_recorded(self, capture, config):
        from core import ai_log

        capture(self._reply())
        with llm.logged_as("dining"):
            llm.call_news_fallback("p", 4000, config, self.SCHEMA)
        row = ai_log.recent()[0]
        assert (row["feature"], row["model"], row["outcome"]) == ("dining", "claude-haiku-5-5", "ok")
        assert row["cost_usd"] == pytest.approx(0.0015)

    def test_the_daily_cap_and_the_hourly_limit_both_stop_it(self, capture, config, monkeypatch):
        calls = capture(self._reply())
        with pytest.raises(llm.ProviderError, match="rate limit"):
            llm.call_news_fallback("p", 4000, config, self.SCHEMA, lambda key: False)
        monkeypatch.setenv("AI_DAILY_DOLLAR_CAP", "0")
        with pytest.raises(llm.SpendCapReached):
            llm.call_news_fallback("p", 4000, config, self.SCHEMA)
        assert calls == []


class TestAReasoningModelThatNeverAnswered:
    """`content` present and null, which is not the same as absent.

    Found on the real deployment the first time NVIDIA was pointed at Kimi K3:

        FAIL  NVIDIA NIM  moonshotai/kimi-k3  'NoneType' object has no
                                              attribute 'replace'

    `.get("content", "")` applies its default only when the key is missing. A
    reasoning model that spends its whole budget thinking sends the key with a
    null value, so the default never fired, `_without_reasoning` handed the
    None straight back, and `parse_json_array` called `.replace` on it. The
    message named a Python attribute rather than anything anyone could act on.

    Six providers share this handler — Groq, Cerebras, Mistral, NVIDIA,
    OpenRouter and OpenCode — and every one of them can be pointed at a
    reasoning model by editing a `*_MODEL` line, which is supposed to be free.
    """

    def _reply(self, message):
        class Response:
            status_code = 200
            headers = {}

            @staticmethod
            def json():
                return {"choices": [{"message": message}]}

        return Response()

    def test_a_null_content_is_not_an_attribute_error(self, monkeypatch):
        monkeypatch.setattr(llm, "_post",
                            lambda *a, **k: self._reply({"content": None}))
        with pytest.raises(llm.ProviderError) as caught:
            llm._call_openai_compatible(
                "Groq", "https://example.test", "k", "m", "p", 100)
        assert "empty response" in str(caught.value)

    def test_thinking_without_answering_says_so_and_names_the_fix(self, monkeypatch):
        monkeypatch.setattr(llm, "_post", lambda *a, **k: self._reply(
            {"content": None, "reasoning_content": "I should list [red door]..."}))
        with pytest.raises(llm.ProviderError) as caught:
            llm._call_openai_compatible(
                "NVIDIA NIM", "https://example.test", "k", "m", "p", 100)
        said = str(caught.value)
        assert "never answered" in said
        assert "max_tokens" in said
        assert "NVIDIA_MODEL" in said

    def test_the_working_is_never_used_as_the_answer(self, monkeypatch):
        """The reasoning text mentions "[red door]". Handing that to
        `parse_json_array` is the exact failure `_without_reasoning` exists to
        prevent, so a model that only thought must fail rather than succeed
        with its own notes."""
        monkeypatch.setattr(llm, "_post", lambda *a, **k: self._reply(
            {"content": "", "reasoning_content": '["red door", "blue chair"]'}))
        with pytest.raises(llm.ProviderError):
            llm._call_openai_compatible(
                "Groq", "https://example.test", "k", "m", "p", 100)

    def test_content_still_wins_when_it_is_there(self, monkeypatch):
        monkeypatch.setattr(llm, "_post", lambda *a, **k: self._reply(
            {"content": '["a", "b"]', "reasoning_content": "thinking..."}))
        assert llm._call_openai_compatible(
            "Groq", "https://example.test", "k", "m", "p", 100) == ["a", "b"]

    def test_without_reasoning_never_returns_none(self):
        assert llm._without_reasoning(None) == ""
        assert llm._without_reasoning("") == ""


class TestAResponseThatWasCutOff:
    """A model that runs out of output budget stops mid-token, so its array
    never closes — and everything before the cut is still perfectly good.

    Seen in production: the skint's extraction returned a reply beginning

        [
          {
            "title": "grand street summer restaurant week",
            "date": "2026-09-04",

    and the whole thing was discarded, reported as "did not contain a JSON
    array". It plainly contained one. `find("[")` succeeded and `rfind("]")`
    did not, because there was no closing bracket — and the one error message
    covering both cases said the wrong thing about this one, which is what sent
    the first investigation to the wrong place.
    """

    def test_complete_items_survive_a_truncation(self):
        cut = ('[\n {"title": "grand street summer restaurant week", "date": "2026-09-04"},\n'
               ' {"title": "unicycle fest", "date": "2026-09-05"},\n'
               ' {"title": "cut off mid-w')
        out = llm.parse_json_array(cut)
        assert [e["title"] for e in out] == [
            "grand street summer restaurant week", "unicycle fest"]

    def test_a_truncation_inside_the_first_item_is_still_an_error(self):
        with pytest.raises(llm.ProviderError) as caught:
            llm.parse_json_array('[\n  {"title": "only a frag')
        assert "cut off" in str(caught.value)

    def test_a_string_containing_a_bracket_does_not_confuse_it(self):
        """Depth tracking has to know it is inside a string, or a title like
        "Session [Live]" closes the array early."""
        cut = ('[{"title": "Session [Live]", "date": "2026-09-04"}, '
               '{"title": "another"')
        out = llm.parse_json_array(cut)
        assert [e["title"] for e in out] == ["Session [Live]"]

    def test_an_escaped_quote_does_not_confuse_it(self):
        cut = '[{"title": "the \\"big\\" one", "date": "2026-09-04"}, {"title": "cut'
        out = llm.parse_json_array(cut)
        assert out[0]["title"] == 'the "big" one'

    def test_nested_objects_are_counted_correctly(self):
        cut = ('[{"title": "a", "meta": {"src": "skint", "tags": ["x"]}}, '
               '{"title": "b", "meta": {"src')
        out = llm.parse_json_array(cut)
        assert [e["title"] for e in out] == ["a"]

    def test_a_complete_array_is_untouched(self):
        out = llm.parse_json_array('[{"title": "a"}, {"title": "b"}]')
        assert len(out) == 2

    def test_an_empty_response_says_so(self):
        """Its own failure with its own fix — change provider, not budget."""
        for empty in ("", "   ", "```json\n```"):
            with pytest.raises(llm.ProviderError) as caught:
                llm.parse_json_array(empty)
            assert "empty" in str(caught.value)

    def test_prose_with_no_array_still_says_so(self):
        with pytest.raises(llm.ProviderError) as caught:
            llm.parse_json_array("I'm sorry, I can't help with that.")
        assert "did not contain" in str(caught.value)

    def test_a_fenced_array_still_parses(self):
        out = llm.parse_json_array('```json\n[{"title": "a"}]\n```')
        assert out == [{"title": "a"}]

    def test_a_preamble_before_the_array_still_parses(self):
        out = llm.parse_json_array('Here are the events:\n[{"title": "a"}]')
        assert out == [{"title": "a"}]


class TestNvidiaNim:
    """A seventh provider, added because a daily cap can take one out for a
    whole day and six is thinner than it sounds."""

    def test_it_is_a_free_provider_with_a_key_of_its_own(self):
        assert "nvidia" in llm.FREE_PROVIDERS
        config = llm.LLMConfig.from_env({"NVIDIA_API_KEY": "nvapi-xxx"})
        assert config.key_for("nvidia") == "nvapi-xxx"
        assert config.configured_providers() == ("nvidia",)

    def test_it_is_absent_until_a_key_is_set(self):
        """Adding a provider must not put a failing rung on the ladder for
        everyone who has not signed up for it."""
        assert "nvidia" not in llm.LLMConfig.from_env({"GROQ_API_KEY": "k"}).configured_providers()

    def test_it_talks_to_the_documented_endpoint(self, capture):
        calls = capture(openai_shape('["ok"]'))

        out = llm.call_nvidia("hello", 100, llm.LLMConfig(nvidia_api_key="nvapi-xxx"))

        assert out == ["ok"]
        assert calls[0]["url"] == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert calls[0]["headers"]["Authorization"] == "Bearer nvapi-xxx"
        assert calls[0]["json"]["model"] == llm.NVIDIA_MODEL

    def test_an_expired_key_is_a_401_the_ladder_steps_past(self, capture):
        """NVIDIA keys expire after six months, which no other key here does.
        The failover has to treat that as one provider being unavailable, not
        as the call failing — and `check-llm-keys.sh` is what says out loud
        that it happened."""
        capture({"error": {"message": "invalid api key"}}, status_code=401)

        with pytest.raises(llm.ProviderError) as caught:
            llm.call_nvidia("hello", 100, llm.LLMConfig(nvidia_api_key="nvapi-expired"))
        assert caught.value.status == 401

    def test_its_default_shares_openrouters_family_and_is_counted_so(self, monkeypatch):
        """Families exist so `next_unused_provider` can prefer a genuine second
        opinion. Since Dec 6 the default is Nemotron 3 Ultra, the one NVIDIA
        model that answered a research-sized prompt in time, which is the same
        family as OpenRouter's free rung: so the two are not each other's check."""
        for name in ("NVIDIA_MODEL", "OPENROUTER_MODEL"):
            monkeypatch.delenv(name, raising=False)
        reloaded = importlib.reload(llm)
        try:
            assert reloaded._family_of("nvidia") == "nemotron"
            assert reloaded.is_independent_check("openrouter", "nvidia") is False
        finally:
            importlib.reload(llm)

    def test_the_deployed_overrides_are_read_from_the_ids_they_run(self, monkeypatch):
        """AI review Nov 19 #5: the server's NVIDIA rung runs Mistral Large 4
        and its Mistral rung DeepSeek V4.1 Flash, while a hand table said glm
        and mistral. The family is the running id's, override included."""
        monkeypatch.setenv("NVIDIA_MODEL", "mistralai/mistral-large-4-1t-a52b")
        monkeypatch.setenv("MISTRAL_MODEL", "deepseek-v4-1-flash-1017")
        reloaded = importlib.reload(llm)
        try:
            assert reloaded._family_of("nvidia") == "mistral"
            assert reloaded._family_of("mistral") == "deepseek"
            assert reloaded.families()["nvidia"] == "mistral"
            assert reloaded.MODEL_FAMILY["nvidia"] == "mistral"
            # NVIDIA's Mistral Large is an independent check on Groq, not on a
            # rung that also runs a Mistral model.
            assert reloaded.is_independent_check("groq", "nvidia") is True
            # Mistral's DeepSeek gets the reasoning headroom.
            assert reloaded.budget_for("mistral", 100) == 100 + reloaded.REASONING_HEADROOM
        finally:
            monkeypatch.delenv("NVIDIA_MODEL")
            monkeypatch.delenv("MISTRAL_MODEL")
            importlib.reload(llm)

    def test_there_is_no_hand_labeled_family_table(self):
        """The table was what went stale; every family is derived now."""
        import pathlib

        source = (pathlib.Path(__file__).resolve().parents[1] / "core" / "llm.py").read_text(encoding="utf-8")
        assert '"nvidia": "glm"' not in source
        assert llm.MODEL_FAMILY == llm.families()

    def test_it_is_reachable_through_the_dispatch_table(self):
        """`call_model` falls back to Groq for an unknown name, so a provider
        missing from the table does not error — it silently calls something
        else and reports that provider's name."""
        assert llm._DISPATCH["nvidia"] is llm.call_nvidia

    def test_every_free_provider_is_wired_all_the_way_through(self):
        """The tables that have to agree, checked as a set rather than one by
        one — this is the assertion that catches the *next* provider someone
        adds to FREE_PROVIDERS and nowhere else."""
        for provider in llm.FREE_PROVIDERS:
            assert provider in llm._DISPATCH, provider
            assert provider in llm.MODEL_FAMILY, provider
            assert provider in llm._LABELS, provider
            assert llm.LLMConfig.from_env({}).key_for(provider) == ""


class TestKeepingPromptsAwayFromATrainingTier:
    """Some free tiers are paid for with permission to train on what you send.

    That is a fair trade for a restaurant shortlist and not one for an
    employment history, and the two go through the same module — so the choice
    has to be made per call rather than per deployment.
    """

    def test_the_set_is_a_subset_of_the_providers_it_names(self):
        assert llm.TRAINS_ON_INPUT
        assert llm.TRAINS_ON_INPUT <= set(llm.FREE_PROVIDERS)

    def test_an_excluded_provider_is_never_called(self, capture):
        calls = capture(openai_shape('["ok"]'))
        config = llm.LLMConfig(
            groq_api_key="g", opencode_api_key="o",
        )

        for _ in range(30):
            provider, _out = llm.call_free_provider(
                "p", 10, config, exclude=llm.TRAINS_ON_INPUT)
            assert provider not in llm.TRAINS_ON_INPUT
        assert not any("opencode.ai" in c["url"] for c in calls)

    def test_excluding_everything_says_so_rather_than_hanging(self):
        # Through the module rather than the name imported at the top of this
        # file: `TestModelIdsAreSettings` reloads `llm`, which rebinds every
        # class in it, and a `pytest.raises` on the pre-reload class catches
        # nothing while looking correct.
        with pytest.raises(llm.ProviderError):
            llm.call_free_provider("p", 10, llm.LLMConfig(), exclude=llm.FREE_PROVIDERS)

    def test_a_provider_not_asked_is_not_reported_as_a_failure(self):
        """A provider deliberately skipped did not fail. Listing it as one
        turns a working call into a failure report that reads like an outage."""
        with pytest.raises(llm.ProviderError) as caught:
            llm.call_free_provider("p", 10, llm.LLMConfig(), exclude=("opencode",))
        assert "opencode" not in str(caught.value)

    def test_it_is_off_by_default_so_the_other_sections_keep_the_capacity(self):
        """dining, kitchen and city send nothing personal. Dropping a free
        provider for all four to protect one would be paying the cost
        everywhere to get the benefit once."""
        assert "opencode" in llm._shuffled(llm.FREE_PROVIDERS)
        assert llm.LLMConfig(opencode_api_key="o").configured_providers() == ("opencode",)


class TestOpenCodeZen:
    """The only free route to a Muse model anywhere: Meta's own API is
    $1.25/$4.25 and no Muse slug on OpenRouter carries a `:free` variant."""

    def test_it_reads_its_own_environment_variable(self):
        config = llm.LLMConfig.from_env({"OPENCODE_ZEN_API_KEY": "zen-xxx"})
        assert config.key_for("opencode") == "zen-xxx"

    def test_it_talks_to_the_documented_endpoint(self, capture):
        calls = capture(openai_shape('["ok"]'))

        out = llm.call_opencode("hello", 100, llm.LLMConfig(opencode_api_key="zen-xxx"))

        assert out == ["ok"]
        # The chat-completions base_url OpenCode's own catalog names for its
        # free models (opencode.ai/zen/v1/models, 2026-11-14).
        assert calls[0]["url"] == "https://opencode.ai/inference/openai/v1/chat/completions"
        assert calls[0]["headers"]["Authorization"] == "Bearer zen-xxx"
        assert calls[0]["json"]["model"] == llm.OPENCODE_MODEL

    def test_its_default_is_a_free_model_and_it_is_named_as_training(self):
        """The Contributor id is gone from the catalog (#32). Its free models
        are `-free` ids, offered on trial terms, so it stays in the set a
        careful caller excludes."""
        assert llm.OPENCODE_MODEL.endswith("-free")
        assert "opencode" in llm.TRAINS_ON_INPUT


class TestPerFeatureProfiles:
    """Two features share this ladder and want different things from it.

    career sends a person's employment history a handful of times a week:
    discretion matters, throughput does not. city's roundup calls once per
    source and can spend a fifty-a-day *request* cap in an afternoon, but
    nothing it sends is personal.

    Two knobs, because two things actually differ. A third would be a policy
    engine for a house with two rooms in it.
    """

    def test_career_will_not_send_to_a_training_tier(self):
        assert llm.PROFILES["career"].exclude == llm.TRAINS_ON_INPUT

    def test_city_defers_the_request_capped_ones_rather_than_refusing_them(self):
        """Last, not never. A rung that is a poor first choice is still better
        than failing."""
        assert llm.PROFILES["city"].last == llm.REQUEST_CAPPED
        assert llm.PROFILES["city"].exclude == frozenset()

    def test_a_deferred_provider_is_still_reached_when_the_others_are_gone(self, capture):
        calls = capture(openai_shape('["ok"]'))
        only_deferred = llm.LLMConfig(cerebras_api_key="c")

        provider, _out = llm.call_free_provider("p", 10, only_deferred, feature="city")

        assert provider == "cerebras"
        assert calls

    def test_load_still_spreads_inside_a_tier(self):
        """The shuffle exists so four features do not all hammer the same
        provider first. A profile must not quietly turn it into a ranking."""
        firsts = set()
        for _ in range(200):
            profile = llm.PROFILES["city"]
            usable = [p for p in llm.FREE_PROVIDERS if p not in profile.exclude]
            order = (llm._shuffled([p for p in usable if p not in profile.last])
                     + llm._shuffled([p for p in usable if p in profile.last]))
            firsts.add(order[0])
        assert len(firsts) > 3
        assert not (firsts & llm.REQUEST_CAPPED)

    def test_an_unregistered_feature_gets_everything(self):
        """A feature with no opinion should not be punished for not having
        registered one."""
        assert llm.PROFILES.get("kitchen", llm.DEFAULT_PROFILE) is llm.DEFAULT_PROFILE
        assert llm.DEFAULT_PROFILE.exclude == frozenset()
        assert llm.DEFAULT_PROFILE.last == frozenset()

    def test_an_explicit_exclude_still_applies_on_top_of_a_profile(self):
        with pytest.raises(llm.ProviderError) as caught:
            llm.call_free_provider(
                "p", 10, llm.LLMConfig(), feature="city", exclude=llm.FREE_PROVIDERS)
        assert "groq" not in str(caught.value)

    def test_every_profile_names_providers_that_exist(self):
        """A typo in a profile is silent: it excludes nothing and defers
        nothing, and the feature quietly gets the default."""
        for name, profile in llm.PROFILES.items():
            assert profile.exclude <= set(llm._DISPATCH), name
            assert profile.last <= set(llm._DISPATCH), name
            assert not (profile.exclude & profile.last), name


class TestOllamaCloud:
    def test_it_reads_its_own_environment_variable(self):
        config = llm.LLMConfig.from_env({"OLLAMA_API_KEY": "oll-xxx"})
        assert config.key_for("ollama") == "oll-xxx"

    def test_it_talks_to_the_openai_compatible_path_not_the_native_one(self, capture):
        """`ollama.com/v1`, not `ollama.com/api/v1`. The native API lives under
        /api and speaks a different shape; the two are one segment apart."""
        calls = capture(openai_shape('["ok"]'))

        out = llm.call_ollama("hello", 100, llm.LLMConfig(ollama_api_key="oll-xxx"))

        assert out == ["ok"]
        assert calls[0]["url"] == "https://ollama.com/v1/chat/completions"
        assert calls[0]["headers"]["Authorization"] == "Bearer oll-xxx"

    def test_career_is_allowed_to_use_it(self):
        """The only provider added this round whose terms say prompts are
        neither logged nor trained on."""
        assert "ollama" not in llm.PROFILES["career"].exclude


class TestAModelFamilyFollowsTheModel:
    """Model ids are settings — the point is repointing a provider from .env
    when a vendor retires something. The moment you do, a hand-labeled family
    is a lie, and `next_unused_provider` uses families to prefer a genuine
    second opinion. A stale label quietly turns a cross-check into the same
    model twice, which is what the table was added to prevent."""

    def test_it_reads_the_family_out_of_the_model_id(self, monkeypatch):
        monkeypatch.setenv("OLLAMA_MODEL", "qwen3:235b")
        reloaded = importlib.reload(llm)
        try:
            assert reloaded._family_of("ollama") == "qwen"
            assert reloaded.is_independent_check("groq", "ollama") is True
        finally:
            monkeypatch.delenv("OLLAMA_MODEL")
            importlib.reload(llm)

    def test_the_default_collides_honestly(self):
        """Ollama's own example model is one this ladder already runs. Saying
        so is better than a guessed distinct default that may not exist."""
        assert llm._family_of("ollama") == llm._family_of("groq")
        assert llm.is_independent_check("groq", "ollama") is False

    def test_groq_and_cerebras_are_still_the_same_opinion(self):
        assert llm.is_independent_check("groq", "cerebras") is False

    def test_an_unrecognized_model_is_its_providers_own_family(self, monkeypatch):
        """An unknown model is still that provider's own opinion. Calling it
        "unknown" would make every unknown look like every other, and two
        providers would stop being a cross-check. (It used to fall back to a
        hand label naming the provider's default, which made an unknown
        Ollama model look like Groq's gpt-oss.)"""
        monkeypatch.setenv("OLLAMA_MODEL", "something-nobody-has-heard-of")
        reloaded = importlib.reload(llm)
        try:
            assert reloaded._family_of("ollama") == "ollama"
            assert reloaded.is_independent_check("groq", "ollama") is True
        finally:
            monkeypatch.delenv("OLLAMA_MODEL")
            importlib.reload(llm)

    def test_the_families_on_offer_are_all_recognized(self):
        """Every model family that turned up in the two catalogs the
        list-models script reads. Without a marker each falls back to the
        hand-labeled table, which names whatever that provider *used* to run —
        so picking a GLM on Ollama would read as a collision with Groq's
        gpt-oss and quietly cost a cross-check."""
        import os

        seen = {
            "glm-5.3": "glm", "kimi-k3": "kimi", "minimax-m3": "minimax",
            "deepseek-v4-pro:0813": "deepseek", "gemma4:31b": "gemma",
            "qwen3.5:397b": "qwen", "nemotron-3-ultra": "nemotron",
            "gpt-oss:120b": "gpt-oss-120b", "mistral-large-3:675b": "mistral",
            "inclusionai/ling-3.0-flash-fin:free": "ling",
            "liquid/lfm-2.5-2.6b:free": "lfm",
            "cohere/north-mini-code:free": "command",
        }
        for model, family in seen.items():
            os.environ["OLLAMA_MODEL"] = model
            try:
                reloaded = importlib.reload(llm)
                assert reloaded._family_of("ollama") == family, model
            finally:
                del os.environ["OLLAMA_MODEL"]
        importlib.reload(llm)

    def test_a_cross_check_still_finds_a_different_family(self):
        picked = llm.next_unused_provider(["groq"])
        assert llm.is_independent_check("groq", picked) is True


class TestWhoTrainsOnWhatYouSend:
    """Read from each provider's own terms, September 2026.

    This set had only OpenCode in it for a week, which made career's policy
    incoherent: it refused one provider over exactly the trade it was making
    with two others on every call. Nothing failed — that is the point. A
    privacy boundary that is wrong does not produce an error, it produces a
    quiet stream of your employment history into somebody's training set.
    """

    def test_the_three_that_train_by_default(self):
        assert llm.TRAINS_ON_INPUT >= {"opencode", "gemini", "mistral"}

    def test_career_refuses_all_of_them(self):
        assert llm.PROFILES["career"].exclude == llm.TRAINS_ON_INPUT

    def test_career_still_has_somewhere_to_go(self):
        """A boundary that leaves nothing on the other side of it is an
        outage, not a policy."""
        left = [p for p in llm.FREE_PROVIDERS if p not in llm.PROFILES["career"].exclude]
        assert len(left) >= 4

    def test_an_operator_can_declare_an_opt_out_they_actually_made(self, monkeypatch):
        """Mistral's opt-out lives in their console and nothing in an API
        response reports it, so this is a declaration rather than a detection."""
        monkeypatch.setenv("LLM_TRAINING_OPTED_OUT", "mistral")
        reloaded = importlib.reload(llm)
        try:
            assert "mistral" not in reloaded.TRAINS_ON_INPUT
            assert "mistral" not in reloaded.PROFILES["career"].exclude
            assert {"opencode", "gemini"} <= reloaded.TRAINS_ON_INPUT
        finally:
            monkeypatch.delenv("LLM_TRAINING_OPTED_OUT")
            importlib.reload(llm)

    def test_declaring_an_opt_out_that_does_not_exist_does_nothing(self, monkeypatch):
        """Google's free tier has no switch. Accepting the claim would let a
        line in .env wish a guarantee into being."""
        monkeypatch.setenv("LLM_TRAINING_OPTED_OUT", "gemini,opencode")
        reloaded = importlib.reload(llm)
        try:
            assert {"gemini", "opencode"} <= reloaded.TRAINS_ON_INPUT
        finally:
            monkeypatch.delenv("LLM_TRAINING_OPTED_OUT")
            importlib.reload(llm)

    def test_junk_in_the_variable_is_ignored_rather_than_crashing(self, monkeypatch):
        monkeypatch.setenv("LLM_TRAINING_OPTED_OUT", " , ,MISTRAL , nonsense,")
        reloaded = importlib.reload(llm)
        try:
            assert "mistral" not in reloaded.TRAINS_ON_INPUT
        finally:
            monkeypatch.delenv("LLM_TRAINING_OPTED_OUT")
            importlib.reload(llm)


class TestATrialIsNotAFreeTier:
    """Cerebras replaced its open free tier with a $5 one-time trial on
    21 July 2026 — verified payment method required, credits expiring thirty
    days after they are granted. Every list still describes the old 1M
    tokens/day, including one that marks its entries as tested."""

    def test_cerebras_is_marked_as_a_trial(self):
        assert "cerebras" in llm.TRIAL_ONLY

    def test_a_trial_provider_is_tried_last_by_every_caller(self):
        """Not only by a profile that asked. A spent trial costs a round trip
        to discover, and every caller pays it."""
        for feature in ("career", "city", "kitchen", ""):
            profile = llm.PROFILES.get(feature, llm.DEFAULT_PROFILE)
            usable = [p for p in llm.FREE_PROVIDERS if p not in profile.exclude]
            deferred = set(profile.last) | llm.TRIAL_ONLY
            order = (llm._shuffled([p for p in usable if p not in deferred])
                     + llm._shuffled([p for p in usable if p in deferred]))
            assert order.index("cerebras") >= len(order) - len(deferred), feature

    def test_it_is_still_reached_when_nothing_else_is_configured(self, capture):
        """Last, not removed. A trial with credit left is a working rung."""
        calls = capture(openai_shape('["ok"]'))
        provider, _out = llm.call_free_provider(
            "p", 10, llm.LLMConfig(cerebras_api_key="c"))
        assert provider == "cerebras"
        assert calls


class TestADailyRequestCapCanBeLifted:
    """Fifty requests a day is a property of an *unfunded* OpenRouter account,
    not of OpenRouter. A deposit — which is not spent, stays yours, and is
    withdrawable — makes it a thousand, and city's roundup is the caller that
    can tell the difference."""

    def test_it_is_deferred_by_default(self):
        assert "openrouter" in llm.REQUEST_CAPPED
        assert llm.PROFILES["city"].last == llm.REQUEST_CAPPED

    def test_declaring_the_deposit_stops_city_deferring_it(self, monkeypatch):
        monkeypatch.setenv("LLM_REQUEST_CAPS_LIFTED", "openrouter")
        reloaded = importlib.reload(llm)
        try:
            assert reloaded.REQUEST_CAPPED == frozenset()
            assert reloaded.PROFILES["city"].last == frozenset()
            # A trial is a different thing and stays last regardless.
            assert "cerebras" in reloaded.TRIAL_ONLY
        finally:
            monkeypatch.delenv("LLM_REQUEST_CAPS_LIFTED")
            importlib.reload(llm)

    def test_naming_a_provider_that_was_never_capped_does_nothing(self, monkeypatch):
        monkeypatch.setenv("LLM_REQUEST_CAPS_LIFTED", "groq,nonsense")
        reloaded = importlib.reload(llm)
        try:
            assert reloaded.REQUEST_CAPPED == frozenset({"openrouter"})
        finally:
            monkeypatch.delenv("LLM_REQUEST_CAPS_LIFTED")
            importlib.reload(llm)


class TestA429CarriesWhatTheProviderSaid:
    """A 429 body is four words. The headers say which limit, how many are
    left and when it resets — and every theory about one provider's 429 this
    week was wrong while that answer sat in a header nobody read."""

    def test_rate_limit_headers_reach_the_caller(self, capture):
        capture({"message": "Rate limit exceeded"}, status_code=429,
                response_headers={"x-ratelimit-limit-req-minute": "1",
                                  "x-ratelimit-remaining-req-minute": "0",
                                  "retry-after": "60",
                                  "content-type": "application/json"})

        with pytest.raises(llm.ProviderError) as caught:
            llm.call_groq("p", 10, llm.LLMConfig(groq_api_key="k"))

        assert caught.value.status == 429
        assert caught.value.headers["retry-after"] == "60"
        assert caught.value.headers["x-ratelimit-remaining-req-minute"] == "0"

    def test_a_response_without_headers_does_not_break_the_error_path(self, monkeypatch):
        """Headers are context on a failure, not part of it. A transport that
        returns a bare object must still produce a ProviderError."""
        class Bare:
            status_code = 429

            def json(self):
                return {"message": "Rate limit exceeded"}

        monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: Bare())

        with pytest.raises(llm.ProviderError) as caught:
            llm.call_groq("p", 10, llm.LLMConfig(groq_api_key="k"))
        assert caught.value.status == 429
        assert caught.value.headers == {}


class TestAReasoningModelIsGivenRoomToThink:
    """Two rungs of this ladder run reasoning models now, which happened by
    changing a model id in .env and nothing else — precisely the kind of change
    that is supposed to be free. Three things broke quietly.
    """

    def test_a_trace_containing_brackets_no_longer_hides_the_answer(self):
        """`parse_json_array` finds the FIRST `[` and the LAST `]`. A model
        that thinks "I see [red door] and [blue chair]" made the parser start
        inside its own working and never reach the array after it — a perfectly
        good response reported as unparseable."""
        assert llm.parse_json_array(
            '<think>I see [red door] and [blue chair]</think>\n["red","blue"]'
        ) == ["red", "blue"]

    @pytest.mark.parametrize("tag", ["think", "thinking", "reasoning", "THINK"])
    def test_every_spelling_of_the_tag(self, tag):
        text = "<{0}>working [here]</{0}>[\"ok\"]".format(tag)
        assert llm.parse_json_array(text) == ["ok"]

    def test_a_trace_that_was_cut_off_reads_as_empty_not_as_malformed(self):
        """An unclosed tag means the model ran out mid-thought and never
        reached an answer. "Empty response" says raise the budget; "not valid
        JSON" sends you to look at the shape of a reply that has none."""
        with pytest.raises(llm.ProviderError, match="empty"):
            llm.parse_json_array("<think>Let me consider [this] carefully")

    def test_the_budget_is_widened_for_a_model_that_thinks(self):
        """A caller's max_tokens is a statement about the *answer*. It cannot
        also account for six hundred tokens of reasoning by a provider the
        failover picked at random."""
        assert llm.budget_for("groq", 900) == 900
        assert llm.budget_for("nvidia", 900) == 900 + llm.REASONING_HEADROOM

    def test_the_timeout_is_widened_too(self):
        assert llm.timeout_for("groq") == llm.REQUEST_TIMEOUT
        assert llm.timeout_for("nvidia") == llm.REASONING_TIMEOUT

    def test_both_follow_the_model_id_rather_than_the_provider(self, monkeypatch):
        """Set NVIDIA_MODEL to something that does not reason and the headroom
        goes away, because it is a fact about the model, not the vendor."""
        monkeypatch.setenv("NVIDIA_MODEL", "meta/llama-3.3-70b-instruct")
        reloaded = importlib.reload(llm)
        try:
            assert reloaded.budget_for("nvidia", 900) == 900
            assert reloaded.timeout_for("nvidia") == reloaded.REQUEST_TIMEOUT
        finally:
            monkeypatch.delenv("NVIDIA_MODEL")
            importlib.reload(llm)

    def test_call_model_applies_it_so_no_caller_has_to(self, monkeypatch):
        seen = {}
        monkeypatch.setattr(
            llm, "_DISPATCH",
            dict(llm._DISPATCH, nvidia=lambda p, mt, c: seen.update(max_tokens=mt) or []))

        llm.call_model("p", 900, "nvidia", llm.LLMConfig(nvidia_api_key="k"))
        assert seen["max_tokens"] == 900 + llm.REASONING_HEADROOM


class TestACallersDeadline:
    """A caller that will stop listening at T must not be handed a ladder longer
    than T.

    `FAILOVER_DEADLINE` is 75 seconds because Cloudflare abandons a request at
    100 — the right ceiling for a whole HTTP request, and the wrong one inside a
    caller that has already promised to give up sooner. city kills any event
    source at `SOURCE_TIMEOUT_SECONDS`, 45 by default, so a 75-second ladder
    inside a 45-second cage could not finish *by construction*: the source was
    killed mid-failover and reported as dead.

    Seen on the real deployment. A reasoning model spent the whole budget
    thinking, eight providers were still untried, and the only evidence was
    `[the skint] gave up after 45s`. Nothing was broken except the arithmetic.
    """

    def test_a_slow_model_gets_a_turn_inside_the_callers_time(self, monkeypatch):
        """A 75 s model was never started on a 35 or 60 s budget, so with the
        quick ones down a search failed with working providers unasked (review,
        Dec 24). It is asked last, and stopped in time."""
        clock = {"now": 0.0}
        waited = []

        def hangs(prompt, max_tokens, provider, cfg):
            allowed = llm.timeout_for(provider)
            waited.append((provider, allowed))
            clock["now"] += allowed
            raise llm.ProviderError("The read operation timed out")

        monkeypatch.setattr(llm, "call_model", hangs)
        monkeypatch.setattr(llm.time, "monotonic", lambda: clock["now"])
        monkeypatch.setattr(llm, "_family_of", lambda p: "llama" if p == "groq" else "qwen")
        config = llm.LLMConfig(groq_api_key="k", nvidia_api_key="k", mistral_api_key="k")
        with pytest.raises(llm.ProviderError):
            call_free_provider("p", 100, config, deadline=35.0)
        assert waited[0] == ("groq", llm.RUNG_FLOOR_SECONDS)
        assert len(waited) == 2 and clock["now"] <= 35.0

    def test_gemini_keeps_to_its_share(self, monkeypatch):
        seen = {}

        class R:
            status_code = 200

            def json(self):
                return {"candidates": [{"content": {"parts": [{"text": "[1]"}]}}]}

        monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: seen.update(k) or R())
        token = llm._RUNG_CAP.set(12.0)
        try:
            llm.call_gemini("p", 100, llm.LLMConfig(gemini_api_key="k"))
        finally:
            llm._RUNG_CAP.reset(token)
        assert seen["timeout"] == 12.0

    def test_a_rung_with_no_time_left_spends_no_budget(self, config, monkeypatch):
        """Neon review Nov 22 #27: the shared hourly budget is charged only for
        a rung that is really asked."""
        charged = []
        monkeypatch.setattr(llm, "call_model", lambda prompt, max_tokens, provider, cfg: [{"ok": provider}])
        with pytest.raises(llm.ProviderError):
            call_free_provider("p", 100, config, deadline=9.0,
                               within_budget=lambda provider: charged.append(provider) or True)
        assert charged == []

    def test_the_quick_ones_go_first_on_a_short_deadline(self, config, monkeypatch):
        tried = []
        monkeypatch.setattr(llm, "call_model",
                            lambda prompt, max_tokens, provider, cfg: tried.append(provider) or [{"ok": provider}])
        monkeypatch.setattr(
            llm, "timeout_for",
            lambda provider: 75.0 if provider in ("nvidia", "openrouter") else 30.0)
        provider, _items = call_free_provider("p", 100, config, deadline=40.0)
        assert provider not in ("nvidia", "openrouter")
        assert tried == [provider]

    def test_no_deadline_leaves_the_old_behavior_exactly_as_it_was(
            self, config, monkeypatch):
        """The default ceiling is *equal* to `REASONING_TIMEOUT`, so applying the
        fit check to it made a reasoning provider unfittable the moment any time
        had elapsed — which is to say always. Two of this module's own tests
        caught that, and this one keeps it caught."""
        tried = []

        def fake(prompt, max_tokens, provider, cfg):
            tried.append(provider)
            return [{"ok": provider}]

        monkeypatch.setattr(llm, "call_model", fake)
        monkeypatch.setattr(llm, "timeout_for", lambda provider: llm.REASONING_TIMEOUT)

        provider, _items = call_free_provider("p", 100, config)
        assert tried == [provider], "the default budget must still try a provider"

    def test_the_default_ceiling_is_not_smaller_than_one_rung(self):
        """The boundary that bit. If these ever disagree the other way, a
        reasoning provider becomes unreachable by default."""
        assert llm.FAILOVER_DEADLINE >= llm.REASONING_TIMEOUT
        assert llm.REASONING_TIMEOUT >= llm.REQUEST_TIMEOUT

    def test_a_deadline_of_zero_tries_nothing_and_says_so(self, config, monkeypatch):
        def fake(prompt, max_tokens, provider, cfg):
            raise AssertionError("should not be called")

        monkeypatch.setattr(llm, "call_model", fake)
        with pytest.raises(llm.ProviderError):
            call_free_provider("p", 100, config, deadline=0.0)

    def test_the_error_names_the_budget_it_ran_out_of(self, config, monkeypatch):
        """"gave up" with no number is what made the real one undiagnosable."""
        monkeypatch.setattr(llm, "call_model", lambda *a: (_ for _ in ()).throw(AssertionError("no time")))
        with pytest.raises(llm.ProviderError) as excinfo:
            call_free_provider("p", 100, config, deadline=9.0)
        assert "9s" in str(excinfo.value)


class TestAnUnusableAnswerIsAFailure:
    """`[]` parses, so it counted as success, so the ladder stopped.

    Measured on city's live feed: the skint's "FRI-MON, 10/2-5: SKINT WEEKEND" is
    23,938 characters carrying 103 showtimes and 82 prices, and the search
    reported `0 events from 1 post(s)`. A roundup that dense cannot legitimately
    hold no events — one provider shrugged and eight went untried, because "found
    nothing" and "did not do the job" are the same value here and the caller
    cannot tell them apart either.

    `accept` is consulted only when a caller supplies it, because only the caller
    knows whether empty is plausible. For a listings roundup it is not; for
    dining's cross-checks and kitchen's audits it very much is.
    """

    def test_an_empty_answer_moves_on_to_the_next_provider(self, config, monkeypatch):
        tried = []

        def fake(prompt, max_tokens, provider, cfg):
            tried.append(provider)
            return [] if len(tried) < 3 else [{"title": "A real event"}]

        monkeypatch.setattr(llm, "call_model", fake)
        _provider, items = call_free_provider("p", 100, config, accept=bool)
        assert items == [{"title": "A real event"}]
        assert len(tried) == 3, tried

    def test_without_accept_an_empty_answer_is_still_a_result(self, config, monkeypatch):
        """Unchanged for every other caller in the estate."""
        tried = []

        def fake(prompt, max_tokens, provider, cfg):
            tried.append(provider)
            return []

        monkeypatch.setattr(llm, "call_model", fake)
        _provider, items = call_free_provider("p", 100, config)
        assert items == []
        assert len(tried) == 1

    def test_every_provider_shrugging_is_reported_as_a_failure(self, config, monkeypatch):
        monkeypatch.setattr(
            llm, "call_model", lambda prompt, max_tokens, provider, cfg: [])
        with pytest.raises(llm.ProviderError) as excinfo:
            call_free_provider("p", 100, config, accept=bool)
        assert "nothing usable" in str(excinfo.value)

    def test_a_rejected_answer_does_not_stop_a_later_good_one_being_returned(
            self, config, monkeypatch):
        """The distinction that matters: rejecting is `continue`, not `break`."""
        def fake(prompt, max_tokens, provider, cfg):
            return [] if provider != llm.FREE_PROVIDERS[-1] else [{"ok": True}]

        monkeypatch.setattr(llm, "call_model", fake)
        provider, items = call_free_provider("p", 100, every_key(), accept=bool)
        assert items == [{"ok": True}]
        assert provider == llm.FREE_PROVIDERS[-1]

    def test_accept_can_reject_on_shape_not_just_emptiness(self, config, monkeypatch):
        """It is a predicate, not an emptiness check — a caller that needs dicts
        can say so."""
        def fake(prompt, max_tokens, provider, cfg):
            return ["a bare string"]

        monkeypatch.setattr(llm, "call_model", fake)
        with pytest.raises(llm.ProviderError):
            call_free_provider(
                "p", 100, config,
                accept=lambda items: all(isinstance(i, dict) for i in items) and bool(items))


class TestEveryCallIsLogged:
    """docs/specs/ai.md: every call appears in ai_log with its latency and
    outcome. call_personal and the vision call write it themselves, so a
    feature cannot forget."""

    @pytest.fixture(autouse=True)
    def _records(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))

    def test_a_personal_call_and_a_failed_one(self, monkeypatch):
        from core import ai_log
        cfg = llm.LLMConfig(anthropic_api_key="k")
        monkeypatch.setattr(llm, "call_claude", lambda *a, **k: [{"ok": True}])
        llm.call_personal("p", 10, cfg, feature="gist")

        def down(*a, **k):
            raise ProviderError("overloaded", 529)

        monkeypatch.setattr(llm, "call_claude", down)
        with pytest.raises(ProviderError):
            llm.call_personal("p", 10, cfg, feature="career")
        got = {(r["feature"], r["model"], r["outcome"]) for r in ai_log.recent()}
        assert got == {("gist", llm.PERSONAL_MODEL, "ok"), ("career", llm.PERSONAL_MODEL, "error")}


class TestTheDefaultsAreInTheVendorsCatalogs:
    """#32: three defaults had drifted out of their providers' catalogs.

    Each set below is what that vendor's own model list returned on
    2026-11-14 (read-only GETs; the Mistral and NVIDIA lists with the
    server's keys). `core/model_check.py` asks the live catalogs every night;
    this pins what was true when the defaults were chosen."""

    NVIDIA_2026_11_14 = {"z-ai/glm-5.3-flash", "mistralai/mistral-large-4-1t-a52b",
                         "deepseek-ai/deepseek-v4.1-flash", "moonshotai/kimi-k2.6"}
    OPENCODE_FREE_2026_11_14 = {"minimax-m3.1-flash-free", "glm-5.3-flash-free",
                                "deepseek-v4.1-flash-free", "mimo-v2.6-flash-free",
                                "nemotron-3.5-lightning-free"}
    MISTRAL_2026_11_14 = {"mistral-medium-latest", "deepseek-v4-1-flash-1017",
                          "mistral-large-latest"}
    # Dec 6, read with the server's keys the same way. Medium 3.5 is still
    # listed but deprecated (Oct 31) and retires Apr 30, 2027.
    NVIDIA_2026_12_06 = {"nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3.5-lightning-30b-a3b",
                         "z-ai/glm-5.3-flash", "mistralai/mistral-large-4-1t-a52b",
                         "minimaxai/minimax-m3.1-flash"}
    MISTRAL_2026_12_06 = {"mistral-small-latest", "mistral-large-latest", "deepseek-v4-1-flash-1017"}

    def _defaults(self, monkeypatch):
        for name in ("NVIDIA_MODEL", "OPENCODE_MODEL", "MISTRAL_MODEL"):
            monkeypatch.delenv(name, raising=False)
        return importlib.reload(llm)

    def test_nvidia(self, monkeypatch):
        try:
            assert self._defaults(monkeypatch).NVIDIA_MODEL in self.NVIDIA_2026_12_06
        finally:
            importlib.reload(llm)

    def test_opencode(self, monkeypatch):
        try:
            assert self._defaults(monkeypatch).OPENCODE_MODEL in self.OPENCODE_FREE_2026_11_14
        finally:
            importlib.reload(llm)

    def test_mistral_default_and_the_live_override_are_both_listed(self, monkeypatch):
        """The review called the live `deepseek-v4-1-flash-1017` unlisted: it is
        not on Mistral's docs page, but Mistral's /v1/models lists it."""
        try:
            assert self._defaults(monkeypatch).MISTRAL_MODEL in self.MISTRAL_2026_12_06
            assert self._defaults(monkeypatch).MISTRAL_MODEL != "mistral-medium-latest"   # deprecated
        finally:
            importlib.reload(llm)

    def test_the_opencode_default_is_deepseek_free_and_reasons(self):
        """MiniMax M3.1 Flash Free was deprecated on Nov 17 and left Zen's
        catalog; DeepSeek V4.1 Flash Free is listed at $0 (AI review Nov 19)."""
        assert llm.OPENCODE_MODEL == "deepseek-v4.1-flash-free"
        assert llm._family_of("opencode") == "deepseek"
        assert "deepseek" in llm.REASONING_FAMILIES


class TestEveryProviderCallIsLoggedWithTokens:
    """#32: the free ladder that dining, city and kitchen use logged nothing,
    and no row ever carried a token count. Every call now goes through one
    logger, with the tokens the provider reported."""

    @pytest.fixture(autouse=True)
    def _records(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))

    def _rows(self):
        from core import ai_log

        return ai_log.recent(50)

    def test_a_ladder_rung_is_one_row_with_its_tokens(self, capture, config, monkeypatch):
        monkeypatch.setattr(llm, "_shuffled", lambda items: list(items))
        payload = openai_shape('["ok"]')
        payload["usage"] = {"prompt_tokens": 120, "completion_tokens": 30,
                            "prompt_tokens_details": {"cached_tokens": 100}}
        capture(payload)
        provider, _ = llm.call_free_provider("p", 100, config, feature="city")
        rows = self._rows()
        assert len(rows) == 1
        row = rows[0]
        assert row["feature"] == "city"
        assert row["model"] == "{}:{}".format(provider, llm.model_for(provider))
        assert (row["tokens_in"], row["tokens_out"], row["cached_tokens"]) == (120, 30, 100)
        assert row["outcome"] == "ok"

    def test_a_failed_rung_is_logged_too(self, monkeypatch, config):
        monkeypatch.setattr(llm, "_shuffled", lambda items: list(items))
        answers = iter([FakeResponse({"error": {"message": "rate limited"}}, 429),
                        FakeResponse(openai_shape('["ok"]'))])
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(answers))
        cfg = LLMConfig(groq_api_key="g", cerebras_api_key="c")
        llm.call_free_provider("p", 100, cfg)
        outcomes = sorted(r["outcome"] for r in self._rows())
        assert outcomes[0] == "error" and "ok" in outcomes
        assert {r["feature"] for r in self._rows()} == {"free-ladder"}

    def test_a_direct_claude_call_carries_anthropics_usage(self, capture, config):
        payload = claude_shape('["ok"]')
        payload["usage"] = {"input_tokens": 10, "output_tokens": 7,
                            "cache_read_input_tokens": 200, "cache_creation_input_tokens": 5}
        capture(payload)
        with llm.logged_as("kitchen-ideas"):
            call_model("p", 100, "claude", config)
        row = self._rows()[0]
        assert row["feature"] == "kitchen-ideas"
        assert row["model"] == "claude:" + llm.CLAUDE_MODEL
        assert (row["tokens_in"], row["tokens_out"], row["cached_tokens"]) == (215, 7, 200)

    def test_gemini_reports_thinking_as_output(self, capture, config):
        payload = gemini_shape('["ok"]')
        payload["usageMetadata"] = {"promptTokenCount": 50, "candidatesTokenCount": 9,
                                    "thoughtsTokenCount": 40}
        capture(payload)
        call_model("p", 100, "gemini", config)
        row = self._rows()[0]
        assert (row["tokens_in"], row["tokens_out"]) == (50, 49)

    def test_a_personal_call_records_its_tokens(self, capture):
        payload = claude_shape('[{"ok": true}]')
        payload["usage"] = {"input_tokens": 40, "output_tokens": 12}
        capture(payload)
        llm.call_personal("p", 10, LLMConfig(anthropic_api_key="k"), feature="gist")
        row = self._rows()[0]
        assert (row["feature"], row["tokens_in"], row["tokens_out"]) == ("gist", 40, 12)

    def test_a_provider_that_sends_no_usage_logs_zero_not_a_guess(self, capture, config):
        capture(openai_shape('["ok"]'))
        call_model("p", 100, "groq", config)
        assert self._rows()[0]["tokens_in"] == 0

    def test_embeddings_are_logged_without_their_text(self, capture):
        capture({"embeddings": [{"values": [0.1]}, {"values": [0.2]}]})
        with llm.logged_as("meaning"):
            llm.embed(["secret words", "more"], LLMConfig(gemini_api_key="g"))
        row = self._rows()[0]
        assert row["feature"] == "meaning" and row["model"] == llm.EMBED_MODEL
        from core import records

        conn = records.connect()
        try:
            prompts = [r[0] for r in conn.execute("SELECT prompt FROM ai_log")]
        finally:
            conn.close()
        assert prompts == ["2 text(s) to embed"]

    def test_a_vision_fallback_logs_each_model_asked(self, monkeypatch):
        answers = iter([FakeResponse({"error": {"message": "quota"}}, 429),
                        FakeResponse(gemini_shape('["menu"]'))])
        monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(answers))
        llm.call_gemini_vision("p", b"img", "image/png", 100, LLMConfig(gemini_api_key="g"),
                               feature="menu")
        assert sorted(r["outcome"] for r in self._rows()) == ["error", "ok"]

    def test_the_summary_adds_up_tokens(self, capture, config):
        from core import ai_log

        payload = openai_shape('["ok"]')
        payload["usage"] = {"prompt_tokens": 5, "completion_tokens": 2}
        capture(payload)
        with llm.logged_as("dining"):
            call_model("p", 100, "groq", config)
            call_model("p", 100, "groq", config)
        entry = ai_log.summary()[0]
        assert (entry["calls"], entry["tokens_in"], entry["tokens_out"]) == (2, 10, 4)


def test_the_kitchen_previews_the_families_the_server_reports():
    """web/src/sections/kitchen/providers.js used to keep its own copy of the
    family table, which said NVIDIA was GLM while the server ran Mistral
    Large 4 there (AI review Nov 19, #5). It now asks the server, so it holds
    no family values of its own."""
    import pathlib

    js = (pathlib.Path(__file__).resolve().parents[1] / "web" / "src" / "sections"
          / "kitchen" / "providers.js").read_text(encoding="utf-8")
    assert "PROVIDER_FAMILY = {" not in js
    assert "'glm'" not in js and "'gpt-oss-120b'" not in js


class TestOneSlowRungCannotSpendTheWholeLadder:
    """Dec 5-6 on the server: 27 of 31 failed research lookups were Cloudflare
    timing out first. `REASONING_TIMEOUT` equals `FAILOVER_DEADLINE`, so one
    reasoning rung that ran to its timeout spent the entire budget and the log
    said "7 provider(s) untried"."""

    def _reasoning_everywhere(self, monkeypatch):
        monkeypatch.setattr(llm, "_family_of", lambda provider: "qwen")
        monkeypatch.setattr(llm, "skipped_rungs", lambda: {}, raising=False)

    def test_the_first_rung_gets_half_and_the_second_still_runs(self, monkeypatch):
        self._reasoning_everywhere(monkeypatch)
        clock = {"now": 0.0}
        waited = []

        def times_out_then_answers(prompt, max_tokens, provider, config):
            allowed = llm.timeout_for(provider)
            waited.append(allowed)
            if len(waited) == 1:
                clock["now"] += allowed          # runs to its own timeout
                raise llm.ProviderError("The read operation timed out")
            clock["now"] += 5.0
            return ["second rung"]

        monkeypatch.setattr(llm, "call_model", times_out_then_answers)
        monkeypatch.setattr(llm.time, "monotonic", lambda: clock["now"])
        _, items = llm.call_free_provider("p", 100, every_key())
        assert items == ["second rung"]
        assert waited[0] <= llm.FAILOVER_DEADLINE / 2
        assert waited[1] >= llm.RUNG_FLOOR_SECONDS

    def test_the_cap_is_only_inside_the_ladder(self, monkeypatch):
        self._reasoning_everywhere(monkeypatch)
        monkeypatch.setattr(llm, "call_model", lambda *a: ["ok"])
        llm.call_free_provider("p", 100, every_key())
        assert llm.timeout_for("cloudflare") == llm.REASONING_TIMEOUT

    def test_the_last_rung_may_use_all_that_is_left(self):
        assert llm.rung_cap(60.0, 0) == 60.0
        assert llm.rung_cap(60.0, 3) == 30.0
        assert llm.rung_cap(20.0, 3) == 20.0      # never more than remains
        assert llm.rung_cap(-1.0, 3) == 0.0


class TestChunkedContent:
    """Mistral's newer models answer in chunks rather than one string (Large 4,
    Dec 6: "expected string or bytes-like object, got 'list'")."""

    def test_text_chunks_are_the_answer_and_thinking_is_not(self, monkeypatch):
        class R:
            status_code = 200
            headers = {}

            def json(self):
                return {"choices": [{"message": {"content": [
                    {"type": "thinking", "thinking": [{"type": "text", "text": '["working"]'}]},
                    {"type": "text", "text": '["the answer"]'},
                ]}}]}

        monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: R())
        out = llm._call_openai_compatible("Mistral", "https://x", "k", "m", "p", 10)
        assert out == ["the answer"]


class TestTheMenusModels:
    """Reading a photo: the next model when one can't, and an answer that was cut says so (review Dec 24)."""

    def _post(self, monkeypatch, *answers):
        queue, asked = list(answers), []

        def post(url, headers=None, json=None, timeout=None):
            asked.append(json["generationConfig"])
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(llm.httpx, "post", post)
        return asked

    def _read(self):
        return llm.call_gemini_vision("p", b"i", "image/png", 500, LLMConfig(gemini_api_key="g"))

    @pytest.mark.parametrize("first", [
        llm.httpx.ReadTimeout("slow"), FakeResponse({"error": {"message": "high demand"}}, 503),
        FakeResponse({"error": {"message": "thinkingLevel is not supported"}}, 400),
        FakeResponse({"candidates": [{"finishReason": "MAX_TOKENS"}]}), FakeResponse(gemini_shape("I can't read it"))])
    def test_the_next_model_is_asked(self, monkeypatch, first):
        asked = self._post(monkeypatch, first, FakeResponse(gemini_shape('[{"original": "Tacos"}]')))
        assert self._read() == (llm.GEMINI_MODEL, [{"original": "Tacos"}], False)
        assert len(asked) == 2

    def test_a_refused_key_is_not_tried_twice(self, monkeypatch):
        asked = self._post(monkeypatch, FakeResponse({"error": {"message": "bad key"}}, 403))
        with pytest.raises(llm.ProviderError, match="bad key"):
            self._read()
        assert len(asked) == 1

    def test_a_list_cut_short_says_so(self, monkeypatch):
        cut = gemini_shape('[{"original": "Tacos"}, {"original": "So')
        cut["candidates"][0]["finishReason"] = "MAX_TOKENS"
        self._post(monkeypatch, FakeResponse(cut))
        assert self._read() == (llm.VISION_MODEL, [{"original": "Tacos"}], True)

    def test_little_thinking_is_asked_only_of_a_model_that_takes_it(self, monkeypatch):
        asked = self._post(monkeypatch, FakeResponse(gemini_shape("[]")))
        self._read()
        assert asked[0] == {"maxOutputTokens": 500, "thinkingConfig": {"thinkingLevel": "LOW"}}
        assert llm._thinks_low("gemini-2.5-flash") == {}
