#!/bin/bash
# Ask every configured LLM provider to answer, and report which actually did.
#
#     bash scripts/check-llm-keys.sh
#
# Model IDs go stale as a matter of course — providers retire them on their own
# schedule, and the failure looks like a broken key rather than a moved model.
# This is the two-minute way to tell those apart: a 401 is a key, a 404 or
# "model not found" is a stale model id — and those are settings, so the fix
# is a PROVIDER_MODEL line in .env and a restart, not an edit and a rebuild.
#
# One tiny prompt per provider. Costs a call from each free tier and nothing
# else; Claude is skipped by default because it is the one that spends money.

set -uo pipefail
CONTAINER="${CONTAINER:-super-app}"

# -i, or the heredoc goes nowhere: without it docker does not attach stdin,
# `python -` reads EOF immediately, and the script exits 0 having printed
# nothing at all — which looks like a hang rather than a mistake.
docker exec -i "$CONTAINER" python - <<'PY'
import datetime
import re
import sys
import time
sys.path.insert(0, "/app")

from core import llm

config = llm.LLMConfig.from_env()
configured = config.configured_providers()

print("configured: %s of %s" % (len(configured), len(llm.FREE_PROVIDERS)))

trains = sorted(p for p in configured if p in llm.TRAINS_ON_INPUT)
trial = sorted(p for p in configured if p in llm.TRIAL_ONLY)
if trains:
    print("  trains on what you send: %s" % ", ".join(trains))
# Personal data (career and the rest) goes only to Claude, never this ladder.
_personal = getattr(llm, "PERSONAL_MODEL", None)
if _personal:
    print("  personal data (career…) goes only to Claude: %s%s" % (
        _personal, "" if config.anthropic_api_key else "  — ANTHROPIC_API_KEY is NOT set"))
if trial:
    print("  one-time trial credit rather than a recurring free tier, tried")
    print("  last everywhere: %s" % ", ".join(trial))
print()

# Looked up by name rather than by attribute, so a container running older
# code than this script says so instead of dying on an AttributeError.
#
# That mismatch is not hypothetical and not rare: this file is piped in from
# the host, `core/llm.py` is COPY'd into the image, and `docker compose up -d`
# recreates the container from the image it already has. Add a provider, pull,
# `up -d` without `--build`, and the new script meets the old module. The
# traceback that produced named a missing constant, which reads like a bug in
# the code you just wrote rather than a container that never took it.
MODELS = {}
_stale = []
for _provider in llm.FREE_PROVIDERS:
    _constant = _provider.upper() + "_MODEL"
    if hasattr(llm, _constant):
        MODELS[_provider] = getattr(llm, _constant)

for _provider in ("groq", "gemini", "cerebras", "mistral", "cloudflare",
                  "openrouter", "nvidia", "opencode", "ollama"):
    if _provider not in MODELS:
        _stale.append(_provider)

if _stale:
    print("The container is running older code than this script.")
    print()
    print("  missing from the image: %s" % ", ".join(_stale))
    print("  the image has %s provider(s): %s"
          % (len(llm.FREE_PROVIDERS), ", ".join(llm.FREE_PROVIDERS)))
    print()
    print("`docker compose up -d` recreates the container from the image it")
    print("already has. core/ is COPY'd in, so a code change needs a rebuild:")
    print()
    print("  docker compose up -d --build")
    print()
    print("Only .env changes are picked up without one.")
    print()
    if not MODELS:
        sys.exit(1)
    print("Probing what the image does have.")
    print()

