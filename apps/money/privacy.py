"""The privacy gate: every way money data leaves the server passes through here.

A private purchase still counts in every total, but anywhere it appears it
shows only the label you gave it ("Christmas present"), its amount, date,
account and category: never the shop, its place, logo, website or your note.
It is left out entirely of what is often seen by someone else or sent
somewhere: the brief, Needs you, the weekly check-in, Claude and MCP.

There are two doors, and only two:

  * `show(row)` for Money's own screens: the purchase, redacted when private.
  * `outside(rows)` for everything else: private purchases dropped, counted.

`tests/test_privacy.py` seeds a private purchase and walks every route Money
serves, failing if the shop's name appears anywhere in any answer. A new route
that forgets the gate fails there, not in front of someone.

Unlocking a private purchase (Face ID) returns the full row through `unlocked`,
the one function allowed to; it is called only by the unlock route.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

# Every column that could identify where the money went.
REVEALING = ("name", "merchant_name", "merchant_entity_id", "merchant_key", "logo_url", "website",
             "city", "region", "country", "lat", "lon", "note", "partner_note", "mcc", "pfc_primary", "pfc_detailed",
             "pfc_confidence", "pfc_version", "transaction_code", "category_reason", "payment_channel",
             "datetime", "authorized_datetime",
             "pending_transaction_id", "refund_of",
             # Names you gave it or its shop (migration 018): a private
             # purchase's label wins over any of them.
             "own_name", "shop_rename", "shown_name",
             # The bank's own words (migration 023): as telling as the shop.
             "original_description")

FALLBACK = "A private purchase"


def _partner() -> bool:
    """Whether the request being answered is the owner's partner's (core/access.py).
    To her a private purchase is only `FALLBACK` and its amount: your label for
    it is yours (2026-11-11), since a label is what private exists to keep."""
    from core import access

    return access.is_partner()


def label_for(row: Mapping[str, Any]) -> str:
    """Your label, else the category's name, else a plain phrase."""
    return (row.get("private_label") or "").strip() or (row.get("category_name") or "").strip() or FALLBACK


def _as_dict(row: Any) -> Dict[str, Any]:
    return dict(row) if not isinstance(row, dict) else dict(row)


# A purchase he renamed (the owner, 2026-11-15: "Renames shouldn't be hidden - they should show the
# new name. The original name should be hidden."): to the partner it reads by the new name, and the
# bank's words for it never reach her. These carry them: the bank's text and merchant, its original
# description, and the shop's website and logo, which name the shop the bank does.
BANK_WORDS = ("name", "merchant_name", "original_description", "website", "logo_url")
# What else the bank says about where a renamed purchase was, each enough to find the shop the new name
# hides (BRIEF, Nov 15): its place, Plaid's merchant entity and category codes, the card network's
# merchant code, and how it was paid.
BANK_PLACE = ("city", "region", "lat", "lon", "mcc", "pfc_primary", "pfc_detailed", "pfc_confidence",
              "pfc_version", "payment_channel", "merchant_entity_id", "transaction_code")


def _renamed_row(out: Mapping[str, Any]) -> bool:
    return bool((out.get("own_name") or "").strip() or (out.get("shop_rename") or "").strip())


def _as_renamed(out: Dict[str, Any]) -> Dict[str, Any]:
    """A renamed purchase as the partner reads it: his name in every name field, nothing of the
    bank's. Renamed by itself, its shop is the one the bank named, so no key to it is hers; a shop
    renamed is addressed by `key_for_her` (a key made of the bank's words would name it)."""
    own = (out.get("own_name") or "").strip()
    new = own or (out.get("shop_rename") or "").strip()
    for key in BANK_WORDS + BANK_PLACE:
        if key in out:
            out[key] = None
    out["name"] = new
    out["merchant_name"] = new
    reason = out.get("category_reason") or ""
    if reason and ("\u201c" in reason or '"' in reason or out.get("category_source") == "claude"):
        # A names-containing rule quotes the bank's words; Claude's reason was written from them.
        out["category_reason"] = {"rule": "Your rule", "claude": "Sorted by Claude"}.get(out.get("category_source"), "")
    if "shown_name" in out:
        out["shown_name"] = (out.get("shown_name") or "").strip() or new
    if own:
        if "merchant_key" in out:
            out["merchant_key"] = None
    elif out.get("merchant_key"):
        if _named_key(out["merchant_key"]):
            out["merchant_key"] = _alias(out["merchant_key"])
    return out


def _named_key(key: Optional[str]) -> bool:
    """A shop key made of what the bank says (store.merchant_key): its cleaned name, a payee's, or
    Plaid's entity id for the merchant (which Plaid's own data names)."""
    return bool(key) and str(key)[:2] in ("n:", "p:", "e:")


