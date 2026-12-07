"""Many purchases at once, each batch with one Undo (the owner's backlog,
2026-11-07: 237 need him and 2,745 are new).

Two kinds of batch, kept alike in `undo_batches` (migration 014):

  * **The nightly accept.** Claude's guesses left alone for 14 days are
    accepted as they stand, behind Settings' "Accept Claude's sorting after
    14 days" (on, the owner's choice of Nov 7; an unset setting is on). The
    exact rule is `AUTO_ACCEPT`. Each night's purchases are one batch, and
    Activity offers Undo for the latest.
  * **An action on a selection** in Activity's Select: a category for all of
    them, not recurring, or private. What each purchase (or recurring
    payment) was before is kept here, never sent to the screen, since a
    private purchase's earlier fields can name its shop; Undo puts exactly
    that back, and leaves alone anything you have changed since.

Nothing here sends anything to Claude, and nothing moves money.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from apps.money import db, privacy, recurring, shops, sorting, splits, store, tags
from core import access

log = logging.getLogger("money.batch")

AUTO_ACCEPT_DAYS = 14
# The Undo line for the latest night's batch shows this long.
AUTO_SHOWN_DAYS = 7
# Batches older than this can no longer be undone, and are dropped.
KEEP_DAYS = 30
# One selection's most purchases: Need you shows 25 at a time, and "All N
# results" of a search can be every purchase from a shop (2026-11-09).
MOST = 5000

# Claude's guess, never looked at, never changed by you, on a purchase that
# has posted, and unchanged for 14 days: Money first saw it 14 days ago and
# nothing has rewritten it since (a re-sort or the bank's update would set
# updated_at). A guess you changed is category_source 'you'; one a rule or
# memory answered is not a guess. Spending and refunds only, as To look over.
AUTO_ACCEPT = ("t.category_source = 'claude' AND t.guess = 1 AND t.looked_at IS NULL AND t.removed = 0 "
               "AND t.pending = 0 AND t.kind IN ('spend', 'refund') "
               "AND t.first_seen <= ? AND COALESCE(t.updated_at, t.first_seen) <= ?")


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now(now: Optional[datetime]) -> datetime:
    return now or datetime.now(timezone.utc)


def _record(conn: sqlite3.Connection, kind: str, rows: List[Any], count: int,
            stamp: Optional[str] = None) -> int:
    cur = conn.execute("INSERT INTO undo_batches (kind, made_at, stamp, rows, count, who) VALUES (?, ?, ?, ?, ?, ?)",
                       (kind, stamp or store.now(), stamp, json.dumps(rows), count, store.who()))
    return int(cur.lastrowid)


# ── The nightly accept ────────────────────────────────────────────────────────

def auto_accept(conn: sqlite3.Connection, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Accept what `AUTO_ACCEPT` finds, as one batch. Does nothing while the
    switch is off. Returns how many, and the batch's id for Undo."""
    when = _now(now)
    conn.execute("DELETE FROM undo_batches WHERE made_at < ?", (_stamp(when - timedelta(days=KEEP_DAYS)),))
    if db.setting(conn, "auto_accept") != "on":
        return {"accepted": 0, "id": None, "off": True}
    cutoff = _stamp(when - timedelta(days=AUTO_ACCEPT_DAYS))
    ids = [r[0] for r in conn.execute("SELECT t.id FROM transactions t WHERE " + AUTO_ACCEPT + " ORDER BY t.id",
                                      (cutoff, cutoff))]
    if not ids:
        return {"accepted": 0, "id": None}
    stamp = _stamp(when)
    conn.executemany("UPDATE transactions SET looked_at = ?, guess = 0 WHERE id = ? AND looked_at IS NULL",
                     [(stamp, i) for i in ids])
    return {"accepted": len(ids), "id": _record(conn, "auto_accept", ids, len(ids), stamp)}


def run_auto_accept_job() -> str:
    conn = db.connect()
    try:
        result = auto_accept(conn)
        conn.commit()
    finally:
        conn.close()
    if result.get("off"):
        return "switched off in Settings"
    return "accepted {} of Claude's guesses".format(result["accepted"])


