"""core/mirror_jobs.py: a poll or sweep with a failing source is a failed run
(review Nov 15, core F6), and the sources that worked are still kept."""

from __future__ import annotations

import pytest

from core import mirror_jobs
from core.notion import NotionError


class FakeClient:
    def close(self):
        pass


def test_a_failing_source_fails_the_run_and_the_others_are_kept(monkeypatch):
    kept, noted = [], []
    monkeypatch.setattr(mirror_jobs, "Client", FakeClient)
    monkeypatch.setattr(mirror_jobs.mirror_sources, "resolve", lambda client: [
        {"label": "Restaurants", "data_source": "a"}, {"label": "Recipes", "data_source": "b"}])

    def poll(client, data_source, label):
        if data_source == "b":
            raise NotionError("unshared from the integration")
        kept.append(data_source)
        return {"changed": 1}

    monkeypatch.setattr(mirror_jobs.mirror, "poll", poll)
    monkeypatch.setattr(mirror_jobs.mirror, "note_error", lambda source, error: noted.append(source))
    with pytest.raises(mirror_jobs.MirrorJobError, match="1 of 2 sources failed: Recipes"):
        mirror_jobs.run_poll_job()
    assert kept == ["a"] and noted == ["b"]


def test_every_source_read_is_a_clean_run(monkeypatch):
    monkeypatch.setattr(mirror_jobs, "Client", FakeClient)
    monkeypatch.setattr(mirror_jobs.mirror_sources, "resolve", lambda client: [{"label": "R", "data_source": "a"}])
    monkeypatch.setattr(mirror_jobs.mirror, "poll", lambda client, ds, label: {"changed": 0})
    assert mirror_jobs.run_poll_job() == {"sources": [{"label": "R", "changed": 0}]}


def test_history_older_than_ninety_days_is_pruned_and_the_cursor_kept(tmp_path, monkeypatch):
    """review Nov 15 F2: changes, outbox and conflicts were never pruned."""
    from core import mirror

    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    old, new = "2026-01-01T00:00:00.000Z", mirror.iso(mirror.now())
    conn = mirror.connect()
    try:
        for at in (old, old, new):
            conn.execute("INSERT INTO changes (page_id, op, source, at) VALUES ('p', 'upsert', 'poll', ?)", (at,))
        conn.execute("INSERT INTO changes (page_id, op, source, at) VALUES ('q', 'upsert', 'poll', ?)", (old,))
        for oid, status, at in (("o1", "pushed", old), ("o2", "pending", old), ("o3", "pushed", new)):
            conn.execute("INSERT INTO outbox (id, page_id, patch_json, not_before, status, created_at) "
                         "VALUES (?, 'p', '{}', ?, ?, ?)", (oid, at, status, at))
        for cid, resolved in (("c1", 1), ("c2", 0)):
            conn.execute("INSERT INTO conflicts (id, page_id, property, at, resolved) VALUES (?, 'p', 'x', ?, ?)",
                         (cid, old, resolved))
        conn.commit()
        newest = conn.execute("SELECT MAX(seq) FROM changes").fetchone()[0]
    finally:
        conn.close()
    assert mirror_jobs.prune_history() == {"changes": 2, "outbox": 1, "conflicts": 1}
    conn = mirror.connect()
    try:
        assert conn.execute("SELECT MAX(seq) FROM changes").fetchone()[0] == newest     # the newest, though old
        assert sorted(r[0] for r in conn.execute("SELECT id FROM outbox")) == ["o2", "o3"]
        assert [r[0] for r in conn.execute("SELECT id FROM conflicts")] == ["c2"]
    finally:
        conn.close()
