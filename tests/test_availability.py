"""Check now's reader, against a fake Resy built from what the real one sent.

The shapes here are the real ones: `3/venue` answering `{"id": {"resy": …}}`
and `4/find` answering `results.venues[].slots[]` with `date.start` and
`config.type`, as returned for Le Bernardin on 2026-10-21. OpenTable's
answers are the shapes Apify's clearpath~opentable-availability-api returned
for Contramar and Sartoria the same day. No test reaches the
network (tests/conftest.py blocks real sockets).
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from core import availability as av


def slot(start, kind="Dining Room"):
    return {"date": {"start": start, "end": start}, "config": {"type": kind, "id": 1, "token": "SECRET-TOKEN"},
            "size": {"min": 1, "max": 2}}


class FakeResy:
    def __init__(self, slots=None, venue_status=200, find_status=200, key_ok=("TESTKEY0TESTKEY0TESTKEY0TESTKEY0",),
                 offered=True, last_day="2026-12-02", scheduled=None):
        self.slots = slots if slots is not None else []
        self.last_day = last_day
        self.scheduled = scheduled
        self.offered = offered
        self.venue_status = venue_status
        self.find_status = find_status
        self.key_ok = set(key_ok)
        self.calls = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.url.host, request.url.path, dict(request.url.params)))
        auth = request.headers.get("authorization", "")
        if request.url.host == "api.resy.com":
            assert "x-resy-auth-token" not in request.headers, "a check must never sign in"
            assert request.headers.get("origin") == "https://resy.com"
            if not any(k in auth for k in self.key_ok):
                return httpx.Response(401, json={"message": "bad key"})
            if request.url.path == "/3/venue":
                if self.venue_status != 200:
                    return httpx.Response(self.venue_status, json={})
                return httpx.Response(200, json={"id": {"resy": 1387}, "name": "Le Bernardin"})
            if request.url.path == "/4/venue/calendar":
                # The shape Resy sent for Golden Diner, 2026-11-03.
                body = {"scheduled": [{"date": "2026-12-02", "inventory": {"reservation": "available"}}]}
                if self.scheduled is not None:
                    body["scheduled"] = self.scheduled
                if self.last_day is not None:
                    body["last_calendar_day"] = self.last_day
                return httpx.Response(200, json=body)
            if request.url.path == "/4/find":
                if self.find_status != 200:
                    return httpx.Response(self.find_status, text="")
                return httpx.Response(200, json={"results": {"venues": [
                    {"venue": {"name": "Le Bernardin"}, "slots": self.slots}] if self.offered else []}})
        if request.url.host == "resy.com" and request.url.path == "/":
            return httpx.Response(200, text='<script src="modules/app.abc123.js"></script>')
        if request.url.host == "resy.com" and request.url.path == "/modules/app.abc123.js":
            return httpx.Response(200, text='x={apiKey:"NEWKEYNEWKEYNEWKEYNEWKEYNEWKEY12"}')
        return httpx.Response(404)

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle))


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(av, "_resy_venues", {})
    monkeypatch.setattr(av, "_resy_key_override", None)
    # As deployed: the public web key in the environment (RESY_API_KEY).
    monkeypatch.setenv("RESY_API_KEY", "TESTKEY0TESTKEY0TESTKEY0TESTKEY0")
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    monkeypatch.delenv("CITY_SOLVER_URL", raising=False)
    monkeypatch.setattr(av, "_tock_session", {})
    monkeypatch.setattr(av, "_tock_pages", {})


URL = "https://resy.com/cities/new-york-ny/venues/le-bernardin"


class TestWhichLinks:
    def test_resy_pages_in_both_spellings(self):
        assert av.resy_page(URL) == {"city": "new-york-ny", "slug": "le-bernardin"}
        assert av.resy_page("https://resy.com/cities/new-york-ny/carbone?date=2026-11-02") == {
            "city": "new-york-ny", "slug": "carbone"}

    def test_search_and_city_pages_are_not_checkable(self):
        assert not av.supported("https://resy.com/cities/new-york-ny")
        assert not av.supported("https://resy.com/cities/new-york-ny/search?query=x")
        assert "search or city page" in av.why_not("https://resy.com/cities/new-york-ny")

    def test_other_platforms_say_why(self):
        assert av.platform_of("https://www.opentable.com.mx/r/sartoria-ciudad-de-mexico") == "opentable"
        assert av.platform_of("https://www.exploretock.com/quintonil") == "tock"
        assert not av.supported("https://www.opentable.com/r/contramar-ciudad-de-mexico")
        assert "APIFY_TOKEN" in av.why_not("https://www.opentable.com/r/contramar-ciudad-de-mexico")
        assert "CITY_SOLVER_URL" in av.why_not("https://www.exploretock.com/quintonil")
        assert av.why_not(None) == "There is no booking link to check."


class TestResy:
    def test_the_nights_times_and_nothing_secret(self):
        fake = FakeResy(slots=[slot("2026-11-04 22:30:00"), slot("2026-11-04 18:00:00"),
                               slot("2026-11-04 18:00:00"), slot("2026-11-05 00:15:00"),
                               slot("2026-11-04 19:30:00", "Bar")])
        result = av.check(URL, date(2026, 11, 4), 2, http=fake.client())
        assert [(s.time, s.kind) for s in result.slots] == [
            ("18:00", "Dining Room"), ("19:30", "Bar"), ("22:30", "Dining Room")]
        assert result.venue == "Le Bernardin"
        assert [s.time for s in result.between("18:00", "20:00")] == ["18:00", "19:30"]
        assert "SECRET-TOKEN" not in repr(result.as_dict())
        find = [c for c in fake.calls if c[1] == "/4/find"][0][2]
        assert find == {"lat": "0", "long": "0", "day": "2026-11-04", "party_size": "2", "venue_id": "1387"}

    def test_the_venue_id_is_remembered(self):
        fake = FakeResy()
        av.check(URL, date(2026, 11, 4), 2, http=fake.client())
        av.check(URL, date(2026, 11, 5), 2, http=fake.client())
        assert [c[1] for c in fake.calls].count("/3/venue") == 1

    def test_a_known_venue_id_skips_the_lookup(self):
        fake = FakeResy(slots=[slot("2026-11-04 19:00:00")])
        result = av.check(URL, date(2026, 11, 4), 2, http=fake.client(), venue_id="1387")
        assert [c[1] for c in fake.calls] == ["/4/find"]
        assert result.venue_id == "1387"

    def test_nothing_open_is_an_answer(self):
        # A closed night comes back as the venue with no slots (Le Bernardin,
        # Sun 2026-10-25, asked for real): listed, nothing open.
        result = av.check(URL, date(2026, 11, 4), 2, http=FakeResy(slots=[]).client())
        assert result.slots == [] and result.summary() == "nothing" and result.state == "none"

    def test_no_venue_at_all_is_not_an_empty_night(self):
        result = av.check(URL, date(2026, 11, 4), 2, http=FakeResy(offered=False).client())
        assert result.state == "unlisted" and not result.listed
        assert result.summary() == "not bookable on Resy" and "isn't taking bookings" in result.note

    def test_a_link_resy_does_not_know(self):
        with pytest.raises(av.LinkUnknown, match="booking link may be wrong"):
            av.check(URL, date(2026, 11, 4), 2, http=FakeResy(venue_status=404).client())

    def test_resy_down_is_a_failure_to_retry(self):
        with pytest.raises(av.CheckFailed, match="answered 500"):
            av.check(URL, date(2026, 11, 4), 2, http=FakeResy(find_status=500).client())

    def test_a_changed_key_is_read_again_from_resys_own_script(self):
        fake = FakeResy(slots=[slot("2026-11-04 19:00:00")], key_ok=("NEWKEYNEWKEYNEWKEYNEWKEYNEWKEY12",))
        result = av.check(URL, date(2026, 11, 4), 2, http=fake.client())
        assert [s.time for s in result.slots] == ["19:00"]
        assert ("resy.com", "/modules/app.abc123.js", {}) in fake.calls

    def test_without_a_configured_key_the_first_check_reads_it_first(self, monkeypatch):
        monkeypatch.delenv("RESY_API_KEY")
        fake = FakeResy(slots=[slot("2026-11-04 19:00:00")], key_ok=("NEWKEYNEWKEYNEWKEYNEWKEYNEWKEY12",))
        result = av.check(URL, date(2026, 11, 4), 2, http=fake.client())
        assert [s.time for s in result.slots] == ["19:00"]
        # resy.com's page and script first, then every API call with the key.
        assert [c[:2] for c in fake.calls[:2]] == [("resy.com", "/"), ("resy.com", "/modules/app.abc123.js")]
        assert all(host != "api.resy.com" for host, _p, _q in fake.calls[:2])

    def test_party_size_is_bounded(self):
        with pytest.raises(av.CannotCheck, match="1 to 20"):
            av.check(URL, date(2026, 11, 4), 0)

    def test_a_time_shared_by_two_experiences_is_said_once(self):
        result = av.Result(platform="tock", day=date(2026, 11, 6), party=2,
                           slots=[av.Slot("12:00", "Dining Room"), av.Slot("12:00", "Lunch Tray"), av.Slot("14:00", "x")])
        assert result.summary() == "12:00pm (noon), 2:00pm"

    def test_the_summary_caps_a_long_list(self):
        result = av.Result(platform="resy", day=date(2026, 11, 4), party=2,
                           slots=[av.Slot("{:02d}:00".format(h)) for h in range(8, 23)])
        assert result.summary(3) == "8:00am, 9:00am, 10:00am (+12 more)"


OT = "https://www.opentable.com/r/contramar-ciudad-de-mexico"


class FakeApify:
    def __init__(self, item=None, status=201):
        self.item = item
        self.status = status
        self.calls = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        import json

        assert request.url.host == "api.apify.com"
        self.calls.append((request.url.path, dict(request.url.params), json.loads(request.content),
                           request.headers.get("authorization")))
        if self.status != 201:
            return httpx.Response(self.status, json={"error": {"type": "x"}})
        return httpx.Response(201, json=[self.item] if self.item is not None else [])

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle))


def ot_item(status="available", slots=(), message=None):
    if message is None:
        message = {"invalid_request": "Could not resolve restaurant URL",
                   "sold_out": "The restaurant is not taking reservations on this date."}.get(status, "")
    # The fields a real answer carries when OpenTable knows the restaurant
    # (Pujol's, 2026-10-21): its details, party limits and booking window.
    return {"status": status, "statusMessage": message,
            "name": "Contramar", "restaurantId": 1026169,
            "restaurant": {"id": 1026169, "city": "Mexico City"}, "minPartySize": 1, "maxPartySize": 10,
            "bookingWindowDays": 30,
            "slots": [{"startTime": t, "seating": k, "token": "BOOKING-TOKEN", "hash": "BOOKING-HASH"} for t, k in slots]}


class TestOpenTable:
    @pytest.fixture(autouse=True)
    def token(self, monkeypatch):
        monkeypatch.setenv("APIFY_TOKEN", "apify_api_" + "x" * 36)

    @pytest.mark.parametrize("given,page", [
        ("https://www.opentable.com.mx/r/sartoria-ciudad-de-mexico",
         "https://www.opentable.com/r/sartoria-ciudad-de-mexico"),
        ("https://www.opentable.com/single.aspx?rid=1056760&lang=es-MX",
         "https://www.opentable.com/restaurant/profile/1056760"),
        ("https://www.opentable.com/restref/client/?restref=1026169", "https://www.opentable.com/restaurant/profile/1026169"),
        ("https://www.opentable.com/corazon-de-maguey", "https://www.opentable.com/corazon-de-maguey"),
        ("https://www.opentable.com/s?term=tacos", None),
        ("https://www.opentable.com/metro/mexico-city-restaurants", None),
    ])
    def test_which_pages_and_how_they_are_asked_for(self, given, page):
        assert av.opentable_page(given) == page
        assert av.supported(given) is (page is not None)

    def test_without_a_token_nothing_is_sent(self, monkeypatch):
        monkeypatch.delenv("APIFY_TOKEN")
        fake = FakeApify()
        with pytest.raises(av.CannotCheck, match="APIFY_TOKEN"):
            av.check(OT, date(2026, 10, 27), 2, http=fake.client())
        assert fake.calls == []

    def test_the_nights_times_and_nothing_that_books(self):
        fake = FakeApify(ot_item(slots=[("2026-10-27T14:00", "Terrace"), ("2026-10-27T13:30", "Standard"),
                                        ("2026-10-27T13:30", "Standard"), ("2026-10-28T13:00", "Standard")]))
        result = av.check(OT, date(2026, 10, 27), 2, http=fake.client())
        assert [(s.time, s.kind) for s in result.slots] == [("13:30", "Standard"), ("14:00", "Terrace")]
        assert result.venue == "Contramar" and result.venue_id == "1026169"
        assert "BOOKING" not in repr(result.as_dict())
        path, params, body, auth = fake.calls[0]
        assert path == "/v2/acts/clearpath~opentable-availability-api/run-sync-get-dataset-items"
        assert body == {"startUrls": [{"url": OT}], "date": "2026-10-27", "partySize": 2}
        assert float(params["maxTotalChargeUsd"]) <= 0.05 and auth.startswith("Bearer ")

    def test_a_stored_venue_number_is_not_trusted(self):
        # Rezdôra kept its Resy number after moving platforms; the link decides.
        fake = FakeApify(ot_item(slots=[]))
        av.check(OT, date(2026, 10, 27), 2, http=fake.client(), venue_id="1387")
        assert fake.calls[0][2]["startUrls"] == [{"url": OT}]

    def test_sold_out_is_an_answer_and_keeps_opentables_words(self):
        result = av.check(OT, date(2026, 10, 27), 2, http=FakeApify(ot_item("sold_out")).client())
        assert result.slots == [] and result.summary() == "nothing" and result.listed
        assert result.note == "The restaurant is not taking reservations on this date."

    @pytest.mark.parametrize("item,note", [
        # The actor's words for a listing OpenTable won't book online.
        (ot_item("invalid_request", message="The restaurant does not take online reservations."), "online reservations"),
        # Pujol's page, 2026-10-21: "Not available on OpenTable".
        (ot_item("sold_out", message="Not available on OpenTable"), "Not available on OpenTable"),
        (dict(ot_item("not_yet_bookable", message=""), bookingWindowDays=30), "books 30 days ahead"),
    ])
    def test_a_listing_opentable_wont_book_is_never_nothing(self, item, note):
        result = av.check(OT, date(2026, 10, 27), 2, http=FakeApify(item).client())
        assert result.state == "unlisted" and result.slots == []
        assert result.summary() == "not bookable on OpenTable" and note in result.note
        assert result.as_dict()["listed"] is False

    def test_sold_out_with_no_restaurant_behind_it_is_not_on_opentable(self):
        # Pujol's real answer had restaurant, party limits and a 121-day window: full, not dead.
        full = dict(ot_item("sold_out"), restaurant={"id": 1545187}, maxPartySize=14, bookingWindowDays=121)
        assert av.check(OT, date(2026, 10, 28), 2, http=FakeApify(full).client()).state == "none"
        bare = {k: v for k, v in ot_item("sold_out").items()
                if k not in ("restaurant", "minPartySize", "maxPartySize", "bookingWindowDays")}
        result = av.check(OT, date(2026, 10, 28), 2, http=FakeApify(bare).client())
        assert result.state == "unlisted" and result.note.startswith("Not on OpenTable")

    def test_an_unknown_status_is_an_error_not_an_empty_night(self):
        with pytest.raises(av.CheckFailed, match="doesn't know"):
            av.check(OT, date(2026, 10, 27), 2, http=FakeApify(ot_item("waitlist_only")).client())

    def test_a_party_outside_the_restaurants_limits(self):
        item = ot_item("invalid_request", message="Party size must be between 1 and 6")
        with pytest.raises(av.CannotCheck, match="party size"):
            av.check(OT, date(2026, 10, 27), 8, http=FakeApify(item).client())

    def test_a_page_opentable_does_not_know(self):
        with pytest.raises(av.LinkUnknown, match="booking link may be wrong"):
            av.check(OT, date(2026, 10, 27), 2, http=FakeApify(ot_item("invalid_request")).client())

    @pytest.mark.parametrize("fake,match", [
        (FakeApify(ot_item("check_failed")), "didn't answer"),
        (FakeApify(status=401), "APIFY_TOKEN"),
        (FakeApify(status=402), "credit"),
        (FakeApify(status=408), "too long"),
        (FakeApify(status=500), "answered 500"),
        (FakeApify(None), "no answer"),
    ])
    def test_failures_say_what_to_do(self, fake, match):
        with pytest.raises(av.CheckFailed, match=match):
            av.check(OT, date(2026, 10, 27), 2, http=fake.client())


SR = "https://www.sevenrooms.com/explore/rezdora/reservations/create/search"


def sr_time(iso, kind="book"):
    return {"time": "x", "time_iso": iso, "type": kind, "access_persistent_id": "ACCESS-SECRET" if kind == "book" else None,
            "is_requestable": kind == "request", "sort_order": 1}


class FakeSevenRooms:
    """The widget's shape, as it answered for Rezdôra on 2026-10-21."""

    def __init__(self, shifts=None, status=200):
        self.shifts = shifts or []
        self.status = status
        self.calls = []

    def handle(self, request):
        assert request.url.host == "www.sevenrooms.com" and "cookie" not in request.headers
        self.calls.append(dict(request.url.params))
        if self.status != 200:
            return httpx.Response(self.status, json={"code": self.status, "msg": "no venue provided"})
        day = "{2}-{0}-{1}".format(*request.url.params["start_date"].split("-"))
        return httpx.Response(200, json={"status": 200, "data": {"availability": {day: self.shifts}}})

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle))


