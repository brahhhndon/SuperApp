"""What a listing's words are taken to mean: its price, place, time and link."""

import asyncio
from datetime import date

import httpx
import pytest

import city as app
import event_facts
import ranking


def ev(title="Metric", **kw):
    base = {"title": title, "venue": "", "address": "", "time": "8:00pm", "description": "", "url": "",
            "image_url": "", "price": "Unknown", "source": "Do NYC", "category": "Music",
            "_event_date": "2026-12-31"}
    base.update(kw)
    return base


@pytest.fixture
def both(monkeypatch):
    monkeypatch.setattr(app, "_active_boroughs", lambda: ["brooklyn", "manhattan"])


@pytest.mark.parametrize("said, card, free", [
    ("free", "Free", True),
    ("Free with RSVP", "Free", True),
    ("free to the public", "Free", True),
    ("free ($5 suggested donation)", "Free", True),
    ("$20 (free for members)", "$20 (free for members)", False),
    ("free before 10pm, $10 after", "free before 10pm, $10 after", False),
    ("$15 [link 2]", "$15", False),
    (None, "Unknown", False),
])
def test_only_a_free_event_is_free(said, card, free):
    assert event_facts._stated_price(said) == (card, free)


@pytest.mark.parametrize("address, borough", [
    ("1018 Manhattan Ave, Brooklyn", "brooklyn"),
    ("1018 Manhattan Avenue", None),
    ("Greenpoint Ave, Queens", "queens"),
    ("90-15 Queens Blvd", "queens"),
    ("7 Times Sq, New York", "manhattan"),
    ("1 Brooklyn Bridge Park, Brooklyn", "brooklyn"),
])
def test_a_street_named_after_a_place_is_not_the_place(address, borough):
    assert app._borough_of(address) == borough


def test_a_manhattan_neighborhood_is_looked_up_in_manhattan(both):
    assert app._hint_key("West Village", app._active_boroughs())
    assert app._hint_key("Nowhere at all", app._active_boroughs()) == []


class TestLinks:
    POST = {"links": ["https://a.test/1", "https://a.test/2"], "url": "https://blog.test/p"}

    @pytest.mark.parametrize("answer, link", [
        (2, "https://a.test/2"), ("[link 1]", "https://a.test/1"), ("link 2", "https://a.test/2"),
        ("https://a.test/1", "https://a.test/1"),
        ("https://made.up/x", ""), (3, ""), (0, ""), (None, ""), ("null", ""),
    ])
    def test_only_a_link_the_post_has(self, answer, link):
        assert app._post_link(answer, self.POST) == link


@pytest.mark.parametrize("text, span", [
    ("7-9pm", (1140, 1260)), ("11-1pm", (660, 780)), ("10pm-4am", (1320, 1680)),
    ("8:00pm – 11:00pm", (1200, 1380)), ("12:00pm (noon) – 2:00pm", (720, 840)),
    ("20:00-23:30", (1200, 1410)), ("20:00", (1200, None)), ("Doors 7pm, show 8pm", (1140, None)),
    ("September 11", (None, None)), ("All day", (None, None)), (None, (None, None)),
])
def test_start_and_end(text, span):
    assert event_facts._clock_span(text) == span


