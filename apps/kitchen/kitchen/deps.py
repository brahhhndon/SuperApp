"""Request-scoped dependencies.

The engine and session factory are built once at import and rebound by
`configure` — tests point them at a temporary file, the app points them at
`DB_PATH`. Building per request would reopen the database on every call.
"""

from __future__ import annotations

from typing import Generator, Optional

from sqlalchemy.orm import Session

from kitchen import db as _db

_engine = None
_factory = None


def configure(path: Optional[str] = None):
    """Bind to a database. Returns the engine, so tests can create tables."""
    global _engine, _factory
    _engine = _db.make_engine(path)
    _factory = _db.make_session_factory(_engine)
    return _engine


def ensure_configured():
    """Bind to DB_PATH only if nothing is bound yet.

    Startup must not clobber an existing binding: a test points this at a
    temporary file *before* creating the app, and a `configure()` in the
    lifespan would silently swap it back to the real database.
    """
    if _engine is None:
        configure()
    return _engine


def engine():
    return ensure_configured()


def get_session() -> Generator[Session]:
    """One session per request: committed on success, rolled back on anything.

    A handler that raises after a partial write must not leave half a recipe
    behind — the Express version wrapped each multi-statement write in
    `db.transaction(...)` for the same reason.

    Every route takes it as `Depends(get_session, scope="function")`, so the
    commit runs before the response is sent: with the default scope it ran
    after, and a commit that failed was rolled back under a phone already told
    the write had landed (review, Nov 15 2026).
    """
    if _factory is None:
        configure()
    session = _factory()  # ty: ignore[not-callable] — configure() has just set it
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