class TestSevenRooms:
    def test_which_pages(self):
        assert av.platform_of(SR) == "sevenrooms" and av.sevenrooms_page(SR) == "rezdora"
        assert av.sevenrooms_page("https://www.sevenrooms.com/reservations/rezdora") == "rezdora"
        assert av.supported(SR)
        # The Corner Store's VIP access page is not its booking page.
        assert not av.supported("https://fp.sevenrooms.com/explore/thecornerstore")
        assert "VIP" in av.why_not("https://fp.sevenrooms.com/explore/thecornerstore")

    def test_only_book_times_are_tables_and_nothing_that_books_leaks(self):
        fake = FakeSevenRooms([
            {"name": "Lunch", "shift_category": "LUNCH", "is_closed": False, "times": [
                sr_time("2026-11-04 13:00:00"), sr_time("2026-11-04 13:45:00", "request")]},
            {"name": "Dinner", "shift_category": "DINNER", "is_closed": False, "times": [
                sr_time("2026-11-04 21:30:00"), sr_time("2026-11-04 18:00:00", "request")]},
            {"name": "Brunch", "is_closed": True, "times": [sr_time("2026-11-04 10:00:00")]},
        ])
        result = av.check(SR, date(2026, 11, 4), 2, http=fake.client())
        assert [(s.time, s.kind) for s in result.slots] == [("13:00", "Lunch"), ("21:30", "Dinner")]
        assert result.state == "open" and result.venue_id == "rezdora"
        assert "ACCESS-SECRET" not in repr(result.as_dict())
        assert fake.calls[0]["venue"] == "rezdora" and fake.calls[0]["start_date"] == "11-04-2026"
        assert fake.calls[0]["party_size"] == "2"

    def test_request_only_is_a_night_not_released_not_an_empty_one(self):
        fake = FakeSevenRooms([{"name": "Dinner", "is_closed": False, "times": [
            sr_time("2026-12-15 19:00:00", "request"), sr_time("2026-12-15 19:15:00", "request")]}])
        result = av.check(SR, date(2026, 12, 15), 2, http=fake.client())
        assert result.state == "unlisted" and "only takes requests" in result.note

    def test_no_times_at_all_is_nothing_open(self):
        result = av.check(SR, date(2026, 11, 4), 2, http=FakeSevenRooms([]).client())
        assert result.state == "none" and result.summary() == "nothing"

    def test_a_venue_sevenrooms_does_not_know(self):
        with pytest.raises(av.LinkUnknown, match="doesn't know that venue"):
            av.check(SR, date(2026, 11, 4), 2, http=FakeSevenRooms(status=400).client())

    def test_down_is_a_failure(self):
        with pytest.raises(av.CheckFailed, match="answered 503"):
            av.check(SR, date(2026, 11, 4), 2, http=FakeSevenRooms(status=503).client())


