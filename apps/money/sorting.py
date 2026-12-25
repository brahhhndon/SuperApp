"""Every new purchase gets a kind, a category and a reason, and maybe privacy.

**Kind** first: spending, income, a transfer between your own accounts, a card
payment, saving, or a refund. Only spending (and refunds against it) counts in
Spending.

**Category** from the first of five sources that answers, and the reason is
kept to print under the purchase:

  1. your rules                      "Your rule" (a shop's, then names containing words)
  2. what you chose before there     "What you chose the last 4 times"
  3. your plans                      "Matches your Date Night plan"
  4. Plaid's category, when sure     "Your bank calls it Coffee"
  5. Claude, for what is left        "Claude's guess", a guess to confirm

A purchase you changed by hand is never re-sorted, and a rule never overrides
it. Claude proposes only: its answer is marked a guess until you accept it,
it runs on the paid personal model (`core.llm.call_personal`), and it is never
sent a private purchase, nor (unless "Let Claude see joint accounts" is on) a
joint one: `db.claude_may_see`. The partner's own purchases on a connection
she made herself are guessed too (2026-11-14), for her to confirm.

**Private** last: a rule that says so, a shop on your private list, or a
heads-up ("about $300 on Amex this week") makes the purchase private the moment
it lands.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from apps.money import categories, db, privacy, recurring, store

log = logging.getLogger("money.sorting")

MEMORY_AFTER = 2       # matching choices before Money does it for you
RULE_OFFER_AFTER = 3   # matching choices before Money offers a rule
REFUND_WINDOW_DAYS = 120
TRANSFER_WINDOW_DAYS = 4
CLAUDE_BATCH = 40
HEADS_UP_LOW, HEADS_UP_HIGH = 0.5, 1.5   # "about $300" fits $150 to $450
# A label surer than "the same amount moved elsewhere that week": what the bank calls it is what it is.
PAY = ("INCOME_WAGES", "INCOME_SALARY")
# LOAN_DISBURSEMENTS is v2's name for what v1 filed under TRANSFER_IN.
TRANSFERISH = {"TRANSFER_IN", "TRANSFER_OUT", "LOAN_PAYMENTS", "LOAN_DISBURSEMENTS"}
INCOMEISH = {"INCOME", "TRANSFER_IN", "LOAN_DISBURSEMENTS"}

# Plan matchers: (conn, row) -> (category, reason) or None. Date Night, Trip
# and Recipes register here in phase 5; an empty list means the step is
# skipped, not that it failed.
PLAN_MATCHERS: List[Callable[[sqlite3.Connection, sqlite3.Row], Optional[Tuple[str, str]]]] = []

# Plan finders: (conn, row) -> the plan a purchase paid for, or None, as
# {"key": "dining:42", "private": bool, "label": "Surprise date night"}.
# Unlike the matchers above they run for every new purchase, whatever sorted
# it, because a second dinner at a place is sorted by memory and must still
# be tied to its night. The merged server registers Date Night's
# (server/nights.py); Money itself knows no section.
PLAN_LINKS: List[Callable[[sqlite3.Connection, Any], Optional[Dict[str, Any]]]] = []
LINK_LOOKBACK_DAYS = 10
# How far back a surprise may still have a charge to hide: (today) -> the day the oldest was planned, or None.
PLAN_SINCE: List[Callable[[date], Optional[date]]] = []


def _rows(conn: sqlite3.Connection, ids: Iterable[str]) -> List[sqlite3.Row]:
    ids = list(ids)
    if not ids:
        return []
    out = []
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        out.extend(conn.execute(
            "SELECT t.*, a.role AS account_role, a.joint AS account_joint, a.owner AS account_owner, "
            "a.hidden AS account_hidden, a." + db.HER_LOGINS + " AS account_on_her_login FROM transactions t "
            "JOIN accounts a ON a.id = t.account_id WHERE t.id IN ({}) AND t.removed = 0".format(
                ",".join("?" for _ in chunk)), chunk).fetchall())
    return out


# ── Kind ──────────────────────────────────────────────────────────────────────

def kind_for(row: Any) -> str:
    kind, _ = categories.from_plaid(row["pfc_primary"], row["pfc_detailed"])
    amount = row["amount"]
    if row["account_role"] == "loan" and amount < 0:
        # The loan's side of a payment already counted where it left (pair_transfers): not a refund.
        return "transfer"
    if row["account_role"] == "card" and amount < 0:
        # Money arriving on a card is a payment toward it or a refund.
        if kind in ("card_payment", "transfer") or (row["pfc_primary"] or "") == "LOAN_PAYMENTS":
            return "card_payment"
        return "refund"
    if kind == "spend" and amount < 0:
        return "income" if row["account_role"] in ("checking", "savings") else "refund"
    return kind


# ── Category sources ──────────────────────────────────────────────────────────

def _rule(conn: sqlite3.Connection, key: str) -> Optional[sqlite3.Row]:
    """The rule a shop's purchases follow: the one shop's, when it is merged
    into another (merges.py), else its own."""
    if not key:
        return None
    into = store.shop_key(conn, key)
    if into and into != key:
        row = conn.execute("SELECT * FROM rules WHERE merchant_key = ?", (into,)).fetchone()
        if row is not None:
            return row
    return conn.execute("SELECT * FROM rules WHERE merchant_key = ?", (key,)).fetchone()


rule_for = _rule


def _group_sql(conn: sqlite3.Connection, key: str) -> Tuple[str, List[Any]]:
    """`merchant_key IN (…)` for a shop and every shop merged into it."""
    keys = store.shop_group(conn, key) or [key]
    return "merchant_key IN ({})".format(",".join("?" * len(keys))), list(keys)


NAME_RULE_MIN = 3   # letters: "AMZ" at least, so a rule can't catch everything


def clean_pattern(pattern: Any) -> str:
    """The words a name rule looks for: trimmed, inner spaces kept as one."""
    return " ".join(str(pattern or "").split())


def _name_rule(conn: sqlite3.Connection, row: Any) -> Optional[sqlite3.Row]:
    """The name rule whose words the bank's name holds and whose conditions
    the purchase meets; the longest wins, so "AMZN PRIME" beats "AMZN"."""
    name = row["name"]
    if not name:
        return None
    for rule in conn.execute("SELECT * FROM name_rules WHERE instr(lower(?), lower(pattern)) > 0 "
                             "ORDER BY length(pattern) DESC, id", (name,)).fetchall():
        if fits(rule, row):
            return rule
    return None


# ── Rules, version 2 (roadmap X8, migration 016) ─────────────────────────────
#
# A rule (a shop's, or names containing words) can match only an amount range
# and one account, and can flag what it sorts: the purchase takes the rule's
# category but lands in Need you (guess = 1, from the rule, so the nightly
# accept, which takes only Claude's guesses, leaves it for you). Conditions
# narrow the category and the flag, never privacy: a private rule hides every
# purchase at its shop, whatever it costs.

CONDITIONS = ("amount_min", "amount_max", "account_id")
FLAG_REASON = "Your rule, flagged to look over"


def fits(rule: Any, row: Any) -> bool:
    """Whether a purchase meets a rule's conditions: what it cost (either
    way) within the rule's range, on the rule's account."""
    keys = rule.keys() if hasattr(rule, "keys") else ()
    low = rule["amount_min"] if "amount_min" in keys else None
    high = rule["amount_max"] if "amount_max" in keys else None
    account = rule["account_id"] if "account_id" in keys else None
    amount = abs(float(row["amount"] or 0))
    if low is not None and amount < float(low) - 0.005:
        return False
    if high is not None and amount > float(high) + 0.005:
        return False
    return not account or row["account_id"] == account


def conditions_sql(conds: Dict[str, Any], column: str = "") -> Tuple[str, List[Any]]:
    """The same conditions as SQL over `transactions` (no alias, or `column`'s)."""
    out, args = [], []
    if conds.get("amount_min") is not None:
        out.append(" AND ABS({}amount) >= ?".format(column))
        args.append(float(conds["amount_min"]) - 0.005)
    if conds.get("amount_max") is not None:
        out.append(" AND ABS({}amount) <= ?".format(column))
        args.append(float(conds["amount_max"]) + 0.005)
    if conds.get("account_id"):
        out.append(" AND {}account_id = ?".format(column))
        args.append(conds["account_id"])
    return "".join(out), args


def clean_conditions(body: Dict[str, Any]) -> Dict[str, Any]:
    """A rule's conditions and flag from a request, checked: amounts are
    dollars above 0, the smaller first; only the keys sent come back."""
    out: Dict[str, Any] = {}
    for key in ("amount_min", "amount_max"):
        if key in body:
            value = body[key]
            if value in (None, ""):
                out[key] = None
                continue
            try:
                value = round(float(str(value).replace("$", "").replace(",", "")), 2)
            except (TypeError, ValueError):
                raise ValueError("amounts are dollar amounts, like 25 or 120.50")
            if value <= 0:
                raise ValueError("an amount is above $0")
            out[key] = value
    if out.get("amount_min") is not None and out.get("amount_max") is not None \
            and out["amount_min"] > out["amount_max"]:
        raise ValueError("from the smaller amount to the larger")
    if "account_id" in body:
        out["account_id"] = str(body["account_id"]) if body["account_id"] else None
    if "flag" in body:
        out["flag"] = 1 if body["flag"] else 0
    return out


def _settings(existing: Any, given: Dict[str, Any]) -> Dict[str, Any]:
    """The conditions and flag a rule will have: what was asked, else what it
    had (so a rule re-pointed from a purchase keeps its conditions)."""
    out = {}
    for key in CONDITIONS + ("flag",):
        if key in given:
            out[key] = given[key]
        else:
            out[key] = existing[key] if existing is not None else (0 if key == "flag" else None)
    return out


def _preview_rows(conn: sqlite3.Connection, where: str, args: List[Any], limit: int) -> Dict[str, Any]:
    total = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total FROM transactions WHERE " + where,
                         args).fetchone()
    rows = conn.execute(
        "SELECT t.*, a.name AS account_name, a.mask AS account_mask, a.owner AS account_owner, "
        "c.name AS category_name, " + store.NAME_COLUMNS + " FROM transactions t "
        "JOIN accounts a ON a.id = t.account_id "
        "LEFT JOIN categories c ON c.id = t.category WHERE t.id IN (SELECT id FROM transactions WHERE " + where +
        ") ORDER BY t.date DESC, t.id DESC LIMIT ?", args + [limit]).fetchall()
    items = []
    for r in rows:
        d = privacy.show(r)
        items.append({k: d.get(k) for k in ("id", "date", "name", "merchant_name", "shown_name", "amount", "category",
                                            "category_name", "account_name", "account_mask", "account_owner",
                                            "private")})
    return {"items": items, "would_change": total["n"], "would_change_total": round(total["total"], 2)}