def latest_auto(conn: sqlite3.Connection, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The latest night's batch, for Activity's "N accepted on their own ·
    Undo": a count and a time, never a purchase."""
    since = _stamp(_now(now) - timedelta(days=AUTO_SHOWN_DAYS))
    row = conn.execute("SELECT id, count, made_at, undone_at FROM undo_batches WHERE kind = 'auto_accept' "
                       "AND made_at >= ? ORDER BY made_at DESC, id DESC LIMIT 1", (since,)).fetchone()
    if row is None or row["undone_at"] or not row["count"]:
        return None
    return {"id": row["id"], "count": row["count"], "made_at": row["made_at"]}


# ── A selection ───────────────────────────────────────────────────────────────

def picked(conn: sqlite3.Connection, ids: Iterable[Any]) -> List[sqlite3.Row]:
    """The purchases asked for that exist, in the order asked."""
    wanted = list(dict.fromkeys(str(i) for i in ids or []))
    if not wanted:
        raise ValueError("pick at least one purchase")
    if len(wanted) > MOST:
        raise ValueError("at most {} at once".format(MOST))
    out = []
    for i in range(0, len(wanted), 500):
        part = wanted[i:i + 500]
        out += conn.execute("SELECT * FROM transactions WHERE removed = 0 AND id IN ({})".format(
            ",".join("?" * len(part))), part).fetchall()
    order = {tx_id: n for n, tx_id in enumerate(wanted)}
    return sorted(out, key=lambda r: order[r["id"]])


def _renamed_alone(row: Any) -> bool:
    """A purchase he renamed by itself: to the partner it is no shop's (privacy._as_renamed), so it
    shares a shop with nothing and reaches no shop's other purchases (Neon review, Nov 22)."""
    return bool((row["own_name"] or "").strip())


def one_shop(conn: sqlite3.Connection, rows: List[Any]) -> Optional[str]:
    """The shop they share, if they all come from one: by the shop each
    counts as, so a shop and the ones merged into it are one (merges.py),
    as a shop's sheet and Activity filtered to it count them."""
    raw = {r["merchant_key"] for r in rows}
    if "" in raw or None in raw:
        return None
    if access.is_partner() and any(_renamed_alone(r) for r in rows):
        return None
    keys = {store.shop_key(conn, k) or k for k in raw}
    return keys.pop() if len(keys) == 1 else None


def _streams(conn: sqlite3.Connection, rows: List[Any]) -> List[sqlite3.Row]:
    """The recurring payments these are charges of, still counted as recurring. For the partner, none
    at a shop her Recurring omits (a private purchase is there: routes._shown_stream)."""
    seen: Dict[int, sqlite3.Row] = {}
    hidden = privacy.private_keys(conn) if access.is_partner() else set()
    for r in rows:
        if r["kind"] != "spend" or not r["merchant_key"] or r["merchant_key"] in hidden:
            continue
        stream = recurring.belongs(conn, r)
        if stream is not None and stream["answer"] not in ("not_one", "cancelled"):
            seen.setdefault(stream["id"], stream)
    return list(seen.values())


def preview(conn: sqlite3.Connection, ids: Iterable[Any], category: Optional[str] = None) -> Dict[str, Any]:
    """What the selection's actions would touch, in numbers only: whether
    they share a shop (and so may make a rule), what a rule to `category`
    would move, and how many recurring payments they are charges of."""
    rows = picked(conn, ids)
    key = one_shop(conn, rows)
    partner = access.is_partner()
    out: Dict[str, Any] = {"count": len(rows), "one_shop": bool(key),
                           "private": sum(1 for r in rows if r["private"]),
                           "recurring": len(_streams(conn, rows)), "rule": None,
                           # Still to look over, for "Mark N looked over".
                           "new": sum(1 for r in rows if r["looked_at"] is None and r["kind"] in ("spend", "refund")),
                           "shops": len({store.shop_key(conn, r["merchant_key"])
                                         if r["merchant_key"] and not (partner and _renamed_alone(r)) else r["id"]
                                         for r in rows}),
                           # Tags on the ordinary ones only: a private purchase's words
                           # stay unsaid outside its own sheet, as in Your changes.
                           "tags": _tags_on(conn, [r["id"] for r in rows if not r["private"]])}
    if key and category:
        out["rule"] = sorting.rule_would_change(conn, key, category)
    # Whether the shop they share can be opened or renamed: only when nothing
    # private is there (P1). Never its name or key, which can be its name:
    # the screen has both on the rows it picked from.
    out["open_shop"] = bool(key and not out["private"] and key not in privacy.shops_named_apart(conn))
    return out


def _tags_on(conn: sqlite3.Connection, ids: List[str]) -> List[Dict[str, Any]]:
    """The tags on these purchases and how many have each: what "Take a tag
    off" can offer first. His words, shown in the app (tags.py)."""
    counts: Dict[int, Dict[str, Any]] = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for r in conn.execute("SELECT g.id, g.name, COUNT(*) AS n FROM transaction_tags tt JOIN tags g "
                              "ON g.id = tt.tag_id WHERE tt.transaction_id IN ({}) GROUP BY g.id".format(
                                  ",".join("?" * len(part))), part):
            entry = counts.setdefault(r["id"], {"id": r["id"], "name": r["name"], "count": 0})
            entry["count"] += r["n"]
    return sorted(counts.values(), key=lambda t: (-t["count"], t["name"].lower()))


def looked(conn: sqlite3.Connection, ids: Iterable[Any]) -> Dict[str, Any]:
    """Each still to look over, looked over (Accept's own). Answers `ids`
    and `guessed` for its Undo, POST /review/unaccept, as Accept's."""
    # Spending and refunds, as To look over and the preview's `new` count them.
    rows = [r for r in picked(conn, ids) if r["looked_at"] is None and r["kind"] in ("spend", "refund")]
    now = store.now()
    for r in rows:
        conn.execute("UPDATE transactions SET looked_at = ?, guess = 0 WHERE id = ? AND looked_at IS NULL",
                     (now, r["id"]))
    return {"accepted": len(rows), "ids": [r["id"] for r in rows], "guessed": [r["id"] for r in rows if r["guess"]]}


def accept_shops(conn: sqlite3.Connection, ids: Iterable[Any]) -> Dict[str, Any]:
    """Accept these, and remember their shops (the owner, 2026-11-10: "if I
    approve a coffee shop guessed as Coffee, I don't want to approve that same
    coffee shop another dozen times").

    Each picked guess is accepted as it stands. For its shop, then:

      * **Earlier ones.** Every other purchase there still to look over, in
        the same category, is looked over too. One in another category stays
        for you: it is a different answer.
      * **Later ones.** The shop gets a rule for that category, which moves
        nothing already here, so what comes next is sorted firmly (Sorted for
        you, one tap) and not guessed again.

    The rule is left out, and the shop's purchases are still accepted, when the
    picks give one shop two categories, when the shop already has a rule
    (never overwritten), when you have sorted it another way by hand (the
    choices Money keeps), or when the pick is private (a rule is made for no
    private shop here). Answers what Accept does, for its Undo
    (POST /review/unaccept), and `rules` (the ones made, to be taken away
    again), `shops` (how many now sort themselves) and `earlier` (how many
    earlier purchases it looked over beyond the picks)."""
    rows = [r for r in picked(conn, ids) if r["looked_at"] is None and r["kind"] in ("spend", "refund")]
    now = store.now()
    done: Dict[str, bool] = {}          # id -> was a guess
    for r in rows:
        conn.execute("UPDATE transactions SET looked_at = ?, guess = 0 WHERE id = ? AND looked_at IS NULL",
                     (now, r["id"]))
        done[r["id"]] = bool(r["guess"])
    picks = len(done)
    # One category per shop among the picks, from the spending ones that have one.
    shops_: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        key = store.shop_key(conn, r["merchant_key"])
        if not key or r["kind"] != "spend" or not r["category"] or (access.is_partner() and _renamed_alone(r)):
            continue
        entry = shops_.setdefault(key, {"categories": set(), "private": False, "row": r})
        entry["categories"].add(r["category"])
        entry["private"] = entry["private"] or bool(r["private"])
    rules: List[int] = []
    for key, entry in shops_.items():
        if len(entry["categories"]) != 1:
            continue
        [category] = entry["categories"]
        group, keys = sorting._group_sql(conn, key)
        # Her Accept never reaches his private purchases at the shop (review, Nov 15, F19): her picks
        # were filtered, and these are looked over and answered by id too.
        ones = conn.execute(
            "SELECT id, guess FROM transactions WHERE " + group + " AND category = ? AND looked_at IS NULL "
            "AND removed = 0 AND kind IN ('spend', 'refund')" + (" AND private = 0" if access.is_partner() else ""),
            keys + [category]).fetchall()
        for o in ones:
            conn.execute("UPDATE transactions SET looked_at = ?, guess = 0 WHERE id = ? AND looked_at IS NULL",
                         (now, o["id"]))
            done[o["id"]] = bool(o["guess"])
        if entry["private"] or sorting.rule_for(conn, key) is not None:
            continue
        if access.is_partner() and key in privacy.kept_private_keys(conn):
            # A shop he keeps private gets no rule from her Accept (Neon review, Nov 22, #8).
            continue
        other = conn.execute("SELECT 1 FROM choices WHERE " + group + " AND category != ? LIMIT 1",
                             keys + [category]).fetchone()
        if other:
            continue
        r = entry["row"]
        label = ""
        named = conn.execute("SELECT " + store.SHOWN_NAME + " AS n FROM transactions t WHERE t.id = ?",
                             (r["id"],)).fetchone()
        if named:
            label = named["n"] or ""
        sorting.make_rule(conn, key, category, label=label or r["merchant_name"] or r["name"] or "",
                          apply_to_past=False)
        made = conn.execute("SELECT id FROM rules WHERE merchant_key = ?", (key,)).fetchone()
        if made:
            rules.append(made["id"])
    return {"accepted": picks, "ids": list(done), "guessed": [i for i, g in done.items() if g],
            "rules": rules, "shops": len(rules), "earlier": len(done) - picks}


def set_category(conn: sqlite3.Connection, ids: Iterable[Any], category: Optional[str]) -> Dict[str, Any]:
    """The purchase sheet's category change, for each: yours now, looked over,
    and (for one not private) counted toward the shop's memory and rule offer."""
    if category is not None and not conn.execute("SELECT 1 FROM categories WHERE id = ?", (category,)).fetchone():
        raise ValueError("no category {}".format(category))
    rows = picked(conn, ids)
    # A split purchase is in its lines' categories (X6): one category for the
    # whole of it would change nothing any total reads, so it keeps its lines.
    kept = [r for r in rows if splits.is_split(conn, r["id"])]
    rows = [r for r in rows if r not in kept]
    now = store.now()
    before = []
    for r in rows:
        before.append({"id": r["id"], "category": r["category"], "category_source": r["category_source"],
                       "category_reason": r["category_reason"], "guess": r["guess"], "looked_at": r["looked_at"],
                       "updated_at": r["updated_at"]})
        conn.execute("UPDATE transactions SET category=?, category_source='you', category_reason='You chose it', "
                     "guess=0, looked_at=COALESCE(looked_at, ?), updated_at=? WHERE id=?",
                     (category, now, now, r["id"]))
        if category and not r["private"]:
            sorting.record_choice(conn, r["merchant_key"], category)
            before[-1]["choice"] = r["merchant_key"]
    return {"changed": len(rows), "kept_split": len(kept),
            "undo": _record(conn, "category", [dict(b, to=category) for b in before], len(rows))}


def not_recurring(conn: sqlite3.Connection, ids: Iterable[Any]) -> Dict[str, Any]:
    """The sheet's "Not recurring", for each recurring payment the selection
    holds a charge of: it leaves Recurring and the forecast."""
    streams = _streams(conn, picked(conn, ids))
    before = [{"stream": s["id"], "answer": s["answer"], "answered_at": s["answered_at"]} for s in streams]
    for s in streams:
        recurring.answer(conn, s["id"], "not_one")
    return {"streams": len(streams), "undo": _record(conn, "not_recurring", before, len(streams))}


def make_private(conn: sqlite3.Connection, ids: Iterable[Any], label: str = "",
                 until: Optional[str] = None) -> Dict[str, Any]:
    """The sheet's "Keep private", for each one not private already: only the
    label shows from now on, and it is left out of the brief, Needs you and
    Claude. The route asks Face ID first."""
    rows = [r for r in picked(conn, ids) if not r["private"]]
    before = [{"id": r["id"], "private_label": r["private_label"], "private_until": r["private_until"],
               "private_source": r["private_source"]} for r in rows]
    for r in rows:
        privacy.make_private(conn, r["id"], label, until)
    return {"made_private": len(rows), "undo": _record(conn, "private", before, len(rows))}


# ── Undo ──────────────────────────────────────────────────────────────────────

def kind_of(conn: sqlite3.Connection, batch_id: Any) -> str:
    row = conn.execute("SELECT kind FROM undo_batches WHERE id = ?", (batch_id,)).fetchone()
    if row is None:
        raise LookupError("nothing to undo with id {}".format(batch_id))
    return row["kind"]


def undo(conn: sqlite3.Connection, batch_id: Any) -> Dict[str, Any]:
    """Put a batch back, once. Anything changed since is left as it is now."""
    batch = conn.execute("SELECT * FROM undo_batches WHERE id = ?", (batch_id,)).fetchone()
    if batch is None:
        raise LookupError("nothing to undo with id {}".format(batch_id))
    if batch["undone_at"]:
        raise ValueError("that was undone already")
    rows = json.loads(batch["rows"] or "[]")
    n = 0
    if batch["kind"] == "auto_accept":
        # Only those still as the night left them: one you've looked at since stays.
        for tx_id in rows:
            n += conn.execute("UPDATE transactions SET looked_at = NULL, guess = 1 WHERE id = ? AND looked_at = ?",
                              (tx_id, batch["stamp"])).rowcount
    elif batch["kind"] == "category":
        for b in rows:
            done = conn.execute(
                "UPDATE transactions SET category=?, category_source=?, category_reason=?, guess=?, looked_at=?, "
                "updated_at=? WHERE id=? AND category_source='you' AND category IS ?",
                (b["category"], b["category_source"], b["category_reason"], b["guess"], b["looked_at"],
                 b["updated_at"], b["id"], b["to"])).rowcount
            n += done
            if done and b.get("choice") and b["to"]:
                conn.execute("UPDATE choices SET n = n - 1 WHERE merchant_key = ? AND category = ?",
                             (b["choice"], b["to"]))
                conn.execute("DELETE FROM choices WHERE merchant_key = ? AND category = ? AND n <= 0",
                             (b["choice"], b["to"]))
    elif batch["kind"] == "not_recurring":
        for b in rows:
            n += conn.execute("UPDATE recurring SET answer = ?, answered_at = ? WHERE id = ? AND answer = 'not_one'",
                              (b["answer"], b["answered_at"], b["stream"])).rowcount
    elif batch["kind"] == "split":
        n = splits.undo_rows(conn, rows)
    elif batch["kind"] in ("tag", "untag"):
        n = tags.undo_rows(conn, batch["kind"], rows)
    elif batch["kind"] in ("shop_tag", "shop_tag_stop"):
        n = tags.undo_shop_rows(conn, batch["kind"], rows)
    elif batch["kind"] == "rule":
        n = shops.undo_rule(conn, rows)
    elif batch["kind"] == "unprivate":
        n = shops.undo_unprivate(conn, rows)
    elif batch["kind"] == "private_shop":
        n = shops.undo_private_shop(conn, rows)
    elif batch["kind"] == "private":
        for b in rows:
            n += conn.execute("UPDATE transactions SET private = 0, private_label = ?, private_until = ?, "
                              "private_source = ? WHERE id = ? AND private = 1 AND private_source = 'you'",
                              (b["private_label"], b["private_until"], b["private_source"], b["id"])).rowcount
    conn.execute("UPDATE undo_batches SET undone_at = ? WHERE id = ?", (store.now(), batch_id))
    return {"restored": n, "kind": batch["kind"]}
