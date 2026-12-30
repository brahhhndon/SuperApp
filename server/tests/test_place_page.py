"""What a restaurant's page fills in on a capture card, with no network and no model.

The pages are cut down from real ones (the MICHELIN Guide, a site with no
restaurant data, one with several locations), with made-up places."""

from __future__ import annotations

import json

import pytest

from core import llm
from server import capture, place_page

GUIDE = "https://guide.michelin.com/us/en/new-york-state/brooklyn/restaurant/fig-and-ash"
RESY = "https://resy.com/cities/new-york-ny/venues/fig-and-ash"
WEEK = {"Monday": "closed", "Tuesday": "5 PM-10 PM", "Wednesday": "5:30 PM-12 AM", "Thursday": "12 PM-3 PM",
        "Friday": "12 PM-3 PM</div><div>5 PM-10 PM", "Saturday": "5 PM-10 PM", "Sunday": "closed"}


def ld(*things):
    return "".join('<script type="application/ld+json">{}</script>'.format(json.dumps(t)) for t in things)


def link(url):
    return '<div><a href="{}">Reserve</a></div>'.format(url)


def guide(said="a One Star: High quality cooking restaurant in the 2026 MICHELIN Guide USA.", zip_code="11222", week=WEEK, body=link(RESY + "?aff_id=x")):
    place = {"@type": "Restaurant", "name": "Fig & Ash", "servesCuisine": "Contemporary", "priceRange": "Special occasion",
             "address": {"@type": "PostalAddress", "addressLocality": "Brooklyn", "postalCode": zip_code}}
    days = "".join("<div>{}</div><div>{}</div>".format(d, h) for d, h in week.items())
    return ('<head><meta property="og:description" content="Fig &amp; Ash – {}">{}</head><body><p>On Tuesday</p>'
            "<div>Cuisine:</div><div>Contemporary, French</div><div>Price:</div><div>$$$</div>{}{}<div>See something wrong?</div>"
            "</body>").format(said, ld(place), body, days)


def read(html, url="https://example.test/"):
    return place_page.read(html, url, capture._ld_things(html), lambda t: bool(capture._types(t) & capture.PLACE_TYPES))


class TestBookingPage:
    @pytest.mark.parametrize("url,kept", [
        (RESY + "?aff_id=x&date=2026-11-30&seats=2", RESY),
        ("https://resy.com/cities/ny/fig-and-ash", "https://resy.com/cities/ny/venues/fig-and-ash"),
        ("https://www.opentable.com/r/fig-and-ash?restref=12&lang=en-US", "https://www.opentable.com/r/fig-and-ash"),
        ("https://www.opentable.com/restref/client/?rid=1234", "https://www.opentable.com/restaurant/profile/1234"),
        ("https://www.exploretock.com/figandash?utm_source=x", "https://www.exploretock.com/figandash"),
        ("https://www.sevenrooms.com/reservations/figandash", "https://www.sevenrooms.com/explore/figandash/reservations/create/search"),
    ])
    def test_a_restaurants_own_without_its_tracking(self, url, kept):
        assert place_page.booking_page(url) == kept

    @pytest.mark.parametrize("url", [
        GUIDE, "https://figandash.example/", "https://resy.com/", "https://resy.com/cities/new-york-ny/list/new",
        "https://www.sevenrooms.com/explore/figmarketing/subscription", "https://www.exploretock.com/join", "javascript:alert(1)",
        "http://[bad", "", None])
    def test_anything_else_is_not_one(self, url):
        assert place_page.booking_page(url) == ""


class TestTheGuide:
    def test_everything_the_page_says(self):
        filed = capture.schema_org(guide(), GUIDE)
        assert filed["fields"] == {
            "name": "Fig & Ash", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": "Contemporary, French",
            "price": "$$$", "michelin": "*", "openDays": "Tue, Wed, Fri, Sat", "bookingUrl": RESY, "note": ""}
        assert filed["note"] == "The neighborhood is a guess from the zip code."

    @pytest.mark.parametrize("said,kept", [
        ("a Two Stars: Excellent cooking restaurant", "**"), ("a Three Stars: Exceptional cuisine restaurant", "***"),
        ("a Bib Gourmand: good quality, good value cooking restaurant", "Bib Gourmand"), ("a MICHELIN restaurant.", "Recommended"),
        ("un restaurant", "")])
    def test_its_ratings(self, said, kept):
        assert capture.schema_org(guide(said), GUIDE)["fields"]["michelin"] == kept

    def test_a_zip_two_neighborhoods_share_names_neither(self):
        fields = capture.schema_org(guide(zip_code="10003"), GUIDE)["fields"]
        assert (fields["neighborhood"], fields["borough"]) == ("", "Manhattan")

    def test_half_a_week_is_not_taken(self):
        assert capture.schema_org(guide(week={"Monday": "closed", "Tuesday": "5 PM-10 PM"}), GUIDE)["fields"]["openDays"] == ""

    def test_no_booking_link_is_said_and_the_guide_is_not_kept_as_one(self):
        filed = capture.schema_org(guide(body=""), GUIDE)
        assert filed["fields"]["bookingUrl"] == "" and "No booking page was found" in filed["note"]

    def test_two_booking_pages_pick_neither(self):
        filed = capture.schema_org(guide(body=link(RESY) + link("https://resy.com/cities/new-york-ny/venues/next-door")), GUIDE)
        assert filed["fields"]["bookingUrl"] == "" and "2 booking pages" in filed["note"]

    def test_another_site_is_not_read_as_the_guide(self):
        fields = capture.schema_org(guide(), "https://guide.michelin.com.example/")["fields"]
        assert (fields["michelin"], fields["price"], fields["cuisine"]) == ("", "", "Contemporary")


