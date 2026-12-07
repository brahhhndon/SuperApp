"""A shop as a whole, and the Undo for what changes one (2026-11-09).

The owner: "Let's add the functionality [to un-private a shop]. In fact,
let's do a review and make sure we have better functionality across all of
the tagging and rules. For example, if I want to search for everything from a
vendor and create a rule or rename or tag."

Three things live here, each kept as one batch in `undo_batches` (migration
027) so its Undo puts back exactly what it found and leaves anything changed
since:

  * **Kept private, and no longer.** A shop is kept private by the private
    list (`private_shops`, "Every purchase there, from now on") or by a
    private rule. `kept_private` lists both, named only behind Face ID;
    `keep_private` puts a shop on the list; `stop_private` takes it off
    (and its rule's privacy) and, when asked, makes ordinary the purchases
    that were private only because of the shop (`private_source` 'shop' for
    the list, 'rule' for a rule, and their refunds). Purchases made private
    one at a time ('you'), by a heads-up or by a plan stay private: each was
    its own choice.
  * **Rules with Undo.** Making, changing or stopping a shop's rule or a
    "names containing" rule records the rule as it was and every purchase
    it could move, so Undo puts the rule back and the purchases it moved
    (only those still as the rule left them).
  * **What a rule covers**, in a number, for the rules list.

Privacy (P1): nothing here answers with a shop's name or key. The private
list's names come back only to a request Face ID opened (the route asks);
an Undo's rows stay on the server. Nothing is sent to Claude, and nothing
moves money.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from apps.money import privacy, sorting, store

# The reasons a rule writes on what it sorts (sorting.categorize, make_rule).
SHOP_REASONS = ("Your rule", sorting.FLAG_REASON)


def _record(conn: sqlite3.Connection, kind: str, rows: List[Any], count: int) -> int:
    cur = conn.execute("INSERT INTO undo_batches (kind, made_at, rows, count, who) VALUES (?, ?, ?, ?, ?)",
                       (kind, store.now(), json.dumps(rows), count, store.who()))
    return int(cur.lastrowid)


def _row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


# ── Kept private ──────────────────────────────────────────────────────────────

def _kept(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """Every shop kept private, by key: on the list, by a private rule, or both."""
    out: Dict[str, Dict[str, Any]] = {}
    for r in conn.execute("SELECT merchant_key, label, created_at FROM private_shops ORDER BY created_at DESC"):
        out[r["merchant_key"]] = {"label": r["label"] or "", "list": True, "rule_id": None,
                                  "created_at": r["created_at"]}
    for r in conn.execute("SELECT id, merchant_key, private_label, created_at FROM rules WHERE private = 1 "
                          "ORDER BY created_at DESC"):
        entry = out.setdefault(r["merchant_key"], {"label": r["private_label"] or "", "list": False,
                                                   "rule_id": None, "created_at": r["created_at"]})
        entry["rule_id"] = r["id"]
        entry["label"] = entry["label"] or r["private_label"] or ""
    return out


def _sources(entry: Dict[str, Any]) -> List[str]:
    """The `private_source` a shop's purchases carry when only the shop made them private."""
    return (["shop"] if entry["list"] else []) + (["rule"] if entry["rule_id"] else [])


def _because(conn: sqlite3.Connection, key: str, sources: List[str]) -> List[sqlite3.Row]:
    """The purchases private only because the shop is: its own (from the
    list or the rule) and the refunds of those, which hid with them."""
    if not sources:
        return []
    marks = ",".join("?" * len(sources))
    # Every one, however many: Stop acts on all of them, so its Undo must know all of them.
    rows = conn.execute("SELECT id, private_label, private_until, private_source FROM transactions "
                        "WHERE merchant_key = ? AND private = 1 AND private_source IN ({})".format(marks),
                        [key] + sources).fetchall()
    ids = [r["id"] for r in rows]
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        rows += conn.execute("SELECT id, private_label, private_until, private_source FROM transactions "
                             "WHERE private = 1 AND private_source = 'refund' AND refund_of IN ({})".format(
                                 ",".join("?" * len(part))), part).fetchall()
    return rows


def _shown_name(conn: sqlite3.Connection, key: str) -> str:
    """The shop as Face ID shows it: the bank's name (as it always has
    here), else a name you gave it."""
    row = conn.execute("SELECT COALESCE(NULLIF(merchant_name, ''), name) FROM transactions WHERE merchant_key = ? "
                       "ORDER BY date DESC, id DESC LIMIT 1", (key,)).fetchone()
    return (row[0] if row and row[0] else "") or store.shop_rename(conn, key) or "A shop"


