-- A talk you gave fifteen times is not fifteen talks.
--
-- The table could hold one row per appearance, and that is the normalized
-- answer. It is also the answer nobody uses: entering the Converge World Tour
-- as fifteen rows with fifteen dates is an afternoon, and what a reader wants
-- is one line saying it happened fifteen times.
--
-- So a row gains a count and an end date. `regions` already recorded how far
-- something reached; these record how often and for how long, which are
-- genuinely different facts — fifteen appearances across five regions is not
-- five appearances, and neither number implies the other.
--
--   times      1  -> a one-off, and the default, so nothing existing changes
--   through   ''  -> the same, a single date in happened_on
--
-- Rebuilt rather than ALTERed because these need CHECK constraints and SQLite
-- cannot add one in place. The same twelve-step dance 003 did, and for the
-- same reason: validation belongs in the schema, where it cannot drift from
-- whichever caller happens to be writing.

CREATE TABLE talks_new (
  id            INTEGER PRIMARY KEY,
  title         TEXT NOT NULL,
  venue         TEXT NOT NULL DEFAULT '',
  kind          TEXT NOT NULL DEFAULT 'talk'
                CHECK (kind IN ('keynote', 'panel', 'workshop', 'podcast',
                                'interview', 'article', 'publication', 'talk')),
  -- The first time, or the only time.
  happened_on   TEXT NOT NULL DEFAULT ''
                CHECK (happened_on = ''
                       OR happened_on GLOB '[0-9][0-9][0-9][0-9]'
                       OR (happened_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(happened_on, 6, 2) AS INTEGER) BETWEEN 1 AND 12)),
  -- The last time. Blank for a one-off, which is most of them.
  through       TEXT NOT NULL DEFAULT ''
                CHECK (through = ''
                       OR through GLOB '[0-9][0-9][0-9][0-9]'
                       OR (through GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                           AND CAST(substr(through, 6, 2) AS INTEGER) BETWEEN 1 AND 12)),
  -- How many appearances. One unless said otherwise.
  times         INTEGER NOT NULL DEFAULT 1 CHECK (times >= 1),
  -- How far it reached. Orthogonal to `times`: fifteen appearances across five
  -- regions is not five appearances, and neither number implies the other.
  regions       INTEGER NOT NULL DEFAULT 0 CHECK (regions >= 0),
  url           TEXT NOT NULL DEFAULT '',
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
  sort          INTEGER NOT NULL DEFAULT 0,
  -- A series that ends before it starts is a typo that reads as one.
  CHECK (through = '' OR happened_on = '' OR through >= happened_on)
);

INSERT INTO talks_new (id, title, venue, kind, happened_on, regions, url, archived, sort)
  SELECT id, title, venue, kind, happened_on, regions, url, archived, sort FROM talks;

DROP TABLE talks;
ALTER TABLE talks_new RENAME TO talks;
