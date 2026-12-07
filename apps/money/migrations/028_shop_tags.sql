-- Tags on every purchase from a shop, later ones too (2026-11-09: "If I tag
-- a shop, I want future purchases tagged the same").
--
-- One row a shop and a tag. The shop is the one it counts as when the rule is
-- made (store.shop_key), so a shop merged into it takes the tag too; a
-- purchase gets the shop's tags once, as it first arrives (store.upsert), and
-- a posted charge carries its pending charge's tags instead, so a tag you
-- took off one purchase never comes back on a later sync.
CREATE TABLE shop_tags (
  id           INTEGER PRIMARY KEY,
  merchant_key TEXT NOT NULL,
  tag_id       INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  UNIQUE (merchant_key, tag_id)
);

-- Their Undo, kept like the others (migration 014): a shop tagged (the
-- purchases tagged now, and the rule made) and a shop's tag rule stopped.
-- Rebuilt to widen the CHECK, as 019, 020 and 027 did.
CREATE TABLE undo_batches_new (
  id        INTEGER PRIMARY KEY,
  kind      TEXT NOT NULL CHECK (kind IN ('auto_accept', 'category', 'not_recurring', 'private', 'split',
                                          'tag', 'untag', 'rule', 'unprivate', 'private_shop',
                                          'shop_tag', 'shop_tag_stop')),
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
