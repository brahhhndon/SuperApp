"""Private trips, Jordan's own trips, and what a country adds (the owner, 2026-11-12): a trip planned privately
is not there at all for the partner, she can make trips of her own and change only those, and a trip knows its
language, units, emergency number and plug."""

from __future__ import annotations

import pytest

from apps.trip import country, creation, geocode, scope, trips
from apps.trip.tests.test_trip_create import REQUEST, conn, fake, make  # noqa: F401
from apps.trip.tests.test_trip_list import TODAY, add  # noqa: F401
from core import access

P = "bbbbbbbb-0000-0000-0000-00000000000a"      # planned privately by the owner
O = "bbbbbbbb-0000-0000-0000-00000000000b"      # an ordinary owner trip


def as_partner(fn):
    token = access.set_viewer(access.PARTNER)
    try:
        return fn()
    finally:
        access.reset_viewer(token)


@pytest.fixture
def both(conn):
    add(conn, P, "Surprise", "2026-12-01", "2026-12-08", private=1)
    add(conn, O, "Lisbon", "2026-12-20", "2026-12-27")
    return conn


def _ids(conn):
    return {t["id"] for t in trips.listing(TODAY, conn)["trips"]}


class TestAPrivateTripIsNotThere:
    def test_the_owner_sees_it_and_the_partner_does_not(self, both):
        assert P in _ids(both)
        assert P not in as_partner(lambda: _ids(both))
        assert O in as_partner(lambda: _ids(both))

    def test_it_is_not_known_pinned_or_active_for_her(self, both):
        assert trips.known(both, P) and not as_partner(lambda: trips.known(both, P))
        assert P in trips.active(30, TODAY, both)
        assert P not in as_partner(lambda: trips.active(30, TODAY, both))

    def test_the_owner_marks_it_private_in_the_list(self, both):
        item = next(t for t in trips.listing(TODAY, both)["trips"] if t["id"] == P)
        assert item["private"] is True and item["can_edit"] is True

    def test_she_can_change_only_what_she_made(self, both):
        mine = ("partner",)
        add(both, "bbbbbbbb-0000-0000-0000-00000000000c", "Hers", "2027-01-01", "2027-01-05", created_by="partner")
        items = {t["id"]: t for t in as_partner(lambda: trips.listing(TODAY, both)["trips"])}
        assert items["bbbbbbbb-0000-0000-0000-00000000000c"]["can_edit"] is True
        assert items[O]["can_edit"] is False and mine

    def test_a_private_flag_is_read_from_the_notion_row(self):
        assert trips.row_config({"Private": True}).get("private") is True
        assert not trips.row_config({"Private": False}).get("private")


