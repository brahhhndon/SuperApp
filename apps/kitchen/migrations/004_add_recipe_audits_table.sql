-- Full per-provider audit history for a saved recipe, replacing the single
-- audited_at/audit_ok/audit_notes snapshot columns. Lets "Audit this recipe" check one
-- new provider per click (picking whichever hasn't reviewed it yet, or the most
-- genuinely different one) instead of re-running every configured free provider on
-- every click. This feature was only added earlier in the same development pass and
-- has no real deployed data yet, so the old columns are dropped outright rather than
-- migrated into synthetic history rows.
CREATE TABLE recipe_audits (
  id TEXT PRIMARY KEY,
  recipe_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  audited_at TEXT NOT NULL DEFAULT (datetime('now')),
  ok INTEGER NOT NULL,
  note TEXT
);

ALTER TABLE recipes DROP COLUMN audited_at;
ALTER TABLE recipes DROP COLUMN audit_ok;
ALTER TABLE recipes DROP COLUMN audit_notes;