def kept_private(conn: sqlite3.Connection, open_: bool) -> Dict[str, Any]:
    """Settings' always-private shops: how many, and (only when `open_`,
    Face ID having opened the request) each by name, with the label it shows
    by, how many purchases it has and how many are private only because of
    it (what "Stop keeping it private" would show again)."""
    kept = _kept(conn)
    if not open_:
        return {"locked": True, "count": len(kept), "items": []}
    items = []
    for key, entry in kept.items():
        total = conn.execute("SELECT COUNT(*) FROM transactions WHERE merchant_key = ? AND removed = 0",
                             (key,)).fetchone()[0]
        because = len(_because(conn, key, _sources(entry)))
        items.append({"merchant_key": key, "label": entry["label"], "shop": _shown_name(conn, key),
                      "count": total, "because": because, "on_list": entry["list"],
                      "rule_id": entry["rule_id"], "created_at": entry["created_at"]})
    return {"locked": False, "count": len(items), "items": items}


def key_of(conn: sqlite3.Connection, body: Dict[str, Any]) -> str:
    """The shop a request means, by its key, a private rule's id, or one of
    its purchases. Never echoed back: a key can be the shop's name."""
    kept = _kept(conn)
    if body.get("merchant_key"):
        key = str(body["merchant_key"])
    elif body.get("rule_id") is not None:
        row = conn.execute("SELECT merchant_key FROM rules WHERE id = ?", (body.get("rule_id"),)).fetchone()
        key = row[0] if row else ""
    elif body.get("transaction_id"):
        row = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?",
                           (str(body["transaction_id"]),)).fetchone()
        key = row[0] if row else ""
    else:
        raise ValueError("say which shop: merchant_key, rule_id or transaction_id")
    if not key or key not in kept:
        raise LookupError("no shop kept private like that")
    return key


def _linked(conn: sqlite3.Connection, key: str) -> List[str]:
    """`key` and the shops merged with it (into it, or into the shop it is
    merged into), whether or not the merge counts now: a merge stops counting
    while a shop is private (store.MERGED), and these were one shop to you."""
    try:
        merges = conn.execute("SELECT merchant_key, into_key FROM shop_merges").fetchall()
    except sqlite3.OperationalError:
        return [key]          # a database from before migration 023
    roots = {key} | {r[1] for r in merges if r[0] == key}
    out = set(roots) | {r[0] for r in merges if r[1] in roots}
    return [key] + sorted(out - {key})


def stop_private(conn: sqlite3.Connection, key: str, ordinary: bool = True) -> Dict[str, Any]:
    """The shop (and any shop merged with it that is kept private too) is no
    longer kept private: off the list, its rule no longer private (a rule
    only for privacy goes; one with a category keeps it). With `ordinary`,
    its purchases private only because of the shop show it again; without,
    they stay private as if made private one at a time (`private_source`
    'you'), so nothing is left private by a shop no longer kept private.
    Those you made private one at a time stay private either way. The route
    asks Face ID first, as this shows the shop."""
    kept = _kept(conn)
    if key not in kept:
        raise LookupError("no shop kept private like that")
    keys = [k for k in _linked(conn, key) if k in kept]
    parts, made = [], 0
    for k in keys:
        listed = conn.execute("SELECT * FROM private_shops WHERE merchant_key = ?", (k,)).fetchone()
        rule = conn.execute("SELECT * FROM rules WHERE merchant_key = ? AND private = 1", (k,)).fetchone()
        rows = _because(conn, k, _sources(kept[k]))
        for r in rows:
            if ordinary:
                conn.execute("UPDATE transactions SET private = 0, private_until = NULL, private_source = '' "
                             "WHERE id = ?", (r["id"],))
            else:
                conn.execute("UPDATE transactions SET private_source = 'you' WHERE id = ?", (r["id"],))
        made += len(rows) if ordinary else 0
        conn.execute("DELETE FROM private_shops WHERE merchant_key = ?", (k,))
        if rule is not None:
            if rule["category"]:
                conn.execute("UPDATE rules SET private = 0, private_label = '' WHERE id = ?", (rule["id"],))
            else:
                conn.execute("DELETE FROM rules WHERE id = ?", (rule["id"],))
        parts.append({"key": k, "list": _row(listed), "rule": _row(rule),
                      "txs": [dict(r) for r in rows] if ordinary else [],
                      "kept": [] if ordinary else [dict(r) for r in rows]})
    # A shop merged with it starts counting again, and their streams' names follow.
    privacy._renamed(conn)
    marks = ",".join("?" * len(keys))
    still = conn.execute("SELECT COUNT(*) FROM transactions WHERE merchant_key IN ({}) AND private = 1 "
                         "AND removed = 0".format(marks), keys).fetchone()[0]
    undo = _record(conn, "unprivate", parts, made)
    return {"ok": True, "made_ordinary": made, "still_private": still, "undo": undo}


