-- The dollar ledger (AI review Nov 19, #4): cache writes are kept apart from
-- the rest of the input (they cost 1.25x input, cache reads 0.05-0.1x), and
-- each call carries what it cost when it was made (core/pricing.py). NULL for
-- calls logged before this, which core/ai_log.py prices from their tokens.
ALTER TABLE ai_log ADD COLUMN cache_write_tokens INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ai_log ADD COLUMN cost_usd REAL;
