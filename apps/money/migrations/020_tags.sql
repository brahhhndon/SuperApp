-- Tags (roadmap X7; Lunch Money's, Copilot's and Actual's): free-form words
-- on a purchase ("trip", "reimbursable", "gift", "tax-deductible", "work"),
-- several a purchase, added and taken off from its sheet or a selection,
-- filtered and added up in Activity, renamed and removed in Settings.
--
-- A tag is one row, matched without regard to case ("Trip" is "trip"), so
-- renaming it renames it everywhere. They are the owner's words: shown in the
-- app, a private purchase's too, but never sent to Claude (agent.py reads
-- no tag) and left out of a private purchase's export row, as its note is.
CREATE TABLE tags (
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(name) BETWEEN 1 AND 40),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE transaction_tags (
  transaction_id TEXT NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
  tag_id         INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (transaction_id, tag_id)
);
CREATE INDEX transaction_tags_by_tag ON transaction_tags (tag_id);

-- A tag put on or taken off a selection has one Undo, kept like the others
-- (migration 014): which purchases it changed. Rebuilt to widen the CHECK,
-- as 019 did (core/migrate.py applies this with foreign keys off).
CREATE TABLE undo_batches_new (
  id        INTEGER PRIMARY KEY,
  kind      TEXT NOT NULL CHECK (kind IN ('auto_accept', 'category', 'not_recurring', 'private', 'split',
                                          'tag', 'untag')),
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