def keep_private(conn: sqlite3.Connection, row: Any, label: str, whole: bool = False) -> Dict[str, Any]:
    """Every purchase from this purchase's shop, now and later, private
    (the private list). With `whole` (a shop's sheet, or a selection of one
    shop: the shop as Money counts it), the shop it counts as and every shop
    merged into it, each on the list, since a merge stops counting once a
    shop is private and a shop left off would go on naming it (P1). Answers
    how many it hid and `undo`, which shows them again and so takes Face ID,
    as making any ordinary does."""
    keys = [row["merchant_key"]]
    if whole:
        key = store.shop_key(conn, row["merchant_key"]) or row["merchant_key"]
        # Read before any goes on the list: the group leaves out a private shop.
        keys = list(dict.fromkeys((store.shop_group(conn, key) or [key]) + keys))
    parts, hidden = [], 0
    for k in keys:
        listed = conn.execute("SELECT * FROM private_shops WHERE merchant_key = ?", (k,)).fetchone()
        conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES (?, ?) "
                     "ON CONFLICT(merchant_key) DO UPDATE SET label = excluded.label", (k, label))
        hid = conn.execute("SELECT id, private_label FROM transactions WHERE merchant_key = ? AND private = 0",
                           (k,)).fetchall()
        # Refunds too: "Catbird +$186" names the shop (review, Nov 5).
        conn.execute("UPDATE transactions SET private=1, private_source='shop', "
                     "private_label=CASE WHEN private_label = '' THEN ? ELSE private_label END "
                     "WHERE merchant_key=? AND private=0", (label, k))
        hidden += len(hid)
        parts.append({"key": k, "list": _row(listed),
                      "txs": [{"id": r["id"], "private_label": r["private_label"]} for r in hid]})
    privacy._renamed(conn)
    undo = _record(conn, "private_shop", parts, hidden)
    return {"ok": True, "made_private": hidden, "undo": undo}


def undo_unprivate(conn: sqlite3.Connection, rows: List[Dict[str, Any]]) -> int:
    """Kept private again: back on the list, its rule private again, and the
    purchases made ordinary private again (any made private since stay), or
    those kept private, private because of the shop again."""
    n = 0
    for r in rows:
        listed, rule = r.get("list"), r.get("rule")
        if listed:
            conn.execute("INSERT OR IGNORE INTO private_shops (merchant_key, label, created_at) VALUES (?, ?, ?)",
                         (listed["merchant_key"], listed["label"], listed["created_at"]))
        if rule:
            if conn.execute("SELECT 1 FROM rules WHERE merchant_key = ?", (rule["merchant_key"],)).fetchone():
                conn.execute("UPDATE rules SET private = 1, private_label = ? WHERE merchant_key = ?",
                             (rule["private_label"], rule["merchant_key"]))
            else:
                _put_rule(conn, "rules", rule)
        for t in r.get("txs") or []:
            n += conn.execute("UPDATE transactions SET private = 1, private_label = ?, private_until = ?, "
                              "private_source = ? WHERE id = ? AND private = 0",
                              (t["private_label"], t["private_until"], t["private_source"], t["id"])).rowcount
        for t in r.get("kept") or []:
            n += conn.execute("UPDATE transactions SET private_source = ? WHERE id = ? AND private = 1 "
                              "AND private_source = 'you'", (t["private_source"], t["id"])).rowcount
    privacy._renamed(conn)
    return n


