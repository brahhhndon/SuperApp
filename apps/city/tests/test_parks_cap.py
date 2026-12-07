"""NYC Parks: how the per-borough cap chooses what survives.

The Parks feed carries every borough at once — 1,294 items on the day this was
written, 107 of them starting that day. Brooklyn's share was seven, which is
why the old flat cap of fifteen never fired and the way it chose was never
examined.

It chose alphabetically. `sorted(results, key=title)` groups duplicates, which
is what it was for, and then the slice kept whatever sorted first. Switching on
the other four boroughs takes that same day to ninety-five events, at which
point a flat fifteen would have kept everything up to roughly "C" and dropped
four boroughs with nothing in the logs to say so.

These tests use a synthetic feed because the recorded fixture is Brooklyn-only
and cannot reach the behavior in question.
"""

from __future__ import annotations

import pytest

import city as app
from tests import replay


def item(title: str, park_id: str, start: str = "10:00", date: str = "2026-09-12") -> str:
    return (
        "<item>"
        "<title>{t}</title>"
        "<link>https://www.nycgovparks.org/e/{t}</link>"
        "<description>A program.</description>"
        "<event:parkids>{p}</event:parkids>"
        "<event:startdate>{d}</event:startdate>"
        "<event:starttime>{s}</event:starttime>"
        "<event:endtime>11:00</event:endtime>"
        "<event:location>A park</event:location>"
        "<event:parknames>A park</event:parknames>"
        "<event:categories>Fitness</event:categories>"
        "</item>"
    ).format(t=title, p=park_id, d=date, s=start)


def feed(*items: str) -> str:
    return "<rss><channel>%s</channel></rss>" % "".join(items)


@pytest.fixture
def serve(monkeypatch):
    """Answer the Parks feed with whatever XML a test hands over."""
    def install(xml: str):
        class Response:
            text = xml
            status_code = 200

            def raise_for_status(self):
                return None

        async def get(url, **kwargs):
            return Response()

        monkeypatch.setattr(app._http, "get", get)
    return install


class TestPerBoroughAllowance:
    def test_one_borough_is_capped_at_its_own_allowance(self, serve, monkeypatch):
        monkeypatch.setattr(app, "PARKS_PER_BOROUGH", 3)
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", ["brooklyn"])
        serve(feed(*[item("Brooklyn %d" % i, "B%03d" % i, start="%02d:00" % (8 + i))
                     for i in range(6)]))
        events = replay.run(app._fetch_nyc_parks_programs("2026-09-12", False))
        assert len(events) == 3

    def test_each_borough_gets_its_own_allowance(self, serve, monkeypatch):
        # The change this file exists for. Under a flat cap the first borough
        # in the feed takes the whole allowance and the rest get nothing.
        monkeypatch.setattr(app, "PARKS_PER_BOROUGH", 2)
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", ["brooklyn", "manhattan", "queens"])
        items = []
        for prefix, name in (("B", "Brooklyn"), ("M", "Manhattan"), ("Q", "Queens")):
            for i in range(5):
                items.append(item("%s %d" % (name, i), "%s%03d" % (prefix, i),
                                  start="%02d:00" % (8 + i)))
        serve(feed(*items))

        events = replay.run(app._fetch_nyc_parks_programs("2026-09-12", False))
        by_borough = {}
        for ev in events:
            name = ev["title"].split()[0]
            by_borough[name] = by_borough.get(name, 0) + 1

        assert by_borough == {"Brooklyn": 2, "Manhattan": 2, "Queens": 2}, (
            "one borough took the whole allowance: %s" % by_borough)

    def test_a_borough_that_is_not_enabled_is_not_carried(self, serve, monkeypatch):
        monkeypatch.setattr(app, "PARKS_PER_BOROUGH", 10)
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", ["brooklyn"])
        serve(feed(item("Brooklyn one", "B001"), item("Queens one", "Q001")))
        events = replay.run(app._fetch_nyc_parks_programs("2026-09-12", False))
        assert [e["title"] for e in events] == ["Brooklyn one"]


class TestWhatSurvivesTheCap:
    def test_the_earliest_events_survive_not_the_alphabetically_first(
            self, serve, monkeypatch):
        # The old sort kept "Aqua Aerobics" over "Zumba at Sunset" for no
        # reason anyone would defend. Time is at least a reason.
        monkeypatch.setattr(app, "PARKS_PER_BOROUGH", 2)
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", ["brooklyn"])
        serve(feed(
            item("Zebra Walk", "B001", start="08:00"),
            item("Aardvark Yoga", "B002", start="20:00"),
            item("Badger Swim", "B003", start="09:00"),
        ))
        events = replay.run(app._fetch_nyc_parks_programs("2026-09-12", False))
        assert [e["title"] for e in events] == ["Zebra Walk", "Badger Swim"]

    def test_a_repeated_program_still_yields_at_most_two(self, serve, monkeypatch):
        # The duplicate rule predates the cap and is the reason it exists: the
        # same "Lap Swim" runs at a dozen pools and would otherwise be the
        # whole answer.
        monkeypatch.setattr(app, "PARKS_PER_BOROUGH", 10)
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", ["brooklyn"])
        serve(feed(*[item("Lap Swim", "B%03d" % i, start="%02d:00" % (8 + i))
                     for i in range(6)]))
        events = replay.run(app._fetch_nyc_parks_programs("2026-09-12", False))
        assert len(events) == 2

    def test_no_internal_field_reaches_the_response(self, serve, monkeypatch):
        # The borough is attached during parsing and popped by the cap. If it
        # ever survives, it ships to the browser as an undocumented key.
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", ["brooklyn"])
        serve(feed(item("A program", "B001")))
        events = replay.run(app._fetch_nyc_parks_programs("2026-09-12", False))
        assert events and not any(k.startswith("_borough") for k in events[0])
