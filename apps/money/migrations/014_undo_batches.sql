-- One Undo for a batch of changes (the owner's backlog, 2026-11-07: 237 need
-- him and 2,745 are new). Each row is one batch: the nightly accept of
-- Claude's guesses left alone for 14 days, or an action on a selection in
-- Activity (a category, not recurring, private). `rows` holds, as JSON, what
-- each purchase or recurring payment was before, so Undo puts back exactly
-- that; it stays on the server, since a private purchase's earlier fields
-- can name its shop. `stamp` is the looked_at the nightly accept wrote, so
-- its Undo leaves a purchase you have looked at since alone.
--
-- Numbered 014: 013 is taken by another branch (money-alert-actions), and
-- the migrator applies any file not yet recorded, in name order.
CREATE TABLE undo_batches (
  id        INTEGER PRIMARY KEY,
  kind      TEXT NOT NULL CHECK (kind IN ('auto_accept', 'category', 'not_recurring', 'private')),
  made_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  stamp     TEXT,
  rows      TEXT NOT NULL DEFAULT '[]',
  count     INTEGER NOT NULL DEFAULT 0,
  undone_at TEXT
);
CREATE INDEX undo_batches_by_kind ON undo_batches (kind, made_at);