def undo_private_shop(conn: sqlite3.Connection, rows: List[Dict[str, Any]]) -> int:
    """Off the private list again (or back to the label it had there), and
    the purchases it hid ordinary again: those it hid, and any that arrived
    since and were hidden by the list alone, once the shop is off it. The
    route asks Face ID first."""
    n = 0
    for r in rows:
        listed = r.get("list")
        if listed:
            conn.execute("UPDATE private_shops SET label = ? WHERE merchant_key = ?", (listed["label"], r["key"]))
        else:
            conn.execute("DELETE FROM private_shops WHERE merchant_key = ?", (r["key"],))
        for t in r.get("txs") or []:
            n += conn.execute("UPDATE transactions SET private = 0, private_until = NULL, private_source = '', "
                              "private_label = ? WHERE id = ? AND private = 1 AND private_source = 'shop'",
                              (t["private_label"], t["id"])).rowcount
        if not listed:
            # Off the list: nothing may stay private because of it (a purchase synced meanwhile).
            n += conn.execute("UPDATE transactions SET private = 0, private_until = NULL, private_source = '' "
                              "WHERE merchant_key = ? AND private = 1 AND private_source = 'shop'",
                              (r["key"],)).rowcount
    privacy._renamed(conn)
    return n


def kept_private_shop(conn: sqlite3.Connection, tx_id: str) -> bool:
    """Whether this purchase's shop is kept private now (the private list or
    a private rule): yes or no, never which shop."""
    row = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (tx_id,)).fetchone()
    if row is None:
        raise LookupError("no transaction {}".format(tx_id))
    return bool(row[0]) and row[0] in _kept(conn)


# ── Rules with Undo ───────────────────────────────────────────────────────────

RULE_TABLES = ("rules", "name_rules")
_TX_FIELDS = ("id", "category", "category_source", "category_reason", "guess", "updated_at")


def _put_rule(conn: sqlite3.Connection, table: str, rule: Dict[str, Any]) -> None:
    """A rule row back as it was, every column it had."""
    have = {r[1] for r in conn.execute("PRAGMA table_info({})".format(table))}
    # Its own id when that is free, so Settings' list keeps its place.
    free = rule.get("id") is not None and conn.execute(
        "SELECT 1 FROM {} WHERE id = ?".format(table), (rule["id"],)).fetchone() is None
    cols = [c for c in rule if c in have and (c != "id" or free)]
    conn.execute("INSERT INTO {} ({}) VALUES ({})".format(table, ", ".join(cols), ", ".join("?" * len(cols))),
                 [rule[c] for c in cols])


def _shop_targets(conn: sqlite3.Connection, key: str) -> Tuple[str, List[Any]]:
    """Every purchase a shop's rule could move (sorting.make_rule's, before its conditions)."""
    group, keys = sorting._group_sql(conn, key)
    return group + " AND kind = 'spend' AND category_source != 'you' AND removed = 0", keys


def _snapshot(conn: sqlite3.Connection, where: str, args: List[Any]) -> List[Dict[str, Any]]:
    """Every purchase the rule could move, however many: Undo puts back all it moved."""
    return [dict(r) for r in conn.execute("SELECT {} FROM transactions WHERE {}".format(
        ", ".join(_TX_FIELDS), where), list(args))]


def shop_rule(conn: sqlite3.Connection, key: str, category: Optional[str], **kwargs: Any) -> Tuple[int, int]:
    """sorting.make_rule, with Undo: (purchases moved, undo id)."""
    before = conn.execute("SELECT * FROM rules WHERE merchant_key = ?", (key,)).fetchone()
    where, args = _shop_targets(conn, key)
    txs = _snapshot(conn, where, args)
    changed = sorting.make_rule(conn, key, category, **kwargs)
    # What it set, so Undo moves back only purchases still as this rule left them.
    return changed, _record(conn, "rule", [{"table": "rules", "match": key, "before": _row(before), "txs": txs,
                                            "set": category, "reasons": list(SHOP_REASONS)}], changed)


def name_rule(conn: sqlite3.Connection, pattern: str, category: str, **kwargs: Any) -> Tuple[int, int, int]:
    """sorting.make_name_rule, with Undo: (rule id, purchases moved, undo id)."""
    pattern = sorting.clean_pattern(pattern)
    before = conn.execute("SELECT * FROM name_rules WHERE pattern = ?", (pattern,)).fetchone()
    txs = _snapshot(conn, sorting._NAME_RULE_TARGETS, [pattern]) if len(pattern) >= sorting.NAME_RULE_MIN else []
    rule_id, changed = sorting.make_name_rule(conn, pattern, category, **kwargs)
    reason = sorting._name_reason(pattern)
    undo = _record(conn, "rule", [{"table": "name_rules", "match": pattern, "before": _row(before), "txs": txs,
                                   "set": category, "reasons": [reason, reason + ", flagged to look over"]}],
                   changed)
    return rule_id, changed, undo


