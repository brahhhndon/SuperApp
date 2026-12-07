-- "Names containing AMZN go to Shopping" (2026-11-06): a rule on the
-- bank's own words for a purchase, for a shop that comes through under many
-- names. A shop's own rule (`rules`) wins over one of these; the longest
-- matching words win among them.
CREATE TABLE name_rules (
  id          INTEGER PRIMARY KEY,
  pattern     TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(pattern) >= 3),
  category    TEXT NOT NULL REFERENCES categories(id) ON UPDATE CASCADE ON DELETE CASCADE,
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
