"""Who added an entry, and who last changed it: Date Night's restaurants and
nights and the Recipe Box's recipes (the owner, 2026-11-11: "all entries have
been added by me. Let's label those and in the future label any new entry as
coming from me or [the partner] ... it doesn't need to be visible in the app
yet, but I might want it in the future, so we should get the data", and the
same for Last Edited By).

**Where it lives.** Notion is the record of an entry, and each section's own
database is rebuilt from it by sync, but a fact such as "the partner added
this from the app" is nowhere in Notion and cannot be rebuilt from it. So it is
kept in two small tables inside the database of the section that owns the
entry (dining's `tracker.db`, kitchen's `recipes.db`): sync never deletes from
them and the section's nightly backup already covers them. The mirror
(`core.mirror`) is a cache and is deliberately not where this goes.

    entry_attribution   one row per entry: who added it, how, when; who last
                        changed it, how, when; the page it is in Notion
    entry_edits         a short history of changes, newest kept, `MAX_EDITS`
                        an entry, so "who changed it" can be asked later

A person is `me` or `partner` (Money's owner words). `via` is how the entry or
change reached the app: `app` (made in it), `notion` (made in Notion), `import`
(made by the integration with nobody at the keyboard, such as an import) or
`backfill` (entries that were here before this was kept; the owner said they
are all his). `notion_user` is the Notion user id behind a change, kept so a
person can be mapped later.

**Where the facts come from.** Made in the app: the person is the one making
the request (`current_person`). Made or changed in Notion: Notion's own
`created_by`, `created_time`, `last_edited_by` and `last_edited_time` on the
page, read when sync reads the page (nothing here writes to Notion). A Notion
user maps to a person through `ATTRIBUTION_NOTION_USERS` ("id=me,id=partner").
Two people use this, so once the owner's own Notion user is mapped (some entry
maps to `me`) any other human is the `partner`; until it is, an unmapped human
stays `me` and one warning says why, so a deploy without the setting never reads
his own edits as hers. The integration's own bot user is how the app writes
to Notion: its writes are not read as a person's edit, since the app records
those itself when they are made, and its automated writes (the link check, the
scans) are nobody's edit at all.

**Existing entries.** An entry first seen before this was switched on
(`started_at`, kept in the same database) is `backfill` / `me`, with Notion's
created and edited times filled in when sync next reads its page.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Generator, List, Optional

log = logging.getLogger("core.attribution")

PEOPLE = ("me", "partner")
VIAS = ("app", "notion", "import", "backfill")
KINDS = ("restaurant", "night", "recipe", "meal", "pantry")
MAX_EDITS = 50
# Notion rounds last_edited_time to the minute; a write the app made and recorded
# reads back up to this much later.
SLACK = timedelta(minutes=2)

DDL = (
    """CREATE TABLE IF NOT EXISTS entry_attribution (
    kind              TEXT NOT NULL,
    entry_id          TEXT NOT NULL,
    page_id           TEXT NOT NULL DEFAULT '',
    added_person      TEXT NOT NULL DEFAULT 'me' CHECK (added_person IN ('me', 'partner')),
    added_via         TEXT NOT NULL DEFAULT 'backfill' CHECK (added_via IN ('app', 'notion', 'import', 'backfill')),
    added_at          TEXT NOT NULL DEFAULT '',
    added_notion_user TEXT NOT NULL DEFAULT '',
    last_person       TEXT NOT NULL DEFAULT 'me' CHECK (last_person IN ('me', 'partner')),
    last_via          TEXT NOT NULL DEFAULT 'backfill' CHECK (last_via IN ('app', 'notion', 'import', 'backfill')),
    last_at           TEXT NOT NULL DEFAULT '',
    last_notion_user  TEXT NOT NULL DEFAULT '',
    notion_seen       TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (kind, entry_id)
)""",
    "CREATE INDEX IF NOT EXISTS entry_attribution_by_page ON entry_attribution (page_id)",
    """CREATE TABLE IF NOT EXISTS entry_edits (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,
    entry_id    TEXT NOT NULL,
    person      TEXT NOT NULL CHECK (person IN ('me', 'partner')),
    via         TEXT NOT NULL CHECK (via IN ('app', 'notion', 'import', 'backfill')),
    at          TEXT NOT NULL,
    notion_user TEXT NOT NULL DEFAULT '',
    UNIQUE (kind, entry_id, at, via, person)
)""",
    "CREATE INDEX IF NOT EXISTS entry_edits_by_entry ON entry_edits (kind, entry_id, at)",
    "CREATE TABLE IF NOT EXISTS attribution_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)

# What a section's migration runs to attribute every entry it already has, as
# the owner's, from the section's own stamps where it has them. Built from the
# columns the table has: a database older than the stamps still migrates.
TABLES = {"restaurant": "restaurants", "night": "planned_nights", "recipe": "recipes",
          "meal": "planned_meals"}
# The pantry is a set of items that are their own names, not rows with ids that last (a save
# deletes and re-inserts them), so it is attributed by the name Notion keys it by, in Python, once
# (kitchen.attribution_backfill), and an item taken off the list is forgotten.


def backfill_sql(kind: str, columns: Any) -> str:
    """The INSERT that attributes every row of `kind`'s table as `me`/`backfill`;
    `columns` are the table's column names."""
    def stamp_of(name: str) -> str:
        return "COALESCE({}, '')".format(name) if name in columns else "''"
    return ("INSERT OR IGNORE INTO entry_attribution (kind, entry_id, added_at, last_at) "
            "SELECT '{kind}', CAST(id AS TEXT), {added}, {last} FROM {table}").format(
                kind=kind, added=stamp_of("created_at"), last=stamp_of("updated_at"), table=TABLES[kind])


