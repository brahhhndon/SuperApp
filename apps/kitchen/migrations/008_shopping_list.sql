-- The List tab: one shopping list the two cooks share (Nov 14 2026, review
-- "A real List tab"; docs/specs/recipe-box.md, List).
--
-- 1. `shopping_items`: every line on the list. `source` is `plan` (built from
--    the week's planned meals, its id `plan-` + a hash of `key`, so building
--    twice updates a line instead of adding a second) or `manual` (typed in:
--    "paper towels"). A plan line that is cleared stays as a row with
--    `cleared = 1` and the `amount` it was cleared at, so the next build does
--    not put it back unless a meal now needs more of it. `version` goes up
--    on every change; a write that names the version it saw and finds a newer
--    one is a 409 (kitchen/routers/shopping.py).
CREATE TABLE IF NOT EXISTS shopping_items (
  id         TEXT PRIMARY KEY,
  source     TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('plan', 'manual')),
  key        TEXT NOT NULL,
  name       TEXT NOT NULL,
  amount     TEXT NOT NULL DEFAULT '',
  text       TEXT NOT NULL DEFAULT '',
  aisle      TEXT NOT NULL DEFAULT 'Other',
  for_meals  TEXT NOT NULL DEFAULT '[]',
  lines      TEXT NOT NULL DEFAULT '[]',
  checked    INTEGER NOT NULL DEFAULT 0,
  checked_by TEXT CHECK (checked_by IS NULL OR checked_by IN ('me', 'partner')),
  added_by   TEXT NOT NULL DEFAULT 'me' CHECK (added_by IN ('me', 'partner')),
  cleared    INTEGER NOT NULL DEFAULT 0,
  version    INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS shopping_items_key ON shopping_items (key);

-- 2. An aisle a person moved an item to, by item. Applied every time that
--    item appears again, on either phone (spec: "a correction is remembered
--    per item").
CREATE TABLE IF NOT EXISTS shopping_aisles (
  key   TEXT PRIMARY KEY,
  aisle TEXT NOT NULL
);

-- 3. Which week the list was built for, and a fingerprint of what that week
--    needed then, so a screen can tell the plan changed since (a meal added in
--    Notion, the pantry restocked) and build again. One row.
CREATE TABLE IF NOT EXISTS shopping_state (
  id          INTEGER PRIMARY KEY CHECK (id = 1),
  start_date  TEXT NOT NULL,
  end_date    TEXT NOT NULL,
  fingerprint TEXT NOT NULL DEFAULT '',
  built_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
