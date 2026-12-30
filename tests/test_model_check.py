"""A configured model that has left its provider's catalog is flagged (#32).

No network: the catalog GET is a fake that answers per URL.
"""

from __future__ import annotations

import pytest

from core import llm, model_check


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


def catalogs(answers):
    """A `get` that answers from a dict of URL substring -> payload or status."""
    seen = []

    def get(url, headers=None, timeout=None):
        seen.append({"url": url, "headers": headers or {}})
        for marker, answer in answers.items():
            if marker in url:
                if isinstance(answer, int):
                    return FakeResponse({}, answer)
                return FakeResponse(answer)
        raise AssertionError("unexpected catalog " + url)

    get.seen = seen
    return get


def test_a_model_missing_from_its_catalog_is_flagged(monkeypatch):
    monkeypatch.setattr(llm, "NVIDIA_MODEL", "z-ai/glm-5.3")
    get = catalogs({"nvidia.com": {"data": [{"id": "z-ai/glm-5.3-flash"}]}})
    result = model_check.check(llm.LLMConfig(nvidia_api_key="nv"), get)
    assert result["missing"] == [{"provider": "nvidia", "model": "z-ai/glm-5.3",
                                  "setting": "NVIDIA_MODEL"}]


def test_a_listed_model_is_fine(monkeypatch):
    monkeypatch.setattr(llm, "MISTRAL_MODEL", "deepseek-v4-1-flash-1017")
    get = catalogs({"mistral.ai": {"data": [{"id": "deepseek-v4-1-flash-1017"}]}})
    result = model_check.check(llm.LLMConfig(mistral_api_key="m"), get)
    assert result == {"missing": [], "listed": ["mistral:deepseek-v4-1-flash-1017"], "unreadable": []}


def test_a_provider_without_a_key_is_not_asked():
    get = catalogs({})
    assert model_check.check(llm.LLMConfig(), get) == {"missing": [], "listed": [], "unreadable": []}
    assert get.seen == []


def test_a_catalog_that_cannot_be_read_is_not_a_missing_model():
    get = catalogs({"groq.com": 503})
    result = model_check.check(llm.LLMConfig(groq_api_key="g"), get)
    assert result["missing"] == [] and result["unreadable"] == ["groq"]


def test_an_empty_catalog_is_unreadable_not_everything_retired():
    get = catalogs({"groq.com": {"data": []}})
    result = model_check.check(llm.LLMConfig(groq_api_key="g"), get)
    assert result["missing"] == [] and result["unreadable"] == ["groq"]


def test_gemini_ids_lose_their_prefix_and_every_gemini_model_is_checked(monkeypatch):
    monkeypatch.setattr(llm, "VISION_MODEL", "gemini-9-gone")
    get = catalogs({"googleapis.com": {"models": [
        {"name": "models/" + llm.GEMINI_MODEL}, {"name": "models/" + llm.EMBED_MODEL}]}})
    result = model_check.check(llm.LLMConfig(gemini_api_key="k"), get)
    assert result["missing"] == [{"provider": "gemini", "model": "gemini-9-gone", "setting": "VISION_MODEL"}]
    assert len(get.seen) == 1, "one catalog read per provider"


def test_claude_models_are_checked_and_named_by_their_setting(monkeypatch):
    monkeypatch.setattr(llm, "AGENT_MODEL", "claude-old-1")
    get = catalogs({"anthropic.com": {"data": [{"id": llm.CLAUDE_MODEL}, {"id": llm.PERSONAL_MODEL}]}})
    result = model_check.check(llm.LLMConfig(anthropic_api_key="a"), get)
    assert result["missing"] == [{"provider": "claude", "model": "claude-old-1",
                                  "setting": "MONEY_AGENT_MODEL"}]


def test_keys_go_in_headers_never_the_url():
    get = catalogs({"googleapis.com": {"models": []}, "groq.com": {"data": []}})
    model_check.check(llm.LLMConfig(gemini_api_key="secret-g", groq_api_key="secret-q"), get)
    for call in get.seen:
        assert "secret" not in call["url"]
    assert any(c["headers"].get("x-goog-api-key") == "secret-g" for c in get.seen)


def test_the_job_fails_on_a_missing_model_so_the_scheduler_announces_it(monkeypatch):
    monkeypatch.setattr(model_check, "check", lambda: {
        "missing": [{"provider": "opencode", "model": "gone-free", "setting": "OPENCODE_MODEL"}],
        "listed": [], "unreadable": []})
    with pytest.raises(llm.ProviderError, match="OpenCode Zen \\(OPENCODE_MODEL=gone-free\\)"):
        model_check.run_job()


def test_the_job_passes_and_says_what_it_could_not_read(monkeypatch):
    monkeypatch.setattr(model_check, "check", lambda: {
        "missing": [], "listed": ["groq:x", "nvidia:y"], "unreadable": ["ollama"]})
    assert model_check.run_job() == "2 model(s) listed; could not read: ollama"


