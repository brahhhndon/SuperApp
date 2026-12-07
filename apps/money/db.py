"""Connection, boot, settings, and where the file lives.

A package under `apps.` like career and trip. **Not in Notion**: transactions
are machine data nobody edits, and keeping finance out of the workspace keeps
it away from every tool connected to Notion. The file can be rebuilt from
Plaid's two years of history; what cannot be rebuilt (your categories, rules,
private marks and notes) is backed up nightly (`backups.py`).
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from typing import Any, Dict

from core import migrate

log = logging.getLogger("money.db")

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATIONS_DIR = os.path.join(HERE, "migrations")

# The migration that adds subcategories; applying it refines what is there.
SUBCATEGORIES = "010_subcategories.sql"

# Set by tests; otherwise MONEY_DB_PATH (compose pins /data/money/money.db).
DB_PATH = ""

_boot_lock = threading.Lock()
# The database file boot() last migrated, or False. A path rather than a flag: a flag said "migrated"
# for whichever file came first in the process, so a second app start pointed at another file (a test
# module after one that booted the app, Nov 19) found no tables. One file in production, so the same.
_booted = False

# Settings you can change, and what they start as. Stored as text.
DEFAULTS: Dict[str, str] = {
    # Kept back from Safe to spend.
    "cushion": "500",
    # "auto" finds payday from deposits on a rhythm; a date pins the next one.
    "payday": "auto",
    # Face ID to open a private purchase (decided Nov 1: on, can be turned off).
    "face_id": "on",
    # Joint accounts (owner 'both') sent to Claude: Settings' "Let Claude see
    # joint accounts". Off: only the owner's own. The partner's own accounts are never
    # sent, whatever this says (claude_accounts below).
    "claude_joint": "off",
    # Yearly bills: "on" keeps back from Safe to spend what they cost for the
    # days until payday, so the year's bills are put aside as you go.
    "set_aside_yearly": "off",
    # Claude's guesses left alone for 14 days are accepted overnight, one
    # Undo per night (batch.AUTO_ACCEPT). On: 2026-11-07, with 237
    # needing him; an install that never set it is on too.
    "auto_accept": "on",
    # The partner ledger (roadmap N19): halve the purchases marked shared with her.
    "split_shared": "off",
    # The partner's name as the app writes it ("Sam’s", "With Sam", "50/50
    # with Sam"). Set in Settings; PARTNER_NAME_MOST characters at most.
    "partner_name": "Partner",
    # The partner's own Safe to spend (2026-11-14: "let her set her own limit"): her cushion, and her
    # payday ("auto" finds it from her own paychecks). Hers to change; he never sets them.
    "partner_cushion": "0",
    "partner_payday": "auto",
}

# The settings the partner reads and changes as her own, by the names his screens use for his.
PARTNER_OWN = {"cushion": "partner_cushion", "payday": "partner_payday"}

PARTNER_NAME_MOST = 30


# Accounts of a connection that is still connected. A disconnected bank's
# history stays (Spending, Cash flow), but its last balance and statements
# must not keep counting in Safe to spend, cards or net worth (review, Nov 5).
LIVE = "login_id IN (SELECT id FROM logins WHERE status != 'removed')"

# Whose a purchase is (the owner, 2026-11-11: a joint card paid out of his own account is his): the owner of
# the account that pays the card when the card's "Paid from" names one, and the owner of the account it went
# on otherwise. A "Paid from" that is hidden, or whose login was removed, does not decide (pre-deploy review
# M5). Every query that uses it joins the purchase's account as `a`. One definition: Who paid (views.PAYER)
# and rent's shares (rent._PAYER) must never tell two stories (second review, L8).
PAYER = ("COALESCE((SELECT p.owner FROM accounts p WHERE p.id = a.paid_from AND p.hidden = 0 AND p." + LIVE
         + "), a.owner)")

# Whose an account is (migration 011; the partner's value renamed by 021):
# the owner's, the partner's, or both (joint).
OWNERS = ("me", "partner", "both")

# Accounts that are the owner's or joint: what Safe to spend, the forecast and
# "a card is due" count. The partner's own checking isn't his to spend, and her
# card's statement doesn't leave his checking. Written after "a." like LIVE.
HIS = "owner != 'partner'"

# Accounts on a connection the partner made herself (migration 030: `logins.owner`), written after "a."
# like LIVE: what her own Safe to spend and forecast count (the owner, 2026-11-14: "Compute hers from
# her accounts"). Joint accounts on his connections are not here: their balances are his to count.
HER_LOGINS = "login_id IN (SELECT id FROM logins WHERE owner = 'partner')"


def claude_accounts(conn: sqlite3.Connection, partner: Any = None) -> str:
    """Accounts whose purchases Claude may be sent on the asker's behalf (Ask
    Money's tools, the monthly subscription check, the examples in Claude's
    sorting), written after "a." like LIVE: the owner's own, and joint ones
    only with "Let Claude see joint accounts" on (2026-11-06). The partner's
    own never for him: they are hers, not his to share, so the switch cannot
    reach them.

    For the partner asking (2026-11-14: "Let her use the AI budget wherever it
    is applicable"): her own, and joint ones under the same switch, never his
    own. `partner` defaults to whoever is asking (core.access)."""
    if partner is None:
        from core import access

        partner = access.is_partner()
    joint = setting(conn, "claude_joint") == "on"
    if partner:
        return "owner IN ('partner', 'both')" if joint else "owner = 'partner'"
    return HIS if joint else "owner = 'me'"


def claude_may_see(conn: sqlite3.Connection, owner: Any) -> bool:
    """The same rule for one account's owner, in Python."""
    owner = owner or "me"
    return owner == "me" or (owner == "both" and setting(conn, "claude_joint") == "on")


def path() -> str:
    return DB_PATH or os.environ.get("MONEY_DB_PATH") or os.path.join(HERE, "data", "money.db")


# A purchase flagged as a work expense (work.py) is not personal spending: every query
# that adds up Spending's own totals (views.SPEND_WHERE and what reads it) carries this,
# so a work expense is left out unless the connection was opened to include them
# (`connect(include_work=True)`, the Spending screen's switch). One SQL function, no
# parameter threaded through every query. Who paid, accounts, balances, Safe to spend,
# the forecast and Cash flow never read it: that is money that really left his account.
WORK_OK = "(t.work = 0 OR include_work())"


def connect(include_work: bool = False) -> sqlite3.Connection:
    target = path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    conn = sqlite3.connect(target, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.create_function("include_work", 0, (lambda: 1) if include_work else (lambda: 0))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def migrate_only() -> None:
    conn = connect()
    try:
        applied = migrate.run(conn, MIGRATIONS_DIR)
        if applied:
            log.info("money: applied %s", ", ".join(applied))
        if SUBCATEGORIES in applied:
            # Once, as the subcategories arrive: what the bank's label already
            # says moves into its type. After this, every sync does it.
            from apps.money import sorting

            sorting.refine_subcategories(conn)
            conn.commit()
    finally:
        conn.close()


def boot() -> None:
    """Migrate, then start the schedule. Idempotent; called at startup."""
    global _booted
    with _boot_lock:
        if _booted == path():
            return
        migrate_only()
        _booted = path()
    from apps.money import jobs

    jobs.start_scheduler()


def reset_for_tests() -> None:
    global _booted
    _booted = False


def setting(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else DEFAULTS.get(key, "")


def settings(conn: sqlite3.Connection) -> Dict[str, str]:
    out = dict(DEFAULTS)
    out.update({r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")})
    return out


def clean_partner_name(value: Any) -> str:
    """The partner's name as typed, spaces tidied. ValueError unless it is
    text of 1 to PARTNER_NAME_MOST characters with nothing unprintable."""
    if not isinstance(value, str):
        raise ValueError("partner_name must be text")
    name = " ".join(value.split())
    if not 1 <= len(name) <= PARTNER_NAME_MOST or not name.isprintable():
        raise ValueError("partner_name must be 1 to {} characters".format(PARTNER_NAME_MOST))
    return name


def partner_name(conn: sqlite3.Connection) -> str:
    """The name the app writes for the partner ("Partner" until it is set)."""
    try:
        return clean_partner_name(setting(conn, "partner_name"))
    except ValueError:
        return DEFAULTS["partner_name"]


# What the partner's screens read of the settings: the shared two, and her own cushion and payday under
# the names his screens use (PARTNER_OWN). The rest (his cushion and payday, whether Face ID is on, the
# model-budget and auto-accept switches) are his (security review F6).
PARTNER_SETTINGS = ("partner_name", "split_shared")


def settings_for(conn: sqlite3.Connection, partner: bool) -> Dict[str, str]:
    """The settings as the asker reads them: all of them for him; for her, the shared ones and her own."""
    everything = settings(conn)
    if not partner:
        return everything
    out = {k: v for k, v in everything.items() if k in PARTNER_SETTINGS}
    out.update({mine: everything[key] for mine, key in PARTNER_OWN.items()})
    return out


def set_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    if key not in DEFAULTS:
        raise ValueError("no setting called {}".format(key))
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))
