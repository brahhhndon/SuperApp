-- Who made a trip, whether it is private, and the country it is in (the owner, 2026-11-12: "the partner can
-- see trip ideas. Give me an option to plan things out privately but it shouldn't be the default. Let
-- the partner also create trips ... add language and anything else helpful").
--
--   created_by  `me` or `partner`: the person whose request made the trip (core/attribution.current_person);
--               every trip that exists is the owner's (Mexico City, and whatever the watcher found).
--   private     1 = the partner cannot see the trip anywhere (trips.py applies it to every read, routes.py
--               answers 404, the mirror and Money leave it out of what she is given). 0 by default.
--   country     ISO 3166 alpha-2, from the geocode or the row's Country column: what the language, the
--               units, the emergency number and the plug default from (apps/trip/country.py).
--   units       `metric` or `imperial`, to override what the country says.
-- Nothing already stored changes meaning: an empty column is the default.
ALTER TABLE trips ADD COLUMN created_by TEXT NOT NULL DEFAULT 'me';
ALTER TABLE trips ADD COLUMN private    INTEGER NOT NULL DEFAULT 0;
ALTER TABLE trips ADD COLUMN country    TEXT;
ALTER TABLE trips ADD COLUMN units      TEXT;