PREVIEW_MOST = 500


def _hers_to_move() -> str:
    """For the partner a shop rule never reaches the owner's private purchases: she cannot see them,
    so her rule preview does not list one and her rule does not move one (second review, H1)."""
    from core import access
    return " AND private = 0" if access.is_partner() else ""


def rule_preview(conn: sqlite3.Connection, key: str, category: Optional[str], conds: Dict[str, Any],
                 limit: int = PREVIEW_MOST) -> Dict[str, Any]:
    """The purchases a shop's rule would move, each named as Money's screens
    name it (a private one by its label): spending you didn't sort by hand,
    in another category, meeting the conditions. For a preview with a
    checkbox on each, before anything moves."""
    cond, cargs = conditions_sql(conds)
    group, keys = _group_sql(conn, key)
    where = (group + " AND removed = 0 AND kind = 'spend' AND category_source != 'you' "
             "AND (category IS NULL OR category != ?)" + cond + _hers_to_move())
    out = _preview_rows(conn, where + categories.keeps_deliveries(category), keys + [category or ""] + cargs, limit)
    # Amazon grocery deliveries and their tips stay in Groceries whatever a rule for the shop says
    # (categorize: the shop's retail and its deliveries are one shop): said, so a short list is no surprise.
    out["left_in_groceries"] = 0 if category == "groceries" else conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE " + where + " AND " + categories.GROCERY_DELIVERY_SQL,
        keys + [category or ""] + cargs).fetchone()[0]
    return out


def name_rule_items(conn: sqlite3.Connection, pattern: str, category: Optional[str], conds: Dict[str, Any],
                    limit: int = PREVIEW_MOST, private: bool = True) -> Dict[str, Any]:
    """The same for a "names containing" rule. `private=False` leaves private purchases out: one
    listed by its label for words you typed says what shop it was, which Face ID guards."""
    pattern = clean_pattern(pattern)
    if len(pattern) < NAME_RULE_MIN:
        return {"items": [], "would_change": 0, "would_change_total": 0}
    cond, cargs = conditions_sql(conds)
    where = _NAME_RULE_TARGETS + " AND (category IS NULL OR category != ?)" + cond + ("" if private else _ORDINARY)
    return _preview_rows(conn, where, [pattern, category or ""] + cargs, limit)


def _only(ids: Optional[Iterable[str]]) -> Tuple[str, List[Any]]:
    """Past purchases limited to the ones kept ticked in the preview, plus
    those already in the category (they move nowhere; the rule takes them)."""
    if ids is None:
        return "", []
    ids = [str(i) for i in ids]
    marks = ",".join("?" * len(ids)) or "NULL"
    return " AND (category = ? OR id IN ({}))".format(marks), ids


# A purchase a name rule may move: spending you didn't choose by hand, at a
# shop without its own category rule (a shop's rule is the more exact one).
_NAME_RULE_TARGETS = ("kind = 'spend' AND category_source != 'you' AND removed = 0 "
                      "AND instr(lower(name), lower(?)) > 0 "
                      "AND (merchant_key = '' OR merchant_key NOT IN "
                      "(SELECT merchant_key FROM rules WHERE category IS NOT NULL))")
