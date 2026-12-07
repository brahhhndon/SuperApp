-- Career: the ground truth a résumé is generated from.
--
-- The organizing idea is that this database is the only thing allowed to
-- assert a fact. The tailor selects rows and orders them; it never writes
-- prose, so it cannot invent a metric it was not given. Everything below
-- exists to make that selection safe:
--
--   * `roles.title` is what the paperwork says. `roles.presented_as` is what
--     a résumé may show instead. Keeping both means a preferred label can
--     never quietly become a claim about a job title.
--   * `achievements.confidence` records how well a number is evidenced, so a
--     figure recalled from memory can be barred from leading a résumé.
--   * `achievements.as_of` dates a figure that drifts. "25% of pipeline" is
--     true of a quarter, not of all time.
--   * every date column checks its RANGE, not only its shape. A GLOB of
--     digits accepts 2021-13, which sorts between December and the
--     following January and is never noticed again.
--   * `exclusions` is applied to rendered output as a literal, case-insensitive
--     substring match, after generation. It is not a prompt instruction,
--     because a prompt instruction is advice and this needs to be a rule.
--
-- Five résumés (2017, 2019, 2022, 2025, 2026) disagreed on nine facts, which
-- is what this schema is a reaction to. There is now one row per fact.

-- ── Identity ────────────────────────────────────────────────────────────────

-- Exactly one row, enforced rather than assumed: a second row would give the
-- renderer two names to choose between and no rule for choosing.
CREATE TABLE profile (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  full_name     TEXT NOT NULL,
  email         TEXT NOT NULL DEFAULT '',
  phone         TEXT NOT NULL DEFAULT '',
  location      TEXT NOT NULL DEFAULT '',
  linkedin      TEXT NOT NULL DEFAULT '',
  updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ── Targets ─────────────────────────────────────────────────────────────────

-- The kinds of role being pursued. Five of them, materially different: the
-- same achievement is a product story to one reader and a partnership story
-- to another, so achievements are tagged rather than ranked once globally.
CREATE TABLE targets (
  key           TEXT PRIMARY KEY,
  label         TEXT NOT NULL,
  active        INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
  sort          INTEGER NOT NULL DEFAULT 0
);

-- One opening paragraph per target, plus an untargeted default. Stored rather
-- than generated: the summary is the most-read sentence on the page and the
-- one most likely to drift from fact if a model writes it fresh each time.
CREATE TABLE summaries (
  id            INTEGER PRIMARY KEY,
  target_key    TEXT REFERENCES targets(key) ON DELETE CASCADE,
  body          TEXT NOT NULL,
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1))
);

-- At most one summary per target, and at most one default. A partial unique
-- index because SQLite treats every NULL as distinct, so a plain UNIQUE on a
-- nullable column would permit any number of defaults.
CREATE UNIQUE INDEX summaries_one_per_target
  ON summaries (target_key) WHERE target_key IS NOT NULL;
CREATE UNIQUE INDEX summaries_one_default
  ON summaries ((1)) WHERE target_key IS NULL;

-- ── History ─────────────────────────────────────────────────────────────────

CREATE TABLE roles (
  id            INTEGER PRIMARY KEY,
  company       TEXT NOT NULL,
  -- What an offer letter or a background check would confirm.
  title         TEXT NOT NULL,
  -- Optional display override. Blank means render `title`.
  presented_as  TEXT NOT NULL DEFAULT '',
  location      TEXT NOT NULL DEFAULT '',
  -- YYYY-MM. Checked as a shape here because a malformed date sorts wrongly
  -- and silently, putting a 2012 role above a 2026 one.
  started_on    TEXT NOT NULL
                CHECK (started_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                       AND CAST(substr(started_on, 6, 2) AS INTEGER) BETWEEN 1 AND 12),
  -- Blank means current.
  ended_on      TEXT NOT NULL DEFAULT ''
                CHECK (ended_on = ''
                       OR (ended_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(ended_on, 6, 2) AS INTEGER) BETWEEN 1 AND 12)),
  -- Kept but off by default: pre-2015 history that fills a gap if asked about
  -- and otherwise stays out of the way.
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
  notes         TEXT NOT NULL DEFAULT '',
  sort          INTEGER NOT NULL DEFAULT 0,
  -- A role that ends before it starts sorts into the wrong decade and reads
  -- as a typo nobody notices. YYYY-MM compares correctly as text.
  CHECK (ended_on = '' OR ended_on >= started_on)
);

CREATE INDEX roles_by_date ON roles (started_on DESC);

