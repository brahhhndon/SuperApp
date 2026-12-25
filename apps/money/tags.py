"""Tags (roadmap X7): free-form words on a purchase, several a purchase.

Put on and taken off from the purchase sheet (the whole set at once, so its
Undo is the set before) or a selection in Activity (one tag on or off every
pick, one Undo), filtered in Activity by the tag's id (never its words, in
an address: P6) and added up there by tag, renamed (two names made one) and
removed in Settings, and written in the export.

They are the owner's words, so the app shows them, a private purchase's too.
They never go to Claude (agent.py reads no tag), and a private purchase's
export row leaves them out, as it leaves out its note.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional

from core import access

from apps.money import store

# Offered before they're used (Lunch Money's and Copilot's usual ones).
SUGGESTED = ("trip", "reimbursable", "gift", "tax-deductible", "work")
LONGEST = 40
MOST_ON_ONE = 20

# Activity's filter: the purchases with this tag.
HAS_TAG = "t.id IN (SELECT tt.transaction_id FROM transaction_tags tt WHERE tt.tag_id = ?)"


def clean(name: Any) -> str:
    """A tag as kept: trimmed, one space between words, at most 40 letters."""
    words = re.sub(r"\s+", " ", str(name or "")).strip()
    if not words:
        raise ValueError("A tag needs a name")
    if len(words) > LONGEST:
        raise ValueError("A tag is at most {} letters".format(LONGEST))
    return words


def find(conn: sqlite3.Connection, name: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT id, name FROM tags WHERE name = ?", (name,)).fetchone()


def get_or_make(conn: sqlite3.Connection, name: Any) -> int:
    words = clean(name)
    row = find(conn, words)
    if row is not None:
        return int(row["id"])
    return int(conn.execute("INSERT INTO tags (name) VALUES (?)", (words,)).lastrowid)


def every(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Every tag with how many purchases have it, by name, and the suggested
    ones not yet made."""
    if access.is_partner():
        # His words on a private purchase are not shown to her, so a tag only
        # private purchases carry is not in her list, and none is counted on one.
        rows = conn.execute(
            "SELECT g.id, g.name, COUNT(CASE WHEN p.private = 0 THEN 1 END) AS n, COUNT(tt.transaction_id) AS total "
            "FROM tags g LEFT JOIN transaction_tags tt ON tt.tag_id = g.id "
            "LEFT JOIN transactions p ON p.id = tt.transaction_id "
            "GROUP BY g.id HAVING total = 0 OR n > 0 ORDER BY g.name COLLATE NOCASE")
    else:
        rows = conn.execute(
            "SELECT g.id, g.name, COUNT(tt.transaction_id) AS n FROM tags g "
            "LEFT JOIN transaction_tags tt ON tt.tag_id = g.id GROUP BY g.id ORDER BY g.name COLLATE NOCASE")
    items = [{"id": r["id"], "name": r["name"], "count": r["n"]} for r in rows]
    have = {x["name"].lower() for x in items}
    return {"items": items, "suggested": [s for s in SUGGESTED if s not in have]}


def of(conn: sqlite3.Connection, tx_id: str) -> List[Dict[str, Any]]:
    # A private purchase's tags are his words about it: none are the partner's to read.
    hidden = " AND NOT EXISTS (SELECT 1 FROM transactions p WHERE p.id = tt.transaction_id AND p.private = 1)" \
        if access.is_partner() else ""
    return [{"id": r["id"], "name": r["name"]} for r in conn.execute(
        "SELECT g.id, g.name FROM transaction_tags tt JOIN tags g ON g.id = tt.tag_id "
        "WHERE tt.transaction_id = ?" + hidden + " ORDER BY g.name COLLATE NOCASE", (tx_id,))]


def on_purchase(conn: sqlite3.Connection, tx_id: str) -> Dict[str, Any]:
    """The sheet's tags: this purchase's, and every tag to offer."""
    return dict(every(conn), tags=of(conn, tx_id))


