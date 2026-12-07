-- What a sync changed, and the calendar the trip is written into.

-- JSON: per source, how many rows were added, changed and removed, and the
-- names of a few changed stops. "Refreshed" means little without "and this
-- is what was different".
ALTER TABLE syncs ADD COLUMN changes TEXT;

-- Small switches the screen sets: whether the calendar is on, and how the
-- last calendar run went.
CREATE TABLE settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- Every calendar event this app created, so it can update and remove exactly
-- those and nothing else in the calendar. `digest` is a hash of what was
-- written, so an unchanged stop costs no request.
CREATE TABLE calendar_events (
    key         TEXT PRIMARY KEY,          -- 'stop:<page id>' or 'deadline:<page id>:<date>'
    event_id    TEXT NOT NULL,
    digest      TEXT NOT NULL,
    summary     TEXT,
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
