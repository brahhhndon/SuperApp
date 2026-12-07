"""Tests for `core/search_cache.py`."""

from __future__ import annotations

import time

import pytest

from core.search_cache import SearchCache, normalize


@pytest.fixture
def cache(tmp_path):
    return SearchCache(str(tmp_path / "search.db"))


class TestKeying:
    def test_case_and_spacing_fold_into_one_entry(self, cache):
        cache.put("searxng", "New Restaurant  Greenpoint", 6, [{"url": "a"}])
        assert cache.get("searxng", "new restaurant greenpoint", 6) == [{"url": "a"}]

    def test_different_questions_stay_different(self, cache):
        """No stemming or word reordering on purpose. "opened in greenpoint"
        and "greenpoint opening" are different questions to a search engine,
        and collapsing them would serve one query's answer to the other — a
        wrong hit is worse than a miss, which only costs a request."""
        cache.put("searxng", "opened in greenpoint", 6, [{"url": "a"}])
        assert cache.get("searxng", "greenpoint opening", 6) is None

    def test_the_backend_is_part_of_the_key(self, cache):
        """Switching backend must not keep serving the old one's answers —
        they return different results and different snippet quality."""
        cache.put("searxng", "same query", 6, [{"url": "from-searxng"}])
        assert cache.get("brave", "same query", 6) is None

    def test_the_limit_is_part_of_the_key(self, cache):
        cache.put("searxng", "q", 6, [{"url": "a"}])
        assert cache.get("searxng", "q", 20) is None

    def test_normalize_is_only_case_and_whitespace(self):
        assert normalize("  Two   Words ") == "two words"
        assert normalize("") == ""
        assert normalize(None) == ""


class TestExpiry:
    def test_a_fresh_entry_is_returned(self, cache):
        cache.put("searxng", "q", 6, [1, 2])
        assert cache.get("searxng", "q", 6) == [1, 2]

    def test_an_expired_entry_is_a_miss(self, tmp_path):
        cache = SearchCache(str(tmp_path / "s.db"), ttl_seconds=0)
        cache.put("searxng", "q", 6, [1])
        time.sleep(0.01)
        assert cache.get("searxng", "q", 6) is None

    def test_expiry_does_not_delete_on_read(self, tmp_path):
        """Reads stay read-only; pruning happens on write. A read that deleted
        rows would need a write lock on every lookup, which is the wrong trade
        for the common case."""
        path = str(tmp_path / "s.db")
        SearchCache(path, ttl_seconds=3600).put("searxng", "q", 6, [1])

        impatient = SearchCache(path, ttl_seconds=0)
        assert impatient.get("searxng", "q", 6) is None      # expired, so a miss
        assert impatient.stats()["rows"] == 1                # but still on disk

    def test_a_zero_ttl_disables_the_cache(self, tmp_path):
        """Pruning runs inside `put`, so with no TTL a write immediately drops
        its own row. That is a coherent way to turn the cache off rather than a
        quirk — nothing is ever served from it, and nothing accumulates."""
        cache = SearchCache(str(tmp_path / "s.db"), ttl_seconds=0)
        cache.put("searxng", "q", 6, [1])
        assert cache.get("searxng", "q", 6) is None
        assert cache.stats()["rows"] == 0


class TestEmptyResults:
    def test_an_empty_result_is_cached(self, cache):
        """A query that genuinely finds nothing will keep finding nothing.
        Re-asking it every night is exactly the waste this exists to stop, so
        [] is a real answer and is stored as one."""
        cache.put("searxng", "no such restaurant anywhere", 6, [])
        assert cache.get("searxng", "no such restaurant anywhere", 6) == []

    def test_an_empty_result_is_distinguishable_from_a_miss(self, cache):
        assert cache.get("searxng", "never asked", 6) is None
        cache.put("searxng", "never asked", 6, [])
        assert cache.get("searxng", "never asked", 6) == []


