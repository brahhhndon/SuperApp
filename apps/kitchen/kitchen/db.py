"""kitchen's schema, as SQLAlchemy models.

A mirror of what `server/migrations/*.sql` already built, not a redefinition of
it. Phase 2 ports the server without touching the database: the same
`recipes.db` file serves both implementations while the port is proven, so these
models describe the existing schema exactly rather than a tidier version of it.

**There is deliberately no migration runner here.** The JavaScript one
(`scripts/migrate.js`, tracked in `schema_migrations`) stays authoritative until
the Express server is gone. Two runners against one file, each with its own idea
of which migrations have been applied, is a way to lose data rather than a
redundancy. `verify_schema` checks the database looks like what these models
expect and refuses to start if not — a loud failure at boot instead of a quiet
one on the first query that touches a missing column.

`create_all` exists for tests, which run against a fresh temporary file.
"""

from __future__ import annotations

import os
from typing import Iterator, List, Optional

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    String,
    Table,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


# SQLite writes these itself via `DEFAULT (datetime('now'))`. Declared as the
# same server-side default so a row created through SQLAlchemy gets the same
# format as one created through better-sqlite3 — a Python-side default would
# write an ISO string with a "T" in it and the two would not sort together.
_NOW = text("(datetime('now'))")


class Recipe(Base):
    __tablename__ = "recipes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    cuisine: Mapped[Optional[str]] = mapped_column(String)
    protein: Mapped[Optional[str]] = mapped_column(String)
    prep_time: Mapped[Optional[int]] = mapped_column(Integer)
    cook_time: Mapped[Optional[int]] = mapped_column(Integer)
    passive_time: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    passive_why: Mapped[Optional[str]] = mapped_column(String)
    servings: Mapped[Optional[int]] = mapped_column(Integer)
    difficulty: Mapped[Optional[str]] = mapped_column(String)
    # The owner's rating and favorite, the ones Notion shows. The partner's
    # are her own, in `recipe_marks` (migration 007); see CLAUDE.md.
    rating: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    favorite: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    url: Mapped[Optional[str]] = mapped_column(String)
    image_url: Mapped[Optional[str]] = mapped_column(String, default="", server_default=text("''"))
    photo_removed: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    notes: Mapped[Optional[str]] = mapped_column(String)
    swaps: Mapped[Optional[str]] = mapped_column(String)
    time_saver: Mapped[Optional[str]] = mapped_column(String)
    ingredients: Mapped[Optional[str]] = mapped_column(String)
    instructions: Mapped[Optional[str]] = mapped_column(String)
    created_at: Mapped[Optional[str]] = mapped_column(String, server_default=_NOW)
    updated_at: Mapped[Optional[str]] = mapped_column(String, server_default=_NOW)


# The three child tables have **no primary key** in the real schema — they are
# pure child rows, deleted and rewritten wholesale on every save. The ORM needs
# a primary key to map a class, and inventing one would mean `create_all` in
# tests building a table production does not have, which is exactly the class of
# bug this port exists to avoid. So they are Core tables: selected, inserted and
# deleted directly, which is also closer to the raw SQL they replace.

