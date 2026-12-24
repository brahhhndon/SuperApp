-- The day a trade was made, where the brokerage gives it (Plaid's transaction_datetime). `date` is the
-- posting date, typically the day it settles: a sale on December 31 posts in January, and a tax year,
-- a lot's term and the wash-sale window all go by the trade.
ALTER TABLE investment_activity ADD COLUMN traded_on TEXT;
