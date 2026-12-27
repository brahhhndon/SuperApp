-- The calendar each event was written to (2026-12-24): after a change of write calendar in Date Night's
-- settings, the old one's events are removed there instead of being looked for on the new one.
-- NULL: written before this, so on the write calendar of the next run.

ALTER TABLE calendar_events ADD COLUMN calendar_id TEXT;