# ── Who is asking ────────────────────────────────────────────────────────────
#
# The person is the access gate's (core/access.py: the verified Cloudflare
# email, set for the length of one request): its partner is `partner`, and
# everyone else, the owner, the tailnet, the scheduler and a widget, is `me`.
# `as_person` (a thread continuing a request, an import, a test) wins over it.
# A request that runs a thread of its own (a write-back to Notion) must read
# the person before it starts the thread and pass it on, or wrap the thread's
# body in `as_person`: a plain thread does not carry the request's context.

_person: contextvars.ContextVar = contextvars.ContextVar("attribution_person", default=None)
_via: contextvars.ContextVar = contextvars.ContextVar("attribution_via", default="app")


def current_person() -> str:
    """`me` or `partner`: whose request this is."""
    who = _person.get()
    if who in PEOPLE:
        return who
    from core import access  # here, not at the top: access imports nothing of this, and must not have to
    return "partner" if access.is_partner() else "me"


def current_via() -> str:
    return _via.get() if _via.get() in VIAS else "app"


@contextlib.contextmanager
def as_person(person: Optional[str], via: Optional[str] = None) -> Generator[None]:
    """Run as `person` (a thread continuing a request, a test) and, when given, `via`."""
    tokens = [(_person, _person.set(person if person in PEOPLE else None))]
    if via in VIAS:
        tokens.append((_via, _via.set(via)))
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


# ── Notion's own facts ───────────────────────────────────────────────────────

def _norm(user_id: Any) -> str:
    return re.sub(r"[^0-9a-f]", "", str(user_id or "").lower())


def notion_people() -> Dict[str, str]:
    """Notion user id → person, from ATTRIBUTION_NOTION_USERS ("id=me,id=partner")."""
    out: Dict[str, str] = {}
    for item in (os.environ.get("ATTRIBUTION_NOTION_USERS") or "").split(","):
        user, _, person = item.strip().replace(":", "=").partition("=")
        if _norm(user) and person.strip() in PEOPLE:
            out[_norm(user)] = person.strip()
    return out


def other_bots() -> set:
    """Notion user ids of automated writers other than the app's own integration
    (ATTRIBUTION_NOTION_BOTS, comma separated: Notion's assistants and connectors).
    A page says only a user id, not whether it is a person, so they are named. What
    they write is the owner's tools at work: `me`, via `import`, never the partner."""
    return {_norm(x) for x in (os.environ.get("ATTRIBUTION_NOTION_BOTS") or "").split(",") if _norm(x)}


_warned: Dict[str, bool] = {}
# Ids Notion could not be asked about: user -> (not before this monotonic time, failures so far). Not asked again
# until then (a few minutes, then longer, never for good: one failed call must not decide a person for the
# life of the process; review2 M3); `shown_person` reads her mapping at read time.
_unreachable: Dict[str, Any] = {}
RETRY_AFTER = (300, 900, 3600)      # seconds after the first, second and later failures