_ORDINARY = " AND private = 0"


def name_rule_preview(conn: sqlite3.Connection, pattern: str, category: Optional[str],
                      private: bool = True) -> Dict[str, Any]:
    """What a name rule would do to purchases already here: how many it finds
    and how many it would move to `category` (`private`: as name_rule_items)."""
    pattern = clean_pattern(pattern)
    if len(pattern) < NAME_RULE_MIN:
        return {"matches": 0, "would_change": 0}
    found = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN category IS NULL OR category != ? "
                         "THEN 1 ELSE 0 END), 0) AS moving FROM transactions WHERE " + _NAME_RULE_TARGETS
                         + ("" if private else _ORDINARY),
                         (category or "", pattern)).fetchone()
    return {"matches": found["n"], "would_change": found["moving"]}


def make_name_rule(conn: sqlite3.Connection, pattern: str, category: str, apply_to_past: bool = True,
                   conditions: Optional[Dict[str, Any]] = None, only: Optional[Iterable[str]] = None,
                   count_private: bool = True) -> Tuple[int, int]:
    """(rule id, purchases moved). Same words again re-points the rule.
    Private purchases move with the rest, and are counted when `count_private`.
    `conditions` (clean_conditions) sets its amount range, account and flag,
    keeping what it had for any not given; `only` limits the purchases
    already here that move to those ids (the preview's ticks)."""
    pattern = clean_pattern(pattern)
    if len(pattern) < NAME_RULE_MIN:
        raise ValueError("a name rule needs at least {} letters".format(NAME_RULE_MIN))
    existing = conn.execute("SELECT * FROM name_rules WHERE pattern = ?", (pattern,)).fetchone()
    conds = _settings(existing, conditions or {})
    conn.execute("INSERT INTO name_rules (pattern, category, flag, amount_min, amount_max, account_id) "
                 "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(pattern) DO UPDATE SET category = excluded.category, "
                 "flag = excluded.flag, amount_min = excluded.amount_min, amount_max = excluded.amount_max, "
                 "account_id = excluded.account_id",
                 (pattern, category, conds["flag"], conds["amount_min"], conds["amount_max"], conds["account_id"]))
    rule_id = conn.execute("SELECT id FROM name_rules WHERE pattern = ?", (pattern,)).fetchone()["id"]
    changed = 0
    if apply_to_past:
        # Every match becomes the rule's, so its reason says so and a guess
        # stops being one; "changed" counts those that moved category.
        cond, cargs = conditions_sql(conds)
        picked, pargs = _only(only)
        changed = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE " + _NAME_RULE_TARGETS + cond + picked +
            ("" if count_private else _ORDINARY) +
            " AND (category IS NULL OR category != ?)",
            [pattern] + cargs + ([category] + pargs if only is not None else []) + [category]).fetchone()[0]
        conn.execute(
            "UPDATE transactions SET category=?, category_source='rule', category_reason=?, guess=0, updated_at=? "
            "WHERE " + _NAME_RULE_TARGETS + cond + picked,
            [category, _name_reason(pattern), store.now(), pattern] + cargs
            + ([category] + pargs if only is not None else []))
    return rule_id, changed


def _name_reason(pattern: str) -> str:
    return "Your rule: names containing \u201c{}\u201d".format(pattern)


def _memory(conn: sqlite3.Connection, key: str) -> Optional[Tuple[str, int]]:
    """Your usual choice at this shop: the most recent one, when you have made
    it at least twice."""
    if not key:
        return None
    row = conn.execute("SELECT category, n FROM choices WHERE merchant_key = ? "
                       "ORDER BY last_at DESC LIMIT 1", (key,)).fetchone()
    if row and row["n"] >= MEMORY_AFTER:
        return row["category"], row["n"]
    return None


def _set_category(conn: sqlite3.Connection, tx_id: str, category: Optional[str], source: str,
                  reason: str, guess: bool) -> None:
    conn.execute("UPDATE transactions SET category=?, category_source=?, category_reason=?, guess=?, "
                 "updated_at=? WHERE id=?",
                 (category, source, reason, 1 if guess else 0, store.now(), tx_id))


def _refund_of(conn: sqlite3.Connection, row: Any) -> Optional[sqlite3.Row]:
    """The purchase money back is for. The one it was tied to already, when that is still here: it posted,
    or the bank sent it again. Else one from the same shop with that much not yet given back (a purchase
    can be refunded in parts): the same amount first, then a private one, so a refund never names what
    its purchase hides, then the latest."""
    if _get(row, "refund_of"):
        tied = conn.execute("SELECT id, category FROM transactions WHERE id = ? AND removed = 0 AND amount > 0 "
                            "AND kind = 'spend'", (row["refund_of"],)).fetchone()
        if tied is not None:
            return tied
    if not row["merchant_key"]:
        return None
    since = (date.fromisoformat(row["date"]) - timedelta(days=REFUND_WINDOW_DAYS)).isoformat()
    return conn.execute(
        "SELECT t.id, t.category FROM transactions t WHERE t.merchant_key = ? AND t.amount > 0 "
        "AND t.date >= ? AND t.date <= ? AND t.removed = 0 AND t.id != ? AND t.kind = 'spend' "
        "AND t.amount + (SELECT COALESCE(SUM(r.amount), 0) FROM transactions r WHERE r.refund_of = t.id "
        "AND r.removed = 0 AND r.id != ?) >= ? "
        "ORDER BY ABS(t.amount + ?) < 0.005 DESC, t.private DESC, t.date DESC LIMIT 1",
        (row["merchant_key"], since, row["date"], row["id"], row["id"], -row["amount"] - 0.005,
         row["amount"])).fetchone()


