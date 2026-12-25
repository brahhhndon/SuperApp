-- Two things that made the record point at the wrong line, or lose one.
--
-- 1. An achievement's id is never given out twice. `document_achievements`,
--    `import_claims` and `questions` keep a bare achievement id on purpose (they
--    outlive the row), and SQLite hands the highest deleted id to the next row:
--    a saved résumé then printed the old sentence under a new employer.
--    AUTOINCREMENT needs a rebuild; the counter starts above every id any of
--    those tables has ever named. Same dance as 003, 005 and 009.
--
-- 2. `notion_tombstones` remembers more about a delete. `trashed_at` is when the
--    page went to Notion's trash: a page seen after that was restored by a person,
--    and comes back instead of being trashed again. `with_role` is the role whose
--    deletion took the achievement along: if its page turns out to name another
--    role, it had been moved in Notion and is kept.

CREATE TABLE achievements_new (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  role_id       INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  body          TEXT NOT NULL,
  confidence    TEXT NOT NULL DEFAULT 'documented'
                CHECK (confidence IN ('documented', 'remembered', 'estimated')),
  sensitivity   TEXT NOT NULL DEFAULT 'public'
                CHECK (sensitivity IN ('public', 'internal')),
  as_of         TEXT NOT NULL DEFAULT ''
                CHECK (as_of = ''
                       OR (as_of GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(as_of, 6, 2) AS INTEGER) BETWEEN 1 AND 12
                           AND CAST(substr(as_of, 9, 2) AS INTEGER) BETWEEN 1 AND 31)),
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
  sort          INTEGER NOT NULL DEFAULT 0,
  origin        TEXT NOT NULL DEFAULT 'imported'
);

INSERT INTO achievements_new (id, role_id, body, confidence, sensitivity, as_of, archived, sort, origin)
  SELECT id, role_id, body, confidence, sensitivity, as_of, archived, sort, origin FROM achievements;

DROP TABLE achievements;
ALTER TABLE achievements_new RENAME TO achievements;
CREATE INDEX achievements_by_role ON achievements (role_id, sort);

DELETE FROM sqlite_sequence WHERE name IN ('achievements', 'achievements_new');
INSERT INTO sqlite_sequence (name, seq)
  SELECT 'achievements', COALESCE(MAX(id), 0) FROM (
    SELECT id FROM achievements
    UNION ALL SELECT achievement_id FROM document_achievements
    UNION ALL SELECT matched_id FROM import_claims
    UNION ALL SELECT achievement_id FROM questions
    UNION ALL SELECT app_id FROM notion_seen WHERE table_name = 'achievements'
    UNION ALL SELECT app_id FROM notion_tombstones WHERE table_name = 'achievements'
  );

ALTER TABLE notion_tombstones ADD COLUMN trashed_at TEXT NOT NULL DEFAULT '';
ALTER TABLE notion_tombstones ADD COLUMN with_role INTEGER;

-- Deletes from before this whose write is no longer waiting have reached Notion.
UPDATE notion_tombstones SET trashed_at = deleted_at
  WHERE NOT EXISTS (SELECT 1 FROM notion_pending p
                    WHERE p.table_name = notion_tombstones.table_name AND p.row_id = notion_tombstones.app_id)
    AND NOT (table_name = 'achievements'
             AND EXISTS (SELECT 1 FROM notion_pending p WHERE p.table_name = 'roles'));