def stop_rule(conn: sqlite3.Connection, table: str, rule_id: int) -> Dict[str, Any]:
    """Stop a rule: a shop's sorts purchase by purchase again, a "names
    containing" rule goes. A private rule keeps hiding its shop: only its
    category goes (Stop keeping it private is its own, with Face ID).
    Purchases it sorted stay where they are. Answers `undo`."""
    if table not in RULE_TABLES:
        raise ValueError("no such rules")
    rule = conn.execute("SELECT * FROM {} WHERE id = ?".format(table), (rule_id,)).fetchone()
    if rule is None:
        raise LookupError("no rule {}".format(rule_id))
    if table == "rules" and rule["private"]:
        conn.execute("UPDATE rules SET category = NULL WHERE id = ?", (rule_id,))
    else:
        conn.execute("DELETE FROM {} WHERE id = ?".format(table), (rule_id,))
    match = rule["merchant_key"] if table == "rules" else rule["pattern"]
    return {"ok": True, "undo": _record(conn, "rule", [{"table": table, "match": match, "before": dict(rule),
                                                         "txs": []}], 0)}


def undo_rule(conn: sqlite3.Connection, rows: List[Dict[str, Any]]) -> int:
    """The rule as it was (gone, if it was new) and the purchases it moved
    as they were, if still as this rule left them: in the category it set,
    for its reason. One you sorted since, or another rule moved since, stays.

    Never less private (review, Nov 9): a shop's rule that is private now
    stays private whatever it was before, as showing the shop again takes
    Face ID (POST /private-shops/stop); a rule that was new keeps only its
    privacy."""
    n = 0
    renamed = False
    for r in rows:
        table, before = r["table"], r.get("before")
        if table not in RULE_TABLES:
            continue
        column = "merchant_key" if table == "rules" else "pattern"
        restore = dict(before) if before else None
        if table == "rules":
            now = conn.execute("SELECT * FROM rules WHERE merchant_key = ?", (r["match"],)).fetchone()
            if now is not None and now["private"] and not (restore and restore.get("private")):
                if restore is None:
                    restore = dict(now, category=None, flag=0, amount_min=None, amount_max=None, account_id=None)
                else:
                    restore.update(private=1, private_label=now["private_label"])
            renamed = True
        conn.execute("DELETE FROM {} WHERE {} = ?".format(table, column), (r["match"],))
        if restore:
            _put_rule(conn, table, restore)
        reasons = r.get("reasons") or []
        if not r.get("set") or not reasons:
            continue
        marks = ",".join("?" * len(reasons))
        for t in r.get("txs") or []:
            n += conn.execute(
                "UPDATE transactions SET category = ?, category_source = ?, category_reason = ?, guess = ?, "
                "updated_at = ? WHERE id = ? AND category_source = 'rule' AND category IS ? "
                "AND category_reason IN ({}) "
                "AND NOT (category IS ? AND category_source IS ? AND category_reason IS ?)".format(marks),
                [t["category"], t["category_source"], t["category_reason"], t["guess"], t["updated_at"], t["id"],
                 r["set"]] + reasons + [t["category"], t["category_source"], t["category_reason"]]).rowcount
    if renamed:
        privacy._renamed(conn)
    return n


# ── What a rule covers ────────────────────────────────────────────────────────

def covers_shop(conn: sqlite3.Connection, key: str, category: Optional[str], private: bool = True) -> int:
    """How many purchases a shop's rule has sorted where they are now. `private=False`
    leaves private purchases out: the partner's sheet, whose purchases and total do, or
    the difference between the two would count them (security review F5)."""
    if not key or not category:
        return 0
    group, keys = sorting._group_sql(conn, key)
    return conn.execute("SELECT COUNT(*) FROM transactions WHERE " + group + " AND removed = 0 "
                        "AND category_source = 'rule' AND category = ? AND category_reason IN (?, ?)"
                        + ("" if private else " AND private = 0"),
                        keys + [category, SHOP_REASONS[0], SHOP_REASONS[1]]).fetchone()[0]


def covers_words(conn: sqlite3.Connection, pattern: str) -> int:
    """How many purchases a "names containing" rule has sorted."""
    reason = sorting._name_reason(pattern)
    return conn.execute("SELECT COUNT(*) FROM transactions WHERE removed = 0 AND category_source = 'rule' "
                        "AND category_reason IN (?, ?)", (reason, reason + ", flagged to look over")).fetchone()[0]
