"""Names you give a shop or one purchase (roadmap X5).

2026-11-07: "Instead of always making something private, I would
like the option to overwrite the name of a vendor (and save for future
purchases). Sometimes a vendor shows up as a weird name and I'd like to be
able to accurately save it."

Two kinds, both read where a name is read (store.SHOWN_NAME), so every
screen agrees and nothing is copied as purchases arrive:

  * the shop's (`shop_names`, by `merchant_key`): every purchase from it,
    those already here and those still to come, and its recurring payments;
  * this purchase only (`transactions.own_name`), which wins over the shop's.

What a name never changes:

  * Privacy. A private purchase shows only its label (privacy.show blanks
    these names with the rest), a purchase that is private can't be renamed,
    and a shop kept private as a whole (privacy.kept_private_keys) isn't
    renamed for every purchase nor listed in Settings. A shop with one private
    purchase among ordinary ones can be: its private purchases keep their
    label, and Settings counts only the ordinary ones.
  * The bank's words. Sorting, name rules, payee matching and what Claude
    reads stay on what the bank sent, so a name you type never goes to
    Claude and never changes how a purchase is sorted.
  * Needs you's rule for a payment to a person: "A payment on <account>",
    whatever the payee is called (signals._shop asks before any name).
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Dict, List

from apps.money import privacy, recurring, store

MOST = 80
SCOPES = ("shop", "this")


def clean(name: Any) -> str:
    """One line, spaces collapsed, at most MOST characters."""
    return re.sub(r"\s+", " ", str(name or "")).strip()[:MOST].strip()


def _bank(row: Any) -> str:
    return row["merchant_name"] or row["name"] or ""


def _tx(conn: sqlite3.Connection, tx_id: str) -> sqlite3.Row:
    row = store.transaction(conn, tx_id)
    if row is None:
        raise LookupError("no transaction {}".format(tx_id))
    if row["private"]:
        # Its label is the one name it has; a name here could say what it hides.
        raise ValueError("A private purchase shows only its private name")
    return row


def _set_shop(conn: sqlite3.Connection, key: str, name: str) -> None:
    if name:
        conn.execute("INSERT INTO shop_names (merchant_key, name) VALUES (?, ?) ON CONFLICT(merchant_key) "
                     "DO UPDATE SET name = excluded.name, updated_at = ?", (key, name, store.now()))
    else:
        conn.execute("DELETE FROM shop_names WHERE merchant_key = ?", (key,))
    # The shops merged into it (merges.py) read the name too.
    for each in store.shop_group(conn, key) or [key]:
        recurring.rename_streams(conn, each)


def _shop_open(conn: sqlite3.Connection, key: str) -> None:
    if key in privacy.kept_private_keys(conn):
        raise ValueError("This shop is kept private, so it keeps the bank's name. "
                         "Rename one purchase at a time instead.")


def rename(conn: sqlite3.Connection, tx_id: str, name: Any, scope: str = "shop") -> Dict[str, Any]:
    """Rename from a purchase: `scope` 'shop' names every purchase from its
    shop (and its recurring payments), 'this' only this one. An empty name,
    or the bank's own, takes the name back. Returns `undo`: the names as
    they were, for `undo`."""
    if scope not in SCOPES:
        raise ValueError("rename this purchase ('this') or every purchase from its shop ('shop')")
    row = _tx(conn, tx_id)
    name = clean(name)
    # A shop merged into another (merges.py) is named as the one shop.
    key = store.shop_key(conn, row["merchant_key"] or "") or ""
    before = {"own_name": row["own_name"] or "", "shop_name": store.shop_rename(conn, key)}
    if scope == "shop":
        if not key:
            raise ValueError("This purchase has no shop to rename. Rename this purchase only.")
        _shop_open(conn, key)
        _set_shop(conn, key, "" if name == _bank(row) else name)
        # This purchase now reads the shop's name, whatever it had of its own.
        conn.execute("UPDATE transactions SET own_name = '' WHERE id = ?", (tx_id,))
    else:
        shop = store.shop_shown_name(conn, row["merchant_key"] or "") or _bank(row)
        conn.execute("UPDATE transactions SET own_name = ? WHERE id = ?", ("" if name == shop else name, tx_id))
    return {"undo": before}


def undo(conn: sqlite3.Connection, tx_id: str, before: Any) -> None:
    """Puts back the names `rename` found: this purchase's own, and its shop's."""
    if not isinstance(before, dict) or not isinstance(before.get("own_name", ""), str) \
            or not isinstance(before.get("shop_name") or "", str):
        raise ValueError("send the undo that came with the rename")
    row = _tx(conn, tx_id)
    conn.execute("UPDATE transactions SET own_name = ? WHERE id = ?", (clean(before.get("own_name")), tx_id))
    key = store.shop_key(conn, row["merchant_key"] or "") or ""
    shop = clean(before.get("shop_name"))
    if key and shop != (store.shop_rename(conn, key) or ""):
        if shop:
            _shop_open(conn, key)
        _set_shop(conn, key, shop)


# ── Settings' "Renamed shops" ────────────────────────────────────────────────

def listing(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Each renamed shop: your name, the bank's (from its latest purchase)
    and how many purchases it covers. A shop kept private, or whose every
    purchase is private, is left out and only counted (`hidden`, "kept
    private" in Settings): this list would name it. A shop whose purchases
    the bank has all removed is left out too, but not counted as private: it
    isn't (review, Nov 8)."""
    hidden = privacy.kept_private_keys(conn)
    rows = conn.execute(
        "SELECT sn.id, sn.merchant_key, sn.name, "
        "(SELECT COALESCE(NULLIF(t.merchant_name, ''), t.name) FROM transactions t WHERE t.merchant_key = "
        "sn.merchant_key AND t.removed = 0 AND t.private = 0 ORDER BY t.date DESC, t.id DESC LIMIT 1) AS bank_name, "
        "(SELECT COUNT(*) FROM transactions t WHERE t.merchant_key = sn.merchant_key AND t.removed = 0 "
        "AND t.private = 0) AS count, "
        "EXISTS (SELECT 1 FROM transactions t WHERE t.merchant_key = sn.merchant_key AND t.removed = 0 "
        "AND t.private = 1) AS secret "
        "FROM shop_names sn ORDER BY lower(sn.name)").fetchall()
    items: List[Dict[str, Any]] = []
    private = 0
    for r in rows:
        if r["merchant_key"] in hidden or (not r["count"] and r["secret"]):
            # Kept private, or only private purchases left (all made private
            # one by one): nothing ordinary names it.
            private += 1
        elif r["count"]:
            items.append({k: r[k] for k in ("id", "merchant_key", "name", "bank_name", "count")})
    return {"items": items, "hidden": private}


