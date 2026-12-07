-- A trip planned privately is not in the partner's Money (the owner, 2026-11-12): Money keeps its own copy
-- of each trip's name and dates (so a past trip keeps its cost), and that copy must carry whether the Trip
-- section hides the trip from her. Set from the Trip section's list by `insights.remember_trip`, and at once
-- when the owner changes it (server/money_trips.py). 0 = shared, as every trip already is.
ALTER TABLE trips ADD COLUMN private INTEGER NOT NULL DEFAULT 0;
