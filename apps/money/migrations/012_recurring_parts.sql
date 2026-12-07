-- A payment made in parts (2026-11-06): one monthly bill sent to a person
-- as two payments on the same day (a transfer limit). Each part alone is
-- half a stream: the detector kept one a day, and a stream you marked took
-- only its own part, so the bill read as the smaller part.
--
--   together  1: the stream's payments a few days apart (recurring.PART_DAYS)
--             add up to one payment, and its amount (last_amount, average,
--             the range you set) is the whole.
--   parts     how many payments the latest one came in, for "in 2 payments".
ALTER TABLE recurring ADD COLUMN together INTEGER NOT NULL DEFAULT 0 CHECK (together IN (0, 1));
ALTER TABLE recurring ADD COLUMN parts INTEGER NOT NULL DEFAULT 1;
