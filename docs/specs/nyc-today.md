# NYC Today

With about 35 sources, density wins. Use The Skint's row anatomy as the default, Dice's in-place tag filters, a map view, follows, and one row per event however many sources list it.

## Phone

- **Date strip:** Tonight · Tomorrow · This weekend · then dates.
- **Tag row:** When, Area, Category, Free, and Filters (with a count).
- **Filters sheet:** category or genre, price, area, time of day, sources. The button shows the result count ("Show 42") and commits as a batch; results don't change under the sheet.
- **Rows (Skint layout):** time (tabular), bold title, one-line blurb, venue · area, price, small poster thumbnail, "3 sources" chip, save star; status pill for sold out or waitlist.
- **Ongoing** exhibitions fold into one row per day.
- **List | Map** toggle.
- **Detail:** date, time, venue and lineup first; every source link; Save, Add to calendar, Directions (link builder).

## Desktop

Filter rail on the left (updates live), list in the middle, detail on the right; `List | Split | Map` view chips switch between the list, side-by-side list + detail (`--large`, ≥ 1200px), and the map view (replacing the list below `--expanded` 840px, and pairing map + list from `--expanded` up).

## Data

- **De-duplication:** match on source ID plus start time, else normalized title + start time + venue. Keep the longest description, fill gaps from duplicates, keep every source link and a duplicate count.
- **Saved events** become Plans (if dated) and appear in Today and on the one-way SuperApp Google Calendar, plus an "Add to Google" link per event.
- **Follows:** following a venue or artist puts their new announcements in the morning brief.
- **Presets:** saved filter sets ("Tonight near home", "Free this weekend"). Filter state lives in the URL. Past events disappear on their own.
- **Saved events:** removing one says so with Undo, which keeps it again with the words and status it had.
- **Left open past midnight:** on coming back, a day that has passed moves on to today and looks only for a saved answer; it never searches by itself. A weekend, or an earlier day you chose, stays.

## Out of scope

Social features (friends going).

## Acceptance criteria

- [ ] De-duplication unit tests with fixtures from at least three sources listing the same event.
- [x] On the phone, changing filters in the sheet doesn't change the list until "Show N"; the count is accurate.
- [x] Filter state round-trips through the URL (reload restores it).
- [ ] Saving a dated event creates a Plan and shows in Today; [phase 4] it also writes the calendar event.
- [ ] The list stays smooth with 500 rows (`content-visibility: auto` or virtualization), within the INP budget.
