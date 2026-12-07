-- A trip's own settings (2026-11-11), for the ones 009's `trips` table does not have yet.
--
-- 009 already holds `timezone`, `currency`, `home_lat`, `home_lon` and `home_label`. The section
-- read all of those, and the rest of what is particular to a place, from constants written for
-- Mexico City: the zone from `TRIP_TIMEZONE`, the stay's pin from outside.py, "pesos" and the
-- MXN-to-USD feed, "Mexico City" and "Ciudad de México" in the model prompts and the searches
-- (research.py, menu.py, calendar_sync.py), and the meal-time windows (hours.py). Each is a
-- column now, apps/trip/config.py resolves them, and every one is nullable: a trip with nothing
-- set behaves exactly as the section always has, Mexico City's values being the defaults.
-- Mexico City's own row is left empty on purpose, so it is the default by being unset, not by
-- a copy of the constants that could drift from them.
--
-- city         the city as a prompt names it ("Paris"); the trip's name when unset
-- local_city   its name in the local language, for searches and a calendar location
-- language     the local language ("French"): picks the local word a hours search uses
-- fx_quote     the currency a price is shown against; USD when unset
-- fx_rate      a rate set by hand (quote per one unit of `currency`); the feed is read when unset
-- meals        JSON {"dinner": [1170, 1320], ...}: minutes from midnight, only the windows this
--              trip changes (hours.py's table is the rest)

ALTER TABLE trips ADD COLUMN city       TEXT;
ALTER TABLE trips ADD COLUMN local_city TEXT;
ALTER TABLE trips ADD COLUMN language   TEXT;
ALTER TABLE trips ADD COLUMN fx_quote   TEXT;
ALTER TABLE trips ADD COLUMN fx_rate    REAL;
ALTER TABLE trips ADD COLUMN meals      TEXT;
