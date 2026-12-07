-- Acting on a shop and on many purchases at once (2026-11-09: "Let's add
-- the functionality [to un-private a shop] … if I want to search for
-- everything from a vendor and create a rule or rename or tag").
--
-- Three more kinds of Undo, kept like the others (migration 014): what each
-- change found, held on the server and never sent to the screen, since a
-- private shop's rule or purchases can name it.
--
--   * 'rule': a shop's rule or a "names containing" rule made, changed or
--     stopped, and the purchases it moved;
--   * 'unprivate': a shop no longer kept private (its place on the private
--     list, its private rule) and the purchases made ordinary with it;
--   * 'private_shop': a shop put on the private list, and the purchases it
--     made private.
--
-- Rebuilt to widen the CHECK, as 019 and 020 did (core/migrate.py applies
-- this with foreign keys off).
CREATE TABLE undo_batches_new (
  id        INTEGER PRIMARY KEY,
  kind      TEXT NOT NULL CHECK (kind IN ('auto_accept', 'category', 'not_recurring', 'private', 'split',
                                          'tag', 'untag', 'rule', 'unprivate', 'private_shop')),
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