def notion_kind(conn: Any, client: Any, user_id: Any) -> str:
    """`person`, `bot` or '' (could not be told) for a Notion user nobody listed. A page names who made and
    last edited it by id alone, so an automation (a new connector, a second integration) looks like a person
    until Notion is asked, once: `GET /users/{id}`. The answer is kept in the sidecar for good (a later process
    does not ask again); a failure is not kept, is warned of once, and is asked again after a few minutes."""
    user = _norm(user_id)
    if not user or conn is None:
        return ""
    kept = _rows(conn, "SELECT value FROM attribution_meta WHERE key = ?", ("notion_user:" + user,))
    if kept:
        return kept[0]["value"]
    if client is None or not hasattr(client, "user"):
        return ""
    blocked = _unreachable.get(user)
    if blocked is not None and time.monotonic() < blocked[0]:
        return ""
    dashed = "{}-{}-{}-{}-{}".format(user[:8], user[8:12], user[12:16], user[16:20], user[20:]) if len(user) == 32 else str(user_id)
    try:
        found = client.user(dashed) or {}
    except Exception as exc:                            # noqa: BLE001 — attribution never breaks a sync
        failures = (blocked[1] if blocked else 0) + 1
        _unreachable[user] = (time.monotonic() + RETRY_AFTER[min(failures, len(RETRY_AFTER)) - 1], failures)
        if failures == 1:                               # said once; the retries are quiet
            log.warning("attribution: could not ask Notion who %s is (%s): until it can, it is read as the owner, "
                        "and put right when it answers", user, exc)
        return ""
    _unreachable.pop(user, None)
    kind = found.get("type") if found.get("type") in ("person", "bot") else ""
    if kind:
        conn.execute("INSERT OR IGNORE INTO attribution_meta (key, value) VALUES (?, ?)", ("notion_user:" + user, kind))
        log.info("attribution: Notion user %s is a %s", user, kind)
    return kind


def notion_person(user_id: Any, conn: Any = None, client: Any = None) -> str:
    """The person a Notion user is, as it is stored. A mapped user is theirs. An automation nobody listed
    (Notion says it is a bot) is the owner's tool: `me`. A human nobody mapped is stored as `me` (the tables
    hold only `me` and `partner`) with the user's id beside it, and is SHOWN as `unknown` (`shown_person`): the
    app never calls anyone the partner on a guess, and never the owner either. A user Notion could not be asked
    about is `me` too, put right when it answers. No user at all is `me`."""
    people = notion_people()
    user = _norm(user_id)
    if not user or user in other_bots():
        return "me"
    if user in people:
        return people[user]
    if conn is not None and client is not None:
        notion_kind(conn, client, user_id)             # asked once and kept: a bot is the owner's tool, a person is unknown
    if "partner" not in people.values() and not _warned.get("partner"):
        _warned["partner"] = True
        log.warning("attribution: ATTRIBUTION_NOTION_USERS names no Notion user for the partner (id=partner), so "
                    "a person nobody mapped is recorded as unknown, not as her")
    return "me"


def shown_person(conn: Any, person: str, via: str, notion_user: Any) -> str:
    """The person to SHOW for an entry: what was stored, except that a change made in Notion by a human nobody
    mapped is `unknown` (and one by a user mapped since is theirs, whatever was stored). Worked out at read
    time from the id kept with the entry and the mapping as it is now, so mapping the partner's id fixes
    what was recorded before it was known."""
    user = _norm(notion_user)
    if via != "notion" or not user:
        return person
    people = notion_people()
    if user in people:
        return people[user]
    if user in other_bots() or user == bot_id():
        return "me"
    kept = _rows(conn, "SELECT value FROM attribution_meta WHERE key = ?", ("notion_user:" + user,)) if conn is not None else []
    if kept and kept[0]["value"] == "bot":
        return "me"
    return "unknown"


_bot: Dict[str, str] = {}


def bot_id(client: Any = None) -> str:
    """The integration's own Notion user id: NOTION_BOT_USER_ID, else asked of
    Notion once (`GET /users/me`, read-only) and kept for the process. '' when
    it cannot be known, in which case no write is read as the app's."""
    if os.environ.get("NOTION_BOT_USER_ID"):
        return _norm(os.environ["NOTION_BOT_USER_ID"])
    if "id" not in _bot and client is not None and hasattr(client, "me"):
        try:
            _bot["id"] = _norm((client.me() or {}).get("id"))
        except Exception as exc:                        # noqa: BLE001 — attribution never breaks a sync
            log.info("attribution: could not learn the integration's user id: %s", exc)
            return ""
    return _bot.get("id", "")


