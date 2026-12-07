-- Work expenses (2026-11-12: "often my charges are related to work trips that I
-- can expense ... I would like the ability to flag charges as being work
-- expenses: they should still show as coming from my account, but should be
-- calculated differently").
--
-- A purchase stays on the account it went on (PAYER and Who paid are not touched);
-- `work` only says it is the employer's money to get back, so Spending's own
-- totals, targets and usual months leave it out unless asked (views.WORK_OK),
-- and Work expenses shows what is owed. Nothing is flagged by migrating.

-- A trip he travels on for work. `source` says how Money learned of it: typed
-- (manual), found in his calendar and confirmed (calendar), or suggested from
-- the charges and confirmed (suggested). Status follows the trip: open (still
-- collecting receipts), submitted (sent to be reimbursed), reimbursed (paid back,
-- for `reimbursed_amount`, which may differ from the total).
CREATE TABLE work_trips (
  id                INTEGER PRIMARY KEY,
  name              TEXT NOT NULL,
  start             TEXT NOT NULL,
  "end"             TEXT NOT NULL,
  city              TEXT NOT NULL DEFAULT '',
  country           TEXT NOT NULL DEFAULT '',
  lat               REAL,
  lon               REAL,
  source            TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'calendar', 'suggested')),
  event_ids         TEXT NOT NULL DEFAULT '[]',
  notes             TEXT NOT NULL DEFAULT '',
  status            TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'submitted', 'reimbursed')),
  submitted_at      TEXT,
  reimbursed_at     TEXT,
  reimbursed_amount REAL,
  created_by        TEXT NOT NULL DEFAULT 'me',
  created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  removed           INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0, 1))
);
CREATE INDEX work_trips_by_start ON work_trips (start);

ALTER TABLE transactions ADD COLUMN work INTEGER NOT NULL DEFAULT 0 CHECK (work IN (0, 1));
-- Flagged but not yet on a trip: work_trip_id is NULL.
ALTER TABLE transactions ADD COLUMN work_trip_id INTEGER REFERENCES work_trips(id) ON DELETE SET NULL;
CREATE INDEX transactions_by_work ON transactions (work, work_trip_id) WHERE work = 1;

-- "Always work": a shop (an airline, a hotel chain) whose new purchases are
-- flagged as they arrive. The rule only decides the flag; past purchases are
-- offered with a preview and move only when ticked.
CREATE TABLE work_rules (
  merchant_key TEXT PRIMARY KEY,
  label        TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- Undo for every change to the flag, a rule or a trip's status: its own log, so
-- it never has to rebuild the shared undo table's list of kinds.
CREATE TABLE work_batches (
  id        INTEGER PRIMARY KEY,
  kind      TEXT NOT NULL,
  made_at   TEXT NOT NULL,
  rows      TEXT NOT NULL DEFAULT '[]',
  count     INTEGER NOT NULL DEFAULT 0,
  undone_at TEXT
);
