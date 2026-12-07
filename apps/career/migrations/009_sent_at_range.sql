-- The one date in this schema that was never range-checked.
--
-- 001 set the rule: every date column checks its RANGE, not only its shape,
-- because a GLOB of digits accepts 2021-13, which sorts between December and
-- the following January and is never noticed again. `documents.sent_at` was
-- written before anything could set it and got a bare TEXT DEFAULT ''.
--
-- It is about to start taking input for the first time — the generated list
-- now has a "mark as sent" control — so the guard goes on before the data
-- does, rather than after somebody types a date that reads fine and sorts
-- wrong. A full date rather than a month: you know the day you sent an
-- application, and "which of these went out before the phone screen" is the
-- question this column exists to answer.
--
-- Rebuilt rather than ALTERed because SQLite cannot add a CHECK in place. The
-- same dance as 003 and 005.

CREATE TABLE documents_new (
  id            INTEGER PRIMARY KEY,
  kind          TEXT NOT NULL DEFAULT 'resume'
                CHECK (kind IN ('resume', 'cover_letter')),
  target_key    TEXT REFERENCES targets(key) ON DELETE SET NULL,
  company       TEXT NOT NULL DEFAULT '',
  role_title    TEXT NOT NULL DEFAULT '',
  job_text      TEXT NOT NULL DEFAULT '',
  content       TEXT NOT NULL,
  provider      TEXT NOT NULL DEFAULT '',
  verified      INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),
  problems      TEXT NOT NULL DEFAULT '[]',
  -- YYYY-MM-DD, or blank for "not sent anywhere yet".
  sent_at       TEXT NOT NULL DEFAULT ''
                CHECK (sent_at = ''
                       OR (sent_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(sent_at, 6, 2) AS INTEGER) BETWEEN 1 AND 12
                           AND CAST(substr(sent_at, 9, 2) AS INTEGER) BETWEEN 1 AND 31)),
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Anything already stored that would not pass is blanked rather than dropped.
-- Nothing can have written this column yet, so this is a formality — but a
-- migration that would fail on unexpected data is a migration that fails on
-- the one box that matters, and losing a résumé to a bad date is not a trade.
INSERT INTO documents_new
  (id, kind, target_key, company, role_title, job_text, content, provider,
   verified, problems, sent_at, created_at)
  SELECT id, kind, target_key, company, role_title, job_text, content, provider,
         verified, problems,
         CASE WHEN sent_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                   AND CAST(substr(sent_at, 6, 2) AS INTEGER) BETWEEN 1 AND 12
                   AND CAST(substr(sent_at, 9, 2) AS INTEGER) BETWEEN 1 AND 31
              THEN sent_at ELSE '' END,
         created_at
  FROM documents;

DROP TABLE documents;
ALTER TABLE documents_new RENAME TO documents;

CREATE INDEX documents_by_date ON documents (created_at DESC);
