-- The partner's account owner value is 'partner', not her name (2026-11-07,
-- with the name itself now a setting, `partner_name`). Every account that
-- was hers stays hers: only the stored word changes.
--
-- SQLite cannot change a CHECK in place, so `accounts` is rebuilt (create,
-- copy, drop, rename) with foreign keys off, as core/migrate.py applies
-- every file: dropping the old table runs no ON DELETE CASCADE into
-- balances, transactions, statements, holdings, investment_activity,
-- heads_up or recurring, and the runner's foreign_key_check after the
-- rename confirms each of their rows still finds its account. The two
-- triggers that keep `joint` and `owner` in step went with the old table and
-- are made again, unchanged.
CREATE TABLE accounts_new (
  id            TEXT PRIMARY KEY,
  login_id      INTEGER NOT NULL REFERENCES logins(id) ON DELETE CASCADE,
  name          TEXT NOT NULL DEFAULT '',
  official_name TEXT NOT NULL DEFAULT '',
  mask          TEXT NOT NULL DEFAULT '',
  type          TEXT NOT NULL DEFAULT '',
  subtype       TEXT NOT NULL DEFAULT '',
  current       REAL,
  available     REAL,
  credit_limit  REAL,
  currency      TEXT NOT NULL DEFAULT 'USD',
  -- What the account is for Money's arithmetic. Derived from type and
  -- subtype when it first arrives, and changeable after.
  role          TEXT NOT NULL DEFAULT 'other'
                CHECK (role IN ('checking', 'savings', 'card', 'investment', 'loan', 'other')),
  -- Not only the owner's (joint or the partner's): kept in step with owner.
  joint         INTEGER NOT NULL DEFAULT 0 CHECK (joint IN (0, 1)),
  hidden        INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0, 1)),
  balance_at    TEXT,
  owner         TEXT NOT NULL DEFAULT 'me' CHECK (owner IN ('me', 'partner', 'both'))
);

INSERT INTO accounts_new (id, login_id, name, official_name, mask, type, subtype, current, available,
                          credit_limit, currency, role, joint, hidden, balance_at, owner)
  SELECT id, login_id, name, official_name, mask, type, subtype, current, available,
         credit_limit, currency, role, joint, hidden, balance_at,
         owner
  FROM accounts;

DROP TABLE accounts;
ALTER TABLE accounts_new RENAME TO accounts;

-- Writing owner sets joint.
CREATE TRIGGER accounts_owner_sets_joint AFTER UPDATE OF owner ON accounts
WHEN NEW.joint IS NOT (NEW.owner != 'me')
BEGIN
  UPDATE accounts SET joint = (NEW.owner != 'me') WHERE id = NEW.id;
END;

-- Writing joint (older clients, the joint switch) sets owner: on means both,
-- unless the account is already the partner's; off means the owner's.
CREATE TRIGGER accounts_joint_sets_owner AFTER UPDATE OF joint ON accounts
WHEN (NEW.joint = 1 AND NEW.owner = 'me') OR (NEW.joint = 0 AND NEW.owner != 'me')
BEGIN
  UPDATE accounts SET owner = CASE WHEN NEW.joint = 1 THEN 'both' ELSE 'me' END WHERE id = NEW.id;
END;