def misfiled_refunds(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    """Money back to checking or savings filed as income before `_refund_of` read a posted, re-sent or
    second refund: nobody chose that, the bank calls it a purchase, and a purchase here is what it is for."""
    return [r for r in conn.execute(
        "SELECT t.*, a.role AS account_role FROM transactions t JOIN accounts a ON a.id = t.account_id "
        "WHERE t.kind = 'income' AND t.kind_source = 'auto' AND t.removed = 0 AND t.amount < 0 "
        "ORDER BY t.date, t.rowid").fetchall()
        if kind_for(r) == "income" and r["pfc_primary"] and r["pfc_primary"] not in INCOMEISH and _refund_of(conn, r)]


def refile_refunds(conn: sqlite3.Connection) -> int:
    """File `misfiled_refunds` as refunds: run by the owner (relink.py), never by a sync, since it changes
    months already seen. Returns how many."""
    n = 0
    for row in misfiled_refunds(conn):
        if row["category_source"] not in ("you", "rule"):
            conn.execute("UPDATE transactions SET category = NULL, category_source = 'none', category_reason = '', "
                         "guess = 0 WHERE id = ?", (row["id"],))
        sort_new(conn, [row["id"]], claude=False)
        n += conn.execute("SELECT kind FROM transactions WHERE id = ?", (row["id"],)).fetchone()[0] == "refund"
    return n


def _apply_name_rule(conn: sqlite3.Connection, row: Any, by_name: Any) -> None:
    flagged = bool(by_name["flag"])
    _set_category(conn, row["id"], by_name["category"], "rule",
                  _name_reason(by_name["pattern"]) + (", flagged to look over" if flagged else ""), flagged)


def categorize(conn: sqlite3.Connection, row: Any) -> Optional[str]:
    """Sources 1 to 4. Returns 'claude' when only Claude is left to ask."""
    key = row["merchant_key"]
    # A grocery delivery bought through Amazon (the bank codes it as a grocery store) goes to
    # Groceries before a SHOP rule and before what you chose last time: both are per shop, and
    # Amazon's retail and its deliveries are one shop, so "Amazon is Shopping" (the owner's own
    # rule, 2026-11-11) would take every Whole Foods delivery. A "names containing" rule you typed
    # about these very words is still first; the shop rule keeps sorting the rest of Amazon.
    keys = row.keys()
    delivery = categories.grocery_delivery(row["name"] if "name" in keys else None,
                                           row["merchant_name"] if "merchant_name" in keys else None,
                                           row["mcc"] if "mcc" in keys else None)
    if delivery:
        by_name = _name_rule(conn, row)
        if by_name:
            _apply_name_rule(conn, row, by_name)
        else:
            _set_category(conn, row["id"], _shown(conn, "groceries"), "plaid", delivery, False)
        return None
    rule = _rule(conn, key)
    if rule and rule["category"] and fits(rule, row):
        # A flagged rule sorts it and still asks you to look (roadmap X8).
        flagged = bool(rule["flag"])
        _set_category(conn, row["id"], rule["category"], "rule", FLAG_REASON if flagged else "Your rule", flagged)
        return None
    by_name = _name_rule(conn, row)
    if by_name:
        _apply_name_rule(conn, row, by_name)
        return None
    remembered = _memory(conn, key)
    if remembered:
        _set_category(conn, row["id"], remembered[0], "memory",
                      "What you chose the last {} times".format(remembered[1]), False)
        return None
    for matcher in PLAN_MATCHERS:
        try:
            found = matcher(conn, row)
        except Exception:                          # noqa: BLE001 — a broken matcher skips, never stops sorting
            log.exception("money: a plan matcher failed")
            found = None
        if found:
            _set_category(conn, row["id"], found[0], "plan", found[1], False)
            return None
    # (A database built at an earlier migration, as the migration tests make,
    # has no transaction_code column yet.)
    code = categories.FEE_CODES.get(
        (row["transaction_code"] if "transaction_code" in row.keys() else "") or "")
    if code:
        # The bank's own fee code is firmer than Plaid's reading of the text.
        _set_category(conn, row["id"], _shown(conn, "bank_fees"), "plaid",
                      "Your bank calls it {}".format(code.lower()), False)
        return None
    _kind, plaid_category = categories.from_plaid(row["pfc_primary"], row["pfc_detailed"])
    plaid_category = _shown(conn, plaid_category)
    if plaid_category and (row["pfc_confidence"] or "") in categories.CONFIDENT:
        _set_category(conn, row["id"], plaid_category, "plaid",
                      "Your bank calls it {}".format(categories.describe(row["pfc_detailed"] or "")), False)
        return None
    # Unsure: Plaid's guess stands in, marked a guess, until Claude answers.
    if plaid_category:
        _set_category(conn, row["id"], plaid_category, "plaid", "Your bank's guess", True)
    else:
        _set_category(conn, row["id"], None, "none", "", True)
    return "claude"


def _shown(conn: sqlite3.Connection, category: Optional[str]) -> Optional[str]:
    """A subcategory you hid stands in as its parent: hiding "Bars" says not
    to file anything there."""
    if not category:
        return category
    row = conn.execute("SELECT parent, hidden FROM categories WHERE id = ?", (category,)).fetchone()
    return row["parent"] if row and row["parent"] and row["hidden"] else category


# Purchases a refine may move: never one you, a rule or a plan sorted.
REFINE_KEEPS = ("you", "rule", "plan")


def refine_subcategories(conn: sqlite3.Connection, ids: Optional[Iterable[str]] = None) -> int:
    """Move a purchase into a subcategory when the bank's own label says which
    one, and only into a type of the category it already has: Eating out with
    Plaid's "Coffee" becomes Coffee, a Bills purchase labeled Internet and
    cable becomes Internet and TV. Never across parents (a Shopping purchase
    Plaid calls coffee stays Shopping), never into a hidden subcategory, and
    never one you, a rule or a plan sorted: those stay exactly as they are.
    The source and reason stay too, since what sorted it hasn't changed.
    Idempotent; runs after every sync (sync.run_all) and once when migration
    010 adds the subcategories (db.migrate_only). `ids` narrows it to those
    purchases. Returns how many moved."""
    children = {r["id"]: r["parent"] for r in conn.execute(
        "SELECT id, parent FROM categories WHERE parent IS NOT NULL AND hidden = 0")}
    labels = [(detailed, child, children[child]) for detailed, child in categories.DETAILED.items()
              if child in children]
    if not labels:
        return 0
    only, only_args = "", []
    if ids is not None:
        chosen = list(ids)
        if not chosen:
            return 0
        only, only_args = " AND id IN (SELECT value FROM json_each(?))", [json.dumps(chosen)]
    moved = 0
    stamp = store.now()
    for detailed, child, parent in labels:
        moved += conn.execute(
            "UPDATE transactions SET category = ?, updated_at = ? WHERE pfc_detailed = ? AND category = ? "
            "AND removed = 0 AND kind IN ('spend', 'refund') AND category_source NOT IN (?, ?, ?)" + only,
            [child, stamp, detailed, parent, *REFINE_KEEPS] + only_args).rowcount
    if moved:
        log.info("money: %s purchase(s) moved into a subcategory", moved)
    return moved


# ── Private ───────────────────────────────────────────────────────────────────

def _make_private(conn: sqlite3.Connection, tx_id: str, label: str, source: str,
                  until: Optional[str] = None, category: Optional[str] = None) -> None:
    conn.execute("UPDATE transactions SET private=1, private_label=?, private_source=?, private_until=?, "
                 "updated_at=? WHERE id=?", (label or "", source, until, store.now(), tx_id))
    if category:
        _set_category(conn, tx_id, category, "you", "From your heads-up", False)


def apply_privacy(conn: sqlite3.Connection, row: Any, landing: bool = True) -> Optional[str]:
    """Private from the moment it lands, when a rule, your private list or a
    heads-up says so. A refund is private when what it refunds is, or when its
    shop is: "Catbird, -$186" would name the shop the purchase hid. Never one
    you chose to show again. `landing`: whether it is new here; a heads-up is
    for a purchase still to come, so it never takes one already here. Returns
    how, or None."""
    if row["private"] or _get(row, "shown_again"):
        return None
    if row["amount"] < 0 and row["refund_of"]:
        original = conn.execute("SELECT private, private_label, private_until FROM transactions WHERE id = ?",
                                (row["refund_of"],)).fetchone()
        if original and original["private"]:
            _make_private(conn, row["id"], original["private_label"], "refund", original["private_until"])
            return "refund"
    elif row["amount"] < 0 and row["merchant_key"]:
        # Tied to no purchase (more back than was paid): from a shop with a private one it could be for.
        since = (date.fromisoformat(row["date"]) - timedelta(days=REFUND_WINDOW_DAYS)).isoformat()
        like = conn.execute("SELECT private_label, private_until FROM transactions WHERE merchant_key = ? AND private = 1 "
                            "AND amount > 0 AND removed = 0 AND date BETWEEN ? AND ? ORDER BY date DESC LIMIT 1",
                            (row["merchant_key"], since, row["date"])).fetchone()
        if like:
            _make_private(conn, row["id"], like["private_label"], "refund", like["private_until"])
            return "refund"
    key = row["merchant_key"]
    rule = _rule(conn, key)
    if rule and rule["private"]:
        _make_private(conn, row["id"], rule["private_label"], "rule")
        return "rule"
    shop = conn.execute("SELECT label FROM private_shops WHERE merchant_key = ?", (key,)).fetchone() if key else None
    if shop:
        _make_private(conn, row["id"], shop["label"], "shop")
        return "shop"
    if row["amount"] <= 0 or not landing:
        return None
    day = row["authorized_date"] or row["date"]
    for h in conn.execute("SELECT * FROM heads_up WHERE transaction_id IS NULL AND opens <= ? AND closes >= ? "
                          "ORDER BY created_at", (day, day)):
        if h["account_id"] and h["account_id"] != row["account_id"]:
            continue
        if not (h["amount"] * HEADS_UP_LOW <= row["amount"] <= h["amount"] * HEADS_UP_HIGH):
            continue
        _make_private(conn, row["id"], h["label"], "heads_up", h["show_after"], h["category"])
        conn.execute("UPDATE heads_up SET transaction_id = ? WHERE id = ?", (row["id"], h["id"]))
        return "heads_up"
    return None


def shop_keys(conn: sqlite3.Connection, ids: Iterable[str]) -> Dict[str, str]:
    """Each purchase's shop key as it is now, for `hide_corrected` after a correction."""
    return {row["id"]: row["merchant_key"] for row in _rows(conn, ids)}


def hide_corrected(conn: sqlite3.Connection, before: Dict[str, str]) -> int:
    """Purchases whose shop Plaid has just corrected (`before`: each one's shop
    key as it was): private when the shop it turns out to be is kept private,
    whatever sorted it. Sorting again leaves yours, a rule's and Claude's alone,
    and privacy was only read there, so such a one went on naming the shop.
    Returns how many it hid."""
    made = 0
    for row in _rows(conn, before):
        if row["merchant_key"] == before[row["id"]]:
            continue
        if apply_privacy(conn, row, landing=False):
            made += 1
            # Its refund, here already, names the shop too (link_plans).
            for refund in conn.execute("SELECT * FROM transactions WHERE refund_of = ?", (row["id"],)).fetchall():
                apply_privacy(conn, refund, landing=False)
    if made:
        privacy._renamed(conn)
    return made


def link_plans(conn: sqlite3.Connection, row: Any, only_private: bool = False) -> Optional[str]:
    """Tie a purchase to the plan it paid for, and make it private when that
    plan is a surprise. Returns "plan" when it made it private. With
    `only_private` a plan that is not a surprise is left alone."""
    if row["amount"] <= 0 or row["removed"]:
        return None
    for finder in PLAN_LINKS:
        try:
            found = finder(conn, row)
        except Exception:                          # noqa: BLE001 — a broken finder skips, never stops sorting
            log.exception("money: a plan finder failed")
            continue
        if not found or (only_private and not found.get("private")):
            continue
        conn.execute("INSERT OR IGNORE INTO plan_links (plan_key, transaction_id) VALUES (?, ?)",
                     (found["key"], row["id"]))
        if not found.get("private"):
            return None
        conn.execute("UPDATE plan_links SET hid = 1 WHERE plan_key = ? AND transaction_id = ?",
                     (found["key"], row["id"]))
        if row["private"]:
            return None
        _make_private(conn, row["id"], found.get("label") or "", "plan")
        # A refund that landed while the purchase was still shown names the shop too (apply_privacy).
        for refund in conn.execute("SELECT id FROM transactions WHERE refund_of = ? AND private = 0",
                                   (row["id"],)).fetchall():
            _make_private(conn, refund["id"], found.get("label") or "", "refund")
        return "plan"
    return None


def link_recent(conn: sqlite3.Connection, today: date) -> int:
    """Look again at the last ten days' purchases no plan has claimed, and at
    every purchase a surprise may still have to hide: back to when the oldest
    one ahead was planned (PLAN_SINCE), tied already or not. One it hid that
    you have shown again since stays shown (plan_links.hid)."""
    recent = (today - timedelta(days=LINK_LOOKBACK_DAYS)).isoformat()
    since = recent
    for ask in PLAN_SINCE:
        try:
            oldest = ask(today)
        except Exception:                          # noqa: BLE001 — as a finder's: the last ten days are still read
            log.exception("money: a plan's start could not be read")
            continue
        if oldest is not None:
            since = min(since, oldest.isoformat())
    made = 0
    for row in conn.execute(
            "SELECT t.*, EXISTS (SELECT 1 FROM plan_links l WHERE l.transaction_id = t.id) AS tied "
            "FROM transactions t WHERE t.date >= ? AND t.kind = 'spend' AND t.removed = 0 AND t.amount > 0 "
            "AND (NOT EXISTS (SELECT 1 FROM plan_links l WHERE l.transaction_id = t.id) OR (t.private = 0 "
            "AND NOT EXISTS (SELECT 1 FROM plan_links l WHERE l.transaction_id = t.id AND l.hid = 1)))",
            (since,)).fetchall():
        if link_plans(conn, row, only_private=bool(row["tied"]) or row["date"] < recent):
            made += 1
    if made:
        from apps.money import recurring

        recurring.rename_merged(conn)              # as for one made private by hand (privacy._renamed)
    return made


# ── Claude ────────────────────────────────────────────────────────────────────

def _guess(conn: sqlite3.Connection, tx_id: str, category: str) -> int:
    """Claude's answer on a purchase, unless you (or a rule) sorted it while Claude was thinking."""
    return conn.execute(
        "UPDATE transactions SET category=?, category_source='claude', category_reason=?, guess=1, "
        "updated_at=? WHERE id=? AND category_source IN ('plaid', 'none', 'claude') AND looked_at IS NULL "
        "AND kind_source = 'auto' AND kind IN ('spend', 'refund')", (category, "Claude's guess", store.now(), tx_id)).rowcount


def _cached_answers(conn: sqlite3.Connection, rows: List[Any]) -> List[Any]:
    """Apply what Claude already said about a shop; return the rows still unasked."""
    left = []
    for row in rows:
        key = row["merchant_key"]
        # An answer naming a category hidden since is asked again.
        cached = conn.execute(
            "SELECT category FROM ai_answers WHERE merchant_key = ? AND (category IS NULL OR category IN "
            "(SELECT id FROM categories WHERE hidden = 0))", (key,)).fetchone() if key else None
        if cached and cached["category"]:
            _guess(conn, row["id"], cached["category"])
        elif not cached:
            left.append(row)
    return left


# Kinds that are never spending, and so never carry a spending category.
NOT_SPENDING = ("saving", "card_payment", "transfer")


def repair_kinds(conn: sqlite3.Connection) -> int:
    """A charge Money filed as a purchase whose bank's label says it's a
    transfer, saving or a card payment is put back to that kind, and loses the
    category guessed for it as a purchase. Never one you sorted by hand.

    How they went wrong (review, 2026-11-06): a pending charge arrives before
    Plaid has labeled it, is filed as a purchase and guessed a category, and
    the posted charge inherits that; a later correction from Plaid wasn't
    re-sorted because the guess was Claude's. One such card payment counted
    as spending, and one brokerage transfer made a "subscription".
    Returns how many were put back."""
    fixed = 0
    for row in conn.execute(
            "SELECT t.*, a.role AS account_role FROM transactions t JOIN accounts a ON a.id = t.account_id "
            "WHERE t.kind = 'spend' AND t.kind_source = 'auto' AND t.removed = 0 "
            "AND t.pfc_detailed IS NOT NULL").fetchall():
        kind = kind_for(row)
        if kind not in NOT_SPENDING:
            continue
        keep = row["category_source"] in ("you", "rule")
        conn.execute("UPDATE transactions SET kind = ?{} WHERE id = ?".format(
            "" if keep else ", category = NULL, category_source = 'none', category_reason = '', guess = 0"),
            (kind, row["id"]))
        fixed += 1
    return fixed


def unsort_for_resort(conn: sqlite3.Connection, ids: Iterable[str]) -> List[str]:
    """Clear Plaid's own answer on corrected transactions so the next pass
    sorts them afresh, and Claude's too when the correction changes what kind
    of money it is (a purchase that turns out to be a card payment). Returns
    the ids cleared.

    Never one that is yours: a category you, a rule or a plan chose, a kind
    you set, a purchase you split, or (unless the correction changes its
    kind) one of Plaid's answers you already looked over and accepted. A
    rename, a note and a private flag are columns Plaid's fields never touch
    (store.YOURS). This is what keeps a re-send from Plaid, such as its v2
    labels arriving for an older purchase, from undoing anything you did."""
    from apps.money import splits

    out = []
    for row in _rows(conn, ids):
        if row["kind_source"] != "auto" or splits.is_split(conn, row["id"]):
            continue
        moved = kind_for(row) != row["kind"]
        guessed = row["category_source"] in ("claude", "memory") and moved
        plaids = (row["category_source"] == "none"
                  or (row["category_source"] == "plaid" and (row["looked_at"] is None or moved)))
        if plaids or guessed:
            conn.execute("UPDATE transactions SET category=NULL, category_source='none', category_reason='', "
                         "guess=0 WHERE id=?", (row["id"],))
            out.append(row["id"])
    return out


def unsure(conn: sqlite3.Connection, ids: Iterable[str]) -> List[Any]:
    """The rows only Claude is left to answer: a guess from Plaid or nothing."""
    return [r for r in _rows(conn, ids) if r["guess"] and r["category_source"] in ("plaid", "none")
            and r["kind"] in ("spend", "refund")]


def _get(row: Any, key: str) -> Any:
    try:
        return row[key]
    except (IndexError, KeyError):
        return None


def may_ask_claude(conn: sqlite3.Connection, row: Any) -> bool:
    """A purchase Claude may guess the category of. The partner's own account's too (2026-11-14: "Let her
    use the AI budget wherever it is applicable"): a purchase on a connection she made herself, its guess
    hers to confirm. An account of hers on one of his connections stays out, as before: she didn't send it.
    A private purchase never, nor one on an account he hid (as Ask Money: leak sweep, 2026-12-07), and a
    joint one only with "Let Claude see joint accounts" on."""
    if row["private"] or _get(row, "account_hidden"):
        return False
    hers = row["account_owner"] == "partner" and bool(_get(row, "account_on_her_login"))
    if not hers and not db.claude_may_see(conn, row["account_owner"]):
        return False
    return bool(row["merchant_key"])


SHOP_WORDS = 80


def _shop_words(name: Any) -> str:
    """A shop's name as one short line of a prompt: the bank's words are whatever the shop sent it."""
    return " ".join(str(name or "").split())[:SHOP_WORDS]


def prompt_for(conn: sqlite3.Connection, rows: List[Any]) -> str:
    from core import llm

    cats = conn.execute("SELECT c.id, c.name, p.name AS parent_name FROM categories c "
                        "LEFT JOIN categories p ON p.id = c.parent WHERE c.hidden = 0 "
                        "ORDER BY COALESCE(p.sort, c.sort), c.parent IS NOT NULL, c.sort").fetchall()
    # An example's name comes only from a purchase Claude may see: a shop
    # sorted by hand on the partner's own card is not his to send.
    past = conn.execute(
        "SELECT c.merchant_key, c.category, (SELECT COALESCE(t.merchant_name, t.name) FROM transactions t "
        "JOIN accounts a ON a.id = t.account_id WHERE t.merchant_key = c.merchant_key AND t.private = 0 "
        "AND a." + db.claude_accounts(conn) + " LIMIT 1) AS shop "
        "FROM choices c ORDER BY c.last_at DESC LIMIT 20").fetchall()
    lines = [
        "Sort each purchase into one category. Answer with a JSON array only, one object per "
        "purchase: {\"i\": <number>, \"category\": \"<category id>\"}, or \"category\": null when "
        "you cannot tell.",
        llm.data_only("a shop's name"),
        "",
        "Categories (id: name):",
    ]
    # A subcategory says whose type it is; choosing one is better than its
    # parent when the purchase plainly is one (a café is coffee).
    lines += ["  {}: {}{}".format(c["id"], c["name"],
                                  " (a type of {})".format(c["parent_name"]) if c["parent_name"] else "")
              for c in cats]
    # A shop that is private now (on the list, a private rule, or with a
    # private purchase) is never an example, even if it was sorted in the
    # open before: the prompt goes to Claude and is kept in ai_log.
    hidden = privacy.private_keys(conn)
    examples = [p for p in past if p["shop"] and p["merchant_key"] not in hidden]
    if examples:
        lines += ["", "How this person has sorted shops before:"]
        lines += ["  {} -> {}".format(_shop_words(p["shop"]), p["category"]) for p in examples]
    lines += ["", "Purchases:"]
    for i, row in enumerate(rows):
        lines.append("  {}. {} | ${:.2f} | {} | bank's group: {}".format(
            i, _shop_words(row["merchant_name"] or row["name"]), row["amount"], row["date"],
            categories.describe(row["pfc_detailed"] or "") or "none"))
    return "\n".join(lines)


def ask_claude(conn: sqlite3.Connection, rows: List[Any],
               call: Optional[Callable[[str], Tuple[str, list]]] = None) -> int:
    """One request per batch of unknown shops; each answer cached per shop.
    Returns how many purchases got Claude's guess. A failure leaves Plaid's
    guess in place and is logged: sorting never stops for it."""
    rows = _cached_answers(conn, [r for r in rows if may_ask_claude(conn, r)])
    # One question per shop, not per purchase.
    by_key: Dict[str, Any] = {}
    for row in rows:
        by_key.setdefault(row["merchant_key"], row)
    unique = list(by_key.values())
    if not unique:
        return 0
    if call is None:
        call = _default_call
    # Only what the prompt lists: a category you hid is no longer a place to put things.
    valid = {r["id"] for r in conn.execute("SELECT id FROM categories WHERE hidden = 0")}
    sorted_count = 0
    for start in range(0, len(unique), CLAUDE_BATCH):
        batch = unique[start:start + CLAUDE_BATCH]
        prompt = prompt_for(conn, batch)
        # What is written so far is complete; committing it frees SQLite's
        # write lock for the length of the model call, so a tap elsewhere in
        # Money isn't refused "database is locked" (review, Nov 5).
        conn.commit()
        try:
            model, answers = call(prompt)
        except Exception as exc:                   # noqa: BLE001 — Plaid's guess stands
            log.warning("money: Claude could not sort %s shop(s): %s", len(batch), exc)
            return sorted_count
        for answer in answers or []:
            if not isinstance(answer, dict):
                continue
            try:
                i = int(answer.get("i"))
            except (TypeError, ValueError):
                continue
            # The schema allows any integer, and -1 would be the batch's last purchase (review Nov 20).
            if not 0 <= i < len(batch):
                continue
            row = batch[i]
            category = answer.get("category")
            category = category if category in valid else None
            conn.execute("INSERT INTO ai_answers (merchant_key, category, model, answered_at) VALUES (?,?,?,?) "
                         "ON CONFLICT(merchant_key) DO UPDATE SET category=excluded.category, "
                         "model=excluded.model, answered_at=excluded.answered_at",
                         (row["merchant_key"], category, model, store.now()))
            if category:
                for r in rows:
                    if r["merchant_key"] == row["merchant_key"]:
                        sorted_count += _guess(conn, r["id"], category)
    return sorted_count


# One answer per purchase, as structured output. The category is a plain
# string, not an enum of the ids: a schema is cached by Anthropic outside zero
# retention, and a person's own category names are theirs. `ask_claude` checks
# the id against the table.
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {"i": {"type": "integer"},
                   "category": {"anyOf": [{"type": "string"}, {"type": "null"}]}},
    "required": ["i", "category"],
    "additionalProperties": False,
}


