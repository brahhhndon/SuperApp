-- A question can stop being worth asking without anybody answering it.
--
-- Edit a bullet to say what changed and the question "what happened because of
-- it?" is answered by the record rather than by you. Delete the bullet and the
-- question is about nothing at all. Both left the question open, quoting text
-- that no longer exists, holding one of the five slots the screen shows —
-- forever, because nothing ever reconciled a written question against the
-- record it came from.
--
-- So `resolved`: closed because the gap went away. Distinct from `answered`,
-- which means you wrote something, and from `dismissed`, which means you
-- decided not to. They behave the same downstream today — only `dismissed`
-- suppresses a re-ask — but recording "you fixed this" as "you answered this"
-- would be writing down something untrue about how the record got better.
--
-- Rebuilt because the status is a CHECK and SQLite cannot widen one in place.
-- Same dance as talks in 003 and 005.

CREATE TABLE questions_new (
  id            INTEGER PRIMARY KEY,
  gap           TEXT NOT NULL,
  body          TEXT NOT NULL,
  role_id       INTEGER REFERENCES roles(id) ON DELETE CASCADE,
  achievement_id INTEGER,
  target_key    TEXT REFERENCES targets(key) ON DELETE CASCADE,
  status        TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'answered', 'dismissed', 'resolved')),
  severity      INTEGER NOT NULL DEFAULT 0,
  created_at    TEXT NOT NULL DEFAULT (datetime('now')),
  closed_at     TEXT NOT NULL DEFAULT ''
);

INSERT INTO questions_new
  (id, gap, body, role_id, achievement_id, target_key, status, severity, created_at, closed_at)
  SELECT id, gap, body, role_id, achievement_id, target_key, status, severity, created_at, closed_at
  FROM questions;

DROP TABLE questions;
ALTER TABLE questions_new RENAME TO questions;

CREATE INDEX questions_open ON questions (status, created_at DESC);

CREATE UNIQUE INDEX questions_one_per_gap
  ON questions (gap, IFNULL(role_id, -1), IFNULL(achievement_id, -1), IFNULL(target_key, ''))
  WHERE status = 'open';