# Generous on purpose. The first version asked for 64, and GPT-OSS spent all of
# them on reasoning tokens before emitting any content — which surfaced as
# "Model response did not contain a JSON array" and looked exactly like a
# broken provider. A probe that starves the model is testing itself.
# Two different 429s wear the same number, and the advice for one is actively
# wrong for the other. A busy upstream pool is per-model, so another slug may
# answer. A daily free-tier cap is per *account*, so every slug is equally
# spent and the "pick another model" list below is a wild goose chase.
#
# OpenRouter says which in the payload — limit_source, and a remedy_hint it
# wrote itself — so this reads rather than guesses.
# A busy *upstream pool* rather than your own ceiling. Keyed on the specific
# signal rather than the general one: "rate limited" appears in both, so a
# pattern matching that would call Mistral's two-requests-a-minute tier a busy
# pool and send you looking for a different slug that would not help.
def NO_ENTITLEMENT(headers):
    """Whether the provider says this key is allowed *zero* requests.

    Mistral answered `x-ratelimit-limit-req-minute=0` under the same four-word
    "Rate limit exceeded" body it sends for a real rate limit. A ceiling of
    zero is not a ceiling you wait out — it is an account with no entitlement,
    and every wait-and-retry in this file is the wrong response to it.
    """
    for name, value in (headers or {}).items():
        flat = name.lower().replace("-", "")
        if flat.startswith("xratelimitlimit") or flat.startswith("ratelimitlimit"):
            try:
                if int(str(value).strip()) == 0:
                    return True
            except ValueError:
                continue
    return False


SHARED_POOL = re.compile(
    r"shared[_ ]pool|upstream|provider returned|another provider", re.I)

DAILY_CAP = re.compile(
    r"free-models-per-day|free_tier_daily|per-day|daily limit", re.I)
_RESET = re.compile(r"X-RateLimit-Reset['\"]?\s*:\s*['\"]?(\d{10,13})")


def reset_at(message):
    """When the cap lifts, if the payload said so. Milliseconds or seconds."""
    found = _RESET.search(message or "")
    if not found:
        return ""
    stamp = int(found.group(1))
    if stamp > 10 ** 11:            # milliseconds, as OpenRouter sends
        stamp //= 1000
    return datetime.datetime.utcfromtimestamp(stamp).strftime("%Y-%m-%d %H:%M UTC")


# Which providers answered, so the OpenRouter note below can say what still
# works instead of leaving the reader to scroll up and count.
answered = []

PROBE_TOKENS = 400

# Model ids are settings now, so a probe that says "the model is retired" can
# name the exact line to change instead of sending you into core/llm.py.
ENV_VARS = {p: p.upper() + "_MODEL" for p in llm.FREE_PROVIDERS}

