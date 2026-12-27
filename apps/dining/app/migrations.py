"""Schema migrations for the SQLite file.

Why this exists: `Base.metadata.create_all()` creates *missing tables* and
nothing else. Adding a column to a model does nothing to a database that
already has that table — the app then breaks on the first query that selects
it. New tables are still handled by create_all; only column changes and data
backfills need a step here.

The mechanism is deliberately small: a numbered list of functions, a table
recording which have run, and a rule for fresh databases.

  * **Fresh database** (no `restaurants` table yet): create_all builds the
    current schema directly, so every migration is *stamped* as applied
    without running. A migration that ran against a table it already
    describes would at best be a no-op and at worst wrong.
  * **Existing database**: unapplied migrations run in order, each in its own
    transaction.
  * **A database from before this file existed** has no `schema_migrations`
    table, so it reads as version 0 and everything applies. That's why each
    step is written to be idempotent — `add_column` checks first.

Adding one: append to MIGRATIONS with the next version number. Never renumber,
never edit a released step; write a new one.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, List, Set

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from core import before_update

log = logging.getLogger(__name__)


# ── Helpers for writing steps ────────────────────────────────────────────────


def table_names(conn: Connection) -> Set[str]:
    rows = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
    return {row[0] for row in rows}


def column_names(conn: Connection, table: str) -> Set[str]:
    rows = conn.execute(text("PRAGMA table_info({})".format(table)))
    return {row[1] for row in rows}


def add_column(conn: Connection, table: str, column: str, ddl: str) -> bool:
    """ALTER TABLE ... ADD COLUMN, skipped if it's already there.

    SQLite can only append columns, which is all any step here has needed. A
    change that genuinely rewrites a table wants the copy-and-swap dance
    instead: create the new table, INSERT SELECT, drop, rename.
    """
    if table not in table_names(conn):
        log.warning("migration wanted to alter %s, which doesn't exist", table)
        return False
    if column in column_names(conn, table):
        return False
    conn.execute(text("ALTER TABLE {} ADD COLUMN {} {}".format(table, column, ddl)))
    log.info("added column %s.%s", table, column)
    return True


# ── The steps ────────────────────────────────────────────────────────────────


def _m1_restaurant_starred(conn: Connection) -> None:
    """Shortlist flag. Drop alarms fire for starred restaurants only, so
    without it every alarm decision would have to be re-made by hand."""
    add_column(conn, "restaurants", "starred", "BOOLEAN NOT NULL DEFAULT 0")


def _m2_calendar_block_origins(conn: Connection) -> None:
    """Which calendars put a block on a day.

    Sync reads several calendars now, but calendar_blocks still holds one row
    per date — the cell has room for one label, and busy-beats-maybe already
    decides which. This records what contributed, so a day can say it came from
    both of you rather than silently crediting whichever sorted first.
    """
    add_column(conn, "calendar_blocks", "origins", "TEXT")


def _m3_planned_night_reservation_time(conn: Connection) -> None:
    """The time you actually got.

    A hold is a 7-9 PM placeholder until a real reservation exists. Recording
    the booked time lets the calendar event stop lying about when dinner is.
    """
    add_column(conn, "planned_nights", "reservation_time", "TEXT")


def _m4_discovery_opening_date(conn: Connection) -> None:
    """When a discovery opened or is due to open, if the article said.

    Without this, "recently opened" had no cutoff at all — a five-month-old
    opening and a same-week one looked identical, and a 2027 press release
    surfaced exactly like a real opening. See discoveries.py.
    """
    add_column(conn, "discoveries", "opening_date", "DATE")


def _m5_discovery_signals(conn: Connection) -> None:
    """Usability signals for the review queue: how many separate runs have
    turned a restaurant up, any anticipation the article's own language
    actually supports, and whether the source said it's open yet or only
    opening soon (which a bare opening_date can't express for dateless
    announcements). See discoveries.py.
    """
    add_column(conn, "discoveries", "times_seen", "INTEGER NOT NULL DEFAULT 1")
    add_column(conn, "discoveries", "buzz_note", "TEXT")
    add_column(conn, "discoveries", "opening_status", "TEXT")


def _m6_discovery_source_published_at(conn: Connection) -> None:
    """When the article behind a discovery was published.

    Without it an "opening soon" claim never expires — a March "will open"
    piece still reads as imminent months later, since nothing recorded how
    old the claim was. See discoveries.py.
    """
    add_column(conn, "discoveries", "source_published_at", "DATE")


def _m7_discovery_date_confidence(conn: Connection) -> None:
    """How much each opening_date is actually worth, plus the bookkeeping
    for the loop that chases the unknown ones.

    The backfill only claims what it can prove. An existing opening_date
    equal to source_published_at is the signature of the publish-date
    fallback in discoveries.py — that's an `inferred` date, not a stated
    one. Everything else keeps a null precision meaning "has a date,
    provenance unknown", which ranks above inferred (so it's never
    clobbered) but still qualifies for research.

    Deliberately NOT using day-of-month != 1 as the "this was a stated
    date" signal: a publish date lands on the 1st only about one time in
    thirty, so that heuristic would stamp ~97% of inferred dates as
    confirmed and, under a never-give-up research policy, exclude them
    from ever being corrected.
    """
    add_column(conn, "discoveries", "opening_date_precision", "TEXT")
    add_column(conn, "discoveries", "research_attempts", "INTEGER NOT NULL DEFAULT 0")
    add_column(conn, "discoveries", "research_next_at", "DATETIME")

    if "discoveries" in table_names(conn):
        conn.execute(
            text(
                "UPDATE discoveries SET opening_date_precision = 'inferred' "
                "WHERE opening_date_precision IS NULL "
                "AND opening_date IS NOT NULL "
                "AND source_published_at IS NOT NULL "
                "AND opening_date = source_published_at"
            )
        )


def _m8_restaurant_link_health(conn: Connection) -> None:
    """Whether the booking link still answers, kept apart from `link_verified`.

    `link_verified` is a *human* judgment — "this is the real reservation page"
    rather than "this is a search page" — and it decides whether the card says
    "Reserve on Resy" or "Search Resy". Overloading it with reachability would
    silently relabel every button the moment a site had a bad night.
    """
    add_column(conn, "restaurants", "link_checked_at", "DATETIME")
    add_column(conn, "restaurants", "link_status", "VARCHAR")


def _m9_drop_alarm_pushed_at(conn: Connection) -> None:
    """When a push went out for an alarm, so the nudge is sent once.

    A column rather than `core.notify`'s in-memory state, which is per-process:
    a restart would re-send every alarm still inside the lead window, and a
    restart loop at 6:55 AM would push the same one every time the container
    came up.
    """
    add_column(conn, "drop_alarms", "pushed_at", "DATETIME")


def _m10_restaurant_live_check(conn: Connection) -> None:
    """What Check now learned that is worth keeping on the restaurant.

    `platform_venue_id` is the restaurant's id on its platform (Resy's venue
    number) — stable, it saves a lookup on every check and confirms the link
    points at the right place. `last_live_check` is the latest answer in a
    sentence, written through to Notion; the history stays in `scans`.
    """
    add_column(conn, "restaurants", "platform_venue_id", "VARCHAR")
    add_column(conn, "restaurants", "last_live_check", "TEXT")


def _m11_restaurant_closed(conn: Connection) -> None:
    """A restaurant that has closed for good, kept in the book rather than
    deleted (its scans and notes are history), and left out of everything
    that plans a night or rings an alarm."""
    add_column(conn, "restaurants", "closed", "BOOLEAN NOT NULL DEFAULT 0")


def _m12_restaurant_open_dates(conn: Connection) -> None:
    """Specific open dates, for a place whose dates no weekday rule can say
    (Blue Hill at Stone Barns opens on dates that change each month)."""
    add_column(conn, "restaurants", "open_dates", "TEXT")


def _m13_planned_night_surprise(conn: Connection) -> None:
    """A surprise night: its calendar hold says only "Busy", and Money makes
    its restaurant's charge private when it lands (server/nights.py)."""
    add_column(conn, "planned_nights", "surprise", "BOOLEAN NOT NULL DEFAULT 0")


