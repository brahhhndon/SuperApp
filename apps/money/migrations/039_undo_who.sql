-- Whose change each Undo batch is (review, Nov 15, F5): batch ids are sequential, so the partner could
-- name one of his. `who` is `me` or `partner` (core.attribution.current_person at the time); she may
-- undo only her own. Batches made before this are his, the only safe reading.
ALTER TABLE undo_batches ADD COLUMN who TEXT NOT NULL DEFAULT 'me' CHECK (who IN ('me', 'partner'));
