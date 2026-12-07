-- Money: bank data read through Plaid, kept only here.
--
-- Amounts keep Plaid's sign: positive is money leaving the account, negative
-- is money arriving. Every screen flips it for display; storing it as Plaid
-- sends it means a re-sync can never disagree with a row about which way a
-- dollar went.
--
-- Dates are ISO strings (YYYY-MM-DD, or a full UTC timestamp where a time is
-- known), like every other database in this repo.

-- One bank login. Its Plaid access token is stored encrypted (vault.py); the
-- key is MONEY_TOKEN_KEY in .env and is never in a backup, so a copied
-- database file cannot be used to read anyone's bank.
CREATE TABLE logins (
  id               INTEGER PRIMARY KEY,
  item_id          TEXT NOT NULL UNIQUE,
  institution_id   TEXT NOT NULL DEFAULT '',
  institution_name TEXT NOT NULL DEFAULT '',
  kind             TEXT NOT NULL DEFAULT 'bank' CHECK (kind IN ('bank', 'investments')),
  token            BLOB NOT NULL,
  cursor           TEXT NOT NULL DEFAULT '',
  status           TEXT NOT NULL DEFAULT 'ok'
                   CHECK (status IN ('ok', 'reconnect', 'error', 'removed')),
  status_detail    TEXT NOT NULL DEFAULT '',
  consent_expires  TEXT,
  created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  synced_at        TEXT,
  daily_at         TEXT
);

CREATE TABLE accounts (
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
  -- Shared with someone else (the joint checking). Its purchases are kept out
  -- of the brief and never sent to Claude unless a setting says otherwise.
  joint         INTEGER NOT NULL DEFAULT 0 CHECK (joint IN (0, 1)),
  hidden        INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0, 1)),
  balance_at    TEXT
);

-- Plaid gives today's balance only, so the history is kept here, one row a
-- day per account. This table is the net worth line.
CREATE TABLE balances (
  account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  day        TEXT NOT NULL,
  current    REAL,
  available  REAL,
  PRIMARY KEY (account_id, day)
);

CREATE TABLE categories (
  id     TEXT PRIMARY KEY,
  name   TEXT NOT NULL,
  -- spend counts in Spending; bills and saving are kept apart from it.
  kind   TEXT NOT NULL DEFAULT 'spend' CHECK (kind IN ('spend', 'bills', 'saving')),
  sort   INTEGER NOT NULL DEFAULT 0,
  target REAL,
  hidden INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0, 1))
);

