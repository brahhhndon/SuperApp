#!/usr/bin/env python3
"""Confirms each Discoveries API key actually authenticates — not just that
it's present in .env, but that the provider accepts it.

Run this wherever the real .env lives — this Mac if you've created one here,
or on the server via `docker compose exec date-night python scripts/check_llm_keys.py`.

Makes one minimal live request per configured key, through the exact same
call_groq/call_gemini/call_cerebras/call_mistral/call_claude functions the
real Discoveries pipeline uses — so a pass here means the actual production
code path works, not just that the key looks well-formed. Never prints a key
value, only pass/fail and the provider's own error message on failure.

One wrinkle worth knowing about: parse_json_array() raises the same
ProviderError whether the HTTP call itself failed (bad key, no quota) or the
call succeeded but the model's reply didn't parse as JSON. Those are very
different outcomes — the second one means the key authenticated fine, the
model just didn't follow the validation prompt. Groq's model (GROQ_MODEL,
openai/gpt-oss-120b) is a reasoning model that can burn its whole token
budget on a reasoning trace before ever emitting the answer, so a tight
max_tokens is the likely cause if you see this, not the key. This script
distinguishes the two by message text (see _is_format_error) so a truncated
reasoning trace doesn't get reported as a bad key.

Usage:
    python3 scripts/check_llm_keys.py
"""

import sys

sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])

from app.config import settings  # noqa: E402
from app.services import llm_providers as lp  # noqa: E402

# A trivial prompt every provider can satisfy — this is checking "does the key
# authenticate," not "can the model follow complex instructions." Generous
# max_tokens for the same reason: enough room that a reasoning model's
# preamble doesn't eat the budget before it reaches the actual answer.
_PROMPT = "Respond with ONLY this exact JSON array, nothing else: []"
_MAX_TOKENS = 300

_PROVIDERS = [
    ("Groq", "groq_api_key", lp.call_groq),
    ("Gemini", "gemini_api_key", lp.call_gemini),
    ("Cerebras", "cerebras_api_key", lp.call_cerebras),
    ("Mistral", "mistral_api_key", lp.call_mistral),
    ("Claude", "anthropic_api_key", lp.call_claude),
]

# parse_json_array's own wording for "the call succeeded but the response
# wasn't parseable JSON" — see app/services/llm_providers.py. Distinct enough
# from any provider's own error-body text that it won't be mistaken for one.
_FORMAT_ERROR_MARKERS = (
    "did not contain a JSON array",
    "was not valid JSON",
    # Added when `parse_json_array` learned to tell these apart. A reply cut off
    # by the output budget is the same *kind* of outcome — the call succeeded,
    # the key works, the text was unusable — so it must not read here as a dead
    # provider.
    "was cut off",
    "returned an empty response",
)


def _is_format_error(message: str) -> bool:
    """True if this ProviderError means "the API call succeeded, but the
    reply wasn't parseable JSON" — as opposed to the request itself failing
    (bad key, no quota, rate limited). Only the latter says anything about
    whether the key works."""
    return any(marker in message for marker in _FORMAT_ERROR_MARKERS)


def main() -> int:
    print("Checking Discoveries LLM provider keys...\n")

    any_working = False
    any_configured = False

    for label, setting_name, call in _PROVIDERS:
        key = getattr(settings, setting_name)
        if not key:
            print("  {:<10} not set".format(label))
            continue

        any_configured = True
        try:
            call(_PROMPT, max_tokens=_MAX_TOKENS)
            print("  {:<10} ✓ key works".format(label))
            any_working = True
        except lp.ProviderError as exc:
            if _is_format_error(str(exc)):
                # The request reached the provider and got a response back —
                # that only happens with a valid, authenticated key. The
                # model just didn't reply in the exact format asked for,
                # which this script doesn't need to insist on.
                print("  {:<10} ✓ key works (response wasn't the expected format, which is fine)".format(label))
                any_working = True
            else:
                print("  {:<10} ✗ {}".format(label, exc))
        except Exception as exc:
            print("  {:<10} ✗ unexpected error: {}".format(label, exc))

    print()
    if not any_configured:
        print("Nothing configured. Discoveries' \"Check now\" will run but every tier will")
        print("report every provider as \"not configured\" — see .env.example for where to")
        print("get a free key from each of Groq, Gemini, Cerebras, or Mistral.")
        return 1
    if not any_working:
        print("Every configured key failed. Discoveries needs at least one working provider")
        print("to extract anything — the errors above are each provider's own reason.")
        return 1

    print("At least one provider is working — Discoveries can extract candidates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
