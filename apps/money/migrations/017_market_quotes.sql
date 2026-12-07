-- Finnhub's quote for each stock or fund held, and for SPY, once a day
-- (roadmap X12). The daily job (sync.py, 5:05am) asks after the holdings
-- are in, so `day` is the holdings day it goes with; at that hour `price` is
-- the last trading day's close and `change` that day's move. Finnhub's
-- free tier gives quotes but not past prices (its candles are premium), so
-- the S&P 500 line starts the first day this table was written.
--
-- Only symbols are ever sent: never a quantity, a value or an account.
-- A new table, so nothing that was here changes.
CREATE TABLE market_quotes (
  symbol      TEXT NOT NULL,
  day         TEXT NOT NULL,
  price       REAL NOT NULL,
  change      REAL,
  change_pct  REAL,
  prev_close  REAL,
  quote_time  INTEGER,
  fetched_at  TEXT NOT NULL,
  PRIMARY KEY (symbol, day)
);
