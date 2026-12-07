-- Split a purchase (roadmap X6; Copilot's and Lunch Money's splits): one
-- purchase as lines, each with its own category, an optional note and its
-- own "Shared with the partner". The purchase itself is left exactly as it was,
-- its category too, so taking the split away (or its Undo) gives back the
-- purchase as it stood. While it has lines, every category total reads the
-- lines in its place (splits.LINES); Activity still lists it once.
--
-- `amount` keeps Plaid's sign, as transactions.amount does, and the lines
-- add up to the purchase's amount to the cent (splits.set_lines checks it;
-- splits.fit keeps it so when the bank changes the amount). `line` counts
-- from 1 in the order the sheet shows them; 0 in splits.LINES means a
-- purchase that isn't split.
--
-- Numbered 019: 018 may be taken by a parallel branch (money-rename-shops),
-- and the migrator applies any file not yet recorded, in name order, so a
-- gap is fine.
CREATE TABLE splits (
  transaction_id TEXT NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
  line           INTEGER NOT NULL CHECK (line >= 1),
  amount         REAL NOT NULL,
  category       TEXT REFERENCES categories(id) ON UPDATE CASCADE ON DELETE SET NULL,
  note           TEXT NOT NULL DEFAULT '',
  shared         INTEGER NOT NULL DEFAULT 0 CHECK (shared IN (0, 1)),
  PRIMARY KEY (transaction_id, line)
);
CREATE INDEX splits_by_category ON splits (category);

-- A split's Undo is kept like a selection's (migration 014): what the lines
-- were before, on the server, since a private purchase's line notes are
-- never sent to the screen. Widening the CHECK means rebuilding the table
-- (core/migrate.py applies this with foreign keys off; nothing references it).
CREATE TABLE undo_batches_new (
  id        INTEGER PRIMARY KEY,
  kind      TEXT NOT NULL CHECK (kind IN ('auto_accept', 'category', 'not_recurring', 'private', 'split')),
  made_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  stamp     TEXT,
  rows      TEXT NOT NULL DEFAULT '[]',
  count     INTEGER NOT NULL DEFAULT 0,
  undone_at TEXT
);
INSERT INTO undo_batches_new (id, kind, made_at, stamp, rows, count, undone_at)
  SELECT id, kind, made_at, stamp, rows, count, undone_at FROM undo_batches;
DROP TABLE undo_batches;
ALTER TABLE undo_batches_new RENAME TO undo_batches;
CREATE INDEX undo_batches_by_kind ON undo_batches (kind, made_at);