def _m14_restaurant_measured_days_out(conn: Connection) -> None:
    """The Days out Measure on Resy read from the booking page's own calendar,
    and when: the one source of a window that research jobs may not overwrite
    (2026-11-03)."""
    add_column(conn, "restaurants", "measured_days_out", "INTEGER")
    add_column(conn, "restaurants", "measured_at", "DATETIME")


def _m15_restaurant_meals(conn: Connection) -> None:
    """Which meals a place serves, from Notion's Meals (2026-11-04):
    a daytime-only place is no longer read as a dinner."""
    add_column(conn, "restaurants", "meals", "TEXT")


def _m16_restaurant_research(conn: Connection) -> None:
    """Notion's Sources and Last researched, written by the research jobs
    (2026-11-06): shown on the card, never written by the app."""
    add_column(conn, "restaurants", "sources", "TEXT")
    add_column(conn, "restaurants", "researched_on", "TEXT")


def _m17_drop_alarm_pushed_t2_at(conn: Connection) -> None:
    """When the T−2 last call went out for an alarm, so it is sent once.

    `pushed_at` keeps its meaning (the early push, now at T−15; it was T−10
    before 2026-11-06), so an alarm already told early is not told early
    again after the upgrade. Its last call is new, and still to come.
    """
    add_column(conn, "drop_alarms", "pushed_t2_at", "DATETIME")


