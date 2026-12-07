-- Bookings from mail, flight status, and transit times (2026-11-14, spec trip.md "Bookings").
--
-- bookings        a flight or a stay read from a labeled confirmation email (core/mail.py hands
--                 each one to apps/trip/bookings.py). `trip_id` NULL is the Unfiled tray: read by
--                 the model, or matching no trip by its dates, until the owner files it. Nothing
--                 here is in Notion: `stop_id` is set only when the owner pressed "Add to the
--                 itinerary" and edits.py wrote the stop. Only the few fields mail_extract keeps
--                 are stored, never the message.
--   state         unfiled | attached (on a trip, by its dates, or filed by the owner) |
--                 added (in the itinerary) | dismissed (the owner said to leave it)
--   how           what put it on the trip: dates, dates and city, or the owner
--   natural       the booking itself (confirmation, flight, day), so a change email updates the
--                 booking an earlier email made instead of adding a second
--
-- flight_status   the latest AeroAPI answer for each tracked flight (apps/trip/flights.py), and
--                 when it was asked, so the polls are spaced and a change is told once.
-- flight_calls    each AeroAPI call and what it cost, for the monthly budget.
-- transit_cache   Google Routes answers (apps/trip/transit.py), kept a week per leg and hour.

CREATE TABLE bookings (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id     TEXT NOT NULL,
    idx            INTEGER NOT NULL DEFAULT 0,
    kind           TEXT NOT NULL CHECK (kind IN ('flight', 'lodging')),
    natural        TEXT NOT NULL,
    fields_json    TEXT NOT NULL,
    source         TEXT NOT NULL DEFAULT '',
    trip_id        TEXT,
    suggested_trip TEXT,
    state          TEXT NOT NULL DEFAULT 'unfiled'
                   CHECK (state IN ('unfiled', 'attached', 'added', 'dismissed')),
    how            TEXT,
    stop_id        TEXT,
    subject        TEXT,
    received_at    TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (kind, natural)
);
CREATE INDEX bookings_trip ON bookings (trip_id, state);

CREATE TABLE flight_status (
    key            TEXT PRIMARY KEY,
    trip_id        TEXT NOT NULL,
    ident          TEXT NOT NULL,
    departs_at     TEXT NOT NULL,
    stop_id        TEXT,
    booking_id     INTEGER,
    data_json      TEXT,
    polls          INTEGER NOT NULL DEFAULT 0,
    polled_at      TEXT,
    changed_at     TEXT,
    error          TEXT
);

CREATE TABLE flight_calls (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    at             TEXT NOT NULL,
    month          TEXT NOT NULL,
    ident          TEXT NOT NULL,
    cents          REAL NOT NULL,
    ok             INTEGER NOT NULL
);
CREATE INDEX flight_calls_month ON flight_calls (month);

CREATE TABLE transit_cache (
    key            TEXT PRIMARY KEY,
    minutes        INTEGER,
    meters         INTEGER,
    fetched_at     TEXT NOT NULL
);
