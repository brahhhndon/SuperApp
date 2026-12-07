-- Who added each recipe, and who last changed it (core/attribution.py; the
-- owner, 2026-11-11: "label those and in the future label any new entry as
-- coming from me or [the partner]"). A sidecar the Notion sync never rebuilds:
-- Notion does not have this fact, and it is backed up with the rest of this file.
-- Kept identical to core.attribution.DDL (a test compares them).

CREATE TABLE IF NOT EXISTS entry_attribution (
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
);

CREATE INDEX IF NOT EXISTS entry_attribution_by_page ON entry_attribution (page_id);

CREATE TABLE IF NOT EXISTS entry_edits (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,
    entry_id    TEXT NOT NULL,
    person      TEXT NOT NULL CHECK (person IN ('me', 'partner')),
    via         TEXT NOT NULL CHECK (via IN ('app', 'notion', 'import', 'backfill')),
    at          TEXT NOT NULL,
    notion_user TEXT NOT NULL DEFAULT '',
    UNIQUE (kind, entry_id, at, via, person)
);

CREATE INDEX IF NOT EXISTS entry_edits_by_entry ON entry_edits (kind, entry_id, at);

CREATE TABLE IF NOT EXISTS attribution_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

INSERT OR IGNORE INTO attribution_meta (key, value) VALUES ('started_at', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));

-- Every recipe and every planned meal already here is the owner's. (The pantry is a set of
-- items that are their own names, so it is attributed once at start-up, in Python:
-- kitchen.notion_sync.attribution_backfill.)
INSERT OR IGNORE INTO entry_attribution (kind, entry_id, added_at, last_at) SELECT 'recipe', CAST(id AS TEXT), COALESCE(created_at, ''), COALESCE(updated_at, '') FROM recipes;
INSERT OR IGNORE INTO entry_attribution (kind, entry_id, added_at, last_at) SELECT 'meal', CAST(id AS TEXT), COALESCE(created_at, ''), '' FROM planned_meals;
