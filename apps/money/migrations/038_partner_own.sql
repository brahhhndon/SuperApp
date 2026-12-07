-- The partner's own goals and Money trips (the owner, 2026-11-14: "Give her her own"). Each person has
-- their own list: `owner` is whose a goal or a trip added in Money is, `me` (his) or `partner` (hers),
-- and everything already here is his. A trip that comes from the Trip section (`source = 'trip'`) is
-- that section's, shared by both (a private one stays out of hers, migration 034); it keeps `me`.
ALTER TABLE goals ADD COLUMN owner TEXT NOT NULL DEFAULT 'me' CHECK (owner IN ('me', 'partner'));
CREATE INDEX goals_by_owner ON goals (owner, removed, sort);

-- A trip she adds may start the day one of his does, so the one-a-day rule is per person: the table is
-- made again with `owner` in its UNIQUE (SQLite cannot change a constraint in place). Nothing refers to it.
CREATE TABLE trips_new (
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL,
  start      TEXT NOT NULL,
  end        TEXT NOT NULL,
  source     TEXT NOT NULL DEFAULT 'you' CHECK (source IN ('trip', 'you')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  private    INTEGER NOT NULL DEFAULT 0,
  owner      TEXT NOT NULL DEFAULT 'me' CHECK (owner IN ('me', 'partner')),
  UNIQUE (source, owner, start)
);
INSERT INTO trips_new (id, name, start, end, source, created_at, private, owner)
  SELECT id, name, start, end, source, created_at, private, 'me' FROM trips;
DROP TABLE trips;
ALTER TABLE trips_new RENAME TO trips;

-- Who made each change to the shared sorting (review, Nov 13, §8.3): core/attribution.py's two
-- tables, in Money's own database as in Date Night's and the Recipe Box's. Kinds here: `rule` (a shop
-- rule), `name_rule`, `category`, and `purchase` (its category set by hand, or looked over).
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