recipe_equipment = Table(
    "recipe_equipment",
    Base.metadata,
    Column("recipe_id", String, ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("item", String, nullable=False),
)

recipe_tools = Table(
    "recipe_tools",
    Base.metadata,
    Column("recipe_id", String, ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("item", String, nullable=False),
    Column("sort", Integer, nullable=False, server_default=text("0")),
)

recipe_steps = Table(
    "recipe_steps",
    Base.metadata,
    Column("recipe_id", String, ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("t_minus", Integer, nullable=False),
    Column("label", String, nullable=False),
    Column("kind", String),
)


class PantryItem(Base):
    __tablename__ = "pantry"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    # CHECK (kind IN ('veg','protein','pantry')) on the table itself.
    kind: Mapped[str] = mapped_column(String, nullable=False, index=True)
    item: Mapped[str] = mapped_column(String, nullable=False)


class PlannedMeal(Base):
    """A meal intended for a date, before it has been cooked.

    `CookLogEntry` is the other half and records what actually happened. Keeping
    them apart matters: a plan you did not follow is not a cook log entry with a
    missing rating, it is a plan you did not follow, and merging the two would
    make "what have I cooked" unanswerable.

    Either `recipe_id` or `title` carries the meal. The free-text half is not a
    fallback — half of planning a week is "something with the chicken" before a
    recipe has been chosen, and demanding an id at that moment is what makes a
    meal planner go unused.
    """

    __tablename__ = "planned_meals"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[str] = mapped_column(String, nullable=False, index=True)
    recipe_id: Mapped[Optional[str]] = mapped_column(
        String, ForeignKey("recipes.id", ondelete="SET NULL")
    )
    title: Mapped[Optional[str]] = mapped_column(String)
    note: Mapped[Optional[str]] = mapped_column(String)
    servings: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[Optional[str]] = mapped_column(String, server_default=_NOW)


class CookLogEntry(Base):
    __tablename__ = "cook_log"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    recipe_id: Mapped[str] = mapped_column(
        String, ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cooked_on: Mapped[str] = mapped_column(String, nullable=False, server_default=_NOW)
    actual_prep: Mapped[Optional[int]] = mapped_column(Integer)
    actual_cook: Mapped[Optional[int]] = mapped_column(Integer)
    notes: Mapped[Optional[str]] = mapped_column(String)
    rating: Mapped[Optional[int]] = mapped_column(Integer)
    # Who cooked it: `me` or `partner` (migration 007).
    cooked_by: Mapped[str] = mapped_column(String, nullable=False, server_default=text("'me'"), default="me")


class RecipeMark(Base):
    """One person's own rating and favorite for a recipe. Only the partner's
    are kept here: the owner's are `recipes.rating`/`favorite`, which Notion
    shows, and hers never go to Notion."""

    __tablename__ = "recipe_marks"

    recipe_id: Mapped[str] = mapped_column(
        String, ForeignKey("recipes.id", ondelete="CASCADE"), primary_key=True
    )
    person: Mapped[str] = mapped_column(String, primary_key=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    favorite: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))


class RecipeTrash(Base):
    """A deleted recipe, whole, for 30 days (migration 007). `payload` is
    JSON: the row, its children, cook log, audits, marks and the planned
    meals that pointed at it, so a restore puts back exactly what was there."""

    __tablename__ = "recipe_trash"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False, default="", server_default=text("''"))
    deleted_at: Mapped[str] = mapped_column(String, nullable=False, server_default=_NOW)
    deleted_by: Mapped[str] = mapped_column(String, nullable=False, default="me", server_default=text("'me'"))
    added_by: Mapped[str] = mapped_column(String, nullable=False, default="me", server_default=text("'me'"))
    payload: Mapped[str] = mapped_column(String, nullable=False)
    notion_page: Mapped[str] = mapped_column(String, nullable=False, default="", server_default=text("''"))
    restored_at: Mapped[Optional[str]] = mapped_column(String)


class RecipeAudit(Base):
    """A log, not a snapshot.

    One row per check. A recipe can be audited by the same provider more than
    once, so this is history — migration 004 dropped the single
    audited_at/audit_ok/audit_notes columns precisely to make that possible.
    """

    __tablename__ = "recipe_audits"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    recipe_id: Mapped[str] = mapped_column(String, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    audited_at: Mapped[str] = mapped_column(String, nullable=False, server_default=_NOW)
    ok: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[Optional[str]] = mapped_column(String)


class ShoppingItem(Base):
    """One line on the shared shopping list (migration 008). `source` is
    `plan` (built from the week; id `plan-` + a hash of `key`) or `manual`.
    `for_meals` and `lines` are JSON lists. A cleared plan line stays, with
    `cleared` set, so building again does not bring it back unchanged."""

    __tablename__ = "shopping_items"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source: Mapped[str] = mapped_column(String, nullable=False, default="manual", server_default=text("'manual'"))
    key: Mapped[str] = mapped_column(String, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    amount: Mapped[str] = mapped_column(String, nullable=False, default="", server_default=text("''"))
    # The column is `text`; named otherwise here so it cannot shadow sqlalchemy.text below.
    line_text: Mapped[str] = mapped_column("text", String, nullable=False, default="", server_default=text("''"))
    aisle: Mapped[str] = mapped_column(String, nullable=False, default="Other", server_default=text("'Other'"))
    for_meals: Mapped[str] = mapped_column(String, nullable=False, default="[]", server_default=text("'[]'"))
    lines: Mapped[str] = mapped_column(String, nullable=False, default="[]", server_default=text("'[]'"))
    checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    checked_by: Mapped[Optional[str]] = mapped_column(String)
    added_by: Mapped[str] = mapped_column(String, nullable=False, default="me", server_default=text("'me'"))
    cleared: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    created_at: Mapped[Optional[str]] = mapped_column(String, server_default=_NOW)
    updated_at: Mapped[Optional[str]] = mapped_column(String, server_default=_NOW)


class ShoppingAisle(Base):
    """The aisle a person moved an item to, remembered by item key."""

    __tablename__ = "shopping_aisles"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    aisle: Mapped[str] = mapped_column(String, nullable=False)


class ShoppingState(Base):
    """The week the list was built for and a fingerprint of what it needed. One row, id 1."""

    __tablename__ = "shopping_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    start_date: Mapped[str] = mapped_column(String, nullable=False)
    end_date: Mapped[str] = mapped_column(String, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String, nullable=False, default="", server_default=text("''"))
    built_at: Mapped[Optional[str]] = mapped_column(String, server_default=_NOW)


# ── Engine ───────────────────────────────────────────────────────────────────

# What the schema must contain before this app will serve a request. Not the
# full column list — enough to catch "pointed at the wrong file" and "migration
# 004 never ran", which are the two failures that would otherwise surface as a
# confusing error on someone's first click.
REQUIRED_TABLES = {
    "recipes",
    "recipe_equipment",
    "recipe_tools",
    "recipe_steps",
    "pantry",
    "cook_log",
    "recipe_audits",
    "recipe_marks",
    "recipe_trash",
    "shopping_items",
    "shopping_aisles",
    "shopping_state",
}


class SchemaError(RuntimeError):
    """The database is not the shape this app expects."""


def db_path() -> str:
    """Where the recipe box lives.

    `KITCHEN_DB_PATH` wins over `DB_PATH`, and that ordering is the whole point:
    **dining reads `DB_PATH` too.** Standalone that is harmless — two containers,
    two environments — but in the merged process one variable pointed both apps
    at the same file, and since dining and kitchen each define a table called
    `schema_migrations` with incompatible schemas, whichever migrated first won
    and the other failed on its first insert. Separate names make that
    impossible to configure by accident; `server/main.py` refuses to start if the
    two still resolve to the same file.

    `DB_PATH` is still honored so an existing single-app container keeps working
    with the environment it already has.
    """
    return os.environ.get("KITCHEN_DB_PATH") or os.environ.get("DB_PATH") or "./data/recipes.db"


def make_engine(path: Optional[str] = None):
    path = path or db_path()
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)

    engine = create_engine(
        "sqlite+pysqlite:///{}".format(path),
        # The scheduler thread and request threads share this engine.
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        # Both match server/db.js. foreign_keys is off by default in SQLite and
        # has to be set per connection, not once per database — without it the
        # ON DELETE CASCADE on the child tables silently does nothing.
        cursor.execute("PRAGMA journal_mode = WAL")
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    return engine


def verify_schema(engine) -> None:
    """Refuse to start against a database that isn't what we expect.

    Deliberately a check and not a migration: `scripts/migrate.js` owns the
    schema until the Express server is gone, and two runners against one file
    would be a way to lose data rather than a redundancy.
    """
    present = set(inspect(engine).get_table_names())
    missing = REQUIRED_TABLES - present
    if missing:
        raise SchemaError(
            "database at {} is missing tables: {}. Run the JavaScript migrations "
            "(npm run migrate) — this app does not migrate, by design.".format(
                engine.url.database, ", ".join(sorted(missing))
            )
        )


def make_session_factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def session_scope(factory: sessionmaker) -> Iterator[Session]:
    """One session per request, committed on success, rolled back on anything."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def create_all(engine) -> None:
    """For tests, which run against a fresh temporary file."""
    Base.metadata.create_all(engine)


__all__: List[str] = [
    "Base",
    "Recipe",
    "recipe_equipment",
    "recipe_tools",
    "recipe_steps",
    "PantryItem",
    "CookLogEntry",
    "RecipeAudit",
    "RecipeMark",
    "RecipeTrash",
    "ShoppingItem",
    "ShoppingAisle",
    "ShoppingState",
    "SchemaError",
    "make_engine",
    "make_session_factory",
    "session_scope",
    "verify_schema",
    "create_all",
    "db_path",
]