def _m18_entry_attribution(conn: Connection) -> None:
    """Who added each restaurant and night, and who last changed it
    (core/attribution.py; the owner, 2026-11-11). Every entry there already is
    the owner's: backfilled as `me`. Not a column on the entry: the section is
    rebuilt from Notion by sync, and this is a fact Notion does not have."""
    from core import attribution

    for statement in attribution.DDL:
        conn.execute(text(statement))
    conn.execute(text("INSERT OR IGNORE INTO attribution_meta (key, value) VALUES ('started_at', :at)"),
                 {"at": attribution.stamp()})
    for kind in ("restaurant", "night"):
        # From the columns it has: a database older than the stamps still migrates.
        conn.execute(text(attribution.backfill_sql(kind, column_names(conn, attribution.TABLES[kind]))))


def _m19_per_person_stars_and_votes(conn: Connection) -> None:
    """Her star apart from his, and each person's vote (the owner, 2026-11-14:
    stars "Split", partner voting "Yes"). Every star already there stays where
    it is, in `starred`, which is his: she starts with none of her own, and no
    one has voted. `partner_release_pushes` is a new table (create_all)."""
    add_column(conn, "restaurants", "partner_starred", "BOOLEAN NOT NULL DEFAULT 0")
    add_column(conn, "restaurants", "owner_vote", "VARCHAR")
    add_column(conn, "restaurants", "partner_vote", "VARCHAR")


def _m20_board_target_booked_change(conn: Connection) -> None:
    """What Booked on the board changed on the planned night, so its Undo can
    put the night back (2026-11-15)."""
    add_column(conn, "board_targets", "booked_change", "TEXT")


def _m21_event_calendar_ids(conn: Connection) -> None:
    """Which calendar each alarm and hold was written to, so a change of
    write calendar in Settings does not leave them unreachable (2026-11-15)."""
    add_column(conn, "drop_alarms", "calendar_id", "VARCHAR")
    add_column(conn, "planned_nights", "calendar_id", "VARCHAR")


def _m22_alarm_digests(conn: Connection) -> None:
    """What each alarm's event was last written with, so a new booking link or
    name reaches the calendar, and a new connection checks them all (2026-12-24)."""
    add_column(conn, "drop_alarms", "digest", "VARCHAR")
    add_column(conn, "partner_drop_alarms", "digest", "VARCHAR")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    run: Callable[[Connection], None]