CREATE TABLE achievements (
  id            INTEGER PRIMARY KEY,
  role_id       INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  body          TEXT NOT NULL,
  -- How well the numbers in `body` are evidenced. `remembered` and `estimated`
  -- are barred from leading a résumé and from appearing in a cover letter,
  -- which is the whole reason the column exists.
  confidence    TEXT NOT NULL DEFAULT 'documented'
                CHECK (confidence IN ('documented', 'remembered', 'estimated')),
  -- `internal` requires an explicit opt-in per document.
  sensitivity   TEXT NOT NULL DEFAULT 'public'
                CHECK (sensitivity IN ('public', 'internal')),
  -- YYYY-MM-DD the figure was true, for figures that drift. Blank means the
  -- claim is not time-sensitive.
  as_of         TEXT NOT NULL DEFAULT ''
                CHECK (as_of = ''
                       OR (as_of GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(as_of, 6, 2) AS INTEGER) BETWEEN 1 AND 12
                           AND CAST(substr(as_of, 9, 2) AS INTEGER) BETWEEN 1 AND 31)),
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
  sort          INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX achievements_by_role ON achievements (role_id, sort);

-- Many-to-many: one achievement can serve several targets, weighted
-- differently for each. `weight` orders within a target; higher leads.
CREATE TABLE achievement_targets (
  achievement_id INTEGER NOT NULL REFERENCES achievements(id) ON DELETE CASCADE,
  target_key     TEXT NOT NULL REFERENCES targets(key) ON DELETE CASCADE,
  weight         INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (achievement_id, target_key)
);

CREATE INDEX achievement_targets_by_target ON achievement_targets (target_key, weight DESC);

-- ── Supporting material ─────────────────────────────────────────────────────

-- Its own table rather than a summary line, so the tailor can pick the two
-- talks relevant to a given company instead of repeating one sentence.
CREATE TABLE talks (
  id            INTEGER PRIMARY KEY,
  title         TEXT NOT NULL,
  venue         TEXT NOT NULL DEFAULT '',
  kind          TEXT NOT NULL DEFAULT 'talk'
                CHECK (kind IN ('keynote', 'panel', 'workshop', 'podcast', 'publication', 'talk')),
  -- YYYY or YYYY-MM. Some of these are a year and nothing more.
  happened_on   TEXT NOT NULL DEFAULT ''
                CHECK (happened_on = ''
                       OR happened_on GLOB '[0-9][0-9][0-9][0-9]'
                       OR (happened_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(happened_on, 6, 2) AS INTEGER) BETWEEN 1 AND 12)),
  -- A series delivered across several regions counts once, with the reach
  -- recorded here rather than smuggled into the title.
  regions       INTEGER NOT NULL DEFAULT 0 CHECK (regions >= 0),
  url           TEXT NOT NULL DEFAULT '',
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
  sort          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE education (
  id            INTEGER PRIMARY KEY,
  institution   TEXT NOT NULL,
  credential    TEXT NOT NULL DEFAULT '',
  location      TEXT NOT NULL DEFAULT '',
  started_on    TEXT NOT NULL DEFAULT ''
                CHECK (started_on = ''
                       OR (started_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(started_on, 6, 2) AS INTEGER) BETWEEN 1 AND 12)),
  ended_on      TEXT NOT NULL DEFAULT ''
                CHECK (ended_on = ''
                       OR (ended_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(ended_on, 6, 2) AS INTEGER) BETWEEN 1 AND 12)),
  notes         TEXT NOT NULL DEFAULT '',
  sort          INTEGER NOT NULL DEFAULT 0
);

-- ── The rule that is not advice ─────────────────────────────────────────────

-- Applied to rendered output, after generation, as a literal case-insensitive
-- substring match. Deliberately not a regex: a regex that is slightly wrong
-- fails open, and the failure mode here is publishing something that was
-- meant to be withheld.
CREATE TABLE exclusions (
  id            INTEGER PRIMARY KEY,
  phrase        TEXT NOT NULL,
  reason        TEXT NOT NULL DEFAULT '',
  active        INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX exclusions_phrase ON exclusions (phrase);

-- ── Seed: the five target lanes ─────────────────────────────────────────────
--
-- Structural, not personal — these are the categories the schema is built
-- around, and an empty `targets` table would make `achievement_targets`
-- unusable on a fresh box. Personal history is imported separately and never
-- lives in this repository.

INSERT INTO targets (key, label, sort) VALUES
  ('field-cto',     'Field CTO',                            1),
  ('alliances',     'VP / Head of Partnerships or Alliances', 2),
  ('gtm',           'VP / Head of GTM or Product Marketing',  3),
  ('solutions',     'Solutions / SE leadership',              4),
  ('founder',       'Founder or very early stage',            5);
