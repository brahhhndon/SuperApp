#!/bin/bash
# Ask one provider's models which of them will actually answer.
#
#     bash scripts/pick-model.sh ollama
#     bash scripts/pick-model.sh nvidia
#
# A catalog says what a provider *serves*. It does not say which of those a
# free account may reach, and the gap between those two is where every model
# choice in this repo has gone wrong so far — `qwen3.5:397b` is in Ollama
# Cloud's catalog and answers 402 for a free key.
#
# So this asks. Each candidate gets a small prompt shaped like the real ones,
# and a model that replies but cannot hold a JSON array fails here rather than
# in production.
#
# OpenRouter has its own version with pool-specific advice:
#     bash scripts/pick-openrouter-model.sh

set -uo pipefail
CONTAINER="${CONTAINER:-super-app}"
PROVIDER="${1:-}"

[ -n "$PROVIDER" ] || { echo "usage: pick-model.sh <provider>"; exit 1; }

docker exec -i -e PROVIDER="$PROVIDER" "$CONTAINER" python - <<'PY'
import os
import re
import sys
import time

sys.path.insert(0, "/app")

import httpx

from core import llm

provider = os.environ["PROVIDER"].strip().lower()

# Where each provider lists what it serves, and where to ask it something.
# Same table as list-models.sh; kept here rather than imported because these
# scripts are piped into the container one at a time and share no module.
CATALOGS = {
    "groq": ("https://api.groq.com/openai/v1/models", "data", "id"),
    "cerebras": ("https://api.cerebras.ai/v1/models", "data", "id"),
    "mistral": ("https://api.mistral.ai/v1/models", "data", "id"),
    "nvidia": ("https://integrate.api.nvidia.com/v1/models", "data", "id"),
    "opencode": ("https://opencode.ai/zen/v1/models", "data", "id"),
    "ollama": ("https://ollama.com/api/tags", "models", "name"),
    # Under the account rather than at /v1/models, wrapped in `result`, and the
    # id field is `name` with the @cf/ prefix already on it. Worth wiring
    # because this catalog turns over weekly — Cloudflare ships models
    # constantly and retires them without notice, which is the one provider
    # here where "what is on offer" genuinely changes between checks.
    "cloudflare": ("https://api.cloudflare.com/client/v4/accounts/{account}/ai/models/search"
                   "?task=Text%20Generation&per_page=200", "result", "name"),
    # Gemini does not take a bearer token. Its key goes in the x-goog-api-key
    # header, as core/llm.py sends it — never the query string: Google's
    # newer keys are refused there (401), and the error that follows printed
    # the URL, key and all (2026-10-25). See _headers and _safe below.
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/models"
               "?pageSize=200", "models", "name"),
}


def _headers(provider, key):
    """How each provider takes its key: a header, never the URL."""
    if provider == "gemini":
        return {"x-goog-api-key": key}
    return {"Authorization": "Bearer " + key}


def _safe(text, key):
    """Error text fit to print: the key, and any key= in a URL, removed."""
    text = str(text)
    if key:
        text = text.replace(key, "[key]")
    return re.sub(r"(key=)[^&\s'\"]+", r"\1[hidden]", text)
CHAT = {
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "cerebras": "https://api.cerebras.ai/v1/chat/completions",
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
    "opencode": "https://opencode.ai/inference/openai/v1/chat/completions",   # the catalog's base_url
    "ollama": "https://ollama.com/v1/chat/completions",
    "cloudflare": ("https://api.cloudflare.com/client/v4/accounts/{account}"
                   "/ai/v1/chat/completions"),
}

if provider not in CATALOGS:
    print("no catalog wired for %r — known: %s"
          % (provider, ", ".join(sorted(CATALOGS))))
    sys.exit(1)

config = llm.LLMConfig.from_env()
key = config.key_for(provider)
if not key:
    print("no key set for %s" % provider)
    sys.exit(1)

url, envelope, ident_key = CATALOGS[provider]
# Cloudflare's catalog is under the account; left as "{account}" it was a
# 404 every time (seen 2026-10-25).
if "{account}" in url:
    url = url.format(account=config.cloudflare_account_id)
headers = _headers(provider, key)

try:
    listing = httpx.get(url, headers=headers, timeout=20.0)
    listing.raise_for_status()
    rows = listing.json().get(envelope) or []
    # See list-models.sh: a task filter that matches nothing reads exactly like
    # a provider that hosts nothing.
    if not rows and "?" in url:
        listing = httpx.get(url.split("?")[0], headers=headers, timeout=20.0)
        listing.raise_for_status()
        rows = listing.json().get(envelope) or []
except Exception as exc:                            # noqa: BLE001
    print("could not list %s: %s" % (provider, _safe(exc, key)))
    sys.exit(1)