TOCK_DINING = "https://www.exploretock.com/bluehillatstonebarns/experience/624918/blue-hill-at-stone-barns-dining-room"

# A slice of Blue Hill's page as Byparr returned it on 2026-10-21: a JavaScript
# object (undefined, an inline function), the business id, the release schedule.
TOCK_PAGE = (
    '<html><script>window.$REDUX_STATE = {"app":{"activeAuth":{"site":"EXPLORETOCK","businessId":4907},'
    '"activePartnerRole":undefined,"config":{"release":[{"id":1,"openUntil":"2099-12-31",'
    '"activeOn":"2099-11-15T09:00:00","activeOnTimeZone":"EST","type":"SCHEDULED_RELEASE"}]}},'
    '"ui":{"onClose":function noop(..._) {},"x":1}};</script></html>')


def tock_group(time, available, low, high, type_id=624918):
    return {"time": time, "availableTickets": available, "minPurchaseSize": low, "maxPurchaseSize": high,
            "ticketTypePrice": [{"ticketTypeId": type_id, "priceCents": 40000}], "token": "SECRET"}


class FakeTock:
    """Byparr on the LAN, and Tock's calendar behind Cloudflare."""

    def __init__(self, groups=None, refuse_first=False, page_status=200):
        self.groups = groups or {}
        self.refuse = refuse_first
        self.page_status = page_status
        self.calls = []

    def handle(self, request):
        import json

        if request.url.host == "solver.lan":
            self.calls.append("byparr")
            body = json.loads(request.content)
            assert body["cmd"] == "request.get" and body["url"] == "https://www.exploretock.com/bluehillatstonebarns"
            return httpx.Response(200, json={"status": "ok", "solution": {
                "status": self.page_status, "userAgent": "Firefox", "response": TOCK_PAGE,
                "cookies": [{"name": "__cf_bm", "value": "cf", "domain": ".exploretock.com"},
                            {"name": "_ga", "value": "x", "domain": ".google.com"}]}})
        assert request.url.host == "www.exploretock.com"
        assert request.url.path == "/api/consumer/calendar/full/v2"
        assert "__cf_bm=cf" in request.headers.get("cookie", "") and "_ga" not in request.headers.get("cookie", "")
        assert json.loads(request.headers["x-tock-scope"])["businessId"] == 4907
        self.calls.append("calendar")
        if self.refuse:
            self.refuse = False
            return httpx.Response(403, text="challenge")
        return httpx.Response(200, json={"result": {
            "ticketType": [{"id": 624918, "name": "Blue Hill at Stone Barns, Dining Room"},
                           {"id": 315029, "name": "Cafeteria: Lunch Tray"}],
            "ticketTypeCalendarDetails": [{"ticketTypeId": 624918, "openDate": ["2026-11-05", "2026-11-06", "2026-11-29"]},
                                          {"ticketTypeId": 315029, "openDate": ["2026-11-25"]}],
            "ticketGroupByBusinessDay": {day: {"ticketGroupByDate": {day: {"ticketGroup": groups}}}
                                         for day, groups in self.groups.items()}}})

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle))


