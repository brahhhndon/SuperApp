"""SQLAlchemy engine and session.

One SQLite file, one process, one user. The only concurrency is the APScheduler
sync job running alongside a request, which is why WAL is on.
"""

import os
from typing import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def _ensure_parent_dir(db_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)


_ensure_parent_dir(settings.db_path)

engine = create_engine(
    settings.database_url,
    # The scheduler thread and the request thread share this engine.
    connect_args={"check_same_thread": False},
    future=True,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record):
    cursor = dbapi_connection.cursor()
    # WAL lets the sync job write while a request reads.
    cursor.execute("PRAGMA journal_mode=WAL")
    # Without this, a restaurant_id pointing at a deleted restaurant would be
    # allowed to linger in planned_nights and scans.
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(SessionLocal, "before_flush")
def _keep_restaurant_ids_apart(session, context, instances):
    # A new restaurant never takes a deleted one's App id (services/removals.py).
    from app.services import removals

    removals.keep_ids_apart(session, context, instances)


@event.listens_for(SessionLocal, "before_flush")
def _keep_ended_surprises(session, _context, _instances):
    # Whatever route or sync ends a surprise, its evening stays hidden (services/surprises.py).
    from app.services import surprises

    surprises.keep_ended(session)


def get_db() -> Generator[Session]:
    """FastAPI dependency."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_all() -> None:
    # Imported for the side effect of registering the mappers.
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
