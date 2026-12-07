-- What is being cooked, and when.
--
-- The cook log has always been retrospective: `cooked_on` records a meal after
-- it happened. There was nothing anywhere for "Tuesday is the braise" — so
-- dining could plan a night out and kitchen could only remember a night in.
--
-- A row is a date plus either a recipe or a free-text idea, never both. The
-- free-text half matters: half of planning a week is "something with the
-- chicken" before you have picked which recipe, and forcing a recipe id at that
-- point is what makes a meal planner go unused.
--
-- `ON DELETE SET NULL` rather than CASCADE: deleting a recipe should not
-- silently empty a night you had planned. It becomes a note instead, keeping
-- the title that was chosen.
CREATE TABLE planned_meals (
  id         TEXT PRIMARY KEY,
  date       TEXT NOT NULL,
  recipe_id  TEXT REFERENCES recipes(id) ON DELETE SET NULL,
  title      TEXT,
  note       TEXT,
  servings   INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Reading is always "what is planned between these two dates".
CREATE INDEX planned_meals_date ON planned_meals (date);
