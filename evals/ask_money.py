"""Ask Money: Opus 5.5 at effort low against Sonnet 5.5 at medium, by cost per
correct answer (AI model review, Nov 19 2026, item 9).

Twenty-three question shapes (evals/ask_money_questions.json) are asked of each
model through Ask Money's own tool loop, against a database this script seeds
with made-up purchases in a temporary folder. No real account, purchase or
name is sent anywhere, and the app's own Money database and ai_log are not
touched. Each expected figure (`key`) is added up from PURCHASES below, never
by Ask Money's own tools: a tool that leaves something out must not mark its
own answer right. An answer is correct when its headline is within 50 cents of
the figure: its first figure, or a number in its summary. A right number
further down, under a wrong headline, is a wrong answer.

It makes live calls (about 46 questions, each a loop of up to 8 requests) and
costs roughly a dollar or two. That spend is not in the app's ai_log (this run
logs to a temporary file), so the daily dollar cap neither sees nor stops
it: run it on a day the cap has a couple of dollars of room. It needs
ANTHROPIC_API_KEY, so run it on the server, from the checkout, as the app's user:

    cd <app-dir> && tar -c evals/ask_money.py evals/ask_money_questions.json | docker exec -i -u 99:100 super-app sh -c 'rm -rf /tmp/ask-eval && mkdir -p /tmp/ask-eval && tar -x -C /tmp/ask-eval && python /tmp/ask-eval/evals/ask_money.py'

Prints one line per question per model, then for each model: correct out of
23, dollars spent (from the usage each response reported, at list prices) and
dollars per correct answer. Keep whichever answers correctly more cheaply;
MONEY_AGENT_MODEL and MONEY_AGENT_EFFORT in .env pick it. `--models` takes other pairs, e.g.
`--models claude-sonnet-5-5:low,claude-sonnet-5-5:medium`.
"""

from __future__ import annotations

import argparse
import base64
import functools
import json
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "ask_money_questions.json"
TOLERANCE = 0.5
DEFAULT_MODELS = "claude-opus-5-5:low,claude-sonnet-5-5:medium"


# ── The seeded database ──────────────────────────────────────────────────────

def _tx(n: int, account: str, amount: float, day: str, merchant: str, primary: str, detailed: str) -> Dict[str, Any]:
    """One transaction as Plaid's /transactions/sync sends it."""
    slug = merchant.lower().replace(" ", "-").replace("'", "")
    return {
        "transaction_id": "eval-{}".format(n), "account_id": account, "amount": amount,
        "iso_currency_code": "USD", "unofficial_currency_code": None, "date": day, "authorized_date": day,
        "authorized_datetime": None, "datetime": None, "name": merchant.upper(), "merchant_name": merchant,
        "merchant_entity_id": "ent-" + slug, "logo_url": None, "website": None,
        "location": {"address": None, "city": "New York", "region": "NY", "postal_code": None, "country": "US",
                     "lat": None, "lon": None, "store_number": None},
        "payment_channel": "in store", "pending": False, "pending_transaction_id": None,
        "personal_finance_category": {"primary": primary, "detailed": detailed, "confidence_level": "VERY_HIGH"},
        "merchant_category_code": None, "counterparties": [],
    }


FOOD, TRANSPORT, ENT, SHOP, RENT, INCOME, TRAVEL = (
    "FOOD_AND_DRINK", "TRANSPORTATION", "ENTERTAINMENT", "GENERAL_MERCHANDISE", "RENT_AND_UTILITIES",
    "INCOME", "TRAVEL")