for provider in llm.FREE_PROVIDERS:
    label = llm.provider_label(provider)
    model = MODELS.get(provider, "?")
    env_var = ENV_VARS.get(provider, "the model id")
    if provider not in configured:
        print("  %-5s %-22s %-46s %s" % ("-", label, model, "no key"))
        continue
    try:
        # A prompt that asks for the shape everything here expects, so a
        # provider that answers but cannot follow the format shows up as a
        # parse failure rather than a pass.
        prompt = 'Reply with only this JSON array: [{"ok":true}]'
        try:
            out = llm.call_model(prompt, PROBE_TOKENS, provider, config)
        except Exception as first:
            # A 429 from a shared upstream pool means busy, not broken, and
            # answering it once turns "try again in five seconds" into what
            # looks like a verdict on the model. Retry exactly once; if it
            # passes, say so, because "429 then fine" and "429 always" call
            # for completely different responses.
            if getattr(first, "status", None) != 429:
                raise
            # Two 429s, two waits. A shared pool clears in seconds; a
            # per-minute ceiling does not clear until the minute does, and
            # five seconds against Mistral's two-a-minute tier guarantees a
            # second 429 — which is how this probe spent a week reporting a
            # working provider as broken.
            # What the provider itself said about its limit. A 429 body is
            # usually four words; the headers carry the limit, the remainder
            # and the reset. Printed rather than interpreted — every theory
            # about Mistral's 429 so far has been wrong, and the answer is
            # sitting in a header nobody was reading.
            limits = {k: v for k, v in (getattr(first, "headers", None) or {}).items()
                      if "ratelimit" in k.lower().replace("-", "")
                      or k.lower() in ("retry-after",)}
            if limits:
                print("        %s said: %s" % (
                    label, ", ".join("%s=%s" % kv for kv in sorted(limits.items()))))

            own_ceiling = not SHARED_POOL.search(str(first))
            retry_after = 35 if own_ceiling else 5
            told = (limits.get("retry-after") or limits.get("Retry-After") or "").strip()
            if told.isdigit() and 0 < int(told) <= 120:
                retry_after = int(told)
            for token in str(first).replace("'", '"').split():
                if token.strip('",:').isdigit() and 0 < int(token.strip('",:')) <= 60:
                    retry_after = int(token.strip('",:'))
                    break
            print("  %-5s %-22s %-46s %s" % (
                "busy", label, model,
                "429 %s — retrying once in %ss" % (
                    "your own per-minute ceiling" if own_ceiling else "upstream pool",
                    retry_after)))
            time.sleep(retry_after)
            out = llm.call_model(prompt, PROBE_TOKENS, provider, config)
        ok = isinstance(out, list) and out and out[0].get("ok") is True
        detail = "answered" if ok else "answered, but not the asked-for shape: %r" % (out,)
        if ok:
            answered.append(label)
        print("  %-5s %-22s %-46s %s" % ("ok" if ok else "hmm", label, model, detail[:90]))
    except Exception as exc:
        message = str(exc)
        # The status comes off the exception, not out of the prose. A provider
        # that returns an error body gets its own sentence relayed verbatim and
        # the code never appears in the text — which is why the 404 branch below
        # sat dead while OpenRouter said "unavailable for free" in plain words.
        status = getattr(exc, "status", None)
        lowered = message.lower()
        missing = status == 404 or "decommission" in lowered or "not found" in lowered

        # Cloudflare puts the account id in the URL, so a wrong id and a retired
        # model produce the same 404. Naming only the model would send you to
        # fix something that is not broken — the id is the likelier of the two,
        # and much the cheaper to check.
        if missing and provider == "cloudflare":
            hint = "404 — check CLOUDFLARE_ACCOUNT_ID first (32 hex chars), then the model"
        elif missing:
            hint = "MODEL LOOKS RETIRED -> set %s in .env" % env_var
        elif status in (401, 403) or "unauthor" in lowered:
            hint = "key rejected"
        elif status == 429 and DAILY_CAP.search(message):
            when = reset_at(message)
            hint = "DAILY FREE QUOTA SPENT (the key works) — resets %s" % (
                when or "at midnight UTC")
        elif status == 429 and NO_ENTITLEMENT(getattr(exc, "headers", None)):
            hint = ("LIMIT IS ZERO — the key is valid and allowed no requests "
                    "at all. Not something waiting fixes: check the plan or "
                    "tier on the provider's console")
        elif status == 429:
            # Two different 429s again. A tier measured in requests per minute —
            # Mistral's free Experiment tier is two — returns this because the
            # probe asked twice inside five seconds, which is the probe's doing
            # and not a problem with anything.
            hint = ("rate limited (the key works) — %s"
                    % ("a busy upstream pool; a different slug is a different pool"
                       if SHARED_POOL.search(message)
                       else "your own per-minute ceiling. This probe asks twice "
                            "in five seconds, so a low-RPM free tier always "
                            "shows this and nothing is wrong"))
        elif status == 402 or "payment" in lowered:
            # Says the *model*, not the provider. A catalog lists what a
            # provider serves; it does not say which of those a free account may
            # reach, and the difference reads as "the free tier is gone" when it
            # is "that one is premium". Ollama Cloud answers 402 for its large
            # models and serves the smaller ones happily.
            hint = ("THIS MODEL IS NOT IN THE FREE TIER — pick another and set "
                    "%s; the key is fine" % env_var)
        elif status == 410 or "retirement" in lowered:
            hint = "BEING RETIRED by the vendor — remove it rather than wait"
        elif "unavailable for free" in lowered or "paid version" in lowered:
            hint = "NO LONGER FREE — pick another slug below and set %s in .env" % env_var
        else:
            hint = message[:70]
        # Not FAIL when the probe caused it. Mistral's free tier is two
        # requests a minute and this asks twice in five seconds, so the row
        # said FAIL above a message explaining that nothing was wrong — which
        # is a contradiction the reader has to resolve every single run.
        # `rpm` means "the probe caused it and nothing is wrong". A limit of
        # zero is the opposite of that, and calling it rpm printed "nothing is
        # wrong" over an account entitled to no requests — which is how a
        # broken provider stayed on this list for a week looking fine.
        verdict = "FAIL"
        if (status == 429 and not SHARED_POOL.search(message)
                and not DAILY_CAP.search(message)
                and not NO_ENTITLEMENT(getattr(exc, "headers", None))):
            verdict = "rpm"
        print("  %-5s %-22s %-46s %s" % (verdict, label, model, hint))

        if status == 402:
            print("        bash scripts/pick-model.sh %s" % provider)

        # Which models are free on OpenRouter changes, and guessing a slug is
        # how the last one went stale. Ask.
        if provider == "openrouter":
            try:
                import httpx
                catalog = httpx.get(
                    "https://openrouter.ai/api/v1/models",
                    headers={"Authorization": "Bearer " + config.openrouter_api_key},
                    timeout=20,
                ).json().get("data", [])
                free = []
                for m in catalog:
                    pricing = m.get("pricing") or {}
                    try:
                        paid = (float(pricing.get("prompt", "1")) != 0
                                or float(pricing.get("completion", "1")) != 0)
                    except (TypeError, ValueError):
                        continue
                    # Zero-priced is not the same as usable here. Lyria is
                    # free and outputs audio; listing it as a candidate for a
                    # provider that must return a JSON array would send the
                    # next person to debug a model that was never going to
                    # answer. Text in, text out, or it is not an option.
                    arch = m.get("architecture") or {}
                    outputs = arch.get("output_modalities") or ["text"]
                    inputs = arch.get("input_modalities") or ["text"]
                    # Text must be the ONLY output, not merely one of them:
                    # Lyria advertises ["text", "audio"] and a "contains text"
                    # test waves it straight through.
                    speaks_text = list(outputs) == ["text"] and "text" in inputs
                    if not paid and speaks_text and m.get("id"):
                        free.append((m["id"], m.get("context_length") or 0))
                if free:
                    # Every one of them, longest context first. The first cut
                    # sorted by name and kept twelve, which silently hid
                    # everything after "n" — including z-ai/glm-5.2:free, the
                    # model the run was actually using. A truncated list of
                    # options reads as the complete set of options.
                    print("        free on OpenRouter right now (%d) — put one in "
                          ".env as OPENROUTER_MODEL:" % len(free))
                    for candidate, ctx in sorted(free, key=lambda t: (-t[1], t[0])):
                        print("          %-56s %s ctx" % (candidate, ctx or "?"))
                    if DAILY_CAP.search(message):
                        # The list above is still worth printing — it is the
                        # current set — but the advice that usually follows it
                        # is wrong here, and wrong advice is worse than none.
                        print("        BUT: this 429 is your ACCOUNT's daily free "
                              "quota, not a busy pool.")
                        print("        Every slug above is equally spent. Changing "
                              "OPENROUTER_MODEL will not help today.")
                        if answered:
                            print("        Nothing is broken: %s answered, and the "
                                  "failover uses whichever does."
                                  % ", ".join(answered))
                        else:
                            print("        And nothing else answered either — that "
                                  "is the one worth acting on.")
                    else:
                        print("        Note: these share upstream pools, so a 429 "
                              "means busy — a different slug is a different pool.")
                        print("        Rather than guessing, let them answer for "
                              "themselves:")
                        print("          bash scripts/pick-openrouter-model.sh")
            except Exception as exc:
                print("        (could not list OpenRouter's free models: %s)" % exc)
PY
