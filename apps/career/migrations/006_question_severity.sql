-- Questions came back in the order they were written, which is the reverse of
-- the order they matter in.
--
-- `find` ranks every gap — a role with no outcome outranks an undated talk,
-- and the same gap on a current role outranks it on one from 2012 — and all of
-- that was computed, used to pick which five to persist, and then thrown away.
-- Reading them back `ORDER BY created_at DESC` put the newest batch first,
-- which is the *least* severe batch, since the worst ones were generated on
-- the first visit.
--
-- So the rank is stored with the question. It is a property of the gap, not of
-- the render, and recomputing it on read would mean matching a stored row back
-- to a freshly computed gap by four nullable columns.

ALTER TABLE questions ADD COLUMN severity INTEGER NOT NULL DEFAULT 0;