-- The nine from the wireframes, plus Bills and Saving (the Sorting and privacy
-- tab's recommendation), plus Travel and Other: Plaid sorts flights and hotels
-- into a travel group, and something has to hold what fits nowhere.
INSERT INTO categories (id, name, kind, sort) VALUES
  ('eating_out',    'Eating out',    'spend',   10),
  ('groceries',     'Groceries',     'spend',   20),
  ('shopping',      'Shopping',      'spend',   30),
  ('entertainment', 'Entertainment', 'spend',   40),
  ('subscriptions', 'Subscriptions', 'spend',   50),
  ('transport',     'Transport',     'spend',   60),
  ('home',          'Home',          'spend',   70),
  ('health',        'Health',        'spend',   80),
  ('gifts',         'Gifts',         'spend',   90),
  ('travel',        'Travel',        'spend',  100),
  ('other',         'Other',         'spend',  110),
  ('bills',         'Bills',         'bills',  200),
  ('saving',        'Saving',        'saving', 300);

CREATE TABLE transactions (
  id                     TEXT PRIMARY KEY,
  account_id             TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  amount                 REAL NOT NULL,
  currency               TEXT NOT NULL DEFAULT 'USD',
  date                   TEXT NOT NULL,
  -- When the purchase was made, which is what Date Night and double-charge
  -- matching need; `date` is when it posted, often a day or two later.
  authorized_date        TEXT,
  datetime               TEXT,
  authorized_datetime    TEXT,
  name                   TEXT NOT NULL DEFAULT '',
  merchant_name          TEXT,
  merchant_entity_id     TEXT,
  -- One stable key per shop: Plaid's entity id when it gives one, otherwise
  -- the cleaned name (sorting.merchant_key).
  merchant_key           TEXT NOT NULL DEFAULT '',
  logo_url               TEXT,
  website                TEXT,
  pfc_primary            TEXT,
  pfc_detailed           TEXT,
  pfc_confidence         TEXT,
  payment_channel        TEXT,
  mcc                    TEXT,
  city                   TEXT,
  region                 TEXT,
  country                TEXT,
  lat                    REAL,
  lon                    REAL,
  pending                INTEGER NOT NULL DEFAULT 0 CHECK (pending IN (0, 1)),
  pending_transaction_id TEXT,
  -- Plaid removes a pending charge when it posts. The row is kept, marked,
  -- so the posted one can inherit what was decided about it.
  removed                INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0, 1)),

  kind        TEXT NOT NULL DEFAULT 'spend'
              CHECK (kind IN ('spend', 'income', 'transfer', 'card_payment', 'saving', 'refund')),
  kind_source TEXT NOT NULL DEFAULT 'auto' CHECK (kind_source IN ('auto', 'you')),
  category        TEXT REFERENCES categories(id) ON UPDATE CASCADE ON DELETE SET NULL,
  category_source TEXT NOT NULL DEFAULT 'none'
                  CHECK (category_source IN ('rule', 'memory', 'plan', 'plaid', 'claude', 'you', 'none')),
  category_reason TEXT NOT NULL DEFAULT '',
  -- A guess for you to confirm, rather than a firm answer.
  guess       INTEGER NOT NULL DEFAULT 0 CHECK (guess IN (0, 1)),
  looked_at   TEXT,

  private        INTEGER NOT NULL DEFAULT 0 CHECK (private IN (0, 1)),
  private_label  TEXT NOT NULL DEFAULT '',
  private_until  TEXT,
  private_source TEXT NOT NULL DEFAULT ''
                 CHECK (private_source IN ('', 'you', 'heads_up', 'shop', 'rule', 'plan', 'refund')),

  shared     INTEGER NOT NULL DEFAULT 0 CHECK (shared IN (0, 1)),
  note       TEXT NOT NULL DEFAULT '',
  refund_of  TEXT,
  first_seen TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  updated_at TEXT
);
CREATE INDEX transactions_by_date ON transactions (date);
CREATE INDEX transactions_by_account ON transactions (account_id, date);
CREATE INDEX transactions_by_merchant ON transactions (merchant_key, date);
CREATE INDEX transactions_by_pending ON transactions (pending_transaction_id);

