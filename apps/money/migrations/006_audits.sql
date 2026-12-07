-- The monthly subscription audit (agent.py): what Claude noticed about the
-- subscriptions and bills, one row a month, replaced when run again. Only
-- suggestions: nothing here changes a subscription.
CREATE TABLE money_audits (
  month      TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  findings   TEXT NOT NULL DEFAULT '[]',
  model      TEXT NOT NULL DEFAULT ''
);
