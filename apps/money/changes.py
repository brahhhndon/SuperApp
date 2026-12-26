"""Everything you've changed, in one place: Settings' "Your changes".

2026-11-08: "I want easier settings to find anything that has been changed.
Which purchases and vendors have been marked as private? Can I mark a single
purchase private from a non-private vendor?"

Read-only: nothing here changes a thing. Each item says what it is and how
the screen reaches it again (a purchase's sheet, a stream's sheet, or the
Settings list that edits it), and every change is made by the route that
already makes it, with its Undo.

Groups, each with a count and its parts:

  * private: shops whose every purchase is private (the private list and
    private rules), and purchases private on their own ("Just this
    purchase": a private purchase whose shop is on neither);
  * names: shops you renamed, purchases you renamed, shops merged into one;
  * sorting: shop rules, rules on the bank's words, purchases you sorted by
    hand, what it is changed by you, and recurring payments you decided on;
  * notes: split purchases, notes, tags and work expenses;
  * other: hidden accounts and subcategories, targets, dismissed alerts.

Who (review, Nov 13, §8.3): a rule, a purchase sorted by hand and a category
the partner changed last carry `by: "partner"` (who.py), and her looking
purchases over ("Mark all looked over", Accept) is a part of its own.

Privacy (P1), the same gates as the lists each part comes from:

  * A private shop is only counted while Face ID is closed, as GET
    /private-shops; a private purchase is its label, date, amount and
    account, never its shop, note, bank text or tags (privacy.show). Their
    shop names come back only to a request Face ID opened (`shop`), or with
    Face ID off.
  * A rename, rule or merge for a shop kept private (privacy.private_keys)
    is never listed, only counted (`hidden`), as Settings' own lists do; a
    rule on the bank's words that would match a private purchase is counted,
    not shown.
  * The partner's and joint accounts are listed as Activity lists them, in
    the app only, with the account labeled ("Amex · Joint"): nothing here
    goes to Claude.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any, Dict, Iterable, List, Optional

from apps.money import db, merges, names, privacy, store, tags, views, who
from apps.money import shops as shop_actions

# Purchases per part: the newest first, and how many in all beside them.
MOST = 50

KIND_WORDS = {"spend": "Spending", "income": "Income", "transfer": "Transfer", "card_payment": "Card payment",
              "saving": "Saving", "refund": "Refund"}

_TX = ("SELECT t.id, t.date, t.amount, t.private, t.private_label, t.private_until, t.private_source, "
       "t.merchant_key, t.merchant_name, t.name, t.own_name, t.note, t.kind, t.category, t.category_source, "
       "c.name AS category_name, a.name AS account_name, a.mask AS account_mask, a.owner AS account_owner, "
       + store.NAME_COLUMNS + ", " + store.SHOP_NAME + " AS shop_shown "
       "FROM transactions t JOIN accounts a ON a.id = t.account_id LEFT JOIN categories c ON c.id = t.category "
       "WHERE t.removed = 0 AND ")


def _account(row: Any, words: Dict[str, str]) -> str:
    out = row["account_name"] or ""
    if row["account_mask"]:
        out = "{} ••{}".format(out, row["account_mask"])
    if row["account_owner"] in words:
        out = "{} · {}".format(out, words[row["account_owner"]])
    return out


def _tx(row: Any, words: Dict[str, str], sub: str = "") -> Dict[str, Any]:
    """One purchase as a row here: what privacy.show leaves of it, and
    nothing it doesn't (no shop, note or bank text when private)."""
    shown = privacy.show(row)
    private = shown["private"]
    return {"type": "tx", "id": shown["id"], "date": shown["date"], "amount": shown["amount"],
            "private": private, "title": shown["private_label"] if private else (shown["shown_name"] or shown["name"]),
            "account": _account(row, words), "category": shown.get("category_name") or "", "sub": sub}


def _part(part_id: str, title: str, items: List[Dict[str, Any]], count: Optional[int] = None,
          hidden: int = 0, note: str = "") -> Dict[str, Any]:
    return {"id": part_id, "title": title, "count": len(items) if count is None else count,
            "items": items, "hidden": hidden, "note": note}