class NoAliasKey(RuntimeError):
    """MONEY_TOKEN_KEY is not set, so no renamed shop's key can be given to the partner safely."""


def _alias(key: str) -> str:
    """A renamed shop's key made of the bank's words, as the partner is given it: a keyed hash,
    which `key_from_her` turns back. Keyed with the token key the app already holds, so it is not
    a dictionary away from the name. Without that key it refuses: a hash keyed with a constant in
    this file would be a dictionary away (BRIEF, Nov 15)."""
    import hashlib
    import hmac
    import os
    secret = (os.environ.get("MONEY_TOKEN_KEY") or "").strip().encode()
    if not secret:
        raise NoAliasKey("MONEY_TOKEN_KEY isn't set, so a renamed shop can't be shown to the partner")
    return "h:" + hmac.new(secret, b"partner-shop-key:" + str(key).encode(), hashlib.sha256).hexdigest()[:24]


def renamed_keys(conn: sqlite3.Connection) -> set:
    """Shops whose bank words are hidden from the partner: renamed (migration 018), or merged into
    another and so read by its name (migration 023)."""
    keys = {r[0] for r in conn.execute("SELECT merchant_key FROM shop_names")}
    try:
        keys |= {r[0] for r in conn.execute("SELECT merchant_key FROM shop_merges")}
    except sqlite3.OperationalError:
        pass
    return keys


def key_for_her(conn: Optional[sqlite3.Connection], key: Optional[str],
                renamed: Optional[set] = None) -> Optional[str]:
    """A shop's key as a screen hands it out: to the partner, a renamed shop's key made of the bank's
    words (or Plaid's entity id for it) is its alias. Anyone else, and any other key, as it is.
    `renamed` is `renamed_keys(conn)` read once by a caller that hands out many keys."""
    if not key or not _partner() or not _named_key(key):
        return key
    if key not in (renamed if renamed is not None else renamed_keys(conn)):
        return key
    return _alias(key)


def key_from_her(conn: sqlite3.Connection, key: Optional[str]) -> Optional[str]:
    """A shop key the partner sent back: an alias is the shop it stands for; a renamed shop's key
    made of the bank's words is no shop (None), since only the bank's words could make it."""
    if not key or not _partner():
        return key
    key = str(key)
    if key.startswith("h:"):
        found = next((k for k in renamed_keys(conn) if _named_key(k) and _alias(k) == key), None)
        if found is None:
            # A recurring payment's key is handed out as an alias whatever its shop's name (show_stream).
            found = next((r[0] for r in conn.execute(
                "SELECT DISTINCT merchant_key FROM recurring WHERE merchant_key LIKE 'n:%' OR merchant_key LIKE 'p:%' "
                "OR merchant_key LIKE 'e:%'")
                if _alias(r[0]) == key), None)
        return found
    if _named_key(key) and key in renamed_keys(conn):
        return None
    return key


def show(row: Any) -> Dict[str, Any]:
    """One transaction for Money's own screens."""
    out = _as_dict(row)
    out["private"] = bool(out.get("private"))
    out.pop("shown_again", None)               # says it was private once
    for key in ("copy", "paired_with"):         # how the bank's rows were matched: no screen's business
        out.pop(key, None)
    partner = _partner()
    if not out["private"]:
        if partner:
            # So do the label and dates it had while it was private, which it keeps.
            for key in ("private_label", "private_until", "private_source"):
                if key in out:
                    out[key] = None
            if _renamed_row(out):
                return _as_renamed(out)
        return out
    label = FALLBACK if partner else label_for(out)
    for key in REVEALING:
        if key in out:
            out[key] = None
    if partner:
        # When it shows again, what made it private, and what it is filed under
        # all say what it is (2026-11-11: its amount stays in every total, its
        # category is not hers to read). `category_hidden` tells her screen not
        # to read "no category" as "not sorted".
        # Whether it is a work expense, on which trip, whether it is split or shared, say more of
        # what it was (review, Dec 24).
        for key in ("private_until", "private_source", "category", "category_name", "category_source",
                    "parent_name", "work_trip_id"):
            if key in out:
                out[key] = None
        for key in ("guess", "work", "split", "shared"):
            if key in out:
                out[key] = 0
        out["category_hidden"] = True
    out["name"] = label
    out["merchant_name"] = None
    out["private_label"] = label
    if "shown_name" in out:
        out["shown_name"] = label
    return out


def show_all(rows: Iterable[Any]) -> List[Dict[str, Any]]:
    return [show(r) for r in rows]


def outside(rows: Iterable[Any]) -> Tuple[List[Dict[str, Any]], int]:
    """For surfaces outside Money (brief, Needs you, review, Claude, MCP):
    private purchases are dropped. Returns (rows, how many were dropped)."""
    kept, dropped = [], 0
    for r in rows:
        d = _as_dict(r)
        if d.get("private"):
            dropped += 1
            continue
        kept.append(d)
    return kept, dropped