def _default_call(prompt: str) -> Tuple[str, list]:
    from core import budget as corebudget
    from core import llm

    # Classification: thinking off (Haiku 5.5 allows it at effort low), so no
    # thinking room on top of the 1,500 tokens a batch of 40 answers needs.
    return llm.call_personal(prompt, 1500, llm.LLMConfig.from_env(),
                             within_budget=lambda p: corebudget.within_budget(p, feature="money"),
                             feature="money", schema=ANSWER_SCHEMA, thinking=False)


# ── Transfers between your own accounts ───────────────────────────────────────

def _surely_not_a_transfer(row: Any) -> bool:
    """The bank is sure it is a purchase, or a paycheck."""
    if (row["pfc_confidence"] or "") not in categories.CONFIDENT or (row["pfc_primary"] or "") in TRANSFERISH:
        return False
    return (row["amount"] > 0 and categories.from_plaid(row["pfc_primary"], row["pfc_detailed"])[0] == "spend") \
        or row["pfc_detailed"] in PAY


def pair_transfers(conn: sqlite3.Connection, ids: Iterable[str]) -> int:
    """Money leaving one of your accounts and arriving in another, same amount,
    within a few days, is a transfer (or saving, when it went into savings or
    investments, or a card payment, when it went to a card). Each is one half of one transfer
    (`paired_with`), never of a second. What the bank is sure is a purchase or a paycheck is not a half,
    and nor is a loan's payment: that is a bill, however the loan's own account shows it."""
    n = 0
    for row in _rows(conn, ids):
        if row["kind_source"] == "you":
            continue
        if "paired_with" not in row.keys():
            return 0              # a database from before migration 045
        day = date.fromisoformat(row["date"])
        lo = (day - timedelta(days=TRANSFER_WINDOW_DAYS)).isoformat()
        hi = (day + timedelta(days=TRANSFER_WINDOW_DAYS)).isoformat()
        now = conn.execute("SELECT paired_with, kind_source FROM transactions WHERE id = ?", (row["id"],)).fetchone()
        if now["kind_source"] == "you" or row["account_role"] == "loan" or _surely_not_a_transfer(row):
            continue
        other = next((o for o in conn.execute(
            "SELECT t.id, t.amount, t.pfc_primary, t.pfc_detailed, t.pfc_confidence, a.role FROM transactions t "
            "JOIN accounts a ON a.id = t.account_id "
            "WHERE t.account_id != ? AND ABS(t.amount + ?) < 0.005 AND t.date BETWEEN ? AND ? "
            "AND t.removed = 0 AND t.kind_source = 'auto' AND a.role != 'loan' AND (t.paired_with = ? OR NOT EXISTS ("
            "SELECT 1 FROM transactions p WHERE p.id = t.paired_with AND p.removed = 0)) "
            "ORDER BY t.id = COALESCE(?, '') DESC, ABS(julianday(t.date) - julianday(?))",
            (row["account_id"], row["amount"], lo, hi, row["id"], now["paired_with"], row["date"]))
            if not _surely_not_a_transfer(o)), None)
        if other is None:
            continue
        out_role, in_role = (row["account_role"], other["role"]) if row["amount"] > 0 else (other["role"], row["account_role"])
        # A purchase on a card is never money leaving for another account, and
        # a $20 coffee the day a friend pays you $20 is not a transfer: one side
        # must be one the bank itself calls a transfer or a payment.
        if out_role not in ("checking", "savings", "investment"):
            continue
        if not ({row["pfc_primary"], other["pfc_primary"]} & TRANSFERISH):
            continue
        if in_role == "card":
            kind = "card_payment"
        elif in_role in ("savings", "investment") and out_role == "checking":
            kind = "saving"
        else:
            kind = "transfer"
        for tx_id, half in ((row["id"], other["id"]), (other["id"], row["id"])):
            conn.execute("UPDATE transactions SET kind=?, category=NULL, category_source='none', "
                         "category_reason='', guess=0, updated_at=?, paired_with=? WHERE id=? AND kind_source='auto' "
                         "AND category_source != 'you'",
                         (kind, store.now(), half, tx_id))
        n += 1
    return n