class TestOneEventOrTwo:
    def test_a_roundup_does_not_replace_the_ticket_link(self):
        ticket = ev(url="https://dice.test/x", source="Dice.fm", venue="Elsewhere")
        prose = ev(url="https://theskint.test/p", source="the skint", venue="Elsewhere",
                   description="Long " * 40, image_url="i", price="$20", address="599 Johnson Ave, Brooklyn")
        for pair in ([ticket, prose], [prose, ticket]):
            out = ranking._dedupe_events([dict(e) for e in pair])
            assert [e["url"] for e in out] == ["https://dice.test/x"]

    @pytest.mark.parametrize("a, b, same", [
        ("Brooklyn Steel", "Brooklyn Bowl", False),
        ("The Bell House", "Bell House Brooklyn", True),
        ("Comedy Club", "Music Hall", False),
        ("Brooklyn Museum", "Brooklyn Museum", True),
    ])
    def test_sharing_a_common_word_is_not_one_venue(self, a, b, same):
        assert ranking._venues_agree(a, b) is same

    def test_a_cinema_s_screenings_stay_apart(self):
        films = [ev(t, venue="Nitehawk Cinema", category="Film") for t in ("Alien", "Moonstruck", "Playtime")]
        assert len(ranking._merge_same_bill(films)) == 3

    def test_one_event_listed_by_its_second_half_is_one(self):
        assert len(ranking._merge_same_bill([
            ev("The Art of Wellbeing | Take A Breath: Music & Creativity", venue="Philharmonic", category="Arts"),
            ev("Music & Creativity", venue="Philharmonic", category="Arts")])) == 1

    def test_a_gig_s_acts_are_one_bill(self):
        assert len(ranking._merge_same_bill([ev("Wednesday", venue="Elsewhere"), ev("Hotline TNT", venue="Elsewhere")])) == 1

    def test_two_sources_wording_one_show_are_one(self):
        assert len(ranking._merge_same_bill([
            ev("An evening of improv", venue="Union Hall", category="Comedy"),
            ev("Baby Wants Candy", venue="Union Hall", category="Comedy", source="Dice.fm")])) == 1

    @pytest.mark.parametrize("venue", ["See listing", "TBA", "Brooklyn", "Prospect Park"])
    def test_an_area_is_not_a_venue(self, venue):
        assert len(ranking._merge_same_bill([ev("Wednesday", venue=venue), ev("Hotline TNT", venue=venue)])) == 2


def tm(name, city="Brooklyn", prices=()):
    return {"name": name, "url": "https://tm.test/" + name, "priceRanges": list(prices),
            "dates": {"start": {"localDate": "2026-12-31", "localTime": "20:00:00"}},
            "_embedded": {"venues": [{"name": "Hall", "city": {"name": city}, "address": {"line1": "1 Main St"}}]}}


class TestTicketmaster:
    def fetch(self, monkeypatch, pages):
        asked = []

        async def get(url, params=None, **kw):
            asked.append(params)
            page = pages[params["page"]]
            if isinstance(page, Exception):
                raise page
            return httpx.Response(200, request=httpx.Request("GET", url), json={
                "_embedded": {"events": page}, "page": {"totalPages": len(pages)}})

        monkeypatch.setattr(app._http, "get", get)
        return asyncio.run(app._fetch_ticketmaster("k", "2026-12-31")), asked

    def test_every_page_is_read_and_new_york_is_asked_for(self, monkeypatch, both):
        got, asked = self.fetch(monkeypatch, [[tm("One")], [tm("Two", city="New York")]])
        assert [e["title"] for e in got] == ["One", "Two"]
        assert asked[0]["city"] == ["Brooklyn", "Manhattan", "New York"]

    def test_a_failed_page_keeps_the_ones_before_it(self, monkeypatch, capsys):
        got, _ = self.fetch(monkeypatch, [[tm("One")], httpx.ConnectError("apikey=SECRET")])
        assert [e["title"] for e in got] == ["One"]
        assert "SECRET" not in capsys.readouterr().out

    def test_no_price_is_not_free(self, monkeypatch):
        got, _ = self.fetch(monkeypatch, [[
            tm("None"), tm("Zero", prices=[{"min": 0, "max": 0}]), tm("Some", prices=[{"min": 0, "max": 40}])]])
        assert {e["title"]: (e["price"], e["is_free"]) for e in got} == {
            "None": ("Unknown", False), "Zero": ("Free", True), "Some": ("Up to $40", False)}


def test_a_story_about_money_is_not_a_listing():
    body = "The agency will spend $559 million this year and raise the $3 fare to $3.25, or $5 for express. " * 12
    listing = "Friday 8pm, $20. Saturday 9pm, free. " * 30
    assert app._PRICE_MENTION_RE.findall("a $559 million plan, $2.4B, $20") == ["$20"]
    assert app._blog_listing_score("Budget passes", body) < app._blog_listing_score("Out and about", listing)


def test_a_weekend_under_way_still_asks_songkick(monkeypatch):
    asked = []

    async def get(url, **kw):
        asked.append(url)
        return httpx.Response(200, text="", request=httpx.Request("GET", url))

    today = app._today()
    friday = date.fromordinal(today.toordinal() - (today.weekday() - 4) % 7)
    monkeypatch.setattr(app, "_today", lambda: date.fromordinal(friday.toordinal() + 2))
    monkeypatch.setattr(app._http, "get", get)
    asyncio.run(app._fetch_songkick(friday.isoformat(), True))
    assert asked            # it used to return before asking
