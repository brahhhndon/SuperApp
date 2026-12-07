-- Research: what was looked up online, and what it found.
--
-- A finding is a *proposal*. Nothing here changes the trip — Notion is the
-- plan — and every finding carries the exact words it rests on and where they
-- came from, so it can be checked by reading rather than by trusting.
--
-- These cost model calls to remake, which is why this migration arrives with
-- the section's first nightly backup.

CREATE TABLE research_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL CHECK (kind IN ('hours', 'events')),
    state        TEXT NOT NULL DEFAULT 'running'
                 CHECK (state IN ('running', 'done', 'failed', 'interrupted')),
    started_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    finished_at  TEXT,
    total        INTEGER NOT NULL DEFAULT 0,
    done         INTEGER NOT NULL DEFAULT 0,
    error        TEXT,
    summary      TEXT
);

CREATE TABLE findings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        INTEGER REFERENCES research_runs(id) ON DELETE SET NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('hours', 'event')),
    -- For hours: the Places page id. For an event: a key made from its name
    -- and date, so a later run replaces rather than duplicates it.
    subject       TEXT NOT NULL,
    name          TEXT NOT NULL,
    status        TEXT NOT NULL,
    found         TEXT,               -- hours in the plan's notation, or the event's when
    quote         TEXT,               -- the source's own words, verified present
    source_url    TEXT,
    source_title  TEXT,
    as_of         TEXT,
    provider      TEXT,
    detail        TEXT,               -- JSON: whatever the kind needs beyond the above
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX findings_subject ON findings (kind, subject, created_at);
