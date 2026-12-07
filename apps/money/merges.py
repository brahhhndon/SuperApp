"""Shops merged into one (roadmap X5, "rename and merge duplicate merchants").

The bank can name one shop two ways ("SQ *BLUE BOTTLE 0423" and "Blue
Bottle Coffee"), and Money keys a shop by Plaid's entity id or its cleaned
name (store.merchant_key), so the two are two shops: two rows in Top shops,
two sheets, two rules. Merging says they are one.

A merge is one row in `shop_merges` (migration 023): a shop's key, the key it
now counts as, and that shop's bank name, which it shows by unless that shop
has one of yours.
Nothing about a purchase changes. Everything reads it at query time
(store.SHOP_KEY, store.shop_key), so Unmerge is deleting the row:

  * Top shops, a shop's sheet and Activity's "every purchase from this shop"
    count the two as one;
  * the name every purchase from either shows by is the one shop's (your
    name for it, else its bank name as it was when merged);
  * a shop's rule covers the other's purchases too, and a rule made from
    either is the one shop's (sorting.rule_for);
  * their recurring payments take the one name.

Privacy (P1): a shop kept private (privacy.private_keys) is never merged,
offered as a merge, or listed. A merge whose shop later becomes private
stops counting, wherever it is read (store.MERGED's NOT IN), and is left out
of Settings' list, so nothing private is named by its partner's name or
folded into its total. Sorting, name rules and what Claude reads stay on the
bank's own words, as renames do.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from core import access
from apps.money import privacy, recurring, store

FIND_MOST = 20


def _bank_name(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT COALESCE(NULLIF(merchant_name, ''), name) FROM transactions WHERE merchant_key = ? "
                       "AND removed = 0 AND private = 0 ORDER BY date DESC, id DESC LIMIT 1", (key,)).fetchone()
    return row[0] if row and row[0] else ""


def _shown(conn: sqlite3.Connection, key: str) -> str:
    """A shop's name as Money shows it: yours, else the bank's."""
    return store.shop_rename(conn, key) or _bank_name(conn, key)


def _ordinary(conn: sqlite3.Connection, key: Any) -> str:
    """A shop with an ordinary purchase here, never one kept private."""
    key = str(key or "")
    if not key or key in privacy.private_keys(conn) or conn.execute(
            "SELECT 1 FROM transactions WHERE merchant_key = ? AND private = 0 AND removed = 0 LIMIT 1",
            (key,)).fetchone() is None:
        raise LookupError("no such shop")        # never echo the key: it can name the shop
    return key


def _rows(conn: sqlite3.Connection, keys: List[str]) -> List[Dict[str, Any]]:
    """What `shop_merges` says of these keys and of the shops merged into
    them, as an Undo puts it back (`into_key` None: not merged)."""
    out: Dict[str, Dict[str, Any]] = {k: {"merchant_key": k, "into_key": None, "name": ""} for k in keys}
    marks = ",".join("?" * len(keys))
    for r in conn.execute("SELECT merchant_key, into_key, name FROM shop_merges WHERE merchant_key IN ({0}) "
                          "OR into_key IN ({0})".format(marks), keys + keys):
        out[r["merchant_key"]] = dict(r)
    return list(out.values())


def _renamed(conn: sqlite3.Connection, keys: List[str]) -> None:
    for key in keys:
        recurring.rename_streams(conn, key)


def _end_of_line(conn: sqlite3.Connection, key: str, into: Any) -> str:
    """The shop `key` would count as, merged into `into`: `into`'s own, or
    the one it is merged into itself, so a merge is never two deep
    (store.SHOP_KEY follows one)."""
    target = _ordinary(conn, into)
    further = conn.execute("SELECT into_key FROM shop_merges WHERE merchant_key = ?", (target,)).fetchone()
    if further:
        target = _ordinary(conn, further[0])
    if target == key:
        raise ValueError("They're one shop already")
    return target


def _merge_into(conn: sqlite3.Connection, key: str, target: str) -> List[str]:
    """Writes `key`'s merge into `target`, with the shops merged into `key`
    along; returns those. The name kept is the bank's for `target`: yours
    is read from shop_names at the time (store.SHOP_RENAME), so "Use the
    bank's name" reaches every purchase merged in too (review, Nov 8)."""
    name = _bank_name(conn, target)
    moved = [r[0] for r in conn.execute("SELECT merchant_key FROM shop_merges WHERE into_key = ?", (key,))]
    conn.execute("INSERT INTO shop_merges (merchant_key, into_key, name) VALUES (?, ?, ?) ON CONFLICT(merchant_key) "
                 "DO UPDATE SET into_key = excluded.into_key, name = excluded.name, created_at = ?",
                 (key, target, name, store.now()))
    conn.execute("UPDATE shop_merges SET into_key = ?, name = ? WHERE into_key = ?", (target, name, key))
    return moved


def merge(conn: sqlite3.Connection, key: Any, into: Any) -> Dict[str, Any]:
    """`key`'s purchases count as `into`'s shop from now on. If `into` is
    itself merged into a third, they all count as that one; shops merged
    into `key` come along. Returns the shop they count as, its name, and
    `undo` (for `put_back`)."""
    key = _ordinary(conn, key)
    target = _end_of_line(conn, key, into)
    before = _rows(conn, [key])
    _merge_into(conn, key, target)
    _renamed(conn, [r["merchant_key"] for r in before] + [target])
    return {"ok": True, "into": target, "name": _shown(conn, target), "undo": before}


