"""Regression test for the one piece of judgment in check_llm_keys.py: telling
a truncated-but-authenticated response apart from a genuinely bad key.

Found live, not hypothetically: Groq's model (a reasoning model) burned its
whole token budget on a reasoning trace under the script's original 20-token
cap, so parse_json_array() correctly raised "did not contain a JSON array" —
but that error only happens *after* a successful HTTP round trip, meaning the
key was fine all along. The classifier below is what stops that from being
reported as a bad key.
"""

import importlib.util
import os
import sys

_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "check_llm_keys.py"
)
_spec = importlib.util.spec_from_file_location("check_llm_keys", _PATH)
check_llm_keys = importlib.util.module_from_spec(_spec)
sys.modules["check_llm_keys"] = check_llm_keys
_spec.loader.exec_module(check_llm_keys)


def test_the_exact_message_seen_in_production_is_a_format_error():
    """This literal string is what Groq's gpt-oss-120b produced against the
    original 20-token validation prompt — pinned so a future prompt-wording
    change in llm_providers.py can't silently break the classification."""
    assert check_llm_keys._is_format_error("Model response did not contain a JSON array") is True


def test_the_other_parse_json_array_message_is_also_a_format_error():
    assert check_llm_keys._is_format_error("Model response was not valid JSON") is True


def test_real_api_errors_are_never_misclassified_as_format_errors():
    genuine_failures = [
        "Invalid API Key",
        "Payment required to access this resource. Visit your billing tab.",
        "GROQ_API_KEY is not configured",
        "rate limit exceeded",
        "unexpected error: Connection timed out",
    ]
    for message in genuine_failures:
        assert check_llm_keys._is_format_error(message) is False, message


def test_max_tokens_is_generous_enough_for_a_reasoning_preamble():
    """The other half of the fix — the classifier is a safety net, but a
    larger budget should mean it rarely needs to fire at all."""
    assert check_llm_keys._MAX_TOKENS >= 200


def test_the_newer_parse_failures_are_still_format_errors():
    """`parse_json_array` used to report every unusable reply as "did not
    contain a JSON array". It now distinguishes a truncated reply and an empty
    one, because they have different fixes — but all of them still mean the API
    call itself succeeded, so none of them says anything about the key."""
    assert check_llm_keys._is_format_error(
        "Model response was cut off before any complete item") is True
    assert check_llm_keys._is_format_error("Model returned an empty response") is True
    # And a genuine transport failure still is not one.
    assert check_llm_keys._is_format_error("Groq API error (401): invalid key") is False
