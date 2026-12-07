-- The trips list (2026-11-11): which trip the owner pinned as current, and which trips
-- Notion no longer has.
--
-- Trips are read from Notion's Travel Plans database (apps/trip/discovery.py); the
-- section keeps one row each in `trips`, never deleted. Two facts are the app's own:
--
-- pinned_at   the trip the owner chose to keep as the current one ("Make this the
--             current trip"); at most one row has it. Without a pin the current trip
--             is the one in progress, else the next to start (trips.py).
-- gone_at     when a trip's row stopped being in Travel Plans (archived or deleted
--             there): it stays listed as history and keeps its data, and a row that
--             comes back clears it.
-- seen_at     the last time a look at Notion found the row.
-- watched_at  the last time Notion was looked at for this trip's databases, so an
--             unchanged trip costs nothing to look at again.

ALTER TABLE trips ADD COLUMN pinned_at  TEXT;
ALTER TABLE trips ADD COLUMN gone_at    TEXT;
ALTER TABLE trips ADD COLUMN seen_at    TEXT;
ALTER TABLE trips ADD COLUMN watched_at TEXT;