class TestMakingAndChanging:
    def test_the_owner_can_plan_privately(self, fake, conn):
        out, row = make(fake, private=True)
        assert row["private"] == 1 and row["created_by"] == "me"

    def test_she_makes_a_trip_that_is_hers_and_not_private(self, fake, conn):
        out = creation.create(fake, dict(REQUEST), person="partner")
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (out["id"],)).fetchone()
        assert row["created_by"] == "partner" and row["private"] == 0

    def test_she_cannot_make_one_private(self, fake, conn):
        with pytest.raises(creation.Invalid):
            creation.create(fake, {**REQUEST, "private": True}, person="partner")

    def test_she_cannot_change_or_trash_the_owners_trip(self, fake, conn):
        out, _ = make(fake)
        with pytest.raises(creation.Forbidden):
            creation.update(fake, out["id"], {"name": "Mine now"}, person="partner")
        with pytest.raises(creation.Forbidden):
            creation.trash(fake, out["id"], person="partner")

    def test_a_private_trip_is_a_404_for_her_not_a_403(self, fake, conn):
        out, _ = make(fake, private=True)
        with pytest.raises(LookupError):
            creation.update(fake, out["id"], {"name": "x"}, person="partner")
        with pytest.raises(LookupError):
            creation.trash(fake, out["id"], person="partner")

    def test_she_changes_her_own_trip(self, fake, conn):
        out = creation.create(fake, dict(REQUEST), person="partner")
        creation.update(fake, out["id"], {"name": "Paris, again"}, person="partner")
        row = conn.execute("SELECT name FROM trips WHERE id = ?", (out["id"],)).fetchone()
        assert row["name"] == "Paris, again"

    def test_the_owner_can_make_a_trip_private_and_back(self, fake, conn):
        out, _ = make(fake)
        creation.update(fake, out["id"], {"private": True})
        assert conn.execute("SELECT private FROM trips WHERE id = ?", (out["id"],)).fetchone()[0] == 1
        creation.update(fake, out["id"], {"private": False})
        assert conn.execute("SELECT private FROM trips WHERE id = ?", (out["id"],)).fetchone()[0] == 0

    def test_its_calendar_events_follow_the_switch_at_once(self, fake, conn, monkeypatch):
        from apps.trip import calendar_sync
        out, _ = make(fake)
        read = []
        monkeypatch.setattr(calendar_sync, "after_sync",
                            lambda trip_id=None: read.append((trip_id, trips.is_private(trip_id))))
        creation.update(fake, out["id"], {"private": True})
        creation.update(fake, out["id"], {"private": True})          # no change, nothing to follow
        creation.update(fake, out["id"], {"private": False})
        assert read == [(out["id"], True), (out["id"], False)]

    def test_and_a_switch_made_in_notion(self, fake, conn, monkeypatch):
        from apps.trip import calendar_sync, discovery
        out, _ = make(fake)
        fake.update_page(out["id"], {"Private": {"checkbox": True}})
        monkeypatch.setattr(discovery, "_app_wrote_since", lambda *a, **k: False)
        monkeypatch.setattr(discovery, "_sync_window", lambda *a, **k: [])
        read = []
        monkeypatch.setattr(calendar_sync, "after_sync",
                            lambda trip_id=None: read.append((trip_id, trips.is_private(trip_id))))
        discovery.watch(client=fake, today=TODAY)
        assert read == [(out["id"], True)]

    def test_a_country_must_be_two_letters_and_units_one_of_two(self):
        with pytest.raises(creation.Invalid):
            creation.validate({**REQUEST, "country": "France"})
        with pytest.raises(creation.Invalid):
            creation.validate({**REQUEST, "units": "furlongs"})
        assert creation.validate({**REQUEST, "country": "fr", "units": "metric"})["country"] == "FR"

    def test_a_change_listener_hears_a_visibility_change(self, fake, conn):
        heard = []
        trips.LISTENERS.append(lambda: heard.append(1))
        try:
            out, _ = make(fake)
            creation.update(fake, out["id"], {"private": True})
        finally:
            trips.LISTENERS.pop()
        assert heard


class TestWhatACountryAdds:
    def test_language_units_emergency_and_plug(self):
        assert country.language_of("FR") == "French"
        assert country.units_of("FR") == "metric" and country.units_of("US") == "imperial"
        assert country.emergency_of("GB") == "999"
        # A police number alone was shown as the one for everything (review, Dec 24).
        assert country.emergency_of("CN") == "Police 110, ambulance 120, fire 119"
        assert country.emergency_of("jp") == "Police 110, ambulance and fire 119"
        assert country.emergency_of("BG") == "112" and geocode.CURRENCY["BG"] == "EUR"
        assert country.plug_of("GB")["types"] == ["G"]

    def test_an_unknown_country_claims_nothing(self):
        assert country.language_of("ZZ") is None and country.emergency_of("ZZ") is None and country.plug_of("ZZ") is None

    def test_mexico_city_keeps_its_own_language_and_units(self, conn):
        from apps.trip import config
        # Called outright: a `hasattr(config, "load")` guard here named a function config never had, so no
        # assertion ever ran. Mexico City with nothing set reads Spanish and °F (its owner's choice, 2026-10-22).
        cfg = config.get(scope.DEFAULT_TRIP_ID, conn)
        assert (cfg.language, cfg.units, cfg.country) == ("Spanish", "imperial", "MX")


class TestFinalReview:
    def test_trash_of_a_private_trip_is_a_404_for_her(self, both):
        # The owner's private trip answers "no such trip" before anything about how it was made.
        row = both.execute("SELECT * FROM trips WHERE id = ?", (P,)).fetchone()
        token = access.set_viewer(access.PARTNER)
        try:
            with pytest.raises(LookupError):
                creation._may_change(row, "partner")
        finally:
            access.reset_viewer(token)

    def test_money_still_knows_a_private_trip_when_she_asks(self, both):
        from server import money_trips

        names = {t["name"] for t in as_partner(money_trips.known_trips)}
        assert "Surprise" in names and "Lisbon" in names


