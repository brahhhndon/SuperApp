# Starting a trip in Notion by hand

The app makes a new trip for you (New trip, which makes the row, the databases and a day for each date). You can
also start one in Notion, and the app notices it: it looks at **Travel Plans** every thirty minutes
(`apps/trip/discovery.py`).

**What the app recognises**

1. A row in Travel Plans: a name and a date range. That is an *idea*: it is in the list and in Coming up, with
   no plan to open.
2. A row whose page has child databases titled **Itinerary** and **Places** is a *plan*. The optional ones, by
   title too: **Trip days**, **Crawls**, **Crawl stops**. A missing optional one just means that part is off.
3. The trip's own settings, from columns on its Travel Plans row: **Where**, **Time zone** (an IANA name like
   `Europe/Paris`), **Home base** (a place, so it has a pin) and **Currency** (`EUR`). A new trip made in the app
   fills them in; in Notion you fill them yourself. A plan without a time zone, home pin and currency reads as
   Mexico City's (with a warning in the log, and a warning on the trip in the list), so set them. A time zone that
   is not an IANA name, or a currency that is not a three-letter ISO code, is ignored the same way. The app also
   adds a sixth column, **App id**, a text column where it writes the tap's request id, so a Create that was
   retried finds its own row instead of making a second. Leave it alone.

**The easy way: let the app make the databases.** Add the row (name, dates and the four columns), then use
*Set up planning* on it in the app (`POST /api/trip/trips/{id}/setup`). It makes the same databases the New trip
does under your row, adopts any of those databases you already made, and never makes a second.

**By duplicating a trip's page.** In Notion, open a finished trip's page (not Mexico City's, if you want to keep it
as it was), choose ••• → Duplicate, move the copy into Travel Plans, rename it, delete the rows in its databases,
and set its dates and columns. The databases keep their names and their relations, so the app finds them. The
Itinerary's *Day* options are the old trip's dates: change them to the new ones (or delete them: the app writes
the Day it needs).

**What the app keeps for itself.** It never changes the *meaning* of a column. Each database's columns and the
select options the code reads by name (Places' *Type*, both *Categories*, *Kind*) are in `apps/trip/template.py`;
a test fails if the template stops carrying a column the code reads.

## Making a trip from the app instead (2026-11-11)

The Trip tab's **New trip** does all of the above for you: type a place and two dates, and the app fills the
time zone, currency and map pin from the place (geocoded by the server; each is a field you can still change),
writes the trip's row in Travel Plans, builds its page (Places, Itinerary, Trip days, Crawl stops, Crawls and a row
for each day) and shows the steps while it runs; a step that stops can be tried again or the trip moved to Notion's
trash. **Edit trip** changes its name, dates, time zone, currency and home pin (new dates add Trip days rows and
trash the rows of days that left, never a stop). Both are the owner's; the partner uses a trip but does not make or
change one. A trip with only a row in Travel Plans (made in Notion) shows **Set up planning**.
