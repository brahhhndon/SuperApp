"""What a model call cost, in dollars (the dollar ledger, AI review Nov 19 #4).

`core/budget.py` counts calls, and a call cap is not a cost cap: 60 Opus
requests an hour at up to 8,000 output tokens each is about $9.60 of output
alone. So every ai_log row now carries what it cost, priced from the four
token counts Anthropic reports (input, output, cache reads, cache writes),
and `core/budget.py` refuses a paid Claude request once the day's total
reaches `AI_DAILY_DOLLAR_CAP`.

Prices are dollars per million tokens, from Anthropic's pricing page as read
on 2026-11-19, and again on 2026-12-23 for the 5.6 models
(platform.claude.com/docs/en/about-claude/pricing.md):

  model              input  output  cache read        5-minute cache write
  claude-opus-5-6    $4     $20     $0.20 (0.05x)     $5 (1.25x)
  claude-sonnet-5-6  $2     $10     $0.10 (0.05x)     $2.50 (1.25x)
  claude-opus-5-5    $4     $20     $0.20 (0.05x)     $5 (1.25x)
  claude-sonnet-5-5  $2     $10     $0.10 (0.05x)     $2.50 (1.25x)
  claude-haiku-5-5   $0.10  $0.50   $0.01 (0.1x)      $0.125 (1.25x)   prompt up to 100K tokens
                     $0.50  $2.50   $0.05 (0.1x)      $0.625 (1.25x)   prompt over 100K tokens

And the models a refused request can be re-run on (`fallbacks: "default"`
picks one; Anthropic's model table, cached 2026-11-03). Their cache-read rate
is as stated there where it is stated, and taken as 0.1x where it is not
(Opus 5, Opus 4.8, Sonnet 5):

  claude-fable-5-1, claude-mythos-5-1       $10  $50    cache read $0.25
  claude-fable-5                            $10  $50    cache read $1
  claude-fable-5-2, claude-mythos-5-2       $8   $40    cache read $0.20
  claude-opus-5, claude-opus-4-8            $5   $25
  claude-sonnet-5                           $2   $10

A one-hour cache write is 2x input. The app writes only five-minute caches
(`cache_control: {"type": "ephemeral"}`), but a response that reports
`usage.cache_creation.ephemeral_1h_input_tokens` is priced at 2x all the same.
Haiku 5.5's tier is decided per request by the whole prompt, cache reads and
writes included ("Each request is priced on its own").

Every other provider here is a free tier and costs $0. A Claude id missing
from the table is priced as Fable 5.1 ($10/$50), the dearest model in the
table, so a new model is over-counted against the cap rather than waved
through it, as long as nothing newer costs more than Fable 5.1. Until Nov 20
the fallback price was Opus 5.5's, and Money's refusal fallback could land on
Opus 5 or a Fable model and be under-counted (second review Nov 20, #4).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

# (input, output, cache-read multiplier) per million tokens.
_Price = Tuple[float, float, float]

PRICES: Dict[str, _Price] = {
    "claude-opus-5-6": (4.0, 20.0, 0.05),
    "claude-sonnet-5-6": (2.0, 10.0, 0.05),
    "claude-opus-5-5": (4.0, 20.0, 0.05),
    "claude-sonnet-5-5": (2.0, 10.0, 0.05),
    "claude-haiku-5-5": (0.10, 0.50, 0.1),
    # Fallback targets and older ids (see the docstring).
    "claude-fable-5-2": (8.0, 40.0, 0.025),
    "claude-mythos-5-2": (8.0, 40.0, 0.025),
    "claude-fable-5-1": (10.0, 50.0, 0.025),
    "claude-mythos-5-1": (10.0, 50.0, 0.025),
    "claude-fable-5": (10.0, 50.0, 0.1),
    "claude-opus-5": (5.0, 25.0, 0.1),
    "claude-opus-4-8": (5.0, 25.0, 0.1),
    "claude-sonnet-5": (2.0, 10.0, 0.1),
}
# Haiku 5.5 over a 100K-token prompt.
LONG_PROMPT_TOKENS = 100_000
LONG_PROMPT_PRICES: Dict[str, _Price] = {
    "claude-haiku-5-5": (0.50, 2.50, 0.1),
}
CACHE_WRITE_5M = 1.25
CACHE_WRITE_1H = 2.0
UNKNOWN_CLAUDE = "claude-fable-5-1"


def model_id(label: str) -> str:
    """The model id out of an ai_log label: "claude:claude-sonnet-5-5" and
    "groq:openai/gpt-oss-120b" carry the provider first; call_personal and
    Money log the bare id."""
    label = (label or "").strip()
    head, sep, rest = label.partition(":")
    if sep and "/" not in head and not head.startswith("claude-"):
        return rest
    return label


def is_paid(label: str) -> bool:
    """A Claude model: the only paid calls the app makes."""
    return model_id(label).startswith("claude-")


def family(model: str) -> str:
    """The table's id for `model`: itself, or the entry it is a dated snapshot
    or variant of ("claude-haiku-5-5-20261015" is Haiku 5.5). Matched exactly
    before, so a snapshot id in a response was priced as Opus, 40 times a
    Haiku call, and the cap tripped early (review Nov 20, lower priority).
    Only a date (eight digits or more) or an `@` version counts as a snapshot, so a new
    model whose id begins with a known one ("claude-opus-5-7" after
    "claude-opus-5") is unknown and priced as the dearest, not as Opus 5."""
    if model in PRICES:
        return model
    for known in sorted(PRICES, key=len, reverse=True):
        rest = model[len(known):]
        if model.startswith(known) and (rest.startswith("@") or (rest[:1] == "-" and len(rest) >= 9 and rest[1:].isdigit())):
            return known
    return model


def _prices(model: str, prompt_tokens: int) -> Optional[_Price]:
    if not model.startswith("claude-"):
        return None
    model = family(model)
    if prompt_tokens > LONG_PROMPT_TOKENS and model in LONG_PROMPT_PRICES:
        return LONG_PROMPT_PRICES[model]
    return PRICES.get(model) or PRICES[UNKNOWN_CLAUDE]


def cost(label: str, tokens_in: int = 0, tokens_out: int = 0, cache_read: int = 0,
         cache_write: int = 0, cache_write_1h: int = 0) -> float:
    """Dollars for one request. `tokens_in` is everything the model read,
    cache reads and writes included (ai_log's meaning); `cache_write` is all
    cache writes, of which `cache_write_1h` were one-hour ones."""
    model = model_id(label)
    tokens_in, tokens_out = max(0, int(tokens_in or 0)), max(0, int(tokens_out or 0))
    cache_read, cache_write = max(0, int(cache_read or 0)), max(0, int(cache_write or 0))
    cache_write_1h = min(cache_write, max(0, int(cache_write_1h or 0)))
    price = _prices(model, tokens_in)
    if price is None:
        return 0.0
    per_in, per_out, read_x = price
    uncached = max(0, tokens_in - cache_read - cache_write)
    dollars = (uncached * per_in + tokens_out * per_out + cache_read * per_in * read_x
               + (cache_write - cache_write_1h) * per_in * CACHE_WRITE_5M
               + cache_write_1h * per_in * CACHE_WRITE_1H) / 1_000_000
    return round(dollars, 6)


def attempts(usage: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each attempt of a request that took more than one, from `usage.iterations`, else [].

    When a refusal is re-run on another model, the top-level counts are only the attempt that answered, and a
    decline partway through its answer is billed too (Anthropic's server-side fallback pricing page, read
    Dec 25). A declined attempt reports its tokens whether or not it is billed, so the sum can be a little
    high: right for a cap."""
    tries = usage.get("iterations")
    tries = [t for t in tries if isinstance(t, dict) and "input_tokens" in t] if isinstance(tries, list) else []
    return tries if len(tries) > 1 else []


def cost_of_response(data: Any, fallback_model: str = "") -> float:
    """Dollars for one Anthropic response body, from its own `model` (which
    names the fallback model when a refusal was re-run) and `usage`."""
    if not isinstance(data, dict):
        return 0.0
    usage = data.get("usage")
    if not isinstance(usage, dict) or not ("input_tokens" in usage or "output_tokens" in usage):
        return 0.0
    model = str(data.get("model") or fallback_model or "")
    tries = attempts(usage)
    if tries:
        return round(sum(cost_of_response({"model": t.get("model") or model, "usage": t}) for t in tries), 6)
    read = usage.get("cache_read_input_tokens") or 0
    write = usage.get("cache_creation_input_tokens") or 0
    detail = usage.get("cache_creation")
    write_1h = detail.get("ephemeral_1h_input_tokens") or 0 if isinstance(detail, dict) else 0
    try:
        tokens_in = int(usage.get("input_tokens") or 0) + int(read) + int(write)
        return cost(model, tokens_in, int(usage.get("output_tokens") or 0), int(read), int(write), int(write_1h))
    except (TypeError, ValueError):
        return 0.0