def unlocked(row: Any) -> Dict[str, Any]:
    """The whole purchase. Only the unlock route calls this."""
    out = _as_dict(row)
    out["private"] = bool(out.get("private"))
    return out


def private_keys(conn: sqlite3.Connection) -> set:
    """Shops to keep unnamed outside the purchases themselves: the private
    list, private rules, and any shop with a private purchase. A recurring
    charge or a place total from one of these is hidden too, or the Recurring
    tab would name the shop the purchase hides."""
    keys = {r[0] for r in conn.execute("SELECT merchant_key FROM private_shops")}
    keys |= {r[0] for r in conn.execute("SELECT merchant_key FROM rules WHERE private = 1")}
    keys |= {r[0] for r in conn.execute(
        "SELECT DISTINCT merchant_key FROM transactions WHERE private = 1 AND merchant_key != ''")}
    return keys | _still_named_by(conn, keys)


def _still_named_by(conn: sqlite3.Connection, keys: set) -> set:
    """Shops merged with one now private whose recurring payments still
    carry the name the merge gave them: a private shop's name, typed or the
    bank's. Every change of privacy here renames them
    (recurring.rename_merged), as does every sync; this keeps them unnamed
    until then whatever turned the shop private (the private list, a rule),
    as every reader of a stream asks this first."""
    from apps.money import recurring
    try:
        rows = conn.execute("SELECT merchant_key, into_key FROM shop_merges").fetchall()
    except sqlite3.OperationalError:
        return set()             # a database from before migration 023
    out: set = set()
    for key, into in rows:
        for other in ((into,) if key in keys else ()) + ((key,) if into in keys else ()):
            if other in keys or other in out:
                continue
            if any(recurring.due_name(conn, s) != s["name"] for s in conn.execute(
                    "SELECT * FROM recurring WHERE merchant_key = ?", (other,)).fetchall()):
                out.add(other)
    return out


def _renamed(conn: sqlite3.Connection) -> None:
    """A purchase turned private or ordinary: a shop merged with its shop
    starts or stops counting, and their streams' names follow."""
    from apps.money import recurring
    recurring.rename_merged(conn)


def names_private(conn: sqlite3.Connection, pattern: str) -> bool:
    """Whether words match a private purchase's name, and so would name it if
    they left the server (roadmap X8): its bank name or its shop's name, any
    purchase at a shop kept private (the private list, a private rule, a shop
    with a private purchase: `private_keys`), a name you gave such a shop,
    and a private rule's label. A "names containing" rule's words, and the
    rules Ask Money proposes (agent.py), are refused when this says so."""

    keys = sorted(private_keys(conn))
    shops = " OR merchant_key IN ({})".format(",".join("?" * len(keys))) if keys else ""
    if conn.execute("SELECT 1 FROM transactions WHERE (private = 1" + shops + ") "
                    "AND (instr(lower(name), lower(?)) > 0 OR instr(lower(COALESCE(merchant_name, '')), lower(?)) > 0 "
                    "OR instr(lower(own_name), lower(?)) > 0) "
                    "LIMIT 1", keys + [pattern, pattern, pattern]).fetchone():
        return True
    # A name you gave a shop now kept private (migration 018) names it too.
    if keys and conn.execute("SELECT 1 FROM shop_names WHERE merchant_key IN ({}) AND instr(lower(name), lower(?)) > 0 "
                             "LIMIT 1".format(",".join("?" * len(keys))), keys + [pattern]).fetchone():
        return True
    return conn.execute("SELECT 1 FROM rules WHERE private = 1 AND instr(lower(COALESCE(label, '')), lower(?)) > 0 "
                        "LIMIT 1", (pattern,)).fetchone() is not None


def names_renamed(conn: sqlite3.Connection, pattern: str) -> bool:
    """Whether words match the bank's words for a purchase he renamed (by itself or by its shop), and
    so would say to the partner what the new name hides (2026-11-15)."""
    from apps.money import store
    if not pattern:
        return False
    return conn.execute(
        "SELECT 1 FROM transactions t WHERE t.private = 0 AND " + store.RENAMED + " AND ("
        "instr(lower(t.name), lower(?)) > 0 OR instr(lower(COALESCE(t.merchant_name, '')), lower(?)) > 0 "
        "OR instr(lower(COALESCE(t.original_description, '')), lower(?)) > 0) LIMIT 1",
        (pattern, pattern, pattern)).fetchone() is not None


def kept_private_keys(conn: sqlite3.Connection) -> set:
    """Shops kept private as a whole: the private list and private rules.
    Narrower than private_keys, which also holds a shop with one private
    purchase among ordinary ones. Such a shop is still named on its ordinary
    purchases, so a name for it says nothing they don't already."""
    keys = {r[0] for r in conn.execute("SELECT merchant_key FROM private_shops")}
    keys |= {r[0] for r in conn.execute("SELECT merchant_key FROM rules WHERE private = 1")}
    return keys


