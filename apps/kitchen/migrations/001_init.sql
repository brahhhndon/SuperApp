CREATE TABLE recipes (
  id            TEXT PRIMARY KEY,
  title         TEXT NOT NULL,
  category      TEXT NOT NULL,
  status        TEXT NOT NULL,
  cuisine       TEXT,
  protein       TEXT,
  prep_time     INTEGER,
  cook_time     INTEGER,
  passive_time  INTEGER DEFAULT 0,
  passive_why   TEXT,
  servings      INTEGER,
  difficulty    TEXT,
  rating        INTEGER DEFAULT 0,
  favorite      INTEGER DEFAULT 0,
  url           TEXT,
  notes         TEXT,
  swaps         TEXT,
  time_saver    TEXT,
  ingredients   TEXT,
  instructions  TEXT,
  created_at    TEXT DEFAULT (datetime('now')),
  updated_at    TEXT DEFAULT (datetime('now'))
);

CREATE TABLE recipe_equipment (
  recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  item      TEXT NOT NULL
);
CREATE INDEX idx_recipe_equipment_recipe_id ON recipe_equipment(recipe_id);

CREATE TABLE recipe_tools (
  recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  item      TEXT NOT NULL,
  sort      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_recipe_tools_recipe_id ON recipe_tools(recipe_id);

CREATE TABLE recipe_steps (
  recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  t_minus   INTEGER NOT NULL,
  label     TEXT NOT NULL,
  kind      TEXT
);
CREATE INDEX idx_recipe_steps_recipe_id ON recipe_steps(recipe_id);

CREATE TABLE pantry (
  id   TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('veg','protein','pantry')),
  item TEXT NOT NULL
);
CREATE INDEX idx_pantry_kind ON pantry(kind);

CREATE TABLE cook_log (
  id           TEXT PRIMARY KEY,
  recipe_id    TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  cooked_on    TEXT NOT NULL DEFAULT (datetime('now')),
  actual_prep  INTEGER,
  actual_cook  INTEGER,
  notes        TEXT,
  rating       INTEGER
);
CREATE INDEX idx_cook_log_recipe_id ON cook_log(recipe_id);