# ── The whole pass ────────────────────────────────────────────────────────────

def sort_new(conn: sqlite3.Connection, ids: Iterable[str], claude: bool = True,
             call: Optional[Callable[[str], Tuple[str, list]]] = None) -> Dict[str, int]:
    ids = list(ids)
    report = {"sorted": 0, "private": 0, "claude": 0, "transfers": 0}
    ask: List[Any] = []
    for row in _rows(conn, ids):
        if row["kind_source"] != "you":
            kind = kind_for(row)
            if kind == "income" and (row["pfc_primary"] or "") not in INCOMEISH and _refund_of(conn, row):
                kind = "refund"
            if kind == "transfer" and recurring.p2p_bill(conn, row) is not None:
                # Rent by Zelle you counted as a bill (recurring.count_as_bill):
                # a bill, as yours, so nothing files it back as a transfer
                # (repair_kinds, pair_transfers and a re-sort leave yours be).
                kind = "spend"
                conn.execute("UPDATE transactions SET kind_source = 'you' WHERE id = ?", (row["id"],))
            conn.execute("UPDATE transactions SET kind = ? WHERE id = ?", (kind, row["id"]))
        else:
            kind = row["kind"]
        # Inherited from its pending charge, or set by hand: leave it.
        if row["category_source"] == "none" and not row["guess"]:
            if kind == "spend":
                if categorize(conn, row) == "claude":
                    ask.append(row)
                report["sorted"] += 1
            elif kind == "refund":
                original = _refund_of(conn, row)
                if original is not None:
                    conn.execute("UPDATE transactions SET refund_of=?, category=?, category_source='plaid', "
                                 "category_reason='A refund of an earlier purchase', guess=0 WHERE id=?",
                                 (original["id"], original["category"], row["id"]))
                else:
                    categorize(conn, row)
                report["sorted"] += 1
        # Money from a shop filed as income is a refund with no purchase here to name: it names the shop too.
        from_shop = kind == "income" and row["amount"] < 0 and bool(row["pfc_primary"]) \
            and row["pfc_primary"] not in INCOMEISH
        if kind in ("spend", "refund") or from_shop:
            def fresh(tx_id: str = row["id"]) -> sqlite3.Row:
                return conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()

            # Your own privacy first, so a heads-up meant for this purchase is
            # used up by it (and its label kept) rather than left to catch a
            # later one; then the plan it paid for, which makes it private
            # only if nothing already has.
            made = apply_privacy(conn, fresh())
            if kind == "spend" and link_plans(conn, fresh()):
                made = made or "plan"
            if made:
                report["private"] += 1
    report["transfers"] = pair_transfers(conn, ids)
    # Memory or a plan may have answered with a parent the bank's label narrows.
    refine_subcategories(conn, ids)
    # An 'always work' shop (work.py): its new purchases arrive flagged, to be seen and undone.
    from apps.money import work

    work.apply_new(conn, ids)
    if claude and ask:
        # Re-read: privacy may have been applied after the row was collected.
        report["claude"] = ask_claude(conn, unsure(conn, [r["id"] for r in ask]), call=call)
    return report