def _named(conn: sqlite3.Connection, name_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM shop_names WHERE id = ?", (name_id,)).fetchone()
    if row is None or row["merchant_key"] in privacy.kept_private_keys(conn) or conn.execute(
            "SELECT 1 FROM transactions WHERE merchant_key = ? AND private = 0 AND removed = 0 LIMIT 1",
            (row["merchant_key"],)).fetchone() is None:
        raise LookupError("no renamed shop {}".format(name_id))
    return row


def edit(conn: sqlite3.Connection, name_id: int, name: Any) -> Dict[str, Any]:
    row = _named(conn, name_id)
    name = clean(name)
    if not name:
        raise ValueError("Type a name, or remove it to use the bank's")
    _set_shop(conn, row["merchant_key"], name)
    return {"ok": True, "undo": {"merchant_key": row["merchant_key"], "name": row["name"]}}


def remove(conn: sqlite3.Connection, name_id: int) -> Dict[str, Any]:
    row = _named(conn, name_id)
    _set_shop(conn, row["merchant_key"], "")
    return {"ok": True, "undo": {"merchant_key": row["merchant_key"], "name": row["name"]}}


def put(conn: sqlite3.Connection, key: Any, name: Any) -> Dict[str, Any]:
    """A shop's name by its key: Undo after an edit or a remove in Settings.
    Only a shop with an ordinary purchase here, never one kept private."""
    key = str(key or "")
    name = clean(name)
    if not name:
        raise ValueError("Type a name")
    if not key or conn.execute("SELECT 1 FROM transactions WHERE merchant_key = ? AND private = 0 LIMIT 1",
                               (key,)).fetchone() is None or key in privacy.kept_private_keys(conn):
        raise LookupError("no such shop")      # never echo the key: it can name the shop
    _set_shop(conn, key, name)
    row = conn.execute("SELECT id FROM shop_names WHERE merchant_key = ?", (key,)).fetchone()
    return {"ok": True, "id": row["id"] if row else None}
