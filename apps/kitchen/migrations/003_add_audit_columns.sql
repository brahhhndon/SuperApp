-- Tracks the last on-demand AI audit for a single saved recipe (server/routes/recipes.js
-- POST /:id/audit), distinct from the always-on deterministic checks in lib/validate.js.
ALTER TABLE recipes ADD COLUMN audited_at TEXT;
ALTER TABLE recipes ADD COLUMN audit_ok INTEGER;
ALTER TABLE recipes ADD COLUMN audit_notes TEXT;
