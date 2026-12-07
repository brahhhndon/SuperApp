-- The coach: raw capture, and an interview that draws out what is missing.
--
-- The rule this section runs on has to widen here, and it is worth writing
-- down. Until now: the model never writes. That is what makes the tailor safe
-- — it returns ids and the text is a database read, so it cannot invent a
-- metric. But reframing a responsibility and improving how something is said
-- are exactly "write me a better sentence", and pretending otherwise would
-- just push the drafting somewhere unrecorded.
--
-- So the rule becomes: **the model may ask and may propose. Nothing enters the
-- record until a person accepts it, and what is accepted is stored as
-- written.** The tailor still selects rather than writes, the verifier still
-- compares verbatim, and career.db is still the only thing allowed to assert a
-- fact. What is new is that a row can now say where it came from.

-- Anything worth keeping before it is worth shaping: a media interview, a
-- responsibility remembered in the shower, a paragraph pasted from a review.
-- Deliberately unstructured — a capture box that demands a company, a date and
-- an evidence level is a capture box nobody uses.
CREATE TABLE notes (
  id            INTEGER PRIMARY KEY,
  body          TEXT NOT NULL,
  -- Where it probably belongs, if known. SET NULL rather than CASCADE: a note
  -- is raw material and outlives being mis-filed.
  role_id       INTEGER REFERENCES roles(id) ON DELETE SET NULL,
  -- What prompted it, when something did.
  question_id   INTEGER,
  -- Set once the note has become a row somewhere, as "achievements:14". Kept
  -- rather than deleted so the original wording survives whatever it became —
  -- which is the difference between a note and a draft.
  promoted_to   TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX notes_open ON notes (promoted_to, created_at DESC);

-- One question, and whether it has been dealt with.
--
-- `gap` is the computed reason it was asked — the questions come from a
-- deterministic reading of the record, not from asking a model what a career
-- coach would say. "What should I ask the owner?" gets generic advice; "this
-- role has four bullets and none of them has an outcome" gets a question worth
-- answering.
CREATE TABLE questions (
  id            INTEGER PRIMARY KEY,
  gap           TEXT NOT NULL,
  body          TEXT NOT NULL,
  role_id       INTEGER REFERENCES roles(id) ON DELETE CASCADE,
  -- No foreign key, like document_achievements: a question about a claim
  -- should outlive the claim being rewritten or removed.
  achievement_id INTEGER,
  target_key    TEXT REFERENCES targets(key) ON DELETE CASCADE,
  status        TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'answered', 'dismissed')),
  created_at    TEXT NOT NULL DEFAULT (datetime('now')),
  closed_at     TEXT NOT NULL DEFAULT ''
);

CREATE INDEX questions_open ON questions (status, created_at DESC);

-- The same question should not be asked twice while it is still open. A coach
-- that reopens what you already dismissed is a coach you stop reading.
CREATE UNIQUE INDEX questions_one_per_gap
  ON questions (gap, IFNULL(role_id, -1), IFNULL(achievement_id, -1), IFNULL(target_key, ''))
  WHERE status = 'open';

-- Where a claim came from. No CHECK constraint: SQLite cannot add one to an
-- existing table without rebuilding it, and the values are documented rather
-- than enforced —
--   imported  the one-time history import
--   typed     written directly in the editor
--   answered  written by you in reply to a question
--   accepted  proposed by a model and accepted by you, as written
ALTER TABLE achievements ADD COLUMN origin TEXT NOT NULL DEFAULT 'imported';

-- Media interviews and written pieces had nowhere to go: the vocabulary ran
-- keynote/panel/workshop/podcast/publication/talk. SQLite cannot widen a CHECK
-- in place, so the table is rebuilt — the standard twelve-step dance, minus the
-- steps that do not apply to a table nothing references.
CREATE TABLE talks_new (
  id            INTEGER PRIMARY KEY,
  title         TEXT NOT NULL,
  venue         TEXT NOT NULL DEFAULT '',
  kind          TEXT NOT NULL DEFAULT 'talk'
                CHECK (kind IN ('keynote', 'panel', 'workshop', 'podcast',
                                'interview', 'article', 'publication', 'talk')),
  happened_on   TEXT NOT NULL DEFAULT ''
                CHECK (happened_on = ''
                       OR happened_on GLOB '[0-9][0-9][0-9][0-9]'
                       OR (happened_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(happened_on, 6, 2) AS INTEGER) BETWEEN 1 AND 12)),
  regions       INTEGER NOT NULL DEFAULT 0 CHECK (regions >= 0),
  url           TEXT NOT NULL DEFAULT '',
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
  sort          INTEGER NOT NULL DEFAULT 0
);

INSERT INTO talks_new (id, title, venue, kind, happened_on, regions, url, archived, sort)
  SELECT id, title, venue, kind, happened_on, regions, url, archived, sort FROM talks;

DROP TABLE talks;
ALTER TABLE talks_new RENAME TO talks;
