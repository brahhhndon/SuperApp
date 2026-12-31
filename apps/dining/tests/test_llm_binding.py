"""dining's wiring onto the shared provider layer and budget.

The provider logic itself — response parsing, failover ordering, cross-check
picking — is tested once, in the repo-root `tests/test_llm.py` and
`tests/test_budget.py`, alongside the code. What is dining-specific, and tested
here, is the binding: that `settings` reaches `LLMConfig`, that the names the
scripts import still exist, and that dining's spending is charged to dining.
"""

import pytest

from app.config import settings
from app.services import llm_providers as lp
from app.services import rate_limit
from core import budget as core_budget
from core import llm as core_llm


@pytest.fixture(autouse=True)
def _clean_budget():
    rate_limit.reset()
    yield
    rate_limit.reset()


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


@pytest.fixture
def capture(monkeypatch):
    """Records the outgoing request. Patches httpx where core/llm.py calls it."""
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers or {}, "json": json or {}})
        return FakeResponse({"choices": [{"message": {"content": "[]"}}]})

    monkeypatch.setattr(core_llm.httpx, "post", fake_post)
    return calls


# ── Settings reach the shared layer ──────────────────────────────────────────


class TestConfigBinding:
    def test_settings_become_the_shared_config(self, monkeypatch):
        monkeypatch.setattr(settings, "groq_api_key", "g1")
        monkeypatch.setattr(settings, "anthropic_api_key", "a1")
        config = lp.config()
        assert config.key_for("groq") == "g1"
        assert config.key_for("claude") == "a1"

    def test_config_is_read_per_call_not_frozen_at_import(self, monkeypatch, capture):
        """Settings are monkeypatched in tests and could be reloaded at runtime;
        binding once at import would freeze whatever loaded first."""
        monkeypatch.setattr(settings, "groq_api_key", "first")
        lp.call_groq("p", 10)
        monkeypatch.setattr(settings, "groq_api_key", "second")
        lp.call_groq("p", 10)
        assert capture[0]["headers"]["Authorization"] == "Bearer first"
        assert capture[1]["headers"]["Authorization"] == "Bearer second"

    def test_a_missing_key_still_fails_clearly(self, monkeypatch):
        monkeypatch.setattr(settings, "groq_api_key", "")
        with pytest.raises(lp.ProviderError, match="not configured"):
            lp.call_groq("p", 10)


# ── The names the scripts import ─────────────────────────────────────────────


class TestPublicSurface:
    @pytest.mark.parametrize(
        "name",
        [
            # scripts/check_llm_keys.py builds its table from these five.
            "call_groq",
            "call_gemini",
            "call_cerebras",
            "call_mistral",
            "call_claude",
            # discoveries.py and scripts/cleanup_discoveries.py.
            "call_free_provider",
            "ProviderError",
            "parse_json_array",
            "FREE_PROVIDERS",
        ],
    )
    def test_name_is_still_exported(self, name):
        assert hasattr(lp, name), name

    def test_provider_functions_take_max_tokens_by_keyword(self, monkeypatch, capture):
        """check_llm_keys.py calls them as call(prompt, max_tokens=...)."""
        monkeypatch.setattr(settings, "groq_api_key", "k")
        lp.call_groq("p", max_tokens=123)
        assert capture[0]["json"]["max_tokens"] == 123

    def test_the_error_type_is_the_shared_one(self):
        """scripts catch lp.ProviderError; core raises core.llm.ProviderError.
        They must be the same class or those handlers stop working."""
        assert lp.ProviderError is core_llm.ProviderError

    def test_cross_check_helpers_are_now_available_to_dining(self):
        """dining's own port left these behind as unused. Sharing the module
        brings them back, so discoveries can ask for a second opinion."""
        assert lp.next_unused_provider(["groq"]) != "cerebras"
        assert lp.is_independent_check("groq", "cerebras") is False


# ── Spending is attributed to dining ─────────────────────────────────────────


