-- Which account pays each card (2026-11-10: "note which bank account different
-- cards get paid out of": Amazon/Chase, American Express and Capital One out
-- of Example Credit Union, Charles Schwab, and so on).
--
-- A note the owner keeps, nothing Money acts on: `paid_from` is another of
-- his accounts (the account goes null if that one is removed), or, for a bank
-- that is not connected, `paid_from_name` is its name as he typed it. One or
-- the other: setting either clears the other.
ALTER TABLE accounts ADD COLUMN paid_from TEXT REFERENCES accounts(id) ON DELETE SET NULL;
ALTER TABLE accounts ADD COLUMN paid_from_name TEXT NOT NULL DEFAULT '';