class TestAPrivateTripsPagesAreNotThereForHer:
    """Routes that name a stop or a place by its Notion id answer for that page's trip: a page of a trip hidden from
    her is the same 404 as the trip (review 2026-11-13, #7)."""

    STOP_P, PLACE_P = "5e1f0a11-0000-0000-0000-0000000000a1", "5e1f0a11-0000-0000-0000-0000000000a2"
    STOP_O = "5e1f0a11-0000-0000-0000-0000000000b1"

    @pytest.fixture
    def pages(self, both):
        for source, pid, trip in (("itinerary", self.STOP_P, P), ("places", self.PLACE_P, P),
                                  ("itinerary", self.STOP_O, O)):
            both.execute("INSERT INTO pages (source, id, url, edited, props, trip_id) VALUES (?, ?, NULL, NULL, '{}', ?)",
                         (source, pid, trip))
        both.commit()
        return both

    def _routes(self):
        from apps.trip import routes

        s, p = self.STOP_P, self.PLACE_P
        return {
            "gist": lambda: routes.page_gist(s),
            "body": lambda: routes.page_body(s),
            "tickets": lambda: routes.stop_tickets(s),
            "reservation": lambda: routes.set_reservation(s, {"status": "Reconfirmed"}),
            "booked": lambda: routes.mark_booked(s, {}),
            "edit": lambda: routes.edit_stop(s, {"notes": "x"}),
            "remove stop": lambda: routes.remove_stop(s),
            "add stop": lambda: routes.add_stop({"day": "2026-12-02", "place_id": p}),
            "remove place": lambda: routes.remove_place(p),
            "place status": lambda: routes.place_status(p, {"status": "Been"}),
            "live": lambda: routes.place_live_check(p, {"date": "2026-12-02", "party": 2}),
        }

    def test_every_page_route_is_a_404_for_her(self, pages):
        from fastapi import HTTPException

        for name, call in self._routes().items():
            with pytest.raises(HTTPException) as caught:
                as_partner(call)
            assert caught.value.status_code == 404, name

    def test_a_page_of_a_trip_she_can_see_passes(self, pages):
        from apps.trip import routes

        assert as_partner(lambda: routes._page_is_visible(self.STOP_O)) is None

    def test_the_owner_passes_for_his_private_trip(self, pages):
        from apps.trip import routes

        assert routes._page_is_visible(self.STOP_P) is None


class TestHerResearchIsForTripsSheCanSee:
    """Re-check hours and Find events are hers too (the owner, 2026-11-14: "Let her use the AI budget wherever it
    is applicable"), for a trip she can see: a private trip is the same 404 as the trip, before any budget is spent."""

    def _start(self, monkeypatch):
        from apps.trip import research, routes, sync

        started = []
        monkeypatch.setattr(sync, "last", lambda: {"last_success": {"ok": True}})
        monkeypatch.setattr(research, "available", lambda: {"ok": True, "reasons": []})
        monkeypatch.setattr(research, "start", lambda kind, force=False: started.append((kind, scope.resolve())) or {"kind": kind})
        return routes, started

    def test_a_private_trip_is_a_404_for_her_and_nothing_starts(self, both, monkeypatch):
        from fastapi import HTTPException

        routes, started = self._start(monkeypatch)
        for kind in ("hours", "events"):
            with scope.use(P), pytest.raises(HTTPException) as caught:
                as_partner(lambda: routes.start_research(kind))  # noqa: B023 — called in this turn of the loop
            assert caught.value.status_code == 404
        assert started == []

    def test_she_starts_it_for_a_trip_she_can_see(self, both, monkeypatch):
        routes, started = self._start(monkeypatch)
        with scope.use(O):
            as_partner(lambda: routes.start_research("hours"))
        assert started == [("hours", O)]

    def test_the_owner_starts_it_for_his_private_trip(self, both, monkeypatch):
        routes, started = self._start(monkeypatch)
        with scope.use(P):
            routes.start_research("events")
        assert started == [("events", P)]
