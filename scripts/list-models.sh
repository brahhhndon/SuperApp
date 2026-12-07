#!/bin/bash
# What each provider is actually offering today, next to what you point at.
#
#     bash scripts/list-models.sh            # every provider with a key
#     bash scripts/list-models.sh groq       # just one
#
# The companion to check-llm-keys.sh, and a different question. That one asks
# "does what I have still work". This one asks "is there something better", and
# it asks the providers rather than a blog post — every list of free models on
# the internet is a snapshot of the month it was written, and this repo has
# already been wrong three times in one afternoon by trusting one.
#
# Nothing here changes anything. Model ids are settings: when you see one worth
# switching to, it is a PROVIDER_MODEL line in .env and `docker compose up -d`.

set -uo pipefail
CONTAINER="${CONTAINER:-super-app}"
ONLY="${1:-}"

docker exec -i -e ONLY="$ONLY" "$CONTAINER" python - <<'PY'
import json
import re
import os
import sys

sys.path.insert(0, "/app")

import httpx

from core import llm

only = (os.environ.get("ONLY") or "").strip().lower()
config = llm.LLMConfig.from_env()

# Where each provider lists what it serves, and how to read the answer.
#
# Cloudflare is the odd one: its catalog lives under an account path and
# comes back wrapped in `result`, and the ids carry an `@cf/` prefix that has
# to survive into the model constant.
CATALOGS = {
    "groq": ("https://api.groq.com/openai/v1/models", "data", "id"),
    "cerebras": ("https://api.cerebras.ai/v1/models", "data", "id"),
    "mistral": ("https://api.mistral.ai/v1/models", "data", "id"),
    "openrouter": ("https://openrouter.ai/api/v1/models", "data", "id"),
    "nvidia": ("https://integrate.api.nvidia.com/v1/models", "data", "id"),
    "opencode": ("https://opencode.ai/zen/v1/models", "data", "id"),
    # Native rather than the OpenAI-compatible path: /v1/models is not served
    # here, and /api/tags is what the cloud catalog actually answers on.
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

CURRENT = {p: getattr(llm, p.upper() + "_MODEL", "")
           for p in llm.FREE_PROVIDERS}


def free_only(provider, ident, row):
    """Whether a listed model costs nothing.

    Only OpenRouter says so in the listing, with a `:free` suffix and a pricing
    block. Everywhere else the whole catalog is free at the tier we are on,
    so filtering would hide models rather than help.
    """
    if provider != "openrouter":
        return True
    if ident.endswith(":free"):
        return True
    pricing = row.get("pricing") or {}
    # Zero only. `-1` is OpenRouter's marker for pricing decided at runtime —
    # what `openrouter/auto` and the other router models carry — and reading it
    # as free is how you end up recommending a model that bills. It listed
    # `openrouter/auto`, `openrouter/fusion` and four others as free.
    return (str(pricing.get("prompt", "1")) in ("0", "0.0")
            and str(pricing.get("completion", "1")) in ("0", "0.0"))


for provider in llm.FREE_PROVIDERS:
    if only and provider != only:
        continue
    key = config.key_for(provider)
    current = CURRENT.get(provider, "")
    label = llm._LABELS.get(provider, provider)

    print("── %s" % label)
    print("   using: %s" % (current or "(none)"))

    if not key:
        print("   no key set — nothing to ask")
        print()
        continue
    if provider not in CATALOGS:
        # Gemini and Cloudflare need their key in the URL or a different shape.
        # Named rather than silently skipped: "not listed here" is a fact worth
        # printing, and guessing an endpoint is how you get a confusing 404.
        print("   no catalog endpoint wired for this one — check its console")
        print()
        continue

    url, envelope, ident_key = CATALOGS[provider]
    # Cloudflare puts the account in the path. Formatted here rather than in
    # the table so the table stays a table.
    url = url.format(account=config.cloudflare_account_id) if "{account}" in url else url
    try:
        response = httpx.get(url, headers=_headers(provider, key), timeout=20.0)
        response.raise_for_status()
        rows = response.json().get(envelope) or []
        # A filter that matches nothing is indistinguishable from a provider
        # that hosts nothing, and the Cloudflare URL filters on a task name
        # that is theirs to rename. Ask again without it rather than report an
        # empty catalog.
        if not rows and "?" in url:
            response = httpx.get(url.split("?")[0], headers=_headers(provider, key),
                                    timeout=20.0)
            response.raise_for_status()
            rows = response.json().get(envelope) or []
    except Exception as exc:                       # noqa: BLE001
        print("   could not list: %s" % _safe(exc, key))
        print()
        continue

    ids = []
    for row in rows:
        ident = (row.get(ident_key) or "")
        # Gemini returns "models/gemini-3.5-flash-lite"; GEMINI_MODEL holds the
        # bare name, so without this every row reads as unfamiliar and the
        # "not in the catalog any more" warning fires on a current model.
        if provider == "gemini" and ident.startswith("models/"):
            ident = ident[len("models/"):]
        if ident and free_only(provider, ident, row):
            ids.append(ident)
    ids.sort()

    if current and current not in ids:
        # The whole reason to run this. A model that has left the catalog
        # still answers for a while at some providers and then stops.
        print("   !! what you are using is NOT in the catalog any more")

    print("   offered: %s" % len(ids))
    for ident in ids[:40]:
        print("     %s%s" % ("* " if ident == current else "  ", ident))
    if len(ids) > 40:
        print("     … and %s more" % (len(ids) - 40))
    print()

print("Model ids are settings. To switch one:")
print("  nano <app-dir>/.env      # PROVIDER_MODEL=...")
print("  docker compose up -d                        # no rebuild needed")
PY