class TestOtherSites:
    def place(self, **said):
        return {"@type": "Restaurant", "name": "Fig & Ash", "address": {"postalCode": "11231-1234"}, **said}

    @pytest.mark.parametrize("said,days", [
        ({"openingHours": ["Mo-We 17:00-22:00", "Fr,Sa 17:00-01:00", "Su 10:00-15:00"]}, "Mon, Tue, Wed, Fri, Sat"),
        ({"openingHours": "Fr-Mo 17:00-22:00"}, "Sun, Mon, Fri, Sat"),
        ({"openingHours": ["Mo-Su 17:00-22:00"]}, ""), ({"openingHours": ["Mo-Su 08:00-15:00"]}, ""),
        ({"openingHours": ["by appointment", 7, None]}, ""),
        ({"openingHoursSpecification": [{"dayOfWeek": ["http://schema.org/Monday", "Tuesday"], "opens": "17:00:00", "closes": "23:00"},
                                        {"dayOfWeek": "Friday", "opens": "17:00", "closes": "23:00", "validFrom": "2026-12-25"}]}, "Mon, Tue"),
    ])
    def test_the_days_it_serves_dinner(self, said, days):
        assert read(ld(self.place(**said)))[0]["openDays"] == days

    def test_the_one_location_in_new_york(self):
        there = {"@type": "FoodEstablishment", "name": "Miami", "priceRange": "$$", "address": {"postalCode": "33139"}}
        here = {"@type": "FoodEstablishment", "name": "Brooklyn", "priceRange": "$$$", "address": {"postalCode": "11231"}}
        assert read(ld({"@type": "Organization", "subOrganization": [there, here]}))[0]["price"] == "$$$"
        assert read(ld({"@type": "Organization", "subOrganization": [here, {**here, "priceRange": "$"}]}))[0]["price"] == ""

    def test_a_page_with_no_restaurant_data_keeps_what_claude_read_and_adds_the_link(self, monkeypatch):
        monkeypatch.setattr(llm, "call_personal", lambda *a, **k: ("m", [{"kind": "restaurant", "confidence": 0.9, "title": "Fig & Ash",
            "fields": {"name": "Fig & Ash", "neighborhood": "Greenpoint", "url": "https://elsewhere.test/"}}]))
        html = "<title>Fig & Ash</title>" + ld({"@type": "WebSite", "name": "FIG"}) + link(RESY)
        out = capture.read("https://figandash.example/", fetch=lambda url: (url, html))
        assert out["fields"] == {"name": "Fig & Ash", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": "", "price": "",
                                 "michelin": "", "openDays": "", "bookingUrl": RESY, "note": ""}
        assert "note" not in out

    def test_what_claude_read_wins_over_the_zip(self, monkeypatch):
        monkeypatch.setattr(llm, "call_personal", lambda *a, **k: ("m", [{"kind": "restaurant", "confidence": 0.9,
            "fields": {"name": "Fig", "neighborhood": "Williamsburg"}}]))
        html = ld({"@type": "Organization", "subOrganization": self.place(address={"postalCode": "11222"})}) + link(RESY)
        out = capture.read("https://figandash.example/", fetch=lambda url: (url, html))
        assert out["fields"]["neighborhood"] == "Williamsburg" and "note" not in out

    def test_a_booking_page_that_will_not_load_is_still_the_link(self, monkeypatch):
        monkeypatch.setattr(llm, "call_personal", lambda *a, **k: ("m", [{"kind": "restaurant", "confidence": 0.8, "fields": {"name": "Fig & Ash"}}]))

        def fails(url):
            raise capture.CaptureError("The page answered 403.")

        assert capture.read(RESY + "?seats=2", fetch=fails)["fields"]["bookingUrl"] == RESY


def test_only_known_values_are_kept():
    out = capture._clean("restaurant", {"name": "Fig", "price": "expensive", "michelin": "★★", "borough": "brooklyn", "openDays": "wed; Mon, someday",
                                        "bookingUrl": "javascript:alert(1)"})
    assert (out["price"], out["michelin"], out["borough"], out["openDays"], out["bookingUrl"]) == ("", "**", "Brooklyn", "Mon, Wed", "")