def set_for(conn: sqlite3.Connection, tx_id: str, names: Iterable[Any]) -> Dict[str, Any]:
    """The purchase's tags become `names` (made as needed). A tag no purchase
    has any more stays, for Settings to rename or remove."""
    if store.transaction(conn, tx_id) is None:
        raise LookupError("no transaction {}".format(tx_id))
    wanted: List[int] = []
    for name in names or []:
        tag_id = get_or_make(conn, name)
        if tag_id not in wanted:
            wanted.append(tag_id)
    if len(wanted) > MOST_ON_ONE:
        raise ValueError("At most {} tags on one purchase".format(MOST_ON_ONE))
    conn.execute("DELETE FROM transaction_tags WHERE transaction_id = ?", (tx_id,))
    conn.executemany("INSERT INTO transaction_tags (transaction_id, tag_id) VALUES (?, ?)",
                     [(tx_id, t) for t in wanted])
    return on_purchase(conn, tx_id)


def _record(conn: sqlite3.Connection, kind: str, name: str, ids: List[str]) -> int:
    return int(conn.execute("INSERT INTO undo_batches (kind, made_at, rows, count, who) VALUES (?, ?, ?, ?, ?)",
                            (kind, store.now(), json.dumps([{"tag": name, "ids": ids}]), len(ids), store.who())).lastrowid)


def tag_many(conn: sqlite3.Connection, rows: List[Any], name: Any) -> Dict[str, Any]:
    """One tag on every picked purchase. Undo takes it off those that didn't
    have it already."""
    tag_id = get_or_make(conn, name)
    words = conn.execute("SELECT name FROM tags WHERE id = ?", (tag_id,)).fetchone()["name"]
    added = [r["id"] for r in rows if conn.execute(
        "INSERT OR IGNORE INTO transaction_tags (transaction_id, tag_id) VALUES (?, ?)",
        (r["id"], tag_id)).rowcount]
    return {"tagged": len(added), "tag": {"id": tag_id, "name": words},
            "undo": _record(conn, "tag", words, added)}


def untag_many(conn: sqlite3.Connection, rows: List[Any], name: Any) -> Dict[str, Any]:
    """One tag off every picked purchase. Undo puts it back on those that had it."""
    row = find(conn, clean(name))
    if row is None or (access.is_partner() and _only_on_private(conn, row["id"])):
        # A tag only his private purchases carry is not in her list (`every`), so it is no tag of
        # hers to take off: the same answer as a name nobody has (Neon review, Nov 22, #20).
        raise LookupError("no tag called {}".format(clean(name)))
    taken = [r["id"] for r in rows if conn.execute(
        "DELETE FROM transaction_tags WHERE transaction_id = ? AND tag_id = ?", (r["id"], row["id"])).rowcount]
    return {"untagged": len(taken), "tag": {"id": row["id"], "name": row["name"]},
            "undo": _record(conn, "untag", row["name"], taken)}


def _only_on_private(conn: sqlite3.Connection, tag_id: int) -> bool:
    """On a private purchase and on no other: the tags `every` leaves out of her list."""
    row = conn.execute("SELECT COUNT(*) AS total, COUNT(CASE WHEN p.private = 0 THEN 1 END) AS n "
                       "FROM transaction_tags tt JOIN transactions p ON p.id = tt.transaction_id "
                       "WHERE tt.tag_id = ?", (tag_id,)).fetchone()
    return bool(row["total"]) and not row["n"]


def undo_rows(conn: sqlite3.Connection, kind: str, rows: List[Dict[str, Any]]) -> int:
    """Put a selection's tag back as it was: off again ("tag"), or on again
    ("untag", the tag made again if it was removed since)."""
    n = 0
    for r in rows:
        if kind == "tag":
            row = find(conn, r["tag"])
            if row is None:
                continue
            n += sum(conn.execute("DELETE FROM transaction_tags WHERE transaction_id = ? AND tag_id = ?",
                                  (i, row["id"])).rowcount for i in r["ids"])
        else:
            tag_id = get_or_make(conn, r["tag"])
            n += sum(conn.execute("INSERT OR IGNORE INTO transaction_tags (transaction_id, tag_id) "
                                  "SELECT id, ? FROM transactions WHERE id = ?", (tag_id, i)).rowcount
                     for i in r["ids"])
            conn.executemany("INSERT OR IGNORE INTO shop_tags (merchant_key, tag_id) VALUES (?, ?)",
                             [(key, tag_id) for key in r.get("shops") or []])
    return n


