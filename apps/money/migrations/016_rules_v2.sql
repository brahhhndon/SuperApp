-- Rules, version 2 (roadmap X8; Lunch Money's rules are the model): a rule
-- can also flag what it sorts for review, so a purchase it matches lands in
-- Need you even though the rule chose its category, and it can match only
-- an amount range (either end may be open) or one account. A shop's rule
-- and a "names containing" rule alike. Every column is new and empty, so
-- every rule made before this matches exactly as it did.
--
-- `account_id` is plain text, not a reference: an account that goes away
-- leaves its rules matching nothing, rather than every account (which is
-- what ON DELETE SET NULL would have done).
ALTER TABLE rules ADD COLUMN flag INTEGER NOT NULL DEFAULT 0 CHECK (flag IN (0, 1));
ALTER TABLE rules ADD COLUMN amount_min REAL;
ALTER TABLE rules ADD COLUMN amount_max REAL;
ALTER TABLE rules ADD COLUMN account_id TEXT;

ALTER TABLE name_rules ADD COLUMN flag INTEGER NOT NULL DEFAULT 0 CHECK (flag IN (0, 1));
ALTER TABLE name_rules ADD COLUMN amount_min REAL;
ALTER TABLE name_rules ADD COLUMN amount_max REAL;
ALTER TABLE name_rules ADD COLUMN account_id TEXT;
