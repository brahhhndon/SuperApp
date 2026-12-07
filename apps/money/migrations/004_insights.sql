-- Insights (2026-11-05: "1, 3, 4, 7, 8, 9 all sound good").
--
-- A category's target can roll over: what was left (or overspent) each month
-- since `rollover_since` carries into the next, so a quiet month leaves room
-- for a big one. Off until you turn it on, per category.
ALTER TABLE categories ADD COLUMN rollover INTEGER NOT NULL DEFAULT 0 CHECK (rollover IN (0, 1));
ALTER TABLE categories ADD COLUMN rollover_since TEXT;
-- What had carried when the target last changed: a new target counts from
-- then on and never rewrites the months the old one covered.
ALTER TABLE categories ADD COLUMN rollover_carry REAL NOT NULL DEFAULT 0;

-- Trips, kept here so a past trip keeps its cost after the Trip section moves
-- on to the next one. `source` says whether it was seen in the Trip section or
-- typed into Money. The charges themselves are found by date, never stored.
CREATE TABLE trips (
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL,
  start      TEXT NOT NULL,
  end        TEXT NOT NULL,
  source     TEXT NOT NULL DEFAULT 'you' CHECK (source IN ('trip', 'you')),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  UNIQUE (source, start)
);
