#!/bin/bash
# Try every free OpenRouter model until enough of them answer, and report which.
#
#     bash scripts/pick-openrouter-model.sh
#
# Exists because picking this slug by hand has now failed three times in a row:
# two were no longer free, and the third sits on an upstream pool that is
# saturated. The catalog says what is free; it does not say what will answer.
# Only asking does, and asking is cheap when the answers cost nothing.
#
# Each candidate gets the same prompt the real pipeline uses, so a model that
# replies but cannot hold a JSON array fails here rather than in production.
set -uo pipefail
CONTAINER="${CONTAINER:-super-app}"
WANT="${WANT:-3}"

docker exec -i "$CONTAINER" python - "$WANT" <<'PY'
import json
import sys
import time

sys.path.insert(0, "/app")

import httpx

from core import llm

want = int(sys.argv[1]) if len(sys.argv) > 1 else 3
config = llm.LLMConfig.from_env()
if not config.openrouter_api_key:
    print("OPENROUTER_API_KEY is not set — nothing to test.")
    raise SystemExit(1)

catalog = httpx.get(
    "https://openrouter.ai/api/v1/models",
    headers={"Authorization": "Bearer " + config.openrouter_api_key},
    timeout=25,
).json().get("data", [])

candidates = []
for m in catalog:
    pricing = m.get("pricing") or {}
    try:
        if (float(pricing.get("prompt", "1")) != 0
                or float(pricing.get("completion", "1")) != 0):
            continue
    except (TypeError, ValueError):
        continue
    arch = m.get("architecture") or {}
    # Text has to be the only output: Lyria is free and returns audio, and it
    # lists "text" alongside it.
    if list(arch.get("output_modalities") or ["text"]) != ["text"]:
        continue
    if "text" not in (arch.get("input_modalities") or ["text"]):
        continue
    if m.get("id"):
        candidates.append((m["id"], m.get("context_length") or 0))

candidates.sort(key=lambda t: (-t[1], t[0]))
print("%d free text models to try, largest context first.\n" % len(candidates))

PROMPT = 'Reply with only this JSON array: [{"ok":true}]'
working = []
for slug, ctx in candidates:
    try:
        # Bypass llm.call_model's provider dispatch: that reads
        # OPENROUTER_MODEL, and the whole point here is to try a slug that is
        # not the configured one.
        response = httpx.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": "Bearer " + config.openrouter_api_key,
                     "Content-Type": "application/json"},
            json={"model": slug, "max_tokens": 400,
                  "messages": [{"role": "user", "content": PROMPT}]},
            timeout=60,
        )
        if response.status_code != 200:
            body = response.json() if response.text.strip().startswith("{") else {}
            note = ((body.get("error") or {}).get("message")
                    or "HTTP %s" % response.status_code)
            state = "busy" if response.status_code == 429 else "FAIL"
            print("  %-5s %-56s %s" % (state, slug, str(note)[:60]))
            continue
        # A 200 is not a promise of the usual shape — nemotron-3-ultra returned
        # one with no "choices" at all, and letting the KeyError escape reported
        # the diagnosis as the bare string 'choices'. Say what actually arrived.
        payload = response.json()
        choices = payload.get("choices")
        if not choices:
            print("  %-5s %-56s %s" % (
                "FAIL", slug,
                "200 but no choices: %s" % json.dumps(payload)[:60]))
            time.sleep(2)
            continue
        text = ((choices[0].get("message") or {}).get("content") or "").strip()
        # core's own parser, not a lookalike: a model that answers in a shape
        # this tolerates but production does not is a failure worth seeing here.
        try:
            parsed = llm.parse_json_array(text)
        except Exception:
            parsed = None
        good = (isinstance(parsed, list) and parsed
                and isinstance(parsed[0], dict) and parsed[0].get("ok") is True)
        print("  %-5s %-56s %s" % (
            "ok" if good else "hmm", slug,
            "answered, %s ctx" % ctx if good else "answered but not as asked: %r" % text[:40]))
        if good:
            working.append(slug)
            if len(working) >= want:
                break
    except Exception as exc:
        print("  %-5s %-56s %s" % ("FAIL", slug, str(exc)[:60]))
    # OpenRouter limits requests per minute per account, and tripping that
    # would make every remaining candidate look broken.
    time.sleep(2)

print()
if working:
    print("Put this in .env, then `docker compose up -d` — NOT `restart`,")
    print("which replays the environment the container was created with:")
    print()
    print("    OPENROUTER_MODEL=%s" % working[0])
    if len(working) > 1:
        print()
        print("Backups if that pool gets busy: %s" % ", ".join(working[1:]))
else:
    print("Nothing free answered. OpenRouter is worth dropping — clear")
    print("OPENROUTER_API_KEY and the other five providers carry on unchanged.")
PY