class TestTock:
    @pytest.fixture(autouse=True)
    def solver(self, monkeypatch):
        monkeypatch.setenv("CITY_SOLVER_URL", "http://solver.lan:8191/")

    def test_which_pages(self):
        assert av.tock_page(TOCK_DINING) == {"slug": "bluehillatstonebarns", "experience": 624918}
        assert av.tock_page("https://www.exploretock.com/quintonil?date=2026-10-27")["experience"] is None
        assert av.tock_page("https://www.exploretock.com/city/mexico-city") is None
        assert av.supported(TOCK_DINING)

    def test_without_byparr_it_says_why(self, monkeypatch):
        monkeypatch.delenv("CITY_SOLVER_URL")
        assert not av.supported(TOCK_DINING) and "CITY_SOLVER_URL" in av.why_not(TOCK_DINING)

    def test_the_experiences_tables_for_the_party_and_nothing_that_books(self):
        fake = FakeTock({"2026-11-06": [
            tock_group("16:00", 6, 4, 6),             # a table for 4-6: not for 2
            tock_group("18:00", 2, 1, 4),             # fits 2
            tock_group("19:30", 0, 1, 4),             # sold
            tock_group("12:00", 25, 1, 6, 315029),    # the cafeteria: another experience
        ]})
        result = av.check(TOCK_DINING, date(2026, 11, 6), 2, http=fake.client())
        assert [(s.time, s.kind) for s in result.slots] == [("18:00", "Blue Hill at Stone Barns, Dining Room")]
        assert result.open_dates == ["2026-11-05", "2026-11-06", "2026-11-29"]
        assert result.next_release == "Nov 15, 9:00am ET (through Dec 31)"
        assert "SECRET" not in repr(result.as_dict()) and result.venue_id == "4907"
        four = av.check(TOCK_DINING, date(2026, 11, 6), 4, http=fake.client())
        assert [s.time for s in four.slots] == ["16:00"]  # 18:00 has 2 seats left
        # The session and the page were kept: Byparr was asked once.
        assert fake.calls.count("byparr") == 1

    def test_sold_out_is_nothing_closed_and_unreleased_are_not(self):
        fake = FakeTock({"2026-11-05": [tock_group("18:00", 0, 1, 4)]})
        assert av.check(TOCK_DINING, date(2026, 11, 5), 2, http=fake.client()).state == "none"
        closed = av.check(TOCK_DINING, date(2026, 11, 25), 2, http=fake.client())
        assert closed.state == "unlisted" and "closed then" in closed.note
        later = av.check(TOCK_DINING, date(2026, 12, 20), 2, http=fake.client())
        assert later.state == "unlisted" and "hasn't released" in later.note and "Nov 15, 9:00am ET" in later.note

    def test_a_refused_session_is_replaced_once(self):
        fake = FakeTock({"2026-11-06": [tock_group("18:00", 2, 1, 4)]}, refuse_first=True)
        result = av.check(TOCK_DINING, date(2026, 11, 6), 2, http=fake.client())
        assert result.slots and fake.calls == ["byparr", "calendar", "byparr", "calendar"]

    def test_a_page_tock_does_not_know(self):
        with pytest.raises(av.LinkUnknown, match="booking link may be wrong"):
            av.check(TOCK_DINING, date(2026, 11, 6), 2, http=FakeTock(page_status=404).client())


