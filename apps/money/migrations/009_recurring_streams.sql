-- Several recurring streams per shop (gameplan item 15, 2026-11-06): Amazon
-- Prime at $14.99 a month beside ordinary Amazon purchases, two plans at one
-- gym. The detector still finds at most one stream per shop, account and
-- direction (source 'found', the partial index below); the ones you mark
-- ("This repeats", source 'you') sit beside it and beside each other, each
-- with an optional amount range you set (amount_min to amount_max) and an
-- optional number of days a charge may come early or late (day_window).
-- Empty, they mean the usual band (5% or $2) and the cadence's tolerance.
--
-- SQLite cannot drop a UNIQUE constraint in place, so the table is rebuilt:
-- every row and id kept (Claude's audit findings name streams by id).
CREATE TABLE recurring_new (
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
  source           TEXT NOT NULL DEFAULT 'found' CHECK (source IN ('found', 'you')),
  amount_min       REAL CHECK (amount_min IS NULL OR amount_min > 0),
  amount_max       REAL,
  day_window       INTEGER CHECK (day_window IS NULL OR day_window BETWEEN 0 AND 182),
  CHECK ((amount_min IS NULL) = (amount_max IS NULL)),
  CHECK (amount_min IS NULL OR amount_min <= amount_max)
);

INSERT INTO recurring_new (id, merchant_key, account_id, direction, name, cadence, average, last_amount,
                           previous_amount, price_changed_on, variable, first_date, last_date, next_date, count,
                           status, kind, answer, answered_at, source)
SELECT id, merchant_key, account_id, direction, name, cadence, average, last_amount, previous_amount,
       price_changed_on, variable, first_date, last_date, next_date, count, status, kind, answer, answered_at, source
FROM recurring;

DROP TABLE recurring;
ALTER TABLE recurring_new RENAME TO recurring;

CREATE UNIQUE INDEX recurring_one_found ON recurring (merchant_key, account_id, direction) WHERE source = 'found';
CREATE INDEX recurring_shop ON recurring (merchant_key, account_id, direction);
