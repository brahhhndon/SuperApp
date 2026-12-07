"""A cache for web-search results, shared across features.

`apps/dining` is the only caller today, and the reason this sits in `core/`
rather than beside it is Phase 4: all three sections share one process now, so a
cache here is one cache. It was three before, and would have been three again.

**What it buys.** dining's discovery pipeline researches each candidate with a
handful of queries per row, and re-checks stale rows on later runs. The same
question — "when did <restaurant> open", "<restaurant> <neighborhood>" — is
therefore asked repeatedly across runs, and the answer changes on the timescale
of a restaurant opening rather than of a cron schedule. Every repeat previously
spent a slot from the hourly budget and, on a metered backend, real money.

**SQLite rather than a dict**, because the value is mostly across restarts: the
discovery job runs nightly, so an in-memory cache would be cold every single
time it mattered.

**Only successes are stored, and an empty result is a success.** A query that
genuinely finds nothing is worth remembering — it is a query that will keep
finding nothing, and re-asking it nightly is the exact waste this exists to
stop. A backend that *failed* is not cached: that is a transient condition, and
freezing it would turn one bad minute into hours of silence.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from typing import Any, Callable, List, Optional

log = logging.getLogger("core.search_cache")

DEFAULT_TTL_SECONDS = 72 * 3600      # three days
DEFAULT_MAX_ROWS = 5000

_WHITESPACE = re.compile(r"\s+")


def normalize(query: str) -> str:
    """Fold the spellings of one question into a single key.

    Case and spacing only. Deliberately not stemming, stripping stop-words or
    reordering: "opened in greenpoint" and "greenpoint opening" are different
    questions to a search engine, and collapsing them would serve one query's
    answer to the other — a wrong hit is worse than a miss, because a miss
    merely costs a request.
    """
    return _WHITESPACE.sub(" ", (query or "").strip().lower())


class SearchCache:
    """Keyed on backend + normalized query + limit.

    The backend is part of the key on purpose. SearXNG, Brave and Tavily return
    different results and different snippet quality for the same words, and a
    switch of backend should not silently keep serving the old one's answers.
    """

    def __init__(
        self,
        path: str,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        max_rows: int = DEFAULT_MAX_ROWS,
    ) -> None:
        self.path = path
        self.ttl_seconds = ttl_seconds
        self.max_rows = max_rows
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.stores = 0
        directory = os.path.dirname(os.path.abspath(path))
        if directory:
            os.makedirs(directory, exist_ok=True)
        self._init_schema()

    # ── storage ──────────────────────────────────────────────────────────────

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def _init_schema(self) -> None:
        with self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS search_cache ("
                "  key TEXT PRIMARY KEY,"
                "  backend TEXT NOT NULL,"
                "  query TEXT NOT NULL,"
                "  stored_at REAL NOT NULL,"
                "  payload TEXT NOT NULL"
                ")"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS search_cache_stored_at "
                "ON search_cache (stored_at)"
            )

    @staticmethod
    def key_for(backend: str, query: str, limit: int) -> str:
        raw = "{}\x00{}\x00{}".format(backend, normalize(query), limit)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    # ── the two operations ───────────────────────────────────────────────────

    def get(self, backend: str, query: str, limit: int) -> Optional[List[Any]]:
        """The stored answer, or None for a miss or an expired entry."""
        key = self.key_for(backend, query, limit)
        with self._lock:
            try:
                with self._connect() as connection:
                    row = connection.execute(
                        "SELECT stored_at, payload FROM search_cache WHERE key = ?", (key,)
                    ).fetchone()
            except sqlite3.Error as exc:
                # A cache is an optimization. If it cannot be read the caller
                # should search, not fail.
                log.warning("search cache read failed: %s", exc)
                return None

            if row is None:
                self.misses += 1
                return None
            stored_at, payload = row
            if time.time() - stored_at > self.ttl_seconds:
                self.misses += 1
                return None
            self.hits += 1
            try:
                return json.loads(payload)
            except ValueError:
                self.misses += 1
                self.hits -= 1
                return None

    def put(self, backend: str, query: str, limit: int, results: List[Any]) -> None:
        key = self.key_for(backend, query, limit)
        with self._lock:
            try:
                with self._connect() as connection:
                    connection.execute(
                        "INSERT OR REPLACE INTO search_cache "
                        "(key, backend, query, stored_at, payload) VALUES (?, ?, ?, ?, ?)",
                        (key, backend, normalize(query), time.time(), json.dumps(results)),
                    )
                    self._prune(connection)
                self.stores += 1
            except (sqlite3.Error, TypeError, ValueError) as exc:
                log.warning("search cache write failed: %s", exc)

    def _prune(self, connection: sqlite3.Connection) -> None:
        """Drop expired rows, then the oldest beyond the cap.

        Both, not either: expiry alone lets a burst of distinct queries grow the
        file without bound inside one TTL window, and the cap alone keeps stale
        answers around as long as nothing newer arrives.
        """
        connection.execute(
            "DELETE FROM search_cache WHERE stored_at < ?", (time.time() - self.ttl_seconds,)
        )
        (count,) = connection.execute("SELECT COUNT(*) FROM search_cache").fetchone()
        if count > self.max_rows:
            connection.execute(
                "DELETE FROM search_cache WHERE key IN ("
                "  SELECT key FROM search_cache ORDER BY stored_at ASC LIMIT ?"
                ")",
                (count - self.max_rows,),
            )

    # ── the wrapper callers actually use ─────────────────────────────────────

    def through(
        self,
        backend: str,
        query: str,
        limit: int,
        fetch: Callable[[], List[Any]],
        serialize: Callable[[Any], Any] = lambda item: item,
        deserialize: Callable[[Any], Any] = lambda item: item,
    ) -> List[Any]:
        """Return a cached answer, or call `fetch` and store what it returns.

        An exception from `fetch` propagates and is not stored — a failing
        backend is a transient condition, and caching it would turn one bad
        minute into hours of silence. The caller's own failover then does its
        job as though the cache were not here.
        """
        cached = self.get(backend, query, limit)
        if cached is not None:
            return [deserialize(item) for item in cached]
        results = fetch()
        self.put(backend, query, limit, [serialize(item) for item in results])
        return results

    def stats(self) -> dict:
        total = self.hits + self.misses
        with self._lock:
            try:
                with self._connect() as connection:
                    (rows,) = connection.execute("SELECT COUNT(*) FROM search_cache").fetchone()
            except sqlite3.Error:
                rows = -1
        return {
            "path": self.path,
            "rows": rows,
            "hits": self.hits,
            "misses": self.misses,
            "stores": self.stores,
            "hit_rate": round(self.hits / total, 3) if total else None,
            "ttl_seconds": self.ttl_seconds,
        }
