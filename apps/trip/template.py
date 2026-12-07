"""A trip's Notion databases, as data (2026-11-11).

The owner: new trips are made in the app, and a new trip needs "the thoroughness of the Mexico
City trip". Mexico City's databases were built by hand in Notion; this is their shape, read from
the live ones on 2026-11-11, so the app can make the same set under a new trip's page and every
feature that reads a Mexico City column (plan.py, guide.py, edits.py, hours.py, booking.py,
research.py, reminders.py) finds its column in a new trip too.

**What is left out, on purpose** (the owner's defaults): the Día de Muertos events database and
its Kind, Tag and Trip-days checkbox (a Mexico trip's); the per-friend text columns named
in `TRIP_FRIENDS` (plan.py reads them by name and treats a missing one as nobody having said anything);
and the options that belong to one trip or one city: Places' `Zone` (a city's neighborhoods) and
Itinerary's `Day` (a trip's dates) start empty, and the `From` options are only `Research`.
`Zone` and `Day` fill themselves: Notion adds a select option the first time a value is written
(proved by a live spike against Notion), and the app writes `Day` from the trip's
dates (`day_options`).

**Which are made, and in what order.** Places first (Itinerary and Crawl stops relate to it),
then Itinerary, Trip days, Crawl stops, and Crawls last: Crawls' `Stops` relation is the dual of
Crawl stops' `Crawl`, so making it creates that column. Every database is a child of the trip's
page, which is how sync.py finds them (by title under the page), and the watcher
(discovery.py) tells a plan from an idea by an Itinerary and a Places there.

**Views are not here.** The REST API makes a database with its default table view and has no
call for further views (the Notion MCP can add them, and a master template page can be
duplicated by hand: docs/trip-notion-by-hand.md). The app never reads a view.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

# The order the databases are made in: a relation needs its target to exist.
ORDER = ("places", "itinerary", "days", "crawl_stops", "crawls")

# What each is called on the trip's page: sync.py finds the guide's databases by these titles.
TITLES = {"places": "Places", "itinerary": "Itinerary", "days": "Trip days",
          "crawl_stops": "Crawl stops", "crawls": "Crawls"}


class Prop(NamedTuple):
    name: str
    type: str                                   # Notion's own property type name
    options: Tuple[Tuple[str, str], ...] = ()   # select / multi_select: (name, color)
    format: str = "number"                      # number
    to: Optional[str] = None                    # relation: the database it points at
    dual: Optional[str] = None                  # relation: the column it makes on the other side


class Database(NamedTuple):
    title: str
    properties: Sequence[Prop]


def title(name: str) -> Prop:
    return Prop(name, "title")


def text(name: str) -> Prop:
    return Prop(name, "rich_text")


def number(name: str, fmt: str = "number") -> Prop:
    return Prop(name, "number", format=fmt)


def select(name: str, options: Sequence[Tuple[str, str]] = ()) -> Prop:
    return Prop(name, "select", tuple(options))


def multi(name: str, options: Sequence[Tuple[str, str]] = ()) -> Prop:
    return Prop(name, "multi_select", tuple(options))


def date_(name: str) -> Prop:
    return Prop(name, "date")


def check(name: str) -> Prop:
    return Prop(name, "checkbox")


def url(name: str) -> Prop:
    return Prop(name, "url")


def phone(name: str) -> Prop:
    return Prop(name, "phone_number")


def files(name: str) -> Prop:
    return Prop(name, "files")


def place(name: str) -> Prop:
    return Prop(name, "place")


def relation(name: str, to: str, dual: Optional[str] = None) -> Prop:
    return Prop(name, "relation", to=to, dual=dual)


DATABASES: Dict[str, Database] = {
    'places': Database(
        'Places',
        [
        text('Reservation window'),
        text('Verify notes'),
        select('Platform', [
            ('OpenTable', 'red'), ('Tock', 'purple'), ('Resy', 'orange'), ('CoverManager', 'blue'),
            ('Ticketmaster', 'blue'), ('Delta', 'gray'), ('WhatsApp', 'green'),
            ('Phone', 'default'), ('Email', 'default'), ('Instagram', 'pink'),
            ('Venue website', 'brown'), ('Tour operator', 'yellow'), ('Walk-in', 'default'),
        ]),
        text('Typical wait'),
        number('Party size'),
        select('Pick', [
            ('⭐ Standout', 'yellow'), ('More', 'gray'),
        ]),
        text('Neighborhood'),
        multi('Michelin 2026', [
            ('★★', 'red'), ('★', 'orange'), ('Bib Gourmand', 'yellow'), ('Recommended', 'gray'),
            ('Green Star', 'green'),
        ]),
        select('Status', [
            ('Want to go', 'blue'), ('Booked', 'yellow'), ('Been', 'green'), ('Skip', 'gray'),
        ]),
        date_('Cancel by'),
        place('Location'),
        multi('Good for', [
            ('Breakfast', 'yellow'), ('Lunch', 'orange'), ('Dinner', 'red'),
            ('Late night', 'purple'),
        ]),
        text('Cancellation policy'),
        number('Walk (min)'),
        number('Review count'),
        date_('Reservation time'),
        select('Walk-in', [
            ('Walk-in only', 'blue'), ('Book ahead', 'red'), ('Either', 'green'),
            ('Unknown', 'gray'),
        ]),
        text('Accolades'),
        url('Booking link'),
        select('Reservation status', [
            ('Booked', 'green'), ('Reconfirmed', 'green'), ('Requested', 'yellow'),
            ('Waitlist', 'orange'), ('Not booked', 'red'), ('Sold out', 'gray'),
            ('Walk-in', 'blue'), ('Not needed', 'default'), ('Cancelled', 'gray'),
        ]),
        text('Closed on trip days'),
        multi('Signals', [
            ('On all 3 lists', 'red'), ('On 2 lists', 'orange'), ("A friend's favorite", 'yellow'),
            ('Research pick', 'gray'),
        ]),
        text('Deposit'),
        number('Google rating'),
        text('Dress code'),
        text('50 Best 2026'),
        select('Zone', []),
        check('Reserve'),
        text('Hours'),
        multi('From', [
            ('Research', 'gray'),
        ]),
        text('Review summary'),
        text('Price per person'),
        number('Score'),
        select('Type', [
            ('Tacos & street food', 'orange'), ('Restaurants', 'red'), ('Cafés', 'brown'),
            ('Panaderías & sweets', 'yellow'), ('Bars & cantinas', 'pink'),
            ('Music & dancing', 'purple'), ('Sights & museums', 'blue'),
            ('Parks & plazas', 'green'), ('Mercados', 'green'), ('Shops', 'gray'),
            ('Spas & wellness', 'default'), ('Day trips', 'blue'), ('Other', 'default'),
        ]),
        text('Notes'),
        date_('Verified'),
        multi('Tags', [
            ('Rooftop', 'yellow'), ('Saturdays', 'green'), ('Sundays', 'green'),
            ('Centro walk', 'red'), ('Limited hours', 'gray'),
        ]),
        url('Manage booking'),
        url('Google Maps'),
        multi('Categories', [
            ('Restaurant', 'red'), ('Fine dining', 'red'), ('Taquería', 'orange'),
            ('Street food', 'orange'), ('Seafood', 'blue'), ('Breakfast & brunch', 'yellow'),
            ('Café', 'brown'), ('Bakery', 'yellow'), ('Dessert & sweets', 'pink'),
            ('Market', 'green'), ('Cocktail bar', 'purple'), ('Speakeasy', 'purple'),
            ('Wine bar', 'purple'), ('Mezcalería', 'purple'), ('Cantina', 'pink'),
            ('Pulquería', 'pink'), ('Beer bar', 'brown'), ('Rooftop', 'yellow'),
            ('Club', 'purple'), ('Live music', 'purple'), ('Dance hall', 'purple'),
            ('Museum', 'blue'), ('Gallery', 'blue'), ('Historic site', 'gray'),
            ('Architecture', 'gray'), ('Church', 'gray'), ('Archaeological site', 'brown'),
            ('Performance venue', 'blue'), ('Park', 'green'), ('Plaza', 'green'),
            ('Garden', 'green'), ('Shop', 'gray'), ('Design & fashion', 'gray'),
            ('Bookstore', 'gray'), ('Crafts & artisan', 'orange'), ('Spa & wellness', 'default'),
            ('Hotel', 'default'), ('Day trip', 'blue'), ('Event', 'orange'),
            ('Tour & activity', 'orange'), ('Sports', 'red'),
        ]),
        phone('Phone'),
        number('Km'),
        url('Instagram'),
        number('Walk stop'),
        check('Open late'),
        multi('Lists', [
            ('Top 10 must-do', 'red'), ('Splurge', 'purple'),
        ]),
        select('Payment', [
            ('Cash only', 'orange'), ('Cards', 'green'), ('Cards (cash preferred)', 'yellow'),
            ('Unknown', 'gray'),
        ]),
        text('Order this'),
        text('Holiday hours'),
        url('Website'),
        text('Confirmation #'),
        text('How to book'),
        select('Priority', [
            ('🥇 Must', 'red'), ('🥈 Worth it', 'orange'), ('🥉 If nearby', 'yellow'),
        ]),
        text('Last check'),
        select('Price', [
            ('$', 'green'), ('$$', 'yellow'), ('$$$', 'orange'), ('$$$$', 'red'),
        ]),
        title('Name'),
        ],
    ),
    'itinerary': Database(
        'Itinerary',
        [
        date_('Reconfirm by'),
        date_('Date'),
        select('Reservation status', [
            ('Booked', 'green'), ('Reconfirmed', 'green'), ('Requested', 'yellow'),
            ('Waitlist', 'orange'), ('Not booked', 'red'), ('Sold out', 'gray'),
            ('Walk-in', 'blue'), ('Not needed', 'default'), ('Cancelled', 'gray'),
        ]),
        text('Address'),
        text('Hours check'),
        check('Optional'),
        text('Time'),
        date_('Verified'),
        select('Booking', [
            ('To book', 'red'), ('Booked', 'green'), ('No booking needed', 'gray'),
        ]),
        multi('Who', [
            ((os.environ.get('ACCESS_OWNER_NAME') or '').strip()[:40] or 'Owner', 'blue'),
            ((os.environ.get('ACCESS_PARTNER_NAME') or '').strip()[:40] or 'Partner', 'pink'),
        ]),
        url('Manage booking'),
        text('Name on booking'),
        text('Confirmation'),
        text('Cancellation policy'),
        text('Calendar clash'),
        select('Day', []),
        text('Notes'),
        text('Cost'),
        text('Getting there'),
        date_('Cancel by'),
        text('Backup'),
        files('Tickets'),
        select('Indoor/outdoor', [
            ('Indoor', 'blue'), ('Outdoor', 'green'), ('Mixed', 'yellow'),
        ]),
        text('Booking contact'),
        url('Link'),
        select('Kind', [
            ('Eat', 'red'), ('Drink', 'pink'), ('See', 'blue'), ('Do', 'green'),
            ('Shop', 'yellow'), ('Event', 'pink'),
        ]),
        number('Order'),
        multi('Categories', [
            ('Restaurant', 'red'), ('Fine dining', 'red'), ('Taquería', 'orange'),
            ('Street food', 'orange'), ('Seafood', 'blue'), ('Breakfast & brunch', 'yellow'),
            ('Café', 'brown'), ('Bakery', 'yellow'), ('Dessert & sweets', 'pink'),
            ('Market', 'green'), ('Cocktail bar', 'purple'), ('Speakeasy', 'purple'),
            ('Wine bar', 'purple'), ('Mezcalería', 'purple'), ('Cantina', 'pink'),
            ('Pulquería', 'pink'), ('Beer bar', 'brown'), ('Rooftop', 'yellow'),
            ('Club', 'purple'), ('Live music', 'purple'), ('Dance hall', 'purple'),
            ('Museum', 'blue'), ('Gallery', 'blue'), ('Historic site', 'gray'),
            ('Architecture', 'gray'), ('Church', 'gray'), ('Archaeological site', 'brown'),
            ('Performance venue', 'blue'), ('Park', 'green'), ('Plaza', 'green'),
            ('Garden', 'green'), ('Shop', 'gray'), ('Design & fashion', 'gray'),
            ('Bookstore', 'gray'), ('Crafts & artisan', 'orange'), ('Spa & wellness', 'default'),
            ('Hotel', 'default'), ('Day trip', 'blue'), ('Event', 'orange'),
            ('Tour & activity', 'orange'), ('Sports', 'red'), ('Flight', 'gray'),
        ]),
        text('Deposit'),
        number('Party size'),
        relation('Place', 'places'),
        number('Duration (min)'),
        select('Platform', [
            ('OpenTable', 'red'), ('Tock', 'purple'), ('Resy', 'orange'), ('CoverManager', 'blue'),
            ('Ticketmaster', 'blue'), ('Delta', 'gray'), ('WhatsApp', 'green'),
            ('Phone', 'default'), ('Email', 'default'), ('Instagram', 'pink'),
            ('Venue website', 'brown'), ('Tour operator', 'yellow'), ('Walk-in', 'default'),
        ]),
        text('Confirmation #'),
        text('Bring'),
        title('Stop'),
        ],
    ),
    'days': Database(
        'Trip days',
        [
        text('Calendar'),
        number('High (°F)'),
        number('Order'),
        text('Events'),
        number('Low (°F)'),
        text('Forecast'),
        text('Sunrise / sunset'),
        date_('Date'),
        text('Bookings'),
        text('Warning'),
        number('Rain chance (%)'),
        text('Headline'),
        text('Closures'),
        title('Day'),
        ],
    ),
    'crawl_stops': Database(
        'Crawl stops',
        [
        relation('Place', 'places'),
        number('Step'),
        text('Tip'),
        title('Stop'),
        ],
    ),
    'crawls': Database(
        'Crawls',
        [
        text('Emoji'),
        relation('Stops', 'crawl_stops', dual='Crawl'),
        text('When'),
        number('Order'),
        title('Name'),
        ],
    ),
}


# ── Travel Plans' own columns (the trip's row) ───────────────────────────────

# Added to Travel Plans once, only where absent; an old row simply leaves them blank. The app reads
# them back for a trip started in Notion (trips.row_config) and writes them for one it makes.
TRAVEL_PLANS_COLUMNS: Tuple[Prop, ...] = (
    text("Where"),
    text("Time zone"),
    place("Home base"),
    text("Currency"),
    select("Status", [("Idea", "gray"), ("Planning", "blue"), ("Booked", "green")]),
    # The app's own mark on a row it made, written with the row: a Create whose answer was lost is found
    # by it, so the next try does not make a second row. Left blank on every row the owner makes.
    text("App id"),
    # What a country says of a trip (country.py), set when the trip is made and read back for a trip started in
    # Notion, and whether the partner may see it (`Private`: a checked row is hidden from her everywhere).
    text("Language"),
    text("Country"),
    select("Units", [("metric", "gray"), ("imperial", "blue")]),
    check("Private"),
)


# ── Turning the data into Notion's request shapes ────────────────────────────

def day_label(day: date) -> str:
    """The Day column's own spelling, as edits.day_label has it: 'Fri Oct 23'."""
    return "{} {} {}".format(day.strftime("%a"), day.strftime("%b"), day.day)


