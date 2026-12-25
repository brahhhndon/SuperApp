# Trip

Trip is a mode of Today while a trip is active (see `navigation-and-objects.md`), and a Trips library otherwise. It combines itinerary and map with travel time between stops, bookings built from forwarded emails, and day headers with a next-activity button that opens the right app.

## Phone (Trip mode, tabs Plan · Places · Bookings)

**Plan**
- Day strip (scrolls sideways on its own; the page never swipes between days, which would fight the edge-swipe Back).
- Day header: high and low, sunset, any tip, local time zone.
- Pinned Now / Next card: current stop; next stop with "leave by 14:20 · 18 min Metro"; a Go button that opens the default app; long-press (and a visible menu button) to choose Apple Maps, Google Maps, Citymapper or Uber via the link builder.
- Stops grouped Morning · Afternoon · Night, leg times between them, passed stops folded into "3 done".
- No map on this tab, so Now / Next and the stops get the screen.

**Places**
- Map (Leaflet) with numbered pins joined in visiting order, and a non-modal place sheet that never covers the selected pin. List toggle.
- Place detail is the shared Place detail (with "Appears in").

**Bookings**
- Parsed confirmations (Gmail, [phase 4]; until then entered by hand) and an Unfiled tray for anything that couldn't be read. Each booking holds its confirmation number and any QR code, cached for offline.
  (2026-11-14, built: on the Book tab as "From your email", apps/trip/bookings.py. schema.org flights and stays on one trip's dates attach to it, the city breaking a tie; what the model read, or what matches no one trip, waits in the owner-only Unfiled tray with a suggested trip. Nothing reaches Notion until he presses Add to the itinerary and confirms the preview, which goes through edits.py. A flight in the next 48 hours shows FlightAware's gate, delay or cancellation (apps/trip/flights.py, `AEROAPI_KEY`), pushed on change, and a delay moves its calendar alerts. Leg times between stops and "Leave by" use Google Routes' transit time where `GOOGLE_MAPS_API_KEY` has the Routes API, the walk otherwise (apps/trip/transit.py). QR codes are not read yet.)
  (2026-12-24: an email that changes or cancels a booking already in the itinerary changes its stop too. Read from the sender's schema.org data, the stop is updated in Notion at once and the phone is told once; read by a model, it waits on the booking's row for Update the itinerary or Leave it. A time the owner set on the stop himself is never written over: that is an offer as well. A stop he deleted is not made again. A rescheduled flight, under a new number or day, takes over the old one's stop. Alerts and the calendar leave out what is cancelled and follow a change Notion has not taken yet.)

**Helpers**
- Show driver: full-screen card with the address in Spanish, neighborhood and a landmark in large type.
- Phrase card and a quick peso ⇄ dollar figure.

**Offline pack (T−3 checklist)**
- Download the area in Apple Maps (gives offline transit directions).
- The app pre-caches the trip, bookings, places and a map tiles (not built); shows "Ready offline" when done. Tickets are not in the pack (2026-12-24): the card names the stops whose tickets need a connection, and says "Ready, except tickets".

## Desktop

Three columns: days on the left, the itinerary in the middle, a large map on the right. Drag a stop between days (with a "Move to day…" menu as the tap alternative); leg times update.

## Out of scope

Route optimization (stops are fixed around reservations).

## Acceptance criteria

- [ ] Trip mode starts the day before departure and ends after the last day, with header and accessory indicators.
- [ ] With the network disabled after the offline pack, Plan, Places (map tiles from the extract), Bookings and Show driver all work. (2026-10-28: the pack is a checklist on More with "Ready offline"; Plan, Places, Bookings and Show driver read the saved copy. Map tiles are not packed: OpenStreetMap forbids bulk download, so Apple Maps' offline map is the checklist's step for that.)
- [ ] Now / Next updates from the frozen clock in tests: current, next, leave-by.
- [ ] Go opens the default app; the chooser lists four apps with correct deep links (unit-tested link builder).
- [ ] The Leaflet map is never inside `<Activity>`; switching tabs keeps it mounted and hidden with CSS.
- [ ] The place sheet on the map is non-modal and never covers the selected pin.
