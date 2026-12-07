-- Where we're staying (stay.py): the trip page's 🏠 callout, as JSON
-- {address, note}, read with each sync. Null when there is no such callout.
ALTER TABLE syncs ADD COLUMN stay TEXT;
