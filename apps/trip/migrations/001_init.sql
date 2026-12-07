-- The trip as last read from Notion, and a record of every attempt to read it.
--
-- `pages` is a snapshot, replaced wholesale by each successful sync. Notion is
-- the canonical copy; nothing here is edited in place, so there is nothing to
-- merge and nothing to lose by replacing it.
--
-- `syncs` keeps failures too. A sync that failed and left yesterday's snapshot
-- on screen looks exactly like a sync that worked, unless something says so.

CREATE TABLE pages (
    source  TEXT NOT NULL CHECK (source IN ('itinerary', 'places')),
    id      TEXT NOT NULL,
    url     TEXT,
    edited  TEXT,
    props   TEXT NOT NULL,              -- JSON: {property name: flattened value}
    PRIMARY KEY (source, id)
);

CREATE TABLE syncs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    -- UTC with a Z, so nothing downstream has to guess the zone.
    started_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    finished_at         TEXT,
    ok                  INTEGER NOT NULL DEFAULT 0 CHECK (ok IN (0, 1)),
    error               TEXT,
    trip_name           TEXT,
    itinerary_rows      INTEGER,
    place_rows          INTEGER,
    missing_properties  TEXT,           -- JSON list of "Database.Property"
    requests            INTEGER
);