# ── Your corrections ──────────────────────────────────────────────────────────

def record_choice(conn: sqlite3.Connection, key: str, category: str) -> None:
    if not key or not category:
        return
    conn.execute("INSERT INTO choices (merchant_key, category, n, last_at) VALUES (?, ?, 1, ?) "
                 "ON CONFLICT(merchant_key, category) DO UPDATE SET n = n + 1, last_at = excluded.last_at",
                 (key, category, store.now()))


def rule_offer(conn: sqlite3.Connection, key: str, category: str) -> Optional[Dict[str, Any]]:
    """After the third matching change, offer a rule, with what it would change."""
    if not key or _rule(conn, key):
        return None
    row = conn.execute("SELECT n FROM choices WHERE merchant_key = ? AND category = ?", (key, category)).fetchone()
    if not row or row["n"] < RULE_OFFER_AFTER:
        return None
    return dict(rule_would_change(conn, key, category), merchant_key=key, category=category)


def rule_would_change(conn: sqlite3.Connection, key: str, category: Optional[str]) -> Dict[str, Any]:
    """What a rule for this shop would move: its purchases in another
    category that you didn't sort by hand (`make_rule` leaves those)."""
    group, keys = _group_sql(conn, key)
    other = conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total FROM transactions WHERE " + group +
        " AND removed = 0 AND kind = 'spend' AND (category IS NULL OR category != ?) AND category_source != 'you'"
        + _hers_to_move() + categories.keeps_deliveries(category), keys + [category]).fetchone()
    return {"would_change": other["n"], "would_change_total": round(other["total"], 2)}


