-- Goals and money set aside (roadmap X10): a target, an optional date, and
-- what funds it: a linked savings account's balance (read only; nothing
-- moves money) or amounts you note yourself.
--
-- The plan a goal is measured against starts when it is made, or when its
-- target, date or funding changes: `plan_from` is that day and `plan_start`
-- what it had then, so "on track" means at or above the straight line from
-- there to the target on its date.
CREATE TABLE goals (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  target      REAL NOT NULL CHECK (target > 0),
  due         TEXT,
  -- A linked account funds it with its balance; none, the amounts noted below.
  account_id  TEXT REFERENCES accounts(id) ON DELETE SET NULL,
  plan_from   TEXT NOT NULL,
  plan_start  REAL NOT NULL DEFAULT 0,
  sort        INTEGER NOT NULL DEFAULT 0,
  -- Removed with Undo: kept, out of every list.
  removed     INTEGER NOT NULL DEFAULT 0 CHECK (removed IN (0, 1)),
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- What you put aside (or took back, negative) for a goal with no account.
CREATE TABLE goal_amounts (
  id         INTEGER PRIMARY KEY,
  goal_id    INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
  day        TEXT NOT NULL,
  amount     REAL NOT NULL CHECK (amount != 0),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX goal_amounts_by_goal ON goal_amounts (goal_id, day);