-- "Uniqlo is Shopping". A rule may also make a shop private.
CREATE TABLE rules (
  id            INTEGER PRIMARY KEY,
  merchant_key  TEXT NOT NULL UNIQUE,
  label         TEXT NOT NULL DEFAULT '',
  category      TEXT REFERENCES categories(id) ON UPDATE CASCADE ON DELETE CASCADE,
  private       INTEGER NOT NULL DEFAULT 0 CHECK (private IN (0, 1)),
  private_label TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- What you chose by hand, per shop. Two matching choices and Money starts
-- doing it for you; three and it offers a rule.
CREATE TABLE choices (
  merchant_key TEXT NOT NULL,
  category     TEXT NOT NULL REFERENCES categories(id) ON UPDATE CASCADE ON DELETE CASCADE,
  n            INTEGER NOT NULL DEFAULT 0,
  last_at      TEXT NOT NULL,
  PRIMARY KEY (merchant_key, category)
);

-- Claude's answer per shop, asked once.
CREATE TABLE ai_answers (
  merchant_key TEXT PRIMARY KEY,
  category     TEXT REFERENCES categories(id) ON UPDATE CASCADE ON DELETE SET NULL,
  model        TEXT NOT NULL DEFAULT '',
  answered_at  TEXT NOT NULL
);

-- "Something private coming": the first charge that fits is private from the
-- moment it arrives.
CREATE TABLE heads_up (
  id             INTEGER PRIMARY KEY,
  account_id     TEXT REFERENCES accounts(id) ON DELETE CASCADE,
  amount         REAL NOT NULL CHECK (amount > 0),
  opens          TEXT NOT NULL,
  closes         TEXT NOT NULL,
  label          TEXT NOT NULL DEFAULT '',
  category       TEXT REFERENCES categories(id) ON UPDATE CASCADE ON DELETE SET NULL,
  show_after     TEXT,
  transaction_id TEXT,
  created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- Shops that are always private (Catbird, Tiffany).
CREATE TABLE private_shops (
  merchant_key TEXT PRIMARY KEY,
  label        TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- What the recurring detector found, and what you said about it.
CREATE TABLE recurring (
  id               INTEGER PRIMARY KEY,
  merchant_key     TEXT NOT NULL,
  account_id       TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  direction        TEXT NOT NULL DEFAULT 'out' CHECK (direction IN ('out', 'in')),
  name             TEXT NOT NULL DEFAULT '',
  cadence          TEXT NOT NULL
                   CHECK (cadence IN ('weekly', 'biweekly', 'semimonthly', 'monthly', 'yearly')),
  average          REAL NOT NULL,
  last_amount      REAL NOT NULL,
  previous_amount  REAL,
  price_changed_on TEXT,
  variable         INTEGER NOT NULL DEFAULT 0 CHECK (variable IN (0, 1)),
  first_date       TEXT NOT NULL,
  last_date        TEXT NOT NULL,
  next_date        TEXT,
  count            INTEGER NOT NULL,
  status           TEXT NOT NULL CHECK (status IN ('early', 'established', 'ended')),
  kind             TEXT NOT NULL DEFAULT 'subscription'
                   CHECK (kind IN ('subscription', 'bill', 'income', 'transfer', 'card_payment')),
  answer           TEXT NOT NULL DEFAULT '' CHECK (answer IN ('', 'yes', 'not_one', 'cancelled')),
  answered_at      TEXT,
  UNIQUE (merchant_key, account_id, direction)
);

-- One row per card statement, so "paid in full, 14 months running" is a count.
CREATE TABLE statements (
  account_id          TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  issued              TEXT NOT NULL,
  balance             REAL,
  due                 TEXT,
  minimum             REAL,
  last_payment_amount REAL,
  last_payment_date   TEXT,
  overdue             INTEGER NOT NULL DEFAULT 0 CHECK (overdue IN (0, 1)),
  interest            REAL,
  apr                 REAL,
  PRIMARY KEY (account_id, issued)
);

CREATE TABLE securities (
  id                TEXT PRIMARY KEY,
  name              TEXT NOT NULL DEFAULT '',
  ticker            TEXT,
  type              TEXT,
  close_price       REAL,
  close_price_as_of TEXT
);

CREATE TABLE holdings (
  account_id  TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  security_id TEXT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
  day         TEXT NOT NULL,
  quantity    REAL,
  price       REAL,
  price_as_of TEXT,
  value       REAL,
  cost_basis  REAL,
  PRIMARY KEY (account_id, security_id, day)
);

CREATE TABLE investment_activity (
  id          TEXT PRIMARY KEY,
  account_id  TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  security_id TEXT,
  date        TEXT NOT NULL,
  name        TEXT NOT NULL DEFAULT '',
  type        TEXT NOT NULL DEFAULT '',
  subtype     TEXT NOT NULL DEFAULT '',
  quantity    REAL,
  amount      REAL,
  price       REAL,
  fees        REAL
);

CREATE TABLE settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- Every sync, kept so "did it run, and did it work" has an answer.
CREATE TABLE sync_runs (
  id          INTEGER PRIMARY KEY,
  login_id    INTEGER REFERENCES logins(id) ON DELETE CASCADE,
  job         TEXT NOT NULL,
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  ok          INTEGER,
  added       INTEGER NOT NULL DEFAULT 0,
  modified    INTEGER NOT NULL DEFAULT 0,
  removed     INTEGER NOT NULL DEFAULT 0,
  message     TEXT NOT NULL DEFAULT ''
);