def unmerge(conn: sqlite3.Connection, key: Any) -> Dict[str, Any]:
    """`key` is its own shop again. Returns `undo`."""
    key = _ordinary(conn, key)
    row = conn.execute("SELECT merchant_key, into_key, name FROM shop_merges WHERE merchant_key = ?", (key,)).fetchone()
    if row is None or row["into_key"] in privacy.private_keys(conn):
        raise LookupError("no such shop")
    conn.execute("DELETE FROM shop_merges WHERE merchant_key = ?", (key,))
    _renamed(conn, [key])
    return {"ok": True, "undo": [dict(row)]}


def put_back(conn: sqlite3.Connection, before: Any) -> Dict[str, Any]:
    """Undo for `merge` and `unmerge`: each shop's merge as it was."""
    if not isinstance(before, list) or not before or not all(isinstance(b, dict) for b in before):
        raise ValueError("send the undo that came with the change")
    rows = [(_ordinary(conn, b.get("merchant_key")), b.get("into_key")) for b in before]
    # Parted first, so a shop put back into one that is its own shop again
    # (an Undo of a merge) finds it so.
    for key, into in rows:
        if not into:
            conn.execute("DELETE FROM shop_merges WHERE merchant_key = ?", (key,))
    keys = [key for key, _ in rows]
    for key, into in rows:
        if into:
            # Where it was merged may have been merged on since: to the end
            # of the line, as merge() does, so nothing is two deep (review, Nov 8).
            target = _end_of_line(conn, key, into)
            keys += _merge_into(conn, key, target) + [target]
    _renamed(conn, keys)
    return {"ok": True}


def merged_into(conn: sqlite3.Connection, key: str) -> List[Dict[str, Any]]:
    """The shops counted as `key`'s, each by its bank name, for its sheet."""
    hidden = privacy.private_keys(conn)
    if key in hidden or access.is_partner():
        # To the partner a merged shop reads by the one shop's name: the bank's names of the shops
        # in it are what that hides (2026-11-15), and unmerging is not hers.
        return []
    return [{"key": r["merchant_key"], "name": _bank_name(conn, r["merchant_key"])}
            for r in conn.execute("SELECT merchant_key FROM shop_merges WHERE into_key = ? ORDER BY created_at",
                                  (key,)) if r["merchant_key"] not in hidden]


def listing(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Settings' merged shops: each shop merged into another, by its bank
    name and the name it shows by now, with its purchases counted. A merge
    with a shop kept private on either side is only counted (`hidden`)."""
    hidden = privacy.private_keys(conn)
    rows = conn.execute("SELECT merchant_key, into_key, name FROM shop_merges ORDER BY created_at DESC").fetchall()
    items = []
    for r in rows:
        if r["merchant_key"] in hidden or r["into_key"] in hidden:
            continue
        count = conn.execute("SELECT COUNT(*) FROM transactions WHERE merchant_key = ? AND removed = 0",
                             (r["merchant_key"],)).fetchone()[0]
        items.append({"key": r["merchant_key"], "into": r["into_key"], "bank_name": _bank_name(conn, r["merchant_key"]),
                      "name": store.shop_rename(conn, r["into_key"]) or r["name"], "count": count})
    return {"items": items, "hidden": len(rows) - len(items)}


def find(conn: sqlite3.Connection, words: Any = "", leave_out: Optional[str] = None,
         most: int = FIND_MOST) -> Dict[str, Any]:
    """Shops to merge with: one row a shop as Money counts it (merged ones
    as their one shop), matching `words` in its name or the bank's, most
    purchases first; never a shop kept private, nor the one asking."""
    words = " ".join(str(words or "").lower().split())[:60]
    hidden = privacy.shops_named_apart(conn)
    partner = access.is_partner()
    leave_out = privacy.key_from_her(conn, leave_out) if leave_out else leave_out
    group = store.shop_key(conn, leave_out) if leave_out else None
    # Her bank's words for a shop are its own purchases' only: those of a shop merged into it (or
    # renamed) are what the merge's name hides from her (privacy.renamed_keys; Neon review, Nov 22, #23).
    bank = "lower(COALESCE(NULLIF(t.merchant_name, ''), t.name))"
    if partner:
        bank = ("CASE WHEN t.merchant_key IN (SELECT merchant_key FROM shop_names UNION "
                "SELECT merchant_key FROM shop_merges) THEN NULL ELSE " + bank + " END")
    rows = conn.execute(
        "SELECT " + store.SHOP_KEY + " AS shop, COUNT(*) AS n, MAX(t.date) AS last, "
        "group_concat(DISTINCT " + bank + ") AS banks "
        "FROM transactions t WHERE t.removed = 0 AND t.private = 0 AND t.merchant_key != '' "
        "AND t.kind IN ('spend', 'refund')"
        # A purchase renamed by itself is not its shop's to the partner: its bank's shop is the
        # name it hides (2026-11-15).
        + (" AND t.own_name = ''" if partner else "") +
        " GROUP BY shop ORDER BY n DESC, last DESC").fetchall()
    out = []
    apart = privacy.renamed_keys(conn) if partner else set()      # once, not once a shop (review, Nov 15)
    for r in rows:
        if r["shop"] in hidden or r["shop"] == group or r["shop"] == leave_out:
            continue
        name = _shown(conn, r["shop"])
        # A renamed shop is found by its name alone for her, never by the bank's words.
        banks = "" if partner and store.shop_shown_name(conn, r["shop"]) else (r["banks"] or "")
        if words and words not in name.lower() and words not in banks:
            continue
        out.append({"key": privacy.key_for_her(conn, r["shop"], apart), "name": name, "count": r["n"], "last": r["last"]})
        if len(out) >= most:
            break
    return {"items": out}