def rename(conn: sqlite3.Connection, tag_id: int, name: Any) -> Dict[str, Any]:
    """A new name everywhere it's used. A name another tag has makes the two
    one (`merged`), every purchase keeping its tag."""
    row = conn.execute("SELECT id, name FROM tags WHERE id = ?", (tag_id,)).fetchone()
    if row is None:
        raise LookupError("no tag {}".format(tag_id))
    words = clean(name)
    if access.is_partner():
        return _rename_hers(conn, row, words)
    other = find(conn, words)
    if other is not None and other["id"] != row["id"]:
        conn.execute("INSERT OR IGNORE INTO transaction_tags (transaction_id, tag_id) "
                     "SELECT transaction_id, ? FROM transaction_tags WHERE tag_id = ?", (other["id"], row["id"]))
        # Shops it is put on as they come go on with the name it has now.
        conn.execute("UPDATE OR IGNORE shop_tags SET tag_id = ? WHERE tag_id = ?", (other["id"], row["id"]))
        conn.execute("DELETE FROM tags WHERE id = ?", (row["id"],))
        return {"id": other["id"], "name": other["name"], "was": row["name"], "merged": True}
    conn.execute("UPDATE tags SET name = ? WHERE id = ?", (words, row["id"]))
    return {"id": row["id"], "name": words, "was": row["name"], "merged": False}


# The purchases a tag is on that are private, and those that are not.
_ON_PRIVATE = "tag_id = ? AND transaction_id IN (SELECT id FROM transactions WHERE private = 1)"
_ON_ORDINARY = "tag_id = ? AND transaction_id NOT IN (SELECT id FROM transactions WHERE private = 1)"


def _rename_hers(conn: sqlite3.Connection, row: sqlite3.Row, words: str) -> Dict[str, Any]:
    """The partner's rename: of the ordinary purchases only, and answered as if the private ones
    were not there. They keep the word he gave them, on a tag her list leaves out (`every`); a word
    only they have is a new one to her. A refusal, or "merged", would say which words he used on
    them (review, Dec 24)."""
    done = {"id": row["id"], "name": words, "was": row["name"], "merged": False}
    other = find(conn, words)
    if other is not None and other["id"] != row["id"] and not _only_on_private(conn, other["id"]):
        conn.execute("INSERT OR IGNORE INTO transaction_tags (transaction_id, tag_id) "
                     "SELECT transaction_id, ? FROM transaction_tags WHERE " + _ON_ORDINARY, (other["id"], row["id"]))
        _drop_hers(conn, row["id"])
        return dict(done, id=other["id"], name=other["name"], merged=True)
    if other is not None and other["id"] != row["id"]:
        # The same word: one tag from here on, hers by its id and as she typed it.
        conn.execute("INSERT OR IGNORE INTO transaction_tags (transaction_id, tag_id) "
                     "SELECT transaction_id, ? FROM transaction_tags WHERE tag_id = ?", (row["id"], other["id"]))
        his = [r[0] for r in conn.execute("SELECT transaction_id FROM transaction_tags WHERE tag_id = ?",
                                          (other["id"],))]
        conn.execute("DELETE FROM tags WHERE id = ?", (other["id"],))
    else:
        his = []
    keep = [r[0] for r in conn.execute("SELECT transaction_id FROM transaction_tags WHERE " + _ON_PRIVATE, (row["id"],))
            if r[0] not in his]
    conn.execute("UPDATE tags SET name = ? WHERE id = ?", (words, row["id"]))
    if keep and words.lower() != row["name"].lower():
        old = get_or_make(conn, row["name"])
        conn.executemany("UPDATE OR REPLACE transaction_tags SET tag_id = ? WHERE transaction_id = ? AND tag_id = ?",
                         [(old, i, row["id"]) for i in keep])
    return done


def _drop_hers(conn: sqlite3.Connection, tag_id: int) -> None:
    """A tag gone as far as she can see: off the ordinary purchases and its shops' rules, and
    out of the list unless a private purchase still has it."""
    conn.execute("DELETE FROM transaction_tags WHERE " + _ON_ORDINARY, (tag_id,))
    if _only_on_private(conn, tag_id):
        conn.execute("DELETE FROM shop_tags WHERE tag_id = ?", (tag_id,))
    else:
        conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))