def make_rule(conn: sqlite3.Connection, key: str, category: Optional[str], label: str = "",
              private: bool = False, private_label: str = "", apply_to_past: bool = True,
              conditions: Optional[Dict[str, Any]] = None, only: Optional[Iterable[str]] = None) -> int:
    """The rule for a shop; returns how many purchases already here moved.
    `conditions` and `only` as make_name_rule's."""
    if not key:
        raise ValueError("a rule needs a shop")
    existing = conn.execute("SELECT * FROM rules WHERE merchant_key = ?", (key,)).fetchone()
    conds = _settings(existing, conditions or {})
    conn.execute("INSERT INTO rules (merchant_key, label, category, private, private_label, flag, amount_min, "
                 "amount_max, account_id) VALUES (?,?,?,?,?,?,?,?,?) "
                 "ON CONFLICT(merchant_key) DO UPDATE SET label=excluded.label, category=excluded.category, "
                 "private=excluded.private, private_label=excluded.private_label, flag=excluded.flag, "
                 "amount_min=excluded.amount_min, amount_max=excluded.amount_max, account_id=excluded.account_id",
                 (key, label, category, 1 if private else 0, private_label, conds["flag"], conds["amount_min"],
                  conds["amount_max"], conds["account_id"]))
    changed = 0
    if private:
        # What is already there too, refunds included, as adding a shop to the
        # private list does: a private rule that left past purchases named
        # would hide nothing (review, Nov 5).
        conn.execute("UPDATE transactions SET private=1, private_source='rule', "
                     "private_label=CASE WHEN private_label = '' THEN ? ELSE private_label END "
                     "WHERE merchant_key=? AND private=0", (private_label or label, key))
    if apply_to_past and category:
        # Never over a purchase you changed by hand; only those that meet
        # its conditions, and of those only the ones kept ticked.
        cond, cargs = conditions_sql(conds)
        picked, pargs = _only(only)
        # Every purchase the shop counts, those merged into it too (merges.py).
        group, keys = _group_sql(conn, key)
        changed = conn.execute(
            "UPDATE transactions SET category=?, category_source='rule', category_reason='Your rule', guess=0, "
            "updated_at=? WHERE " + group + " AND kind='spend' AND category_source != 'you' AND removed=0" + cond
            + _hers_to_move()
            + categories.keeps_deliveries(category)      # a delivery stays in Groceries (categorize)
            + picked, [category, store.now()] + keys + cargs + ([category] + pargs if only is not None else [])).rowcount
    return changed