PURCHASES: List[Tuple[str, float, str, str, str, str]] = [
    # (account, amount, date, merchant, primary, detailed)
    *[("card", 6.50, "2026-10-{:02d}".format(d), "Blue Bottle", FOOD, "FOOD_AND_DRINK_COFFEE")
      for d in (1, 2, 6, 8, 13, 15, 20, 27)],
    *[("card", 6.50, "2026-09-{:02d}".format(d), "Blue Bottle", FOOD, "FOOD_AND_DRINK_COFFEE") for d in (3, 10, 17)],
    ("card", 5.75, "2026-11-03", "Blue Bottle", FOOD, "FOOD_AND_DRINK_COFFEE"),
    ("card", 92.40, "2026-10-03", "Lilia", FOOD, "FOOD_AND_DRINK_RESTAURANT"),
    ("card", 138.00, "2026-10-17", "Via Carota", FOOD, "FOOD_AND_DRINK_RESTAURANT"),
    ("card", 76.25, "2026-09-12", "Dhamaka", FOOD, "FOOD_AND_DRINK_RESTAURANT"),
    ("card", 210.00, "2026-08-22", "Torrisi", FOOD, "FOOD_AND_DRINK_RESTAURANT"),
    ("card", 84.12, "2026-10-05", "Whole Foods", FOOD, "FOOD_AND_DRINK_GROCERIES"),
    ("card", 102.33, "2026-10-19", "Whole Foods", FOOD, "FOOD_AND_DRINK_GROCERIES"),
    ("card", 45.10, "2026-10-26", "Trader Joe's", FOOD, "FOOD_AND_DRINK_GROCERIES"),
    ("card", 95.00, "2026-09-14", "Whole Foods", FOOD, "FOOD_AND_DRINK_GROCERIES"),
    ("card", 61.80, "2026-09-28", "Trader Joe's", FOOD, "FOOD_AND_DRINK_GROCERIES"),
    ("card", 23.40, "2026-10-08", "Uber", TRANSPORT, "TRANSPORTATION_TAXIS_AND_RIDE_SHARES"),
    ("card", 31.75, "2026-10-21", "Uber", TRANSPORT, "TRANSPORTATION_TAXIS_AND_RIDE_SHARES"),
    ("card", 18.20, "2026-10-30", "Lyft", TRANSPORT, "TRANSPORTATION_TAXIS_AND_RIDE_SHARES"),
    ("card", 120.00, "2026-10-04", "Uniqlo", SHOP, "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
    ("card", 1299.00, "2026-09-20", "Apple Store", SHOP, "GENERAL_MERCHANDISE_ELECTRONICS"),
    ("card", 64.00, "2026-09-02", "Uniqlo", SHOP, "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"),
    *[("card", 15.49, "2026-{:02d}-07".format(m), "Netflix", ENT, "ENTERTAINMENT_TV_AND_MOVIES") for m in (7, 8, 9, 10)],
    *[("card", 17.99, "2026-{:02d}-09".format(m), "Hulu", ENT, "ENTERTAINMENT_TV_AND_MOVIES") for m in (7, 8, 9, 10)],
    *[("card", 11.99, "2026-{:02d}-15".format(m), "Spotify", ENT, "ENTERTAINMENT_MUSIC_AND_AUDIO") for m in (7, 8, 9, 10)],
    *[("checking", 3100.00, "2026-{:02d}-01".format(m), "Greystar", RENT, "RENT_AND_UTILITIES_RENT")
      for m in (8, 9, 10, 11)],
    ("checking", 88.40, "2026-10-12", "Con Edison", RENT, "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY"),
    ("checking", 79.15, "2026-09-12", "Con Edison", RENT, "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY"),
    *[("checking", -4200.00, "2026-{:02d}-{:02d}".format(m, d), "Acme Payroll", INCOME, "INCOME_WAGES")
      for m in (8, 9, 10) for d in (1, 15)],
    # The Mexico City trip, Oct 23 - Nov 2.
    ("card", 412.00, "2026-10-23", "Hotel Condesa", TRAVEL, "TRAVEL_LODGING"),
    ("card", 58.30, "2026-10-25", "Contramar", FOOD, "FOOD_AND_DRINK_RESTAURANT"),
    ("card", 22.10, "2026-10-28", "Uber", TRANSPORT, "TRANSPORTATION_TAXIS_AND_RIDE_SHARES"),
    # More purchases than one lookup lists (50): the answer has to come from the total.
    *[("card", 2.90, "2026-{:02d}-{:02d}".format(m, d), "MTA", TRANSPORT, "TRANSPORTATION_PUBLIC_TRANSIT")
      for m in (7, 8) for d in range(1, 32)],
]

# (name, ticker, value, cost). A cost of 0 is how some brokerages say they don't know it.
HOLDINGS: List[Tuple[str, str, float, float]] = [
    ("Apple", "AAPL", 2000.0, 1500.0),
    ("Fidelity Index Fund", "FXAIX", 3400.0, 0.0),
]


def seed(today: date) -> None:
    """A fresh Money database in MONEY_DB_PATH, filled with PURCHASES."""
    from apps.money import db, recurring, sorting, store, vault

    db.migrate_only()
    conn = db.connect()
    try:
        cur = conn.execute("INSERT INTO logins (item_id, institution_name, kind, token) VALUES (?,?,?,?)",
                           ("eval-item", "Eval Bank", "bank", vault.seal("access-eval", "eval-item")))
        login = cur.lastrowid
        balances = {"available": None, "limit": None, "iso_currency_code": "USD"}
        store.upsert_accounts(conn, login, [
            {"account_id": "card", "name": "Card", "official_name": None, "mask": "1111", "type": "credit",
             "subtype": "credit card", "balances": {"current": 900.0, **balances}},
            {"account_id": "checking", "name": "Checking", "official_name": None, "mask": "2222",
             "type": "depository", "subtype": "checking", "balances": {"current": 8000.0, **balances}},
            {"account_id": "brokerage", "name": "Brokerage", "official_name": None, "mask": "3333",
             "type": "investment", "subtype": "brokerage", "balances": {"current": 5400.0, **balances}}])
        store.upsert_securities(conn, [{"security_id": ticker, "name": name, "ticker_symbol": ticker, "type": "equity"}
                                       for name, ticker, _, _ in HOLDINGS])
        store.upsert_holdings(conn, today.isoformat(), [
            {"account_id": "brokerage", "security_id": ticker, "quantity": 10, "institution_price": value / 10,
             "institution_value": value, "cost_basis": cost} for _, ticker, value, cost in HOLDINGS])
        ids = store.upsert_transactions(conn, [_tx(i, *p) for i, p in enumerate(PURCHASES)])
        sorting.sort_new(conn, ids, claude=False)
        conn.execute("INSERT INTO trips (name, start, end, source, owner) VALUES (?,?,?,?,?)",
                     ("Mexico City", "2026-10-23", "2026-11-02", "you", "me"))
        recurring.detect(conn, today)
        conn.commit()
    finally:
        conn.close()


# ── The answer key ───────────────────────────────────────────────────────────

def seeded(key: Dict[str, Any]) -> float:
    """The right figure, from PURCHASES and HOLDINGS alone. A key says which rows (`from`, `to`, `shops`, `groups`: the
    start of a bank label; bills and income only when a group names them) and what to do with them (`do`)."""
    if "minus" in key:
        first, second = key["minus"]
        return round(seeded(first) - seeded(second), 2)
    if key.get("do") == "gain":
        return round(sum(value - cost for _, _, value, cost in HOLDINGS if cost), 2)
    groups = tuple(key.get("groups") or ())
    rows = [p for p in PURCHASES
            if key.get("from", "") <= p[2] <= key.get("to", "9999")
            and (p[5].startswith(groups) if groups else p[4] not in (RENT, INCOME))
            and (not key.get("shops") or p[3] in key["shops"])]
    amounts = [p[1] for p in rows]
    do = key.get("do", "sum")
    if do == "count":
        return float(len(amounts))
    if do == "largest":
        return max(amounts)
    if do == "top_shop":
        shops: Dict[str, float] = {}
        for p in rows:
            shops[p[3]] = shops.get(p[3], 0.0) + p[1]
        return round(max(shops.values()), 2)
    return round(abs(sum(amounts)), 2)


def pick(value: Any, path: List[Any]) -> Any:
    """Follow `path` into a tool's result: a key, an index, {"field": "words"}
    for the first list item whose field contains the words (any case), or "*"
    for every item (whose numbers are then added up)."""
    for i, step in enumerate(path):
        if step == "*":
            return round(sum(float(pick(item, path[i + 1:]) or 0) for item in value or []), 2)
        if isinstance(step, dict):
            (field, words), = step.items()
            value = next(item for item in value if str(words).lower() in str(item.get(field) or "").lower())
        else:
            value = value[step]
    return value


def expected(conn: Any, spec: Dict[str, Any], today: date) -> float:
    """What Ask Money's tools say, for the test that they agree with `seeded`."""
    from apps.money import agent

    if "minus" in spec:
        first, second = spec["minus"]
        return round(expected(conn, first, today) - expected(conn, second, today), 2)
    if "plus" in spec:
        return round(sum(expected(conn, s, today) for s in spec["plus"]), 2)
    result = agent.TOOLS[spec["tool"]]["run"](conn, dict(spec["args"]), today)
    return round(float(pick(result, spec["pick"])), 2)


_NUMBER = re.compile(r"-?\$?\d[\d,]*(?:\.\d+)?")


def numbers_in(answer: Dict[str, Any]) -> List[float]:
    """The headline's numbers: the first figure, and any in the summary."""
    found = [f.get("amount") for f in (answer.get("figures") or [])[:1]]
    text = answer.get("summary") or ""
    found += [m.group(0).replace("$", "").replace(",", "") for m in _NUMBER.finditer(text)]
    out = []
    for x in found:
        try:
            out.append(float(x))
        except (TypeError, ValueError):
            continue
    return out


def correct(answer: Dict[str, Any], want: float) -> bool:
    return any(abs(abs(x) - abs(want)) <= TOLERANCE for x in numbers_in(answer))


# ── Running it ───────────────────────────────────────────────────────────────

def _counting(tally: Dict[str, Any], model: str) -> Callable:
    """core.llm._claude_request, adding each response's usage and dollars to
    `tally`. Priced a response at a time by core/pricing.py, the table the
    daily cap uses: Haiku's price depends on each prompt's length, and a
    refused request re-run on another model costs that model's rate."""
    from core import llm, pricing

    real = llm._claude_request

    def request(body: Dict[str, Any], config: Any) -> Dict[str, Any]:
        data = real(body, config)
        usage = data.get("usage") or {}
        tally["input"] += int(usage.get("input_tokens") or 0)
        tally["write"] += int(usage.get("cache_creation_input_tokens") or 0)
        tally["read"] += int(usage.get("cache_read_input_tokens") or 0)
        tally["output"] += int(usage.get("output_tokens") or 0)
        tally["requests"] += 1
        tally["dollars"] += pricing.cost_of_response(data, fallback_model=model)
        return data

    return request


def live_call(model: str, effort: str) -> Callable:
    """Ask Money's own loop on `model` at `effort`, with its prompt caching."""
    from core import llm

    return functools.partial(llm.call_claude_tools, model=model, effort=effort, cache=True)


def run(models: List[Tuple[str, str]], call_for: Callable[[str, str], Callable] = live_call,
        only: Optional[int] = None, out=print) -> Dict[str, Dict[str, Any]]:
    """Seed, ask every question of every model, and return each model's score."""
    from apps.money import agent
    from core import llm

    spec = json.loads(QUESTIONS.read_text())
    today = date.fromisoformat(spec["today"])
    questions = spec["questions"][:only] if only else spec["questions"]
    seed(today)
    keys = [seeded(q["key"]) for q in questions]

    results: Dict[str, Dict[str, Any]] = {}
    real_request = llm._claude_request
    for model, effort in models:
        name = "{}:{}".format(model, effort)
        tally = {"input": 0, "write": 0, "read": 0, "output": 0, "requests": 0, "dollars": 0.0}
        llm._claude_request = _counting(tally, model)
        right = 0
        try:
            for q, want in zip(questions, keys):
                job = agent.ask(q["q"], today=today, call=call_for(model, effort), background=False)
                answer = job.get("answer") or {}
                ok = job.get("status") == "done" and correct(answer, want)
                right += ok
                out("{}  {:<26} want {:>10.2f}  {}  | {}".format(
                    "pass" if ok else "FAIL", name, want, q["q"][:60],
                    (answer.get("summary") or job.get("error") or "")[:100].replace("\n", " ")))
        finally:
            llm._claude_request = real_request
        dollars = tally["dollars"]
        results[name] = {"correct": right, "of": len(questions), "dollars": round(dollars, 4),
                         "per_correct": round(dollars / right, 4) if right else None, "usage": tally}
    out("")
    for name, r in results.items():
        out("{:<26} {}/{} correct  ${:.3f} spent  {} per correct  ({} requests, {} cache-read tokens)".format(
            name, r["correct"], r["of"], r["dollars"],
            "${:.4f}".format(r["per_correct"]) if r["per_correct"] is not None else "n/a",
            r["usage"]["requests"], r["usage"]["read"]))
    return results


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--models", default=DEFAULT_MODELS, help="model:effort pairs, comma-separated")
    parser.add_argument("--only", type=int, default=0, help="ask only the first N questions")
    args = parser.parse_args(argv)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set; run this on the server (see the top of this file).")
        return 2
    models = [tuple(pair.split(":", 1)) for pair in args.models.split(",") if pair]
    with tempfile.TemporaryDirectory(prefix="ask-money-eval-") as folder:
        # Everything this run writes goes to the temporary folder: the seeded
        # Money database, and ai_log's rows for these questions.
        os.environ["MONEY_DB_PATH"] = os.path.join(folder, "money.db")
        os.environ["MIRROR_DB_PATH"] = os.path.join(folder, "mirror.db")
        # A throwaway key for the seeded login's fake token, this process only.
        os.environ["MONEY_TOKEN_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode()
        sys.path.insert(0, os.getcwd())
        run(models, only=args.only or None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