class TestThrough:
    def test_the_first_call_fetches_and_the_second_does_not(self, cache):
        calls = []

        def fetch():
            calls.append(1)
            return [{"url": "x"}]

        assert cache.through("searxng", "q", 6, fetch) == [{"url": "x"}]
        assert cache.through("searxng", "q", 6, fetch) == [{"url": "x"}]
        assert len(calls) == 1

    def test_a_failing_fetch_is_not_cached(self, cache):
        """A backend that failed is a transient condition. Freezing it would
        turn one bad minute into hours of silence, and the caller's own
        failover could never see the backend recover."""
        calls = []

        def failing():
            calls.append(1)
            raise RuntimeError("backend down")

        for _ in range(2):
            with pytest.raises(RuntimeError):
                cache.through("searxng", "q", 6, failing)
        assert len(calls) == 2
        assert cache.get("searxng", "q", 6) is None

    def test_objects_round_trip_through_serialize_hooks(self, cache):
        class Result:
            def __init__(self, url):
                self.url = url

            def __eq__(self, other):
                return self.url == other.url

        out = cache.through(
            "searxng", "q", 6,
            fetch=lambda: [Result("a")],
            serialize=lambda r: {"url": r.url},
            deserialize=lambda d: Result(d["url"]),
        )
        assert out == [Result("a")]
        again = cache.through(
            "searxng", "q", 6,
            fetch=lambda: (_ for _ in ()).throw(AssertionError("should not be called")),
            serialize=lambda r: {"url": r.url},
            deserialize=lambda d: Result(d["url"]),
        )
        assert again == [Result("a")]


class TestPruning:
    def test_the_row_cap_is_enforced_oldest_first(self, tmp_path):
        cache = SearchCache(str(tmp_path / "s.db"), max_rows=5)
        for i in range(12):
            cache.put("searxng", "query %d" % i, 6, [i])
            time.sleep(0.002)          # distinct stored_at, so "oldest" is defined
        assert cache.stats()["rows"] <= 5
        # The most recent survived; the first did not.
        assert cache.get("searxng", "query 11", 6) == [11]
        assert cache.get("searxng", "query 0", 6) is None

    def test_expired_rows_are_dropped_on_write(self, tmp_path):
        """The cap alone would keep stale answers as long as nothing newer
        arrives; expiry alone would let a burst of distinct queries grow the
        file without bound inside one window. Both, not either."""
        cache = SearchCache(str(tmp_path / "s.db"), ttl_seconds=0, max_rows=1000)
        for i in range(3):
            cache.put("searxng", "q%d" % i, 6, [i])
        assert cache.stats()["rows"] <= 1


class TestResilience:
    def test_an_unreadable_cache_is_a_miss_rather_than_an_error(self, tmp_path, monkeypatch):
        """It is an optimization. If it cannot be read the caller should
        search, not fail.

        The failure is injected at the connection rather than by corrupting the
        file. Writing garbage over the .db does not reliably corrupt anything —
        the database runs in WAL mode, so on a newer SQLite the row is still
        served from the -wal beside it and the test passed for the wrong reason
        on one Python and failed on another. What matters is the contract: a
        sqlite3.Error on read becomes a miss.
        """
        import sqlite3

        cache = SearchCache(str(tmp_path / "s.db"))
        cache.put("searxng", "q", 6, [1])
        assert cache.get("searxng", "q", 6) == [1]

        def broken():
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(cache, "_connect", broken)
        assert cache.get("searxng", "q", 6) is None

    def test_an_unwritable_cache_does_not_raise(self, tmp_path, monkeypatch):
        """The same contract on the write side: a search that succeeded must
        not fail because its result could not be stored."""
        import sqlite3

        cache = SearchCache(str(tmp_path / "s.db"))

        def broken():
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(cache, "_connect", broken)
        cache.put("searxng", "q", 6, [1])          # must not raise
        assert cache.stats()["rows"] == -1         # reported, not crashed

    def test_unserializable_results_do_not_raise(self, cache):
        cache.put("searxng", "q", 6, [object()])
        assert cache.get("searxng", "q", 6) is None

    def test_stats_report_what_happened(self, cache):
        cache.get("searxng", "cold", 6)
        cache.put("searxng", "warm", 6, [1])
        cache.get("searxng", "warm", 6)
        stats = cache.stats()
        assert stats["hits"] == 1 and stats["misses"] == 1
        assert stats["stores"] == 1
        assert stats["hit_rate"] == 0.5
