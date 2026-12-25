-- A bank connected again keeps its history (relink.py). Plaid gives a new sign-in new account and
-- transaction ids, so every purchase came in a second time. Ours stay as they are, with everything that
-- points at them, and Plaid's new ids are kept here beside them; an id not here is its own.
CREATE TABLE plaid_accounts (
  plaid_id   TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE
);
CREATE TABLE plaid_transactions (
  plaid_id       TEXT PRIMARY KEY,
  transaction_id TEXT NOT NULL REFERENCES transactions(id) ON DELETE CASCADE
);
CREATE INDEX plaid_transactions_by_ours ON plaid_transactions (transaction_id);

-- While a bank connected again re-sends its history: the purchases it hasn't named yet, and the ones it
-- sent that may or may not be one of those. The second kind count nowhere until the person says.
CREATE TABLE relink_waiting (
  transaction_id TEXT PRIMARY KEY REFERENCES transactions(id) ON DELETE CASCADE,
  login_id       INTEGER NOT NULL REFERENCES logins(id) ON DELETE CASCADE
);
CREATE TABLE relink_held (
  id             INTEGER PRIMARY KEY,
  plaid_id       TEXT NOT NULL UNIQUE,
  login_id       INTEGER NOT NULL REFERENCES logins(id) ON DELETE CASCADE,
  transaction_id TEXT NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
  payload        TEXT NOT NULL,
  refused        TEXT NOT NULL DEFAULT '[]'    -- ours the person has said it is not, as JSON
);
-- When it was connected again and how the matching went, as JSON; '' for a bank never reconnected.
ALTER TABLE logins ADD COLUMN relinked TEXT NOT NULL DEFAULT '';

-- Connections at Plaid that Money doesn't use but that Plaid hasn't ended: one just made (until it is
-- stored), or one disconnected while Plaid couldn't be reached. Each still bills, so each is tried again.
CREATE TABLE plaid_ending (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id          TEXT NOT NULL UNIQUE,
  token            BLOB NOT NULL,
  institution_name TEXT NOT NULL DEFAULT '',
  owner            TEXT NOT NULL DEFAULT 'me',
  why              TEXT NOT NULL CHECK (why IN ('linking', 'ended')),
  added_at         TEXT NOT NULL,
  unreadable       INTEGER NOT NULL DEFAULT 0 CHECK (unreadable IN (0, 1))
);

-- The same id for an account across sign-ins, at the few banks where Plaid gives one.
ALTER TABLE accounts ADD COLUMN persistent_id TEXT;
-- One account linked by both people: the second is a copy, whose purchases (`copy`, always with `removed`)
-- and balance are in no total. `duplicate_settled`: 0 to look for a copy as it syncs, 1 for an account from
-- before this (it may be suggested, never marked on its own), 2 once the owner has said.
ALTER TABLE accounts ADD COLUMN duplicate_of TEXT REFERENCES accounts(id) ON DELETE SET NULL;
ALTER TABLE accounts ADD COLUMN duplicate_hid INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_hid IN (0, 1));
ALTER TABLE accounts ADD COLUMN duplicate_settled INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_settled IN (0, 1, 2));
UPDATE accounts SET duplicate_settled = 1;
ALTER TABLE transactions ADD COLUMN copy INTEGER NOT NULL DEFAULT 0 CHECK (copy IN (0, 1));

-- The other half of a transfer between two accounts, so a second one never takes a half already spoken for.
ALTER TABLE transactions ADD COLUMN paired_with TEXT;