def _group(group_id: str, title: str, parts: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    parts = [p for p in parts if p["count"] or p["hidden"]]
    return {"id": group_id, "title": title, "count": sum(p["count"] for p in parts), "parts": parts}


def _txs(conn: sqlite3.Connection, where: str, args: Iterable[Any] = ()) -> List[sqlite3.Row]:
    return conn.execute(_TX + where + " ORDER BY t.date DESC, t.id DESC LIMIT ?", list(args) + [MOST]).fetchall()


def _count(conn: sqlite3.Connection, where: str, args: Iterable[Any] = ()) -> int:
    return conn.execute("SELECT COUNT(*) FROM transactions t WHERE t.removed = 0 AND " + where,
                        list(args)).fetchone()[0]


# ── Private ───────────────────────────────────────────────────────────────────

def _shop_keys(conn: sqlite3.Connection) -> Dict[str, str]:
    """Shops whose every purchase is private, each with the label it shows by:
    the private list, then private rules."""
    keys: Dict[str, str] = {}
    for r in conn.execute("SELECT merchant_key, private_label AS label FROM rules WHERE private = 1 "
                          "ORDER BY created_at DESC"):
        keys[r["merchant_key"]] = r["label"] or ""
    for r in conn.execute("SELECT merchant_key, label FROM private_shops ORDER BY created_at DESC"):
        keys[r["merchant_key"]] = r["label"] or keys.get(r["merchant_key"], "")
    return keys


def _bank_name(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT COALESCE(NULLIF(merchant_name, ''), name) FROM transactions WHERE merchant_key = ? "
                       "ORDER BY date DESC, id DESC LIMIT 1", (key,)).fetchone()
    return row[0] if row and row[0] else ""


def _private(conn: sqlite3.Connection, words: Dict[str, str], open_: bool) -> Dict[str, Any]:
    keys = _shop_keys(conn)
    shops: List[Dict[str, Any]] = []
    if open_:
        # Each with its key (Face ID opened this answer), to stop keeping it
        # private here, and how many are private only because of it.
        for item in shop_actions.kept_private(conn, True)["items"]:
            shops.append({"type": "private_shop", "label": item["label"] or privacy.FALLBACK,
                          "shop": item["shop"], "count": item["count"], "key": item["merchant_key"],
                          "because": item["because"]})
    marks = ",".join("?" * len(keys))
    alone = "t.private = 1" + (" AND t.merchant_key NOT IN ({})".format(marks) if keys else "")
    args = list(keys)
    rows = _txs(conn, alone, args)
    items = []
    for r in rows:
        item = _tx(r, words)
        item["until"] = r["private_until"]
        if open_:
            # The one door that names it (passkeys.open_to said so).
            item["shop"] = r["merchant_name"] or r["name"] or ""
        items.append(item)
    return _group("private", "Private", [
        _part("shops", "Every purchase from this shop", shops, count=len(keys)),
        _part("purchases", "Just this purchase", items, count=_count(conn, alone, args)),
    ])


# ── Names ─────────────────────────────────────────────────────────────────────

def _names(conn: sqlite3.Connection, words: Dict[str, str]) -> Dict[str, Any]:
    renamed = names.listing(conn)
    shops = [{"type": "shop_name", "id": s["id"], "title": s["name"], "bank_name": s["bank_name"] or "",
              "count": s["count"]} for s in renamed["items"]]
    # A private purchase shows only its label: a name of its own is moot,
    # and would say what it hides.
    own = "t.own_name != '' AND t.private = 0"
    purchases = [_tx(r, words, "Shop: {}".format(r["shop_shown"] or "")) for r in _txs(conn, own)]
    merged = merges.listing(conn)
    joined = [{"type": "merge", "key": m["key"], "title": m["bank_name"] or "A shop", "into": m["name"],
               "count": m["count"]} for m in merged["items"]]
    return _group("names", "Names", [
        _part("shops", "Shops you renamed", shops, hidden=renamed["hidden"]),
        _part("purchases", "Purchases you renamed", purchases, count=_count(conn, own),
              hidden=_count(conn, "t.own_name != '' AND t.private = 1")),
        _part("merges", "Shops merged into one", joined, hidden=merged["hidden"]),
    ])


# ── Sorting ───────────────────────────────────────────────────────────────────

STREAM_KINDS = {"bill": "a bill", "subscription": "a subscription", "income": "income"}


def _stream_why(r: Any) -> str:
    """What you said of a recurring payment, in a few words."""
    if r["together"]:
        return "Counted as one payment"
    if r["answer"] == "not_one":
        return "Not recurring"
    if r["answer"] == "cancelled":
        return "You cancelled it"
    if r["source"] == "you":
        return "You marked it as {}".format(STREAM_KINDS.get(r["kind"], "repeating"))
    return "You said it recurs"


def _sorting(conn: sqlite3.Connection, words: Dict[str, str], hidden_keys: set) -> Dict[str, Any]:
    from apps.money.routes import _hides_private  # one test of a name rule's words, shared with /rules

    rules, rules_hidden = [], 0
    hers = who.by_partner(conn, "rule")
    for r in conn.execute("SELECT r.id, r.merchant_key, r.label, r.private, c.name AS category_name FROM rules r "
                          "JOIN categories c ON c.id = r.category ORDER BY r.created_at DESC"):
        if r["private"] or r["merchant_key"] in hidden_keys:
            rules_hidden += 1
            continue
        rules.append({"type": "rule", "id": r["id"], "title": store.shop_rename(conn, r["merchant_key"]) or r["label"]
                      or "A shop", "category": r["category_name"] or "", "by": "partner" if str(r["id"]) in hers else "me"})
    by_words, words_hidden = [], 0
    for r in conn.execute("SELECT n.id, n.pattern, c.name AS category_name FROM name_rules n "
                          "LEFT JOIN categories c ON c.id = n.category ORDER BY n.created_at DESC"):
        if _hides_private(conn, r["pattern"]):
            words_hidden += 1
            continue
        by_words.append({"type": "name_rule", "id": r["id"], "title": "Names containing “{}”".format(r["pattern"]),
                         "category": r["category_name"] or ""})
    by_hand = "t.category_source = 'you'"
    sorted_ = _by(conn, [_tx(r, words, r["category_name"] or "No category") for r in _txs(conn, by_hand)])
    # What she looked over (Accept, "Mark all looked over"), and not sorted by hand: hers, apart.
    looked = ("t.looked_at IS NOT NULL AND t.category_source != 'you' AND t.id IN (SELECT entry_id FROM "
              "entry_attribution WHERE kind = 'purchase' AND last_person = 'partner')")
    looked_items = [dict(_tx(r, words, r["category_name"] or "No category"), by="partner")
                    for r in _txs(conn, looked)]
    kind = "t.kind_source = 'you'"
    kinds = [_tx(r, words, KIND_WORDS.get(r["kind"], r["kind"])) for r in _txs(conn, kind)]
    streams, streams_hidden = [], 0
    apart = privacy.StreamsApart(conn)
    for r in conn.execute("SELECT r.*, a.name AS account_name, a.mask AS account_mask, a.owner AS account_owner "
                          "FROM recurring r JOIN accounts a ON a.id = r.account_id "
                          "WHERE r.answer != '' OR r.together = 1 OR r.source = 'you' "
                          "ORDER BY COALESCE(r.answered_at, r.last_date) DESC"):
        if apart.hides(r):
            streams_hidden += 1
            continue
        streams.append({"type": "stream", "id": r["id"], "title": r["name"] or "A payment", "sub": _stream_why(r),
                        "cadence": r["cadence"], "kind": r["kind"], "answer": r["answer"],
                        "account": _account(r, words)})
    return _group("sorting", "Sorting", [
        _part("rules", "Shop rules", rules, hidden=rules_hidden),
        _part("name_rules", "Rules on the bank’s words", by_words, hidden=words_hidden),
        _part("by_hand", "Sorted by hand, this purchase only", sorted_, count=_count(conn, by_hand)),
        _part("looked_by_partner", "Looked over by {}".format(db.partner_name(conn)), looked_items,
              count=_count(conn, looked)),
        _part("kinds", "What it is, changed", kinds, count=_count(conn, kind)),
        _part("recurring", "Recurring payments you decided on", streams, hidden=streams_hidden),
    ])


def _by(conn: sqlite3.Connection, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each purchase row with who changed it last (who.py)."""
    hers = who.by_partner(conn, "purchase", [i["id"] for i in items])
    return [dict(i, by="partner" if str(i["id"]) in hers else "me") for i in items]


# ── Splits, notes, tags and work ────────────────────────────────────────────────

def _shop_tags(conn: sqlite3.Connection, open_: bool, hidden_keys: set) -> Dict[str, Any]:
    """Tags a shop puts on its purchases as they come (migration 028), each
    by its shop's name, with Stop. A shop kept private (or with a private
    purchase: privacy.private_keys) is named only behind Face ID, else
    counted."""
    items, hidden = [], 0
    for r in tags.shop_rule_rows(conn):
        secret = r["merchant_key"] in hidden_keys
        if secret and not open_:
            hidden += 1
            continue
        name = store.shop_rename(conn, r["merchant_key"]) or _bank_name(conn, r["merchant_key"]) or "A shop"
        items.append({"type": "shop_tag", "id": r["id"], "title": name, "tag": r["name"],
                      "sub": "Tags each new purchase “{}”".format(r["name"])})
    return _part("shop_tags", "Tagged as they arrive", items, count=len(items), hidden=hidden)


def _notes(conn: sqlite3.Connection, words: Dict[str, str], open_: bool = False,
           hidden_keys: Optional[set] = None) -> Dict[str, Any]:
    split = "EXISTS (SELECT 1 FROM splits sp WHERE sp.transaction_id = t.id)"
    lines = {r[0]: r[1] for r in conn.execute("SELECT transaction_id, COUNT(*) FROM splits GROUP BY transaction_id")}
    splits = [_tx(r, words, "In {} parts".format(lines.get(r["id"], 2))) for r in _txs(conn, split)]
    noted = "t.note != ''"
    # A private purchase's note is never sent (P1): its row says only that it has one.
    notes = [_tx(r, words, "A note, kept private" if r["private"] else r["note"]) for r in _txs(conn, noted)]
    tagged = "EXISTS (SELECT 1 FROM transaction_tags tt WHERE tt.transaction_id = t.id)"
    tag_names: Dict[str, List[str]] = {}
    for r in conn.execute("SELECT tt.transaction_id, g.name FROM transaction_tags tt JOIN tags g ON g.id = tt.tag_id "
                          "ORDER BY g.name COLLATE NOCASE"):
        tag_names.setdefault(r[0], []).append(r[1])
    # Tags are his words, as free as a note: a private purchase's stay unsaid, as in an export.
    tags = [_tx(r, words, "Tags kept private" if r["private"] else ", ".join(tag_names.get(r["id"], [])))
            for r in _txs(conn, tagged)]
    # Marked as work: left out of Spending's totals, so it changes what every month says.
    work = "t.work = 1"
    trips = {r[0]: r[1] for r in conn.execute(
        "SELECT t.id, w.name FROM transactions t JOIN work_trips w ON w.id = t.work_trip_id AND w.removed = 0 WHERE t.work = 1")}
    worked = [_tx(r, words, "On {}".format(trips[r["id"]]) if r["id"] in trips else "Not on a trip")
              for r in _txs(conn, work)]
    return _group("notes", "Splits, notes, tags and work", [
        _part("splits", "Split", splits, count=_count(conn, split)),
        _part("notes", "Notes", notes, count=_count(conn, noted)),
        _part("tags", "Tagged", tags, count=_count(conn, tagged)),
        _shop_tags(conn, open_, hidden_keys or set()),
        _part("work", "Work expenses", worked, count=_count(conn, work)),
    ])


# ── Other ─────────────────────────────────────────────────────────────────────

def _other(conn: sqlite3.Connection, today: date) -> Dict[str, Any]:
    accounts = [{"type": "account", "id": r["id"], "title": "{}{}".format(r["name"], " ••" + r["mask"] if r["mask"]
                                                                            else "")}
                for r in conn.execute("SELECT id, name, mask FROM accounts WHERE hidden = 1 AND " + db.LIVE +
                                      " ORDER BY name")]
    hers = who.by_partner(conn, "category")
    cats = [{"type": "category", "id": r["id"], "title": "{} › {}".format(r["parent_name"], r["name"])
             if r["parent_name"] else r["name"], "by": "partner" if r["id"] in hers else "me"}
            for r in conn.execute("SELECT c.id, c.name, p.name AS parent_name FROM categories c "
                                  "LEFT JOIN categories p ON p.id = c.parent WHERE c.hidden = 1 ORDER BY c.sort")]
    targets = [{"type": "target", "id": r["id"], "title": r["name"], "target": r["target"],
                "rollover": bool(r["rollover"]), "by": "partner" if r["id"] in hers else "me"}
               for r in conn.execute("SELECT id, name, target, rollover FROM categories WHERE target IS NOT NULL "
                                     "ORDER BY sort")]
    dismissed = conn.execute("SELECT COUNT(*) FROM dismissed WHERE until IS NULL OR until > ?",
                             (today.isoformat(),)).fetchone()[0]
    return _group("other", "Hidden, targets and alerts", [
        _part("accounts", "Hidden accounts", accounts),
        _part("categories", "Hidden categories", cats),
        _part("targets", "Targets", targets),
        # Counted only: an alert's id can carry a shop's key.
        _part("dismissed", "Alerts you dismissed", [], count=dismissed,
              note="They stay away until something new happens."),
    ])


def listing(conn: sqlite3.Connection, open_: bool, today: Optional[date] = None) -> Dict[str, Any]:
    """Every group, with its count and its parts. `open_`: Face ID opened
    this request (or is off), so private shops are named."""
    words = views.owner_words(conn)
    hidden_keys = privacy.private_keys(conn)
    groups = [
        _private(conn, words, open_),
        _names(conn, words),
        _sorting(conn, words, hidden_keys),
        _notes(conn, words, open_, hidden_keys),
        _other(conn, today or date.today()),
    ]
    return {"locked": not open_, "most": MOST, "count": sum(g["count"] for g in groups), "groups": groups}