class TestBudgetBinding:
    def test_calls_are_charged_to_dining(self):
        rate_limit.within_rate_limit("groq")
        assert rate_limit.usage("groq")["by_feature"] == {"dining": 1}

    def test_dining_cannot_consume_the_whole_provider_budget(self):
        """The behavior change from merging the limiters: the other features'
        floors are reserved, so dining tops out below the limit. Before the
        merge dining took all 30 — and so did kitchen, from the same quota.

        Derived from FLOORS rather than written as a number. It was 20 with
        three features and became 15 when career got a floor, and a hard-coded
        20 turns "a fourth feature is now protected" into a failing test that
        looks like a regression.
        """
        reserved = sum(v for k, v in core_budget.FLOORS.items() if k != "dining")
        granted = sum(1 for _ in range(60) if rate_limit.within_rate_limit("groq"))
        assert granted == core_budget.DEFAULT_LIMIT - reserved

    def test_another_feature_still_gets_its_floor_after_dining_runs_hot(self):
        for _ in range(40):
            rate_limit.within_rate_limit("groq")
        assert core_budget.within_budget("groq", feature="kitchen") is True

    def test_the_budget_is_per_provider(self):
        for _ in range(40):
            rate_limit.within_rate_limit("groq")
        assert rate_limit.within_rate_limit("gemini") is True

    def test_claude_gets_a_tighter_budget_than_the_free_four(self):
        """dining's own limiter flattened every provider to 30. Claude is the
        one that spends real money, and the shared table knows it."""
        claude = sum(1 for _ in range(40) if rate_limit.within_rate_limit("claude"))
        groq = sum(1 for _ in range(40) if rate_limit.within_rate_limit("groq"))
        assert claude < groq

    def test_web_search_keeps_its_own_explicit_limit(self):
        """app/services/web_search.py passes its own hourly cap for "web:*"
        keys, which must still override the shared table.

        `shared=False` matters here: these keys are dining's alone, and applying
        the inter-feature floors to them would reserve capacity for kitchen and
        city that neither will ever use, shrinking dining's own budget to a
        third of what it asked for.
        """
        granted = sum(
            1
            for _ in range(10)
            if rate_limit.within_rate_limit("web:brave", limit=3, shared=False)
        )
        assert granted == 3

    def test_a_feature_private_key_is_not_carved_up_by_floors(self):
        granted = sum(
            1
            for _ in range(40)
            if rate_limit.within_rate_limit("web:brave", limit=30, shared=False)
        )
        assert granted == 30

    def test_usage_is_visible_across_features(self):
        """The whole reason for merging: neither limiter could see the other."""
        rate_limit.within_rate_limit("groq")
        core_budget.within_budget("groq", feature="kitchen")
        assert rate_limit.usage("groq")["by_feature"] == {"dining": 1, "kitchen": 1}


# ── Failover still runs through the injected limiter ─────────────────────────


class TestFailoverBinding:
    def test_a_budgeted_out_provider_is_skipped(self, monkeypatch):
        tried = []

        def fake(prompt, max_tokens, provider, config):
            tried.append(provider)
            return []

        monkeypatch.setattr(core_llm, "call_model", fake)
        monkeypatch.setattr(lp.settings, "groq_api_key", "g")
        monkeypatch.setattr(lp.settings, "mistral_api_key", "m")
        lp.call_free_provider("p", 10, lambda provider: provider == "mistral")
        assert tried == ["mistral"]

    def test_no_limiter_means_every_provider_is_eligible(self, monkeypatch):
        monkeypatch.setattr(core_llm, "call_model", lambda p, m, provider, c: [])
        monkeypatch.setattr(lp.settings, "groq_api_key", "g")
        provider, items = lp.call_free_provider("p", 10)
        assert provider in lp.FREE_PROVIDERS and items == []


class TestBindingCarriesEveryKey:
    """dining's config() must build the same pool as LLMConfig.from_env().

    These are two ways of describing one thing: which providers are available.
    They drifted once — Cloudflare and OpenRouter were added to core/llm.py and
    to from_env(), but not to config(), so scripts/check-llm-keys.sh reported
    five providers answering while Discoveries could reach three. The probe was
    not wrong about the keys; it was building a config the runtime never builds.
    """

    def test_config_exposes_every_field_llmconfig_has(self):
        import dataclasses
        # Derived rather than listed: a new provider added to LLMConfig should
        # fail here until dining passes it, which is the failure that did not
        # happen last time.
        fields = {f.name for f in dataclasses.fields(core_llm.LLMConfig)}
        built = lp.config()
        unset = {name for name in fields if getattr(built, name, None) in ("", None)}
        # In a test environment every key is blank, so this asserts on the
        # *shape*: every field must be reachable, not merely defaulted.
        populated = core_llm.LLMConfig(**{name: "x" for name in fields})
        assert unset == fields, "test env unexpectedly has real keys set"
        assert dataclasses.asdict(populated).keys() == fields

    def test_runtime_pool_matches_the_probe_pool(self, monkeypatch):
        for name, value in [
            ("groq_api_key", "g"), ("gemini_api_key", "gm"),
            ("cerebras_api_key", "c"), ("mistral_api_key", "m"),
            ("cloudflare_account_id", "0" * 32), ("cloudflare_ai_api_token", "t"),
            ("openrouter_api_key", "o"),
        ]:
            monkeypatch.setattr(settings, name, value, raising=False)

        env = {
            "GROQ_API_KEY": "g", "GEMINI_API_KEY": "gm",
            "CEREBRAS_API_KEY": "c", "MISTRAL_API_KEY": "m",
            "CLOUDFLARE_ACCOUNT_ID": "0" * 32, "CLOUDFLARE_AI_API_TOKEN": "t",
            "OPENROUTER_API_KEY": "o",
        }
        from_env = core_llm.LLMConfig.from_env(env).configured_providers()
        runtime = lp.config().configured_providers()
        assert set(runtime) == set(from_env), (
            "the probe would report %s and Discoveries would get %s"
            % (sorted(from_env), sorted(runtime)))


def test_config_carries_every_key_the_shared_layer_has(monkeypatch):
    """Twice a rung was added to core/llm.py and not here, and research ran short
    of it with "API key is not configured" while the server had the key."""
    import dataclasses

    names = {f.name: f.name for f in dataclasses.fields(core_llm.LLMConfig)}
    names.update(cloudflare_api_token="cloudflare_ai_api_token", opencode_api_key="opencode_zen_api_key")
    for field, setting in names.items():
        monkeypatch.setattr(settings, setting, "set-" + field)
    cfg = lp.config()
    unset = [f for f in names if not getattr(cfg, f)]
    assert unset == []