class TestMeasure:
    """How far ahead a page books, from Resy's own calendar (Golden Diner,
    2026-11-03: its calendar ended Dec 2, 29 days out; the press said 30)."""

    def test_the_last_bookable_day_in_one_calendar_request(self):
        fake = FakeResy()
        window = av.measure_window(URL, date(2026, 11, 3), http=fake.client())
        assert window.last_day == date(2026, 12, 2) and window.platform == "resy" and window.venue_id == "1387"
        calendar = [c for c in fake.calls if c[1] == "/4/venue/calendar"]
        assert len(calendar) == 1 and [c[1] for c in fake.calls].count("/4/find") == 0
        assert calendar[0][2] == {"venue_id": "1387", "num_seats": "2", "start_date": "2026-11-03",
                                  "end_date": "2027-03-03"}

    def test_a_known_venue_id_is_one_request(self):
        fake = FakeResy()
        av.measure_window(URL, date(2026, 11, 3), http=fake.client(), venue_id="1387")
        assert [c[1] for c in fake.calls] == ["/4/venue/calendar"]

    def test_a_calendar_without_an_end_is_a_failure(self):
        with pytest.raises(av.CheckFailed, match="how far ahead"):
            av.measure_window(URL, date(2026, 11, 3), http=FakeResy(last_day=None).client())

    def test_other_platforms_say_why_not(self):
        with pytest.raises(av.CannotCheck, match="OpenTable answers one night at a time"):
            av.measure_window("https://www.opentable.com/r/carbone-new-york", date(2026, 11, 3))
        with pytest.raises(av.CannotCheck, match="no booking link"):
            av.measure_window(None, date(2026, 11, 3))


