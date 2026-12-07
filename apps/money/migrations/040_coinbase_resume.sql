-- Where a Coinbase wallet's history was cut off (review, Nov 15, F26): a history longer than
-- coinbase.MAX_PAGES pages used to be marked read, so its older buys were never fetched and their
-- lots read as "held from before". `resume_uri` is Coinbase's own next_uri at the cut; the next run
-- reads on from it until the history ends. NULL: nothing left to read.
ALTER TABLE coinbase_wallets ADD COLUMN resume_uri TEXT;
