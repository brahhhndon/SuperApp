-- Needs-you items answered from the bell without a change elsewhere to end
-- them: a price rise you expected, a card you paid off another way, an audit
-- finding, a pace warning snoozed for a week (signals.act, Nov 7). `until`
-- empty is for good; a date is a snooze.
CREATE TABLE dismissed (
  item_id TEXT PRIMARY KEY,
  until   TEXT,
  at      TEXT NOT NULL
);
