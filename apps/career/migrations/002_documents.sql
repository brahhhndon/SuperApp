-- Generated documents, and what they claimed.
--
-- A document is a historical record: it says what was sent, on a date, built
-- from rows that have since been edited. That shapes two decisions here.
--
-- `content` holds the assembled document as JSON rather than a set of
-- references to rebuild from. Re-rendering a résumé from today's rows would
-- quietly change what you believe you sent — which is the opposite of what a
-- record is for.
--
-- `document_achievements` carries a bare achievement id with NO foreign key,
-- deliberately. Every other reference in this schema cascades, because a
-- deleted role should take its achievements with it. Here the opposite is
-- wanted: if you correct a figure or delete a claim, the record that a
-- document once asserted it has to survive, or the question this table exists
-- to answer — "which of the résumés I have already sent said the old number?"
-- — becomes unanswerable at exactly the moment it matters.

CREATE TABLE documents (
  id            INTEGER PRIMARY KEY,
  kind          TEXT NOT NULL DEFAULT 'resume'
                CHECK (kind IN ('resume', 'cover_letter')),
  -- Which lane this was pitched at. SET NULL rather than CASCADE: retiring a
  -- target must not delete the documents written for it.
  target_key    TEXT REFERENCES targets(key) ON DELETE SET NULL,
  company       TEXT NOT NULL DEFAULT '',
  role_title    TEXT NOT NULL DEFAULT '',
  -- The posting it was tailored to, kept so a selection can be re-examined
  -- later without the original tab still being open.
  job_text      TEXT NOT NULL DEFAULT '',
  -- The assembled document, exactly as it was verified and rendered.
  content       TEXT NOT NULL,
  provider      TEXT NOT NULL DEFAULT '',
  -- Whether it passed every check. A document may be stored while failing —
  -- seeing why is more useful than losing it — but it is stored knowing so.
  verified      INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),
  problems      TEXT NOT NULL DEFAULT '[]',
  sent_at       TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX documents_by_date ON documents (created_at DESC);

CREATE TABLE document_achievements (
  document_id    INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  achievement_id INTEGER NOT NULL,
  position       INTEGER NOT NULL,
  PRIMARY KEY (document_id, achievement_id)
);

CREATE INDEX document_achievements_by_achievement
  ON document_achievements (achievement_id);
