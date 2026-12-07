-- Loans from Plaid's Liabilities (roadmap X11, 2026-11-07): mortgages,
-- student loans, other closed-end loans (auto, personal) and lines of
-- credit. /liabilities/get has answered with them all along; only the cards
-- (`credit`, into `statements`) were kept, so a mortgage or a car loan
-- showed as a balance with nothing about its rate or payment.
--
-- One row a loan, the latest answer only: Plaid sends today's terms, not a
-- history, and the balance itself (and its daily history) is the account's,
-- in `accounts` and `balances`. Read-only: nothing here pays anything.
--
-- Field names follow Plaid's Liabilities reference (checked 2026-11-07):
--   rate      mortgage/loan/line_of_credit `interest_rate.percentage`,
--             student `interest_rate_percentage`
--   rate_type `interest_rate.type` (fixed or variable; students have none)
--   minimum   mortgage `next_monthly_payment`, student and line of credit
--             `minimum_payment_amount`, loan `next_payment_amount`
--   payoff    mortgage and loan `maturity_date`, student `expected_payoff_date`
--   original  `origination_principal_amount` (none for a line of credit)
--   term      mortgage `loan_term` ("30 year"), loan `loan_term_months`
--   kind_name mortgage `loan_type_description`, student `loan_name`
-- Any of them can be null when the lender doesn't share it.
CREATE TABLE loans (
  account_id           TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
  kind                 TEXT NOT NULL CHECK (kind IN ('mortgage', 'student', 'loan', 'line_of_credit')),
  kind_name            TEXT NOT NULL DEFAULT '',
  rate                 REAL,
  rate_type            TEXT,
  minimum              REAL,
  due                  TEXT,
  payoff               TEXT,
  original             REAL,
  term                 TEXT,
  last_payment_amount  REAL,
  last_payment_date    TEXT,
  outstanding_interest REAL,
  overdue              INTEGER NOT NULL DEFAULT 0 CHECK (overdue IN (0, 1)),
  updated_at           TEXT NOT NULL
);
