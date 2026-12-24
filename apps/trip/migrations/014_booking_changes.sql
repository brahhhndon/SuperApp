-- A booking that changes after it is in the itinerary (2026-12-24, bookings.py "A change to a booking").
--
--   stop_json     the stop as this app last wrote it for the booking (day, minute, Time, name, notes, cancelled),
--                 so a time the owner has since changed by hand is told apart and never overwritten
--   change_json   the latest change an email made to a booking whose stop is in the itinerary: what it says, the
--                 fields it read, and whether the stop was updated (applied), waits for his tap (offered), or
--                 he left it as it was (left)

ALTER TABLE bookings ADD COLUMN stop_json TEXT;
ALTER TABLE bookings ADD COLUMN change_json TEXT;