def remove(conn: sqlite3.Connection, tag_id: int) -> Dict[str, Any]:
    """Take a tag off every purchase and out of the list. `undo` (an
    "untag" batch) puts it back on all of them. The partner's takes it off
    the ordinary ones, and says nothing of the private ones that keep it."""
    row = conn.execute("SELECT id, name FROM tags WHERE id = ?", (tag_id,)).fetchone()
    if row is None:
        raise LookupError("no tag {}".format(tag_id))
    if access.is_partner():
        ids = [r[0] for r in conn.execute("SELECT transaction_id FROM transaction_tags WHERE " + _ON_ORDINARY +
                                          " ORDER BY transaction_id", (tag_id,))]
        _drop_hers(conn, tag_id)
        return {"removed": row["name"], "purchases": len(ids), "undo": _record(conn, "untag", row["name"], ids)}
    ids = [r[0] for r in conn.execute("SELECT transaction_id FROM transaction_tags WHERE tag_id = ? "
                                      "ORDER BY transaction_id", (tag_id,))]
    # The shops it goes on as they come stop with it, and Undo starts them again.
    shops = [r[0] for r in conn.execute("SELECT merchant_key FROM shop_tags WHERE tag_id = ? ORDER BY id", (tag_id,))]
    conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
    return {"removed": row["name"], "purchases": len(ids),
            "undo": _undo_record(conn, "untag", [{"tag": row["name"], "ids": ids, "shops": shops}], len(ids))}


def carry(conn: sqlite3.Connection, pending_id: str, posted_id: str) -> None:
    """A pending charge's tags go with it when it posts (store.inherit)."""
    conn.execute("INSERT OR IGNORE INTO transaction_tags (transaction_id, tag_id) "
                 "SELECT ?, tag_id FROM transaction_tags WHERE transaction_id = ?", (posted_id, pending_id))
    conn.execute("DELETE FROM transaction_tags WHERE transaction_id = ?", (pending_id,))


def totals(conn: sqlite3.Connection, lines_sql: str, where: str, args: List[Any],
           most: int = 8) -> List[Dict[str, Any]]:
    """What each tag adds up to in a filtered list (Activity's summary), by
    line, so a split purchase filtered to a category adds only its lines
    there; biggest first. `lines_sql` is splits.LINES."""
    if conn.execute("SELECT 1 FROM transaction_tags LIMIT 1").fetchone() is None:
        return []
    rows = conn.execute(
        "SELECT g.id, g.name, COUNT(DISTINCT t.id) AS n, "
        "COALESCE(SUM(CASE WHEN t.kind IN ('spend', 'refund') THEN t.amount END), 0) AS spent "
        "FROM " + lines_sql + " t JOIN accounts a ON a.id = t.account_id "
        "LEFT JOIN categories c ON c.id = t.category "
        "JOIN transaction_tags tt ON tt.transaction_id = t.id JOIN tags g ON g.id = tt.tag_id "
        # Not what her partner tagged on a private purchase: a name here would say what it was.
        "WHERE " + where + (" AND t.private = 0" if access.is_partner() else "") +
        " GROUP BY g.id ORDER BY spent DESC, g.name LIMIT ?", list(args) + [most]).fetchall()
    return [{"id": r["id"], "name": r["name"], "count": r["n"], "spent": round(r["spent"], 2)} for r in rows]


# ── A shop's tags, later purchases too (migration 028) ─────────────────────────
#
# 2026-11-09: "If I tag a shop, I want future purchases tagged the same." A
# rule is a shop (the one it counts as, store.shop_key, so a shop merged into
# it shares its rules) and a tag. A purchase gets them as it first arrives
# (store.upsert_transactions), never again: a tag taken off one purchase
# stays off whatever later syncs bring, and a posted charge carries its
# pending charge's tags instead. Stopping a rule leaves the tags already on
# purchases. A rule for a shop kept private is never listed by its shop's
# name without Face ID (changes.py asks). Nothing here goes to Claude.

def _shop_rules_sql() -> str:
    return ("SELECT st.id, st.merchant_key, st.tag_id, st.created_at, g.name FROM shop_tags st "
            "JOIN tags g ON g.id = st.tag_id ")


def apply_shop_tags(conn: sqlite3.Connection, tx_id: str, key: Any) -> int:
    """A new purchase's shop's tags on it. Returns how many."""
    if not key:
        return 0
    try:
        shown = store.shop_key(conn, key) or key
        return conn.execute("INSERT OR IGNORE INTO transaction_tags (transaction_id, tag_id) "
                            "SELECT ?, tag_id FROM shop_tags WHERE merchant_key IN (?, ?)",
                            (tx_id, shown, key)).rowcount
    except sqlite3.OperationalError:
        return 0              # a database from before migration 028