def said(day, word):
    return {"date": day, "inventory": {"reservation": word, "event": "not available", "walk-in": "available"}}


class TestDaysWithTables:
    """Which days have a table, from one read of Resy's calendar (2027-01-01)."""

    TODAY = date(2026, 11, 3)

    def test_each_day_in_one_request_that_asks_for_no_times(self):
        fake = FakeResy(scheduled=[said("2026-11-04", "available"), said("2026-11-05", "sold-out"),
                                   said("2026-11-06", "closed")])
        found = av.days_with_tables(URL, self.TODAY, http=fake.client(), venue_id="1387")
        assert found.days == {date(2026, 11, 4): "table", date(2026, 11, 5): "sold_out", date(2026, 11, 6): "closed"}
        assert found.last_day == date(2026, 12, 2)
        assert [c[1:] for c in fake.calls] == [("/4/venue/calendar", {
            "venue_id": "1387", "num_seats": "2", "start_date": "2026-11-03", "end_date": "2027-01-01"})]

    @pytest.mark.parametrize("word", ["sold-out", "sold_out", "Sold Out"])
    def test_sold_out_however_it_is_spelled(self, word):
        found = av.days_with_tables(URL, self.TODAY, http=FakeResy(scheduled=[said("2026-11-05", word)]).client())
        assert found.days == {date(2026, 11, 5): "sold_out"}

    def test_a_day_it_does_not_answer_for_is_left_out_and_never_sold_out(self):
        fake = FakeResy(scheduled=[
            said("2026-11-04", "available"), said("2026-11-05", "paused"), said("2026-11-06", None),
            {"date": "2026-11-07"}, {"date": "2026-11-08", "inventory": {"event": "sold-out"}}, said("soon", "sold-out"),
            "sold-out", {"date": "2026-11-09", "inventory": None}])
        assert av.days_with_tables(URL, self.TODAY, http=fake.client()).days == {date(2026, 11, 4): "table"}

    @pytest.mark.parametrize("scheduled", [[], {}, "sold-out", [said("2026-11-05", "paused")]])
    def test_an_answer_that_says_nothing_is_a_failure(self, scheduled):
        with pytest.raises(av.CheckFailed, match="didn't say which days"):
            av.days_with_tables(URL, self.TODAY, http=FakeResy(scheduled=scheduled).client())

    def test_a_calendar_without_an_end_still_answers(self):
        fake = FakeResy(scheduled=[said("2026-11-04", "available")], last_day=None)
        assert av.days_with_tables(URL, self.TODAY, http=fake.client()).last_day is None

    def test_other_platforms_are_not_asked(self):
        with pytest.raises(av.CannotCheck, match="this place books on SevenRooms"):
            av.days_with_tables("https://www.sevenrooms.com/reservations/thebistro", self.TODAY)
        with pytest.raises(av.CannotCheck, match="search or city page"):
            av.days_with_tables("https://resy.com/cities/new-york-ny", self.TODAY)