# Catalogs list everything a provider hosts, and most of it does not answer
# chat. NVIDIA NIM offered eighty models: embedders, rerankers, vision-language
# models, OCR, translation, safety classifiers, an image generator and a video
# detector. Probing those costs a minute of timeouts each and produces failures
# that mean nothing — the translation model dutifully translated the prompt.
#
# Matched on the name, which is a heuristic, so the count is printed rather
# than the list being silently shortened. Anything skipped can still be set by
# hand; this only decides what is worth asking.
import re as _re

NOT_CHAT = _re.compile(
    r"embed|rerank|retriev|-vlm|vision|ocr|clip|translate|riva|"
    r"guard|safety|content-safety|topic-control|reward|parse|deplot|kosmos|"
    r"diffusion|video|image|tts|whisper|speech|lyria|neva|vila",
    _re.I)

def _ident(row):
    value = row.get(ident_key) or ""
    if provider == "gemini" and value.startswith("models/"):
        value = value[len("models/"):]
    return value


everything = sorted({_ident(row) for row in rows if row.get(ident_key)})
candidates = [m for m in everything if not NOT_CHAT.search(m)]
skipped = len(everything) - len(candidates)
current = getattr(llm, provider.upper() + "_MODEL", "")

# The same shape the real pipeline asks for. A model that chats happily and
# cannot produce a bare JSON array is no use to any caller in this repo.
PROMPT = ('Reply with ONLY a JSON array of the two words in this sentence that '
          'are colors: "the red door and the blue chair". No prose.')

# The same 400 check-llm-keys.sh uses, and for the reason written beside it
# there: a reasoning model spends its budget thinking before it emits any
# content, so a tight ceiling truncates the answer and the probe reports a
# working model as broken. This script asked for 60 and failed four models
# that way — gpt-oss and two nemotrons — with one of them cut off mid-array at
# `["red","blue`, which is the tell.
#
# A probe that starves the model is testing itself.
PROBE_TOKENS = 400

print("%s — %s chat candidates%s, current: %s\n"
      % (provider, len(candidates),
         " (%s skipped as not chat models)" % skipped if skipped else "",
         current or "(none)"))

# Gemini's chat call is its own shape (generateContent), not wired here. Say
# so rather than fail: set GEMINI_MODEL and run check-llm-keys.sh to test one.
if provider not in CHAT:
    print("  no chat probe wired for %s; the catalog above is what it offers." % provider)
    print("  To try one: bash scripts/set-env.sh %s_MODEL=<id>, docker compose up -d,"
          " then bash scripts/check-llm-keys.sh" % provider.upper())
    sys.exit(0)

usable = []
absent = []
for model in candidates:
    try:
        chat_url = CHAT[provider]
        if "{account}" in chat_url:
            chat_url = chat_url.format(account=config.cloudflare_account_id)
        response = httpx.post(
            chat_url, headers=headers, timeout=45.0,
            json={"model": model, "max_tokens": PROBE_TOKENS,
                  "messages": [{"role": "user", "content": PROMPT}]})
    except Exception as exc:                        # noqa: BLE001
        print("  %-46s could not reach it: %s" % (model, _safe(exc, key)[:40]))
        continue

    if response.status_code == 402:
        print("  %-46s premium — not in the free tier" % model)
        continue
    if response.status_code == 429:
        print("  %-46s rate limited (try again shortly)" % model)
        continue
    if response.status_code == 404:
        # Listed but not deployed for this account. Fifty of NVIDIA's eighty
        # were this, and printing each one buries the four that worked.
        absent.append(model)
        continue
    if response.status_code >= 400:
        detail = ""
        try:
            detail = str(response.json())[:60]
        except Exception:                           # noqa: BLE001
            detail = response.text[:60]
        print("  %-46s %s %s" % (model, response.status_code, _safe(detail, key)))
        continue

    text = ""
    try:
        text = ((response.json().get("choices") or [{}])[0]
                .get("message") or {}).get("content", "")
        # Some models answer with content parts rather than one string.
        if isinstance(text, list):
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        parsed = llm.parse_json_array(text or "")
    except Exception:                               # noqa: BLE001
        parsed = None

    if parsed:
        marker = " (current)" if model == current else ""
        print("  %-46s ANSWERED, held the array%s" % (model, marker))
        usable.append(model)
    elif str(text or "").strip().startswith("["):
        # Started an array and did not finish it. With 400 tokens that is a
        # model that will not stop talking, not one that ran out of room.
        print("  %-46s started an array and ran on" % model)
    else:
        print("  %-46s answered, but not as a JSON array" % model)

    time.sleep(0.6)     # a low-RPM free tier will 429 on a tight loop

print()
if absent:
    print("%s listed but not deployed for this key (404)." % len(absent))
    print()
if usable:
    print("Usable (%s):" % len(usable))
    for model in usable:
        print("  %s" % model)
    print()
    print("Set one with:")
    print("  bash scripts/set-env.sh %s_MODEL=%s" % (provider.upper(), usable[0]))
    print("  docker compose up -d")
else:
    print("Nothing answered. If they were all 402, this provider's free tier")
    print("does not cover any of its catalog — clear its key and skip it.")
PY
