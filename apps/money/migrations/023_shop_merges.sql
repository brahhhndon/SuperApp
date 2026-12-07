-- Merged shops and the bank's own words (roadmap X5).
--
-- A shop merged into another (2026-11-07: "rename and merge duplicate
-- merchants"): its key and the key it counts as now, and the name it shows
-- by unless that shop has one of yours (shop_names). Read at query time
-- (store.SHOP_KEY), so no purchase changes and Unmerge is a delete. One
-- level only: merges.py points a shop merged into a merged one at the end
-- of the line, and moves the ones merged into it along with it. A merge with
-- a shop kept private on either side stops counting (store.MERGED).
CREATE TABLE shop_merges (
  merchant_key TEXT PRIMARY KEY CHECK (merchant_key != ''),
  into_key     TEXT NOT NULL CHECK (into_key != '' AND into_key != merchant_key),
  name         TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX shop_merges_into ON shop_merges (into_key);

-- The bank's description as the bank wrote it ("SQ *BLUE BOTTLE 0423 NEW
-- YORK NY"), from /transactions/sync with include_original_description on.
-- Activity's "Show the bank's text" shows it, else Plaid's `name`. Only
-- purchases synced (added or changed) after this arrive with it. Like the
-- shop's name, it is never shown or sent for a private purchase
-- (privacy.REVEALING).
ALTER TABLE transactions ADD COLUMN original_description TEXT;