def days_between(start: date, end: date, limit: int = 120) -> List[date]:
    """Every date of a trip, start to end inclusive; refuses one longer than `limit` days."""
    if end < start:
        raise ValueError("the trip ends before it starts")
    count = (end - start).days + 1
    if count > limit:
        raise ValueError("a trip of {} days is more than the {} the app plans in one trip".format(count, limit))
    return [start + timedelta(days=i) for i in range(count)]


MAX_OPTIONS = 100        # Notion refuses a request array of more than 100: a select made with more fails the whole step


def day_options(start: date, end: date) -> List[Tuple[str, str]]:
    """Itinerary's `Day` options for a trip: one per date, the colors cycling. A trip of more days than
    Notion takes at once (MAX_OPTIONS) has none: Notion adds an option the first time a day is written,
    which the live spike found it to do, so the column fills as the trip is planned."""
    colors = ("blue", "green", "orange", "purple", "pink", "yellow", "red", "brown")
    days = days_between(start, end)
    if len(days) > MAX_OPTIONS:
        return []
    return [(day_label(d), colors[i % len(colors)]) for i, d in enumerate(days)]


def _options(options: Sequence[Tuple[str, str]]) -> List[Dict[str, str]]:
    return [{"name": name, "color": color} for name, color in options]


def property_body(prop: Prop, targets: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """One property as Notion's create-database request writes it. `targets` maps a database
    key to its data source id, for a relation to a database already made."""
    t = prop.type
    if t in ("select", "multi_select"):
        return {t: {"options": _options(prop.options)}}
    if t == "number":
        return {"number": {"format": prop.format}}
    if t == "relation":
        target = (targets or {}).get(prop.to or "")
        if not target:
            raise ValueError("{} points at {!r}, which has not been made yet".format(prop.name, prop.to))
        if prop.dual:
            return {"relation": {"data_source_id": target, "dual_property": {"synced_property_name": prop.dual}}}
        return {"relation": {"data_source_id": target, "single_property": {}}}
    return {t: {}}


def properties_body(key: str, targets: Optional[Dict[str, str]] = None,
                    days: Optional[Sequence[Tuple[str, str]]] = None) -> Dict[str, Any]:
    """`initial_data_source.properties` for one database. `days` are Itinerary's Day options."""
    out: Dict[str, Any] = {}
    for prop in DATABASES[key].properties:
        if key == "itinerary" and prop.name == "Day" and days is not None:
            prop = prop._replace(options=tuple(days))
        out[prop.name] = property_body(prop, targets)
    return out


def names(key: str) -> List[str]:
    return [p.name for p in DATABASES[key].properties]


def option_names(key: str, column: str) -> List[str]:
    """The choices of a select column of a template database ('places', 'Type'): what the app may
    write into it without making a new option."""
    for p in DATABASES[key].properties:
        if p.name == column:
            return [name for name, _ in p.options]
    return []