def shops_named_apart(conn: sqlite3.Connection) -> set:
    """The shops to keep unnamed on a shop-keyed screen (Spending's shops, a category's shops and
    purchases, the tag route, the shop picker): for the owner `private_keys`, for the partner only
    `kept_private_keys`. A shop with ONE private purchase among ordinary ones is an ordinary shop to
    her: its ordinary purchases are named and tagged like any other's, so nothing that goes missing
    names it (second review, H1). Her private purchase itself is hidden whatever the shop is."""
    from core import access
    return kept_private_keys(conn) if access.is_partner() else private_keys(conn)


class StreamsApart:
    """Which recurring payments go unnamed for whoever is asking: the one rule for
    every reader of a stream (Recurring, Coming up, Safe to spend, Left to spend,
    the forecast, a purchase's and a shop's sheet, Ask Money).

    For the owner, every stream at a shop with anything private (`private_keys`).
    For the partner that would point at the shop: one private purchase on his card
    took her own subscription there off her list, or renamed it "A private
    purchase" (review, Dec 24). Hers go by the stream: unnamed when the shop is
    kept private as a whole, or when a private charge is in its figures (average,
    dates, last amount): one of its own for a stream someone marked, any on its
    shop and account for the one the detector found, which reads them all."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn, self._partner = conn, _partner()
        if not self._partner:
            self._keys, self._mixed = private_keys(conn), set()
            return
        kept = kept_private_keys(conn)
        self._keys = kept | _still_named_by(conn, kept)
        # Only a shop with a private charge on the stream's own account can have one in it.
        self._mixed = {(r[0], r[1], r[2]) for r in conn.execute(
            "SELECT DISTINCT merchant_key, account_id, CASE WHEN amount > 0 THEN 'out' ELSE 'in' END "
            "FROM transactions WHERE private = 1 AND removed = 0 AND merchant_key != '' AND kind != 'refund'")}
        self._seen: Dict[int, bool] = {}

    def hides(self, stream: Any) -> bool:
        """`stream`: a whole row of `recurring`."""
        if stream["merchant_key"] in self._keys:
            return True
        if not self._partner or (stream["merchant_key"], stream["account_id"], stream["direction"]) not in self._mixed:
            return False
        if stream["source"] != "you":
            return True
        if stream["id"] not in self._seen:
            from apps.money import recurring
            self._seen[stream["id"]] = any(c["private"] for c in recurring.charges_of(self._conn, stream["id"]))
        return self._seen[stream["id"]]


def show_stream(row: Any, apart: StreamsApart) -> Optional[Dict[str, Any]]:
    """A recurring charge, or None when it goes unnamed (`StreamsApart`)."""
    d = _as_dict(row)
    if apart.hides(d):
        return None
    if _named_key(d.get("merchant_key")) and _partner():
        # Its name is its shop's as he named it (recurring.due_name); a key made of the bank's words
        # would say what that hides (2026-11-15), so hers is the alias (key_from_her reads it back).
        d["merchant_key"] = _alias(d["merchant_key"])
    return d


def reveal_due(conn: sqlite3.Connection, today: date) -> int:
    """Private purchases whose "show it again" date has passed become ordinary.
    Not at a shop kept private as a whole: that is every purchase there, and one
    shown by its date would name it. Its date is kept, so it shows once the shop
    no longer is."""
    n = conn.execute(
        "UPDATE transactions SET private = 0, private_source = '', private_until = NULL, shown_again = 1 "
        "WHERE private = 1 AND private_until IS NOT NULL AND private_until < ? AND merchant_key NOT IN "
        "(SELECT merchant_key FROM private_shops UNION SELECT merchant_key FROM rules WHERE private = 1)",
        (today.isoformat(),)).rowcount
    if n:
        _renamed(conn)
    return n


def make_private(conn: sqlite3.Connection, tx_id: str, label: str = "", until: Optional[str] = None) -> None:
    if until:
        date.fromisoformat(until)
    if conn.execute("UPDATE transactions SET private=1, private_label=?, private_until=?, private_source='you' "
                    "WHERE id=?", ((label or "").strip()[:80], until, tx_id)).rowcount == 0:
        raise LookupError("no transaction {}".format(tx_id))
    _renamed(conn)


def make_public(conn: sqlite3.Connection, tx_id: str) -> None:
    if conn.execute("UPDATE transactions SET private=0, private_until=NULL, private_source='', shown_again=1 "
                    "WHERE id=?", (tx_id,)).rowcount == 0:
        raise LookupError("no transaction {}".format(tx_id))
    _renamed(conn)