# ── Time ─────────────────────────────────────────────────────────────────────

def stamp(when: Optional[datetime] = None) -> str:
    utc = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + "{:03d}Z".format(utc.microsecond // 1000)


def _parse(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# ── The tables ───────────────────────────────────────────────────────────────

def _rows(conn: Any, sql: str, args: tuple = ()) -> List[Dict[str, Any]]:
    """Rows as dicts whatever the connection's row factory (the section databases differ)."""
    cur = conn.execute(sql, args)
    names = [d[0] for d in cur.description or []]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def ensure(conn: Any) -> None:
    """Create the tables if the database lacks them; remember when this began."""
    for statement in DDL:
        conn.execute(statement)
    conn.execute("INSERT OR IGNORE INTO attribution_meta (key, value) VALUES ('started_at', ?)", (stamp(),))


_ensured: set = set()


def _ensure_once(conn: Any) -> None:
    """`ensure`, once a database file a process: a section's tests and a first
    boot reach a database no migration made yet, and every hook can count on the tables."""
    files = [row[2] for row in conn.execute("PRAGMA database_list").fetchall() if row[1] == "main"]
    key = files[0] if files else ""
    if key and key in _ensured:
        return
    ensure(conn)
    if key:
        _ensured.add(key)


def note(session: Any, fn: Any, *args: Any, commit: bool = False, **kwargs: Any) -> bool:
    """Record through a section's SQLAlchemy session (`fn` is `added`, `edited`
    or `observe`). Never raises: a failure to attribute an entry must not fail
    the request or the sync that made it, it is logged and the entry is simply
    unattributed until the next time it is read. `commit` for a request that has
    already committed its own work."""
    try:
        conn = session.connection().connection
        _ensure_once(conn)
        fn(conn, *args, **kwargs)
        if commit:
            session.commit()
        return True
    except Exception as exc:                            # noqa: BLE001 — see above
        log.warning("attribution: could not record %s %s: %s", getattr(fn, "__name__", "?"), args[:2], exc)
        return False


def started_at(conn: Any) -> str:
    rows = _rows(conn, "SELECT value FROM attribution_meta WHERE key = 'started_at'")
    return rows[0]["value"] if rows else ""


def get(conn: Any, kind: str, entry_id: Any) -> Optional[Dict[str, Any]]:
    rows = _rows(conn, "SELECT * FROM entry_attribution WHERE kind = ? AND entry_id = ?", (kind, str(entry_id)))
    return rows[0] if rows else None


def _log(conn: Any, kind: str, entry_id: str, person: str, via: str, at: str, notion_user: str) -> None:
    conn.execute("INSERT OR IGNORE INTO entry_edits (kind, entry_id, person, via, at, notion_user) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (kind, entry_id, person, via, at, notion_user))
    # Bounded: the newest MAX_EDITS an entry.
    conn.execute("DELETE FROM entry_edits WHERE kind = ? AND entry_id = ? AND id NOT IN ("
                 "SELECT id FROM entry_edits WHERE kind = ? AND entry_id = ? ORDER BY at DESC, id DESC LIMIT ?)",
                 (kind, entry_id, kind, entry_id, MAX_EDITS))


def added(conn: Any, kind: str, entry_id: Any, person: Optional[str] = None, via: Optional[str] = None,
          at: Optional[str] = None, page_id: str = "", notion_user: str = "") -> None:
    """An entry was made, here and now by default. The first record of an entry
    is the one that stands: a second call (a retried request) changes nothing."""
    entry_id = str(entry_id)
    person = person if person in PEOPLE else current_person()
    via = via if via in VIAS else current_via()
    at = at or stamp()
    conn.execute(
        "INSERT OR IGNORE INTO entry_attribution (kind, entry_id, page_id, added_person, added_via, added_at, "
        "added_notion_user, last_person, last_via, last_at, last_notion_user) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (kind, entry_id, page_id, person, via, at, notion_user, person, via, at, notion_user))


def edited(conn: Any, kind: str, entry_id: Any, person: Optional[str] = None, via: Optional[str] = None,
           at: Optional[str] = None, page_id: str = "", notion_user: str = "") -> None:
    """An entry was changed, here and now by default: it is who last changed it
    and one more line of its history. An entry nobody has recorded yet is first
    taken as the owner's backfill, so the answer is never missing."""
    entry_id = str(entry_id)
    person = person if person in PEOPLE else current_person()
    via = via if via in VIAS else current_via()
    at = at or stamp()
    if get(conn, kind, entry_id) is None:
        conn.execute("INSERT INTO entry_attribution (kind, entry_id, page_id) VALUES (?, ?, ?)",
                     (kind, entry_id, page_id))
    conn.execute("UPDATE entry_attribution SET last_person = ?, last_via = ?, last_at = ?, last_notion_user = ?, "
                 "page_id = CASE WHEN page_id = '' THEN ? ELSE page_id END WHERE kind = ? AND entry_id = ?",
                 (person, via, at, notion_user, page_id, kind, entry_id))
    _log(conn, kind, entry_id, person, via, at, notion_user)


def forget(conn: Any, kind: str, entry_id: Any) -> None:
    """An entry that is its own name (a pantry item) is gone: forget it, so that
    putting it back later is a new addition by whoever does."""
    conn.execute("DELETE FROM entry_attribution WHERE kind = ? AND entry_id = ?", (kind, str(entry_id)))
    conn.execute("DELETE FROM entry_edits WHERE kind = ? AND entry_id = ?", (kind, str(entry_id)))


def once(conn: Any, key: str) -> bool:
    """True the first time `key` is asked in this database, false after (a one-time step)."""
    return conn.execute("INSERT OR IGNORE INTO attribution_meta (key, value) VALUES (?, ?)", (key, stamp())).rowcount > 0


def observe(conn: Any, kind: str, entry_id: Any, page: Dict[str, Any], bot: str = "", client: Any = None) -> None:
    """Take what Notion says about a page, read when sync reads it: who made it,
    when, who last edited it, when. Never writes to Notion.

    An entry seen here for the first time that Notion made before this was
    switched on is the owner's backfill; one made after is read from Notion's
    `created_by`. A later edit by a person is a `notion` edit; one by the
    integration is the app's own write, which the app recorded when it made it
    (or an automated write that is nobody's edit); one by another automated
    writer (`other_bots`) is an `import` edit, the owner's."""
    entry_id = str(entry_id)
    bot = _norm(bot)
    page_id = re.sub(r"-", "", str(page.get("id") or ""))
    created_at = page.get("created_time") or ""
    edited_at = page.get("last_edited_time") or ""
    made_by = _norm((page.get("created_by") or {}).get("id"))
    edit_by = _norm((page.get("last_edited_by") or {}).get("id"))
    automated = other_bots()
    people = notion_people()

    def is_bot(user: str) -> bool:
        """The integration itself, a listed automation, or one Notion says is a bot (asked once)."""
        return bool(user) and ((bool(bot) and user == bot) or user in automated
                               or (user not in people and notion_kind(conn, client, user) == "bot"))

    row = get(conn, kind, entry_id)

    if row is None:
        made, start = _parse(created_at), _parse(started_at(conn))
        if made is None or start is None or made < start:
            person, via = "me", "backfill"
        elif is_bot(made_by):
            person, via = "me", "import"
        else:
            person, via = notion_person(made_by, conn, client), "notion"
        # The last edit's person, via and Notion id are stored together, since the
        # read side works the person out from the via and the id (shown_person): the
        # creator's via beside the editor's id showed her page the integration then
        # touched as the owner's, and an import a stranger then edited as the owner's.
        by_app = (bot and edit_by == bot) or not edit_by
        if via == "backfill":
            who_last = person if by_app else notion_person(edit_by, conn, client)
            last_via, last_user = via, edit_by
        elif by_app:
            who_last, last_via, last_user = person, via, made_by
        elif is_bot(edit_by):
            who_last, last_via, last_user = "me", "import", edit_by
        else:
            who_last, last_via, last_user = notion_person(edit_by, conn, client), "notion", edit_by
        conn.execute(
            "INSERT INTO entry_attribution (kind, entry_id, page_id, added_person, added_via, added_at, "
            "added_notion_user, last_person, last_via, last_at, last_notion_user, notion_seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (kind, entry_id, page_id, person, via, created_at, made_by, who_last, last_via,
             edited_at or created_at, last_user, edited_at))
        if via == "backfill" and edited_at:
            _log(conn, kind, entry_id, who_last, "backfill", edited_at, edit_by)
        return

    row = get(conn, kind, entry_id) or row
    if page_id and not row["page_id"]:
        conn.execute("UPDATE entry_attribution SET page_id = ? WHERE kind = ? AND entry_id = ?", (page_id, kind, entry_id))
    if created_at and not row["added_at"]:
        conn.execute("UPDATE entry_attribution SET added_at = ? WHERE kind = ? AND entry_id = ?", (created_at, kind, entry_id))
    if made_by and not row["added_notion_user"]:
        # Kept apart from added_at: an entry backfilled from the section's own created_at has that already, and its
        # Notion creator (so a person can be mapped later) was never filled in (every recipe, on the first deploy).
        conn.execute("UPDATE entry_attribution SET added_notion_user = ? WHERE kind = ? AND entry_id = ?", (made_by, kind, entry_id))
    seen, now_edit = _parse(row["notion_seen"]), _parse(edited_at)
    if now_edit is None or (seen is not None and now_edit <= seen):
        return
    conn.execute("UPDATE entry_attribution SET notion_seen = ? WHERE kind = ? AND entry_id = ?", (edited_at, kind, entry_id))
    if row["last_via"] == "backfill" and seen is None:
        # The first time Notion's own times are known for an entry from before this
        # began: they replace the section's stamps, and are not an edit by anyone.
        who = "me" if (bot and edit_by == bot) or not edit_by else notion_person(edit_by, conn, client)
        conn.execute("UPDATE entry_attribution SET last_person = ?, last_at = ?, last_notion_user = ? "
                     "WHERE kind = ? AND entry_id = ?", (who, edited_at, edit_by, kind, entry_id))
        _log(conn, kind, entry_id, who, "backfill", edited_at, edit_by)
        return
    if bot and edit_by == bot:
        return
    if is_bot(edit_by):
        # The owner's other tools (a Notion assistant, a connector): a change, made by no person here.
        edited(conn, kind, entry_id, "me", "import", edited_at, page_id, edit_by)
        return
    last = _parse(row["last_at"])
    if last is not None and now_edit <= last + SLACK and row["last_via"] == "app":
        return                                   # the app's own write read back, already recorded
    edited(conn, kind, entry_id, notion_person(edit_by, conn, client), "notion", edited_at, page_id, edit_by)


# ── Reading ──────────────────────────────────────────────────────────────────

def _shape(row: Dict[str, Any], conn: Any = None) -> Dict[str, Any]:
    return {"kind": row["kind"], "id": row["entry_id"], "page_id": row["page_id"],
            "added": {"person": shown_person(conn, row["added_person"], row["added_via"], row["added_notion_user"]),
                      "via": row["added_via"], "at": row["added_at"]},
            "last_edited": {"person": shown_person(conn, row["last_person"], row["last_via"], row["last_notion_user"]),
                            "via": row["last_via"], "at": row["last_at"]}}


def report(conn: Any, kinds: Optional[List[str]] = None, entry_id: Optional[str] = None,
           history: bool = False) -> Dict[str, Any]:
    """Every attributed entry (or one), for the owner's eyes: who added it, who
    last changed it, and with `history` its short list of changes, newest first."""
    wanted = [k for k in (kinds or KINDS) if k in KINDS]
    marks = ",".join("?" for _ in wanted)
    sql, args = "SELECT * FROM entry_attribution WHERE kind IN ({})".format(marks), list(wanted)
    if entry_id is not None:
        sql, args = sql + " AND entry_id = ?", args + [str(entry_id)]
    items = [_shape(r, conn) for r in _rows(conn, sql + " ORDER BY kind, entry_id", tuple(args))]
    if history:
        for item in items:
            item["edits"] = [{"person": shown_person(conn, e["person"], e["via"], e["notion_user"]), "via": e["via"], "at": e["at"]}
                             for e in _rows(
                conn, "SELECT person, via, at, notion_user FROM entry_edits WHERE kind = ? AND entry_id = ? "
                      "ORDER BY at DESC, id DESC", (item["kind"], item["id"]))]
    counts: Dict[str, Dict[str, int]] = {}
    for item in items:
        by = counts.setdefault(item["kind"], {})
        by[item["added"]["person"]] = by.get(item["added"]["person"], 0) + 1
    return {"started_at": started_at(conn), "added_by": counts, "items": items}