def test_it_runs_at_startup_and_is_scheduled_nightly(monkeypatch, tmp_path):
    from core import schedules

    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setenv("MODEL_CHECK_ENABLED", "true")
    ran = []
    monkeypatch.setattr(model_check, "run_job", lambda: ran.append(1) or "ok")
    schedules.reset()
    try:
        scheduler = model_check.start_scheduler()
        job = scheduler.jobs["model_catalog_check"]
        assert job.trigger == "cron" and job.kwargs == {"hour": 4, "minute": 5}
        for _ in range(200):
            if ran and not job.running:
                break
            import time

            time.sleep(0.01)
        assert ran == [1]
    finally:
        model_check.stop_scheduler()
        schedules.reset()


def test_it_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("MODEL_CHECK_ENABLED", "false")
    assert model_check.start_scheduler() is None


# ── The callable probe (AI review Nov 19, #6) ───────────────────────────────


class FakePost:
    """`httpx.post` answering per URL substring: a status, or 200 with a reply
    (the right answer to the probe's question unless told otherwise)."""

    def __init__(self, answers, reply='[{"source_index": 1, "name": "Larkspur Lantern"}]'):
        self.answers = answers
        self.reply = reply
        self.seen = []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.seen.append(url)
        for marker, status in self.answers.items():
            if marker in url:
                if status == 200:
                    return _Reply({"choices": [{"message": {"content": self.reply}}]}, 200)
                return _Reply({"error": {"message": "premium — not in the free tier"}}, status)
        raise AssertionError("unexpected call " + url)


class _Reply(FakeResponse):
    headers: dict = {}


@pytest.fixture
def probe_store(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setattr(model_check, "_probe_cache", {"mtime": None, "data": None})
    return tmp_path / "model_probe.json"


def _config():
    return llm.LLMConfig(groq_api_key="g", mistral_api_key="m", nvidia_api_key="n",
                         anthropic_api_key="a")


def test_the_probe_records_each_free_rung_and_never_claude(monkeypatch, probe_store):
    post = FakePost({"groq.com": 200, "mistral.ai": 402, "nvidia.com": 404})
    monkeypatch.setattr(llm.httpx, "post", post)
    results = model_check.probe(_config())["results"]
    assert {p: r["outcome"] for p, r in results.items() if r["outcome"] != "no_key"} == {
        "groq": "answered", "mistral": "paid_only", "nvidia": "error"}
    assert results["cerebras"]["outcome"] == "no_key"
    assert results["mistral"]["model"] == llm.MISTRAL_MODEL
    assert "claude" not in results
    assert not any("anthropic.com" in url for url in post.seen)
    assert probe_store.exists()


def test_a_402_rung_is_skipped_by_the_ladder_until_a_probe_passes(monkeypatch, probe_store):
    monkeypatch.setattr(llm, "_shuffled", lambda items: list(items))
    monkeypatch.setattr(llm.httpx, "post", FakePost({"mistral.ai": 402, "groq.com": 200}))
    model_check.probe(llm.LLMConfig(mistral_api_key="m", groq_api_key="g"))
    assert model_check.skipped_rungs() == {"mistral": "402: paid only"}

    post = FakePost({"mistral.ai": 200, "groq.com": 503})
    monkeypatch.setattr(llm.httpx, "post", post)
    with pytest.raises(llm.ProviderError) as caught:
        llm.call_free_provider("p", 10, llm.LLMConfig(mistral_api_key="m", groq_api_key="g"))
    assert not any("mistral.ai" in url for url in post.seen)
    assert "mistral: skipped until its next probe passes (402: paid only)" in str(caught.value)

    monkeypatch.setattr(llm.httpx, "post", FakePost({"mistral.ai": 200, "groq.com": 200}))
    model_check.probe(llm.LLMConfig(mistral_api_key="m", groq_api_key="g"))   # Mistral answers now
    assert model_check.skipped_rungs() == {}


def test_the_skip_list_survives_a_restart(monkeypatch, probe_store):
    monkeypatch.setattr(llm.httpx, "post", FakePost({"mistral.ai": 402}))
    model_check.probe(llm.LLMConfig(mistral_api_key="m"))
    monkeypatch.setattr(model_check, "_probe_cache", {"mtime": None, "data": None})
    assert model_check.skipped_rungs() == {"mistral": "402: paid only"}


def test_a_new_model_id_is_not_skipped_for_the_old_ones_402(monkeypatch, probe_store):
    monkeypatch.setattr(llm.httpx, "post", FakePost({"mistral.ai": 402}))
    model_check.probe(llm.LLMConfig(mistral_api_key="m"))
    monkeypatch.setattr(llm, "MISTRAL_MODEL", "qwen3:235b")
    assert model_check.skipped_rungs() == {}


def test_a_rate_limited_rung_is_not_skipped(monkeypatch, probe_store):
    monkeypatch.setattr(llm.httpx, "post", FakePost({"groq.com": 429}))
    results = model_check.probe(llm.LLMConfig(groq_api_key="g"))["results"]
    assert results["groq"]["outcome"] == "busy"
    assert model_check.skipped_rungs() == {}


def test_a_5xx_or_a_network_blip_at_probe_time_does_not_skip_the_rung(monkeypatch, probe_store):
    """Review Nov 20, M1: a 503 or a timeout at 04:20 took the rung off the
    ladder for a day, though the provider was back minutes later."""
    import httpx

    answers = FakePost({"groq.com": 503, "nvidia.com": 200})

    def post(url, headers=None, json=None, timeout=None):
        if "mistral.ai" in url:
            raise httpx.ConnectError("no route to host")
        return answers(url, headers, json, timeout)

    monkeypatch.setattr(llm.httpx, "post", post)
    results = model_check.probe(llm.LLMConfig(groq_api_key="g", mistral_api_key="m",
                                              nvidia_api_key="n"))["results"]
    assert results["groq"]["outcome"] == "down"
    assert results["mistral"]["outcome"] == "down"
    assert model_check.skipped_rungs() == {}

    # And the ladder asks them, so the morning's first call reaches a provider that recovered.
    monkeypatch.setattr(llm, "_shuffled", lambda items: list(items))
    monkeypatch.setattr(llm.httpx, "post", FakePost({"groq.com": 200}))
    provider, _ = llm.call_free_provider("p", 10, llm.LLMConfig(groq_api_key="g"))
    assert provider == "groq"


def test_a_definite_4xx_still_skips_the_rung(monkeypatch, probe_store):
    monkeypatch.setattr(llm.httpx, "post", FakePost({"groq.com": 401}))
    model_check.probe(llm.LLMConfig(groq_api_key="g"))
    assert list(model_check.skipped_rungs()) == ["groq"]


@pytest.mark.parametrize("reply", ["", "[]", '["ok"]', "Sorry, I cannot help.",
                                   '[{"source_index": 0, "name": "City to repave"}]'])
def test_no_answer_or_a_wrong_one_skips_the_rung(monkeypatch, probe_store, reply):
    """Dec 30: a model that returned nothing to every real prompt passed the
    old probe each night, because any HTTP 200 counted as an answer."""
    post = FakePost({"groq.com": 200}, reply)
    monkeypatch.setattr(llm.httpx, "post", post)
    results = model_check.probe(llm.LLMConfig(groq_api_key="g"))["results"]
    assert results["groq"]["outcome"] == "no_answer"
    assert len(post.seen) == model_check.PROBE_TRIES, "asked again once before it is skipped"
    assert model_check.skipped_rungs()["groq"].startswith("no usable answer")


def test_one_odd_reply_is_forgiven(monkeypatch, probe_store):
    good = FakePost({"groq.com": 200})
    bad = FakePost({"groq.com": 200}, "")
    posts = iter([bad, good])
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(posts)(*a, **k))
    results = model_check.probe(llm.LLMConfig(groq_api_key="g"))["results"]
    assert results["groq"]["outcome"] == "answered"


