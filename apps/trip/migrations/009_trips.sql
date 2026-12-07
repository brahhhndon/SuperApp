-- Trips: the foundation for more than one (2026-11-11).
--
-- The section was built around one trip and read "the snapshot". Notion's
-- Travel Plans database holds more than that, so each row the section keeps now
-- says which trip it belongs to, and a sync of one trip can only replace that
-- trip's rows. Additive: nothing is dropped, renamed or rewritten, and every
-- existing row becomes Mexico City's, which is what every one of them is.
--
-- `trips.id` is the Notion page id of the trip's row in Travel Plans. Mexico
-- City's is seeded here (the same id as apps/trip/scope.py, which a test holds
-- to this file); its databases come from .env until discovery reads them from
-- Notion, so `itinerary_ds` and `places_ds` are empty for it.
--
-- The `trip_id` columns DEFAULT to Mexico City's id: the only trip there is
-- until a second is discovered, and a row written without one (a test, an old
-- code path) is that trip's, exactly as it was before this column existed.
-- Everything that writes a row says its trip out loud (sync.py, edits.py,
-- research.py, calendar_sync.py).

CREATE TABLE trips (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    start_date     TEXT,
    end_date       TEXT,
    kind           TEXT NOT NULL DEFAULT 'planned' CHECK (kind IN ('idea', 'planned')),
    where_         TEXT,
    timezone       TEXT,
    currency       TEXT,
    home_lat       REAL,
    home_lon       REAL,
    home_label     TEXT,
    itinerary_ds   TEXT,
    places_ds      TEXT,
    modules        TEXT,                       -- JSON: which guide databases the trip has
    url            TEXT,
    row_edited     TEXT,                       -- Notion's last_edited_time for the row
    setup          TEXT,                       -- JSON: where creating the trip's databases got to
    discovered_at  TEXT,
    last_synced_at TEXT,
    frozen_at      TEXT,
    hidden_at      TEXT
);

INSERT INTO trips (id, name, kind, discovered_at)
VALUES ('86ed4247-bf7f-4050-a691-ba494af2616c', 'Mexico City', 'planned', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));

ALTER TABLE pages           ADD COLUMN trip_id TEXT NOT NULL DEFAULT '86ed4247-bf7f-4050-a691-ba494af2616c';
ALTER TABLE syncs           ADD COLUMN trip_id TEXT NOT NULL DEFAULT '86ed4247-bf7f-4050-a691-ba494af2616c';
ALTER TABLE research_runs   ADD COLUMN trip_id TEXT NOT NULL DEFAULT '86ed4247-bf7f-4050-a691-ba494af2616c';
ALTER TABLE findings        ADD COLUMN trip_id TEXT NOT NULL DEFAULT '86ed4247-bf7f-4050-a691-ba494af2616c';
ALTER TABLE calendar_events ADD COLUMN trip_id TEXT NOT NULL DEFAULT '86ed4247-bf7f-4050-a691-ba494af2616c';

-- `pages` keeps its (source, id) key: Notion page ids are unique across trips,
-- so a second trip's rows can never collide with the first's. The index is for
-- scoping a read or a delete to one trip, and ends in `id` so a read of one
-- trip's one source comes back in the same order the (source, id) key gave it
-- (the map's order is the order of its places).
CREATE INDEX pages_trip ON pages (trip_id, source, id);
CREATE INDEX syncs_trip ON syncs (trip_id, id);
CREATE INDEX findings_trip ON findings (trip_id, kind);