MIGRATIONS: List[Migration] = [
    Migration(1, "restaurant_starred", _m1_restaurant_starred),
    Migration(2, "calendar_block_origins", _m2_calendar_block_origins),
    Migration(3, "planned_night_reservation_time", _m3_planned_night_reservation_time),
    Migration(4, "discovery_opening_date", _m4_discovery_opening_date),
    Migration(5, "discovery_signals", _m5_discovery_signals),
    Migration(6, "discovery_source_published_at", _m6_discovery_source_published_at),
    Migration(7, "discovery_date_confidence", _m7_discovery_date_confidence),
    Migration(8, "restaurant_link_health", _m8_restaurant_link_health),
    Migration(9, "drop_alarm_pushed_at", _m9_drop_alarm_pushed_at),
    Migration(10, "restaurant_live_check", _m10_restaurant_live_check),
    Migration(11, "restaurant_closed", _m11_restaurant_closed),
    Migration(12, "restaurant_open_dates", _m12_restaurant_open_dates),
    Migration(13, "planned_night_surprise", _m13_planned_night_surprise),
    Migration(14, "restaurant_measured_days_out", _m14_restaurant_measured_days_out),
    Migration(15, "restaurant_meals", _m15_restaurant_meals),
    Migration(16, "restaurant_research", _m16_restaurant_research),
    Migration(17, "drop_alarm_pushed_t2_at", _m17_drop_alarm_pushed_t2_at),
    Migration(18, "entry_attribution", _m18_entry_attribution),
    Migration(19, "per_person_stars_and_votes", _m19_per_person_stars_and_votes),
    Migration(20, "board_target_booked_change", _m20_board_target_booked_change),
    Migration(21, "event_calendar_ids", _m21_event_calendar_ids),
    Migration(22, "alarm_digests", _m22_alarm_digests),
]


# ── The runner ───────────────────────────────────────────────────────────────

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    applied_at TIMESTAMP NOT NULL
)
"""


def _applied_versions(conn: Connection) -> Set[int]:
    rows = conn.execute(text("SELECT version FROM schema_migrations"))
    return {row[0] for row in rows}


def _record(conn: Connection, migration: Migration) -> None:
    conn.execute(
        text(
            "INSERT OR REPLACE INTO schema_migrations (version, name, applied_at) "
            "VALUES (:version, :name, :applied_at)"
        ),
        {
            "version": migration.version,
            "name": migration.name,
            "applied_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
        },
    )


def current_version(engine: Engine) -> int:
    with engine.connect() as conn:
        if "schema_migrations" not in table_names(conn):
            return 0
        applied = _applied_versions(conn)
    return max(applied) if applied else 0


def migrate(engine: Engine) -> List[str]:
    """Bring the database up to date. Returns the names of steps that ran."""
    from app.database import Base

    # Imported for the side effect of registering every mapper.
    from app import models  # noqa: F401

    with engine.connect() as conn:
        names = table_names(conn)
        is_fresh = "restaurants" not in names
        done = _applied_versions(conn) if "schema_migrations" in names else set()
        waiting = [m for m in sorted(MIGRATIONS, key=lambda m: m.version) if m.version not in done]
        if waiting and not is_fresh:
            before_update.copy(conn.connection.driver_connection, "{:03d}".format(waiting[0].version))

    # Creates any table the models declare and the file lacks — including, on a
    # fresh database, all of them.
    Base.metadata.create_all(bind=engine)

    with engine.begin() as conn:
        conn.execute(text(_CREATE_TABLE))

    if is_fresh:
        with engine.begin() as conn:
            already = _applied_versions(conn)
            for migration in MIGRATIONS:
                if migration.version not in already:
                    _record(conn, migration)
        log.info(
            "fresh database created at schema version %s",
            MIGRATIONS[-1].version if MIGRATIONS else 0,
        )
        return []

    with engine.connect() as conn:
        applied = _applied_versions(conn)

    ran: List[str] = []
    for migration in sorted(MIGRATIONS, key=lambda m: m.version):
        if migration.version in applied:
            continue
        log.info("applying migration %s: %s", migration.version, migration.name)
        # One transaction per step: a failure leaves earlier steps applied and
        # recorded, so a re-run picks up where it stopped.
        with engine.begin() as conn:
            migration.run(conn)
            _record(conn, migration)
        ran.append(migration.name)

    if ran:
        log.info("applied %s migration(s): %s", len(ran), ", ".join(ran))
    return ran
