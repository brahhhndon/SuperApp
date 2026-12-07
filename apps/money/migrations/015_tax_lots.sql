-- Plaid's tax lots per holding (added to Robinhood holdings Jun 18, 2026;
-- roadmap N21), kept exactly as sent: their cost and acquired date can fill
-- in what the 24-month activity window can't (21 of 24 stocks bought before
-- it). Stored whole until a real answer shows their shape.
ALTER TABLE holdings ADD COLUMN tax_lots TEXT;
