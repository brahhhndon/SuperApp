-- A recurring charge you marked from a purchase ("This repeats", owner,
-- 2026-11-06), not one the detector found: how often it comes and what it is
-- are yours, and the detector keeps following it instead of replacing them.
ALTER TABLE recurring ADD COLUMN source TEXT NOT NULL DEFAULT 'found' CHECK (source IN ('found', 'you'));
