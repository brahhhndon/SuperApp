-- Coinbase, read with a view-only API key (coinbase.py), beside Plaid.
--
-- A Coinbase connection is a row in `logins` like a bank's: its key is sealed
-- in `token` by the vault, keyed to `item_id` ("coinbase:<portfolio id>"), so
-- a new key for the same portfolio replaces the old one in place.
ALTER TABLE logins ADD COLUMN source TEXT NOT NULL DEFAULT 'plaid'
  CHECK (source IN ('plaid', 'coinbase'));

-- Coinbase keeps one wallet per currency and lists each one's history
-- separately. A wallet's history is read again only when its `updated_at`
-- has moved since the last read (`read_for`), so a sync asks about the few
-- wallets that changed rather than every currency Coinbase has.
CREATE TABLE coinbase_wallets (
  id        TEXT PRIMARY KEY,
  login_id  INTEGER NOT NULL REFERENCES logins(id) ON DELETE CASCADE,
  currency  TEXT NOT NULL DEFAULT '',
  name      TEXT NOT NULL DEFAULT '',
  kind      TEXT NOT NULL DEFAULT '',
  balance   REAL,
  updated_at TEXT,
  read_for  TEXT,
  read_at   TEXT
);