def shop_rules(conn: sqlite3.Connection, keys: Iterable[str]) -> List[Dict[str, Any]]:
    """The tags a shop (and those merged into it: `keys`) puts on purchases as they come."""
    keys = [k for k in keys if k]
    if not keys:
        return []
    return [{"id": r["id"], "name": r["name"]} for r in conn.execute(
        _shop_rules_sql() + "WHERE st.merchant_key IN ({}) ORDER BY g.name COLLATE NOCASE".format(
            ",".join("?" * len(keys))), keys)]


def _undo_record(conn: sqlite3.Connection, kind: str, rows: List[Dict[str, Any]], count: int) -> int:
    return int(conn.execute("INSERT INTO undo_batches (kind, made_at, rows, count, who) VALUES (?, ?, ?, ?, ?)",
                            (kind, store.now(), json.dumps(rows), count, store.who())).lastrowid)


def tag_shop(conn: sqlite3.Connection, key: str, rows: List[Any], name: Any, future: bool) -> Dict[str, Any]:
    """One tag on every purchase from a shop now (`rows`), and with `future`
    on every one that comes later. One Undo takes it off those it tagged and
    stops the rule if this made it."""
    tag_id = get_or_make(conn, name)
    words = conn.execute("SELECT name FROM tags WHERE id = ?", (tag_id,)).fetchone()["name"]
    added = [r["id"] for r in rows if conn.execute(
        "INSERT OR IGNORE INTO transaction_tags (transaction_id, tag_id) VALUES (?, ?)",
        (r["id"], tag_id)).rowcount]
    made = None
    if future:
        shown = store.shop_key(conn, key) or key
        cur = conn.execute("INSERT OR IGNORE INTO shop_tags (merchant_key, tag_id) VALUES (?, ?)", (shown, tag_id))
        made = int(cur.lastrowid) if cur.rowcount else None
    undo = _undo_record(conn, "shop_tag", [{"tag": words, "ids": added, "rule": made}], len(added))
    return {"tagged": len(added), "tag": {"id": tag_id, "name": words}, "future": bool(future), "undo": undo}


def stop_shop_tag(conn: sqlite3.Connection, rule_id: int) -> Dict[str, Any]:
    """Later purchases from the shop no longer get the tag; those that have it keep it."""
    row = conn.execute(_shop_rules_sql() + "WHERE st.id = ?", (rule_id,)).fetchone()
    if row is None:
        raise LookupError("no shop tag {}".format(rule_id))
    conn.execute("DELETE FROM shop_tags WHERE id = ?", (rule_id,))
    return {"ok": True, "undo": _undo_record(conn, "shop_tag_stop", [
        {"id": row["id"], "merchant_key": row["merchant_key"], "tag": row["name"], "created_at": row["created_at"]}], 1)}


def undo_shop_rows(conn: sqlite3.Connection, kind: str, rows: List[Dict[str, Any]]) -> int:
    """A shop tagged, put back (the tag off those it tagged, its rule gone);
    or a stopped rule, back."""
    n = 0
    for r in rows:
        if kind == "shop_tag":
            n += undo_rows(conn, "tag", [{"tag": r["tag"], "ids": r.get("ids") or []}])
            if r.get("rule"):
                conn.execute("DELETE FROM shop_tags WHERE id = ?", (r["rule"],))
        else:
            tag_id = get_or_make(conn, r["tag"])
            free = conn.execute("SELECT 1 FROM shop_tags WHERE id = ?", (r["id"],)).fetchone() is None
            n += conn.execute("INSERT OR IGNORE INTO shop_tags ({}merchant_key, tag_id, created_at) "
                              "VALUES ({}?, ?, ?)".format("id, " if free else "", "?, " if free else ""),
                              ([r["id"]] if free else []) + [r["merchant_key"], tag_id, r["created_at"]]).rowcount
    return n


def shop_rule_rows(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    """Every shop tag rule, for Settings' Your changes."""
    try:
        return conn.execute(_shop_rules_sql() + "ORDER BY st.created_at DESC").fetchall()
    except sqlite3.OperationalError:
        return []
