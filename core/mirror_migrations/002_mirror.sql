-- The rest of the mirror (phase 2.2; docs/ARCHITECTURE.md §2): a copy of every
-- Notion row the app reads, a change log the app can ask "what changed since
-- N?", the outbox and conflicts phase 2.3 fills, where each data source's
-- reconciliation got to, and the webhook's page hints waiting to be fetched.

-- One row per Notion page. `props_json` is the page's properties flattened
-- (core.notion.flatten); `base_json` is what Notion last said, which the
-- outbox compares against before a PATCH (2.3). `seq` is the change that last
-- touched the row, so a client holding seq N asks for rows with seq > N.
CREATE TABLE rows (
    page_id            TEXT    PRIMARY KEY,
    data_source        TEXT    NOT NULL,
    props_json         TEXT    NOT NULL DEFAULT '{}',
    notion_last_edited TEXT    NOT NULL DEFAULT '',
    base_json          TEXT    NOT NULL DEFAULT '{}',
    seq                INTEGER NOT NULL DEFAULT 0,
    in_trash           INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX rows_by_source ON rows (data_source);
CREATE INDEX rows_by_seq ON rows (seq);

-- Every upsert or trashing, in order. The sequence number is the clock the
-- app syncs by; nothing else is.
CREATE TABLE changes (
    seq      INTEGER PRIMARY KEY AUTOINCREMENT,
    page_id  TEXT    NOT NULL,
    op       TEXT    NOT NULL CHECK (op IN ('upsert', 'trash', 'restore')),
    source   TEXT    NOT NULL DEFAULT '' CHECK (source IN ('', 'sweep', 'poll', 'hook', 'app')),
    at       TEXT    NOT NULL
);

-- Phase 2.3 writes here; created now so the schema is the documented one.
CREATE TABLE outbox (
    id         TEXT    PRIMARY KEY,
    idem_key   TEXT    UNIQUE,
    page_id    TEXT    NOT NULL,
    patch_json TEXT    NOT NULL,
    base_seq   INTEGER NOT NULL DEFAULT 0,
    not_before TEXT    NOT NULL,
    attempts   INTEGER NOT NULL DEFAULT 0,
    status     TEXT    NOT NULL DEFAULT 'pending'
);

CREATE TABLE conflicts (
    id       TEXT    PRIMARY KEY,
    page_id  TEXT    NOT NULL,
    property TEXT    NOT NULL,
    ours     TEXT,
    theirs   TEXT,
    at       TEXT    NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0
);

-- Where each data source stands. `last_edited_cursor` is the newest
-- last_edited_time seen; the 5-minute poll asks Notion for rows edited on or
-- after it (less a minute, since Notion rounds to the minute). `swept_at` is the
-- last full read, which is also how rows deleted in Notion are noticed.
CREATE TABLE sync_cursors (
    data_source        TEXT PRIMARY KEY,
    label              TEXT NOT NULL DEFAULT '',
    last_edited_cursor TEXT NOT NULL DEFAULT '',
    swept_at           TEXT NOT NULL DEFAULT '',
    polled_at          TEXT NOT NULL DEFAULT '',
    error              TEXT NOT NULL DEFAULT ''
);

-- Page ids a webhook named, waiting to be fetched. The webhook does nothing
-- but write here; the worker reads the page and deletes the hint.
CREATE TABLE hints (
    page_id     TEXT    PRIMARY KEY,
    received_at TEXT    NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE ai_log (
    id            TEXT    PRIMARY KEY,
    feature       TEXT    NOT NULL,
    model         TEXT    NOT NULL DEFAULT '',
    prompt        TEXT    NOT NULL DEFAULT '',
    response      TEXT    NOT NULL DEFAULT '',
    tokens_in     INTEGER NOT NULL DEFAULT 0,
    tokens_out    INTEGER NOT NULL DEFAULT 0,
    cached_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms    INTEGER NOT NULL DEFAULT 0,
    outcome       TEXT    NOT NULL DEFAULT '',
    at            TEXT    NOT NULL
);
