"""Is every configured model still in its provider's catalog?

Model ids go stale on the vendor's schedule, not ours. In November 2026 three
had drifted at once without anything saying so: OpenCode Zen's free Muse id
was gone, NVIDIA's default `z-ai/glm-5.3` had left its catalog, and the ladder
simply stepped past the dead rungs. A rung that fails every call looks, from
the outside, like a provider having a bad day.

So this asks each provider that has a key for its own model list (read-only
GETs, the same endpoints `scripts/list-models.sh` reads) and compares it with
the model id that rung is running now, env override or default. Run at
startup and nightly as the `model_catalog_check` job. A missing model makes the
job fail, and a failing job is announced once on the transition by
`core/scheduler.py`, and shown on /schedules, which is the flag.

A catalog that cannot be read is reported but is not a missing model: an
outage at the catalog endpoint says nothing about the id.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from core import llm

log = logging.getLogger("core.model_check")

FEATURE = "platform"
HOUR = 4
MINUTE = 5
TIMEOUT = 20.0

# provider -> (catalog URL, envelope key, id key). Cloudflare's lives under
# the account; Gemini's ids carry a `models/` prefix that GEMINI_MODEL does
# not. Ollama's OpenAI-compatible path serves no list; /api/tags does.
CATALOGS: Dict[str, Tuple[str, str, str]] = {
    "groq": ("https://api.groq.com/openai/v1/models", "data", "id"),
    "cerebras": ("https://api.cerebras.ai/v1/models", "data", "id"),
    "mistral": ("https://api.mistral.ai/v1/models", "data", "id"),
    "openrouter": ("https://openrouter.ai/api/v1/models", "data", "id"),
    "nvidia": ("https://integrate.api.nvidia.com/v1/models", "data", "id"),
    "opencode": ("https://opencode.ai/zen/v1/models", "data", "id"),
    "ollama": ("https://ollama.com/api/tags", "models", "name"),
    "cloudflare": ("https://api.cloudflare.com/client/v4/accounts/{account}/ai/models/search"
                   "?task=Text%20Generation&per_page=200", "result", "name"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000", "models", "name"),
    "claude": ("https://api.anthropic.com/v1/models?limit=1000", "data", "id"),
}


def _headers(provider: str, key: str) -> Dict[str, str]:
    """A header, never the URL: Google prints a refused URL, key and all."""
    if provider == "gemini":
        return {"x-goog-api-key": key}
    if provider == "claude":
        # The same version the Messages requests send (core/llm.py).
        return {"x-api-key": key, "anthropic-version": llm.ANTHROPIC_VERSION}
    return {"Authorization": "Bearer " + key}


def configured_models() -> List[Tuple[str, str]]:
    """(provider, model id) for every model this deployment would call."""
    out = [(p, llm.model_for(p)) for p in llm.FREE_PROVIDERS]
    out += [("gemini", llm.VISION_MODEL), ("gemini", llm.EMBED_MODEL)]
    out += [("claude", m) for m in (llm.CLAUDE_MODEL, llm.PERSONAL_MODEL, llm.NEWS_MODEL, llm.AGENT_MODEL)]
    seen, unique = set(), []
    for pair in out:
        if pair[1] and pair not in seen:
            seen.add(pair)
            unique.append(pair)
    return unique


def catalog(provider: str, config: llm.LLMConfig, get: Callable[..., Any]) -> List[str]:
    """The model ids a provider lists today. Raises if it cannot be read."""
    url, envelope, ident = CATALOGS[provider]
    if "{account}" in url:
        url = url.format(account=config.cloudflare_account_id)
    response = get(url, headers=_headers(provider, config.key_for(provider)), timeout=TIMEOUT)
    status = getattr(response, "status_code", 200)
    if status >= 400:
        raise llm.ProviderError("{} catalog answered {}".format(llm.provider_label(provider), status), status)
    rows = (response.json() or {}).get(envelope) or []
    ids = []
    for row in rows:
        name = str((row or {}).get(ident) or "")
        if provider == "gemini" and name.startswith("models/"):
            name = name[len("models/"):]
        if name:
            ids.append(name)
    return ids


def check(config: Optional[llm.LLMConfig] = None,
          get: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """What is missing, what is listed, and what could not be asked.

    Only providers with a key are asked: an unconfigured rung is not called,
    so its model cannot be wrong in a way that matters yet.
    """
    if get is None:
        import httpx

        get = httpx.get
    config = config or llm.LLMConfig.from_env()
    missing: List[Dict[str, Any]] = []
    listed: List[str] = []
    unreadable: List[str] = []
    catalogs: Dict[str, Optional[List[str]]] = {}
    for provider, model in configured_models():
        if not config.key_for(provider) or provider not in CATALOGS:
            continue
        if provider not in catalogs:
            try:
                catalogs[provider] = catalog(provider, config, get)
            except Exception as exc:                  # noqa: BLE001 — reported, not raised
                log.warning("model check: could not read %s's catalog: %s",
                            provider, type(exc).__name__)
                catalogs[provider] = None
                unreadable.append(provider)
        ids = catalogs[provider]
        if ids is None:
            continue
        if not ids:
            # An empty list is a filter or envelope that changed, not a
            # provider that retired everything at once.
            if provider not in unreadable:
                unreadable.append(provider)
            continue
        if model in ids:
            listed.append("{}:{}".format(provider, model))
        else:
            missing.append({"provider": provider, "model": model,
                            "setting": _setting_for(provider, model)})
    return {"missing": missing, "listed": listed, "unreadable": unreadable}


# Which .env name sets which model, where one provider serves several.
_SETTINGS = {
    "claude": (("CLAUDE_MODEL", "CLAUDE_MODEL"), ("PERSONAL_MODEL", "PERSONAL_MODEL"),
               ("NEWS_MODEL", "NEWS_MODEL"),
               ("MONEY_AGENT_MODEL", "AGENT_MODEL")),
    "gemini": (("GEMINI_MODEL", "GEMINI_MODEL"), ("VISION_MODEL", "VISION_MODEL"),
               ("EMBED_MODEL", "EMBED_MODEL")),
}


def _setting_for(provider: str, model: str) -> str:
    """The .env name that changes this model, for the message."""
    for env_name, attr in _SETTINGS.get(provider, ()):
        if getattr(llm, attr, "") == model:
            return env_name
    return provider.upper() + "_MODEL"


def run_job() -> str:
    """The scheduled check. Raises when a configured model is missing, so the
    scheduler records a failure and announces it once."""
    result = check()
    if result["missing"]:
        raise llm.ProviderError("not in the provider's catalog: " + "; ".join(
            "{} ({}={})".format(llm.provider_label(m["provider"]), m["setting"], m["model"])
            for m in result["missing"]))
    note = "{} model(s) listed".format(len(result["listed"]))
    if result["unreadable"]:
        note += "; could not read: " + ", ".join(result["unreadable"])
    return note


# ── The callable probe (AI review Nov 19, #6) ───────────────────────────────
#
# "Listed" is not "callable". On Nov 19 every model in Ollama Cloud's catalog,
# gemma4:31b included, answered a free key with 402 ("premium — not in the
# free tier"), and the catalog check above reported it listed every night. So
# a second nightly job asks each configured free rung, never Claude, one real
# question, and records how it ended:
#
#   answered   it replied, and the answer was right
#   no_key     nothing to probe
#   paid_only  402: the model is not in that account's free tier
#   busy       429: the key and model work, the window is spent; not skipped
#   error      any other 4xx (401, 403, 404, 410): a durable answer about the key or model
#   down       a 5xx, a timeout or a network error; not skipped
#   no_answer  it replied twice with nothing, or with the wrong thing
#
# The question is a small copy of what Discoveries asks: made-up news items,
# one of them an opening. It used to be `Reply with exactly ["ok"]`, with any
# HTTP 200 counted as an answer, so a model that returned nothing to every real
# prompt passed every night (Dec 30).
#
# `down` is not skipped because it says nothing lasting (review Nov 20, M1): a
# DNS or WAN blip at 04:20, or one provider's 503, used to be `error` and took
# every rung off the ladder until the next night's probe, though the providers
# were back minutes later. A rung that is really down still fails fast in the
# ladder and the next rung is tried, which is what the ladder is for.
#
# A rung that was `paid_only`, `error` or `no_answer` for the model it runs now is skipped
# by the free ladder (core/llm.py `_free_ladder`) until a later probe passes;
# changing its model id in .env un-skips it, since the new id was not probed.
# The job fails while any rung is skipped, so /schedules shows which and why.

PROBE_HOUR = 4
PROBE_MINUTE = 20
PROBE_NAME = "Larkspur Lantern"
PROBE_PROMPT = """Here are 3 news items, numbered.