def test_the_job_names_an_unreachable_rung_without_failing(monkeypatch, probe_store):
    monkeypatch.setattr(llm.httpx, "post", FakePost({"groq.com": 200, "mistral.ai": 502}))
    monkeypatch.setattr(llm.LLMConfig, "from_env", classmethod(
        lambda cls, env=None: llm.LLMConfig(groq_api_key="g", mistral_api_key="m")))
    assert "unreachable tonight (not skipped): Mistral" in model_check.run_probe_job()


def test_the_job_fails_naming_the_skipped_rungs(monkeypatch, probe_store):
    monkeypatch.setattr(llm.httpx, "post", FakePost({"groq.com": 200, "mistral.ai": 402}))
    monkeypatch.setattr(llm.LLMConfig, "from_env", classmethod(
        lambda cls, env=None: llm.LLMConfig(groq_api_key="g", mistral_api_key="m")))
    with pytest.raises(llm.ProviderError) as caught:
        model_check.run_probe_job()
    message = str(caught.value)
    assert message.startswith("skipped by the free ladder until the next probe passes: "
                              "Mistral (402: paid only)")
    assert "answered: Groq" in message and "no key: " in message


def test_the_job_passes_when_every_keyed_rung_answers(monkeypatch, probe_store):
    monkeypatch.setattr(llm.httpx, "post", FakePost({"groq.com": 200}))
    monkeypatch.setattr(llm.LLMConfig, "from_env", classmethod(
        lambda cls, env=None: llm.LLMConfig(groq_api_key="g")))
    assert model_check.run_probe_job().startswith("answered: Groq; no key: ")


def test_the_probe_is_scheduled_nightly(monkeypatch, tmp_path):
    from core import schedules

    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setenv("MODEL_CHECK_ENABLED", "true")
    monkeypatch.setattr(model_check, "run_job", lambda: "ok")
    schedules.reset()
    try:
        scheduler = model_check.start_scheduler(run_at_start=False)
        job = scheduler.jobs["model_callable_probe"]
        assert job.trigger == "cron" and job.kwargs == {"hour": 4, "minute": 20}
        assert "402" in job.description
    finally:
        model_check.stop_scheduler()
        schedules.reset()


def test_the_models_api_is_asked_with_the_current_anthropic_version():
    """The same version the Messages requests send (2026-10-21, AI review Nov 19 #14)."""
    assert model_check._headers("claude", "k")["anthropic-version"] == "2026-10-21"
