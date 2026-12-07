-- Three things for two cooks (Nov 14 2026, review items #6, #23 and "two people, one field").
--
-- 1. A deleted recipe goes to `recipe_trash`, not away. The row holds the whole
--    recipe as JSON (its columns, children, cook log, audits, both people's
--    marks, and the planned meals that pointed at it), so Undo and Restore put
--    back exactly what was there. Kept 30 days (kitchen/repo.py TRASH_DAYS),
--    as long as Notion keeps the page in its own trash. `notion_page` is the
--    page the sync moved to Notion's trash, so a restore takes that same page
--    back out instead of making a second one.
CREATE TABLE IF NOT EXISTS recipe_trash (
  id          TEXT PRIMARY KEY,
  title       TEXT NOT NULL DEFAULT '',
  deleted_at  TEXT NOT NULL DEFAULT (datetime('now')),
  deleted_by  TEXT NOT NULL DEFAULT 'me' CHECK (deleted_by IN ('me', 'partner')),
  added_by    TEXT NOT NULL DEFAULT 'me' CHECK (added_by IN ('me', 'partner')),
  payload     TEXT NOT NULL,
  notion_page TEXT NOT NULL DEFAULT '',
  restored_at TEXT
);

-- 2. Each person's own rating and favorite. The owner's stay in `recipes`
--    (rating, favorite) and keep going to Notion; the partner's live here
--    only, never in Notion.
CREATE TABLE IF NOT EXISTS recipe_marks (
  recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  person    TEXT NOT NULL CHECK (person IN ('me', 'partner')),
  rating    INTEGER NOT NULL DEFAULT 0,
  favorite  INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (recipe_id, person)
);

-- 3. Who cooked it. Every entry before this one is the owner's: the partner's
--    sign-in was built but off until now.
ALTER TABLE cook_log ADD COLUMN cooked_by TEXT NOT NULL DEFAULT 'me' CHECK (cooked_by IN ('me', 'partner'));
