-- Interest paid on a loan, one row a calendar year (Dec 24, 2026). Plaid's mortgage and student loans carry
-- `ytd_interest_paid` (null where the lender doesn't share it), today's total only: the lender starts it
-- again in January, and `loans` keeps the latest answer only, so last year's total was gone when the year
-- turned. store.interest_year says which year a reading belongs to.
CREATE TABLE loan_interest (
  account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  year       INTEGER NOT NULL,
  paid       REAL NOT NULL,
  read_on    TEXT NOT NULL,
  PRIMARY KEY (account_id, year)
);