class TestARefusalAboutTheDateIsNotAboutTheListing:
    """A date not released yet marked a good link "unbookable" (2026-12-24)."""

    def test_opentable_not_open_yet_is_the_date_and_no_online_booking_is_the_listing(self, monkeypatch):
        monkeypatch.setenv("APIFY_TOKEN", "apify_api_" + "x" * 36)

        def asked(item):
            return av.check(OT, date(2026, 10, 27), 2, http=FakeApify(item).client())

        assert asked(dict(ot_item("not_yet_bookable", message=""), bookingWindowDays=30)).date_only
        assert not asked(ot_item("invalid_request",
                                 message="The restaurant does not take online reservations.")).date_only

    def test_sevenrooms_by_request_is_the_date(self):
        fake = FakeSevenRooms([{"name": "Dinner", "is_closed": False,
                                "times": [sr_time("2026-12-15 19:00:00", "request")]}])
        assert av.check(SR, date(2026, 12, 15), 2, http=fake.client()).date_only

    def test_tock_past_its_list_is_the_date(self, monkeypatch):
        monkeypatch.setenv("CITY_SOLVER_URL", "http://solver.lan:8191/")
        result = av.check(TOCK_DINING, date(2027, 1, 20), 2, http=FakeTock().client())
        assert not result.listed and result.date_only

    def test_resy_without_the_venue_is_the_listing(self):
        result = av.check(URL, date(2026, 11, 4), 2, http=FakeResy(offered=False).client())
        assert not result.listed and not result.date_only
