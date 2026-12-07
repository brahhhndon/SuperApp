-- Renamed shops (roadmap X5; 2026-11-07: "Sometimes a vendor shows
-- up as a weird name and I'd like to be able to accurately save it"). A
-- shop's name of your choosing, kept by its key (store.merchant_key), so
-- every purchase from it reads that name, the ones already here and the ones
-- still to come, with nothing to copy as they arrive. `own_name` on a
-- purchase is "this purchase only", and wins over the shop's.
--
-- Read, a name goes: a private purchase's label (privacy always wins), this
-- purchase's own name, the shop's, the bank's merchant name, the bank's
-- text (store.SHOWN_NAME). The bank's own words are never changed, so
-- sorting, name rules, payee matching and Claude read what they always did.
CREATE TABLE shop_names (
  id           INTEGER PRIMARY KEY,
  merchant_key TEXT NOT NULL UNIQUE CHECK (merchant_key != ''),
  name         TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 80),
  created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  updated_at   TEXT
);

ALTER TABLE transactions ADD COLUMN own_name TEXT NOT NULL DEFAULT '';
