-- Persist explicit owner photo removal so Notion covers do not re-fill it on later syncs.
ALTER TABLE recipes ADD COLUMN photo_removed INTEGER NOT NULL DEFAULT 0;