0. City to repave two avenues in Queens next spring
1. {name}, a noodle bar from two first-time owners, opens in Greenpoint
2. Ferry riders ask for later weekend boats

List only the items about a named restaurant that is opening. For each, respond with an object: \
{{"source_index": <the item's number>, "name": "the restaurant's name, exactly as given"}}.

Respond with ONLY a JSON array, no markdown fences, no preamble.""".format(name=PROBE_NAME)
# Room for gpt-oss to think: it has no room added for it (llm.budget_for).
PROBE_TOKENS = 1000
# One odd reply should not cost a rung a day, so it is asked again once.
PROBE_TRIES = 2
SKIPPED_OUTCOMES = ("paid_only", "error", "no_answer")

_probe_cache: Dict[str, Any] = {"mtime": None, "data": None}


def _probe_path() -> Optional[str]:
    """Beside the schedules database (data/model_probe.json), so it survives a
    restart. None for a test that has not pointed the schedules somewhere."""
    if "PYTEST_CURRENT_TEST" in os.environ and not os.environ.get("SCHEDULES_DB_PATH"):
        return None
    from core import schedules as coreschedules

    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "model_probe.json")


def _save_probe(data: Dict[str, Any]) -> None:
    import json

    _probe_cache.update(mtime=None, data=data)
    target = _probe_path()
    if target is None:
        return
    try:
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, target)
        _probe_cache["mtime"] = os.path.getmtime(target)
    except OSError as exc:
        log.warning("model probe: could not save the results: %s", exc)


def last_probe() -> Optional[Dict[str, Any]]:
    """The last probe's results, or None if there has not been one."""
    import json

    target = _probe_path()
    if target is None or not os.path.exists(target):
        return _probe_cache["data"]
    try:
        mtime = os.path.getmtime(target)
        if _probe_cache["mtime"] != mtime:
            with open(target, encoding="utf-8") as fh:
                _probe_cache.update(mtime=mtime, data=json.load(fh))
    except (OSError, ValueError) as exc:
        log.warning("model probe: could not read the results: %s", exc)
    return _probe_cache["data"]


def _reason(result: Dict[str, Any]) -> str:
    if result.get("outcome") == "paid_only":
        return "402: paid only"
    if result.get("outcome") == "no_answer":
        return "no usable answer: {}".format(str(result.get("detail") or "")[:80])
    return "probe failed: {}".format(str(result.get("detail") or "error")[:80])


def skipped_rungs() -> Dict[str, str]:
    """provider -> why, for every rung the free ladder should skip now."""
    try:
        data = last_probe() or {}
    except Exception:                                 # noqa: BLE001 — never stops the ladder
        return {}
    out = {}
    for provider, result in (data.get("results") or {}).items():
        if (result or {}).get("outcome") in SKIPPED_OUTCOMES and result.get("model") == llm.model_for(provider):
            out[provider] = _reason(result)
    return out


def _probe_answered(items: Any) -> bool:
    """The one opening, by name, and nothing else."""
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        return False
    return str(items[0].get("name") or "").strip().lower() == PROBE_NAME.lower()


def _probe_one(provider: str, config: llm.LLMConfig) -> Dict[str, Any]:
    model = llm.model_for(provider)
    if not config.key_for(provider):
        return {"model": model, "outcome": "no_key", "detail": ""}
    result: Dict[str, Any] = {}
    for _ in range(PROBE_TRIES):
        result = _ask_once(provider, model, config)
        if result["outcome"] != "no_answer":
            break
    return result


def _ask_once(provider: str, model: str, config: llm.LLMConfig) -> Dict[str, Any]:
    try:
        items = llm.call_model(PROBE_PROMPT, PROBE_TOKENS, provider, config)
        if _probe_answered(items):
            return {"model": model, "outcome": "answered", "detail": ""}
        return {"model": model, "outcome": "no_answer", "detail": "the wrong answer to the test question"}
    except llm.ProviderError as exc:
        if exc.status == 402:
            return {"model": model, "outcome": "paid_only", "detail": str(exc)[:200]}
        if exc.status == 429:
            return {"model": model, "outcome": "busy", "detail": str(exc)[:200]}
        if exc.status is None:
            # HTTP 200 with an empty reply, or one that is not JSON.
            return {"model": model, "outcome": "no_answer", "detail": str(exc)[:200]}
        outcome = "down" if exc.status >= 500 else "error"
        return {"model": model, "outcome": outcome, "detail": "{}: {}".format(exc.status, exc)[:200]}
    except Exception as exc:                          # noqa: BLE001 — a timeout or network error: transient
        return {"model": model, "outcome": "down", "detail": "{}: {}".format(type(exc).__name__, exc)[:200]}


def probe(config: Optional[llm.LLMConfig] = None) -> Dict[str, Any]:
    """One real question to each free rung (never Claude), recorded and saved."""
    from datetime import datetime, timezone

    config = config or llm.LLMConfig.from_env()
    with llm.logged_as("model-probe"):
        results = {p: _probe_one(p, config) for p in llm.FREE_PROVIDERS}
    data = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "results": results}
    _save_probe(data)
    return data


def run_probe_job() -> str:
    """The scheduled probe. Raises while a rung is skipped, so /schedules
    shows the job failing and names the rungs the ladder is skipping (the
    skipped ones first: a run's message is cut at 300 characters)."""
    results = probe()["results"]

    def named(outcome: str) -> List[str]:
        return [llm.provider_label(p) for p, r in results.items() if r["outcome"] == outcome]

    skipped = ["{} ({})".format(llm.provider_label(p), _reason(r)) for p, r in results.items()
               if r["outcome"] in SKIPPED_OUTCOMES]
    note = "answered: {}".format(", ".join(named("answered")) or "none")
    if named("busy"):
        note += "; rate limited (not skipped): " + ", ".join(named("busy"))
    if named("down"):
        note += "; unreachable tonight (not skipped): " + ", ".join(named("down"))
    if named("no_key"):
        note += "; no key: " + ", ".join(named("no_key"))
    if skipped:
        raise llm.ProviderError("skipped by the free ladder until the next probe passes: "
                                + "; ".join(skipped) + ". " + note)
    return note


_scheduler = None


def enabled() -> bool:
    return (os.environ.get("MODEL_CHECK_ENABLED") or "true").strip().lower() in ("1", "true", "yes", "on")


def start_scheduler(run_at_start: bool = True):
    """Nightly, and once now: a deploy that changed a model id hears about a
    wrong one the same minute, not the next morning."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    if not enabled():
        log.info("model check: MODEL_CHECK_ENABLED is off")
        return None
    from core import schedules as coreschedules
    from core.scheduler import Scheduler

    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)
    scheduler.add("model_catalog_check", FEATURE, run_job, "cron",
                  description="nightly at {}:{:02d}am, and at startup: is every model id in use "
                              "still in its provider's catalog".format(HOUR, MINUTE),
                  hour=HOUR, minute=MINUTE)
    scheduler.add("model_callable_probe", FEATURE, run_probe_job, "cron",
                  description="nightly at {}:{:02d}am: one real question to each free rung (never Claude); "
                              "a rung that answers 402, nothing or wrongly is skipped by the free ladder until "
                              "the next probe passes".format(PROBE_HOUR, PROBE_MINUTE),
                  hour=PROBE_HOUR, minute=PROBE_MINUTE)
    coreschedules.apply_saved(scheduler)
    scheduler.start()
    _scheduler = scheduler
    if run_at_start:
        try:
            scheduler.start_now("model_catalog_check")
        except Exception:                             # noqa: BLE001 — the nightly run still happens
            log.exception("model check: could not start the first run")
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown()
        except Exception:                             # noqa: BLE001
            log.exception("model check: the scheduler did not stop cleanly")
        try:
            from core import schedules as coreschedules

            coreschedules.unregister(_scheduler)
        except Exception:                             # noqa: BLE001
            pass
        _scheduler = None
