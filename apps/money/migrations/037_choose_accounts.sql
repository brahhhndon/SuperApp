-- Choose accounts again (review, Nov 13, #24: Schwab's brokerage accounts could not be added to its
-- existing login). Plaid's update mode with `update.account_selection_enabled` lets him tick accounts
-- the login didn't share and untick ones it did, and `additional_consented_products: ["investments"]`
-- asks consent for holdings on a login connected as a bank (plaid.com/docs/link/update-mode/).
--
-- `logins.investments`: 1 once a bank login has that consent and shares an investment account, so the
-- daily run reads its holdings too (sync.sync_daily). A login connected as a brokerage needs no flag.
ALTER TABLE logins ADD COLUMN investments INTEGER NOT NULL DEFAULT 0;
-- `accounts.unshared_at`: when Plaid stopped sharing an account he unticked. It is hidden (its history
-- stays) and shown again, with this cleared, if he ticks it again. A hidden account without it is one he
-- hid himself, which a later choice never shows.
ALTER TABLE accounts ADD COLUMN unshared_at TEXT;
