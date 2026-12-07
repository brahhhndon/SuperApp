-- Whose connection a bank is (2026-11-11: the owner's partner may connect her own
-- accounts and sees all of his). A login is `me` (his: everything there is) or
-- `partner` (hers: she linked it, and may disconnect or relink it). A new
-- account takes its login's owner (store.upsert_accounts); an existing login
-- is his.
ALTER TABLE logins ADD COLUMN owner TEXT NOT NULL DEFAULT 'me' CHECK (owner IN ('me', 'partner', 'both'));
