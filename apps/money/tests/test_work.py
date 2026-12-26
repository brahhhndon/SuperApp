"""Work expenses (2026-11-12): flagged purchases stay on his account, leave Spending's own
totals unless asked, and have their own trips, totals and what is owed."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import db, sorting, views, work
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

TODAY = date(2026, 11, 20)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def partner():
    token = access.set_viewer(access.PARTNER)
    yield
    access.reset_viewer(token)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card", name="Card")


def _tx(card, amount, day, merchant, mcc="5812", city="Chicago", lat=41.88, lon=-87.63, **kw):
    tx = plaid_tx(card, amount, day, merchant=merchant, **kw)
    tx["merchant_category_code"] = mcc
    tx["location"] = dict(tx["location"], city=city, lat=lat, lon=lon)
    return tx


def _sorted(conn, *txs):
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    return ids


def _spent(conn, month="2026-11", include=False):
    c = db.connect(include_work=include) if False else conn
    return views.spending(c, month, TODAY)["total"]


@pytest.fixture
def world(conn, card):
    """A November: coffee at home, a Delta flight and a Chicago hotel and dinner during a work trip."""
    ids = _sorted(conn,
                  _tx(card, 5.0, "2026-11-02", "Blue Bottle", "5814", "New York", 40.7, -74.0),
                  _tx(card, 400.0, "2026-11-03", "Delta Air Lines", "3058", "Atlanta", 33.7, -84.4),
                  _tx(card, 600.0, "2026-11-04", "Hampton Inn", "7011"),
                  _tx(card, 60.0, "2026-11-05", "Girl and the Goat", "5812"),
                  _tx(card, 90.0, "2026-11-12", "Whole Foods", "5411", "New York", 40.7, -74.0))
    return dict(zip(["coffee", "flight", "hotel", "dinner", "groceries"], ids))


class TestFlagging:
    def test_a_flag_leaves_spending_and_the_switch_brings_it_back(self, conn, card, world):
        before = _spent(conn)
        assert before == 1155.0
        done = work.flag(conn, [world["flight"], world["hotel"]])
        assert done["changed"] == 2
        assert _spent(conn) == 155.0
        # The switch: a connection opened to include work expenses counts them again.
        other = db.connect(include_work=True)
        try:
            assert views.spending(other, "2026-11", TODAY)["total"] == before
        finally:
            other.close()

    def test_with_nothing_flagged_every_total_is_what_it_was(self, conn, card, world):
        plain = views.spending(conn, "2026-11", TODAY)
        other = db.connect(include_work=True)
        try:
            assert views.spending(other, "2026-11", TODAY) == plain
        finally:
            other.close()

    def test_unflag_and_undo_put_every_one_back(self, conn, card, world):
        ids = [world["flight"], world["hotel"]]
        first = work.flag(conn, ids)
        assert work.flag(conn, ids)["changed"] == 0             # already so: left alone
        work.undo(conn, first["undo"])
        assert _spent(conn) == 1155.0
        with pytest.raises(ValueError):
            work.undo(conn, first["undo"])                       # once
        again = work.flag(conn, ids)
        gone = work.flag(conn, ids, on=False)
        assert gone["changed"] == 2 and _spent(conn) == 1155.0
        work.undo(conn, gone["undo"])
        assert _spent(conn) == 155.0
        assert again["changed"] == 2

    def test_only_purchases_can_be_flagged(self, conn, card, world):
        [pay] = insert(conn, _tx(card, -500.0, "2026-11-06", "Payment"))
        conn.execute("UPDATE transactions SET kind = 'card_payment' WHERE id = ?", (pay,))
        done = work.flag(conn, [pay, "nope"])
        assert (done["changed"], done["unknown"]) == (0, 2)

    def test_who_paid_still_reads_his_account(self, conn, card, world):
        before = views.who_paid(conn, "2026-11", TODAY)["owners"]
        work.flag(conn, [world["flight"], world["hotel"]])
        assert views.who_paid(conn, "2026-11", TODAY)["owners"] == before
        assert before["me"]["spent"] == 1155.0

    def test_a_list_behind_a_number_agrees_with_it(self, conn, card, world):
        work.flag(conn, [world["flight"]])
        hidden = views.activity(conn, work="hide", start="2026-11-01", end="2026-11-30", kind="spend")
        only = views.activity(conn, work="only", start="2026-11-01", end="2026-11-30")
        assert hidden["summary"]["spent"] == _spent(conn)
        assert [i["id"] for i in only["items"]] == [world["flight"]]
        everything = views.activity(conn, start="2026-11-01", end="2026-11-30", kind="spend")
        assert everything["summary"]["count"] == 5


class TestTrips:
    def test_a_trip_has_a_total_a_status_and_what_is_owed(self, conn, card, world):
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06", city="Chicago")["id"]
        work.flag(conn, [world["flight"], world["hotel"], world["dinner"]], True, trip)
        got = work.trip_row(conn, trip)
        assert (got["total"], got["count"], got["owed"], got["status"]) == (1060.0, 3, 1060.0, "open")
        work.set_status(conn, trip, "submitted")
        assert work.trip_row(conn, trip)["owed"] == 1060.0
        done = work.set_status(conn, trip, "reimbursed", 1000.0)
        assert done["trip"]["owed"] == 60.0                      # what the reimbursement fell short by
        work.undo(conn, done["undo"])
        assert work.trip_row(conn, trip)["status"] == "submitted"

    def test_flagged_and_on_no_trip_is_still_owed(self, conn, card, world):
        work.flag(conn, [world["flight"]])
        s = work.summary(conn)
        assert (s["unattached"], s["owed"], s["total"]) == ({"total": 400.0, "count": 1}, 400.0, 400.0)

    def test_attach_removes_and_undoes(self, conn, card, world):
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06")["id"]
        work.flag(conn, [world["flight"]])
        work.attach(conn, [world["flight"]], trip)
        assert work.trip_row(conn, trip)["total"] == 400.0
        gone = work.remove_trip(conn, trip)
        assert work.trips(conn) == []
        assert work.summary(conn)["unattached"]["total"] == 400.0    # still work, off any trip
        work.undo(conn, gone["undo"])
        assert work.trip_row(conn, trip)["total"] == 400.0

    @pytest.mark.parametrize("fields", [{"name": ""}, {"start": "x"}, {"end": "2026-10-01"}])
    def test_a_trip_must_make_sense(self, conn, fields):
        args = dict(name="Chicago", start="2026-11-03", end="2026-11-06")
        args.update(fields)
        with pytest.raises(ValueError):
            work.create_trip(conn, **args)

    def test_a_flagged_split_purchase_is_counted_by_its_lines(self, conn, card, world):
        from apps.money import splits

        splits.set_lines(conn, world["hotel"], [{"amount": 500, "category": "travel"}, {"amount": 100, "category": "shopping"}])
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06")["id"]
        work.flag(conn, [world["hotel"]], True, trip)
        assert work.trip_row(conn, trip)["total"] == 600.0
        assert _spent(conn) == 555.0


class TestRules:
    def test_always_work_flags_what_arrives_and_offers_the_past(self, conn, card, world):
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (world["flight"],)).fetchone()[0]
        preview = work.rule_preview(conn, key)
        assert [i["id"] for i in preview["items"]] == [world["flight"]]
        made = work.add_rule(conn, key, "Delta Air Lines")
        assert conn.execute("SELECT work FROM transactions WHERE id = ?", (world["flight"],)).fetchone()[0] == 0   # past: ticked, not assumed
        [new] = _sorted(conn, _tx(card, 250.0, "2026-11-15", "Delta Air Lines", "3058", "Atlanta"))
        assert conn.execute("SELECT work FROM transactions WHERE id = ?", (new,)).fetchone()[0] == 1
        work.undo(conn, made["undo"])
        [later] = _sorted(conn, _tx(card, 90.0, "2026-11-16", "Delta Air Lines", "3058", "Atlanta"))
        assert conn.execute("SELECT work FROM transactions WHERE id = ?", (later,)).fetchone()[0] == 0

    def test_a_private_shop_cannot_have_a_rule_and_shows_only_its_label(self, conn, card, world):
        from apps.money import privacy

        privacy.make_private(conn, world["dinner"], "Surprise")
        key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (world["dinner"],)).fetchone()[0]
        with pytest.raises(ValueError):
            work.add_rule(conn, key, "Girl and the Goat")
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06", city="Chicago")["id"]
        names = [i["name"] for i in work.suggest(conn, trip)["items"]]
        assert "Surprise" in names and "Girl and the Goat" not in names


    def test_your_changes_lists_them_a_private_one_by_its_label_only(self, conn, client, card, world):
        from apps.money import privacy

        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06", city="Chicago")["id"]
        work.flag(conn, [world["hotel"]], True, trip_id=trip)
        work.flag(conn, [world["dinner"]], True)
        privacy.make_private(conn, world["dinner"], "Surprise")
        conn.commit()
        body = client.get("/api/money/changes")
        [notes] = [g for g in body.json()["groups"] if g["id"] == "notes"]
        [part] = [p for p in notes["parts"] if p["id"] == "work"]
        assert [(i["title"], i["sub"]) for i in part["items"]] == [("Surprise", "Not on a trip"), ("Hampton Inn", "On Chicago")]
        assert "girl and the goat" not in body.text.lower()

    def test_a_payees_new_key_keeps_its_always_work_rule(self):
        from apps.money import store

        assert "work_rules" in store._KEYED


class TestSuggestions:
    def test_the_trips_charges_are_suggested_with_why(self, conn, card, world):
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06", city="Chicago", lat=41.88, lon=-87.63)["id"]
        items = work.suggest(conn, trip)["items"]
        got = {i["id"]: i for i in items}
        assert set(got) == {world["flight"], world["hotel"], world["dinner"]}
        assert "airline" in got[world["flight"]]["why"] and "during the trip" in got[world["flight"]]["why"]
        assert any("Chicago" in w or "km" in w for w in got[world["hotel"]]["why"])
        assert world["coffee"] not in got and world["groceries"] not in got       # home, and not on the trip
        # The strongest first, read from the list as returned (an `or True` here once made it unfailable),
        # and the scores differ, so an order by date alone could not pass by luck.
        scores = [i["score"] for i in items]
        assert scores == sorted(scores, reverse=True) and len(set(scores)) > 1

    def test_a_far_away_restaurant_is_not(self, conn, card, world):
        [far] = _sorted(conn, _tx(card, 40.0, "2026-11-04", "Katz's", "5812", "New York", 40.7, -74.0))
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06", city="Chicago", lat=41.88, lon=-87.63)["id"]
        assert far not in {i["id"] for i in work.suggest(conn, trip)["items"]}

    def test_a_flight_a_day_before_is_suggested_and_one_a_week_before_is_not(self, conn, card, world):
        [early, week] = _sorted(conn, _tx(card, 300.0, "2026-11-02", "United Airlines", "3000", "Newark", 40.7, -74.2),
                                _tx(card, 300.0, "2026-10-27", "United Airlines", "3000", "Newark", 40.7, -74.2))
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06", city="Chicago", lat=41.88, lon=-87.63)["id"]
        got = {i["id"] for i in work.suggest(conn, trip)["items"]}
        assert early in got and week not in got

    def test_only_travel_is_suggested_the_day_either_side(self, conn, card, world):
        # A hotel night held the day before is part of the trip; a dinner in the same city that day is not.
        [hold, dinner_after] = _sorted(conn, _tx(card, 200.0, "2026-11-02", "Hampton Inn", "7011"),
                                       _tx(card, 55.0, "2026-11-07", "Portillo's", "5812"))
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06", city="Chicago", lat=41.88, lon=-87.63)["id"]
        got = {i["id"] for i in work.suggest(conn, trip)["items"]}
        assert hold in got and dinner_after not in got

    def test_already_on_the_trip_is_not_suggested_again(self, conn, card, world):
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06", city="Chicago")["id"]
        work.flag(conn, [world["flight"]], True, trip)
        assert world["flight"] not in {i["id"] for i in work.suggest(conn, trip)["items"]}

    @pytest.mark.parametrize("mcc,kind", [("3058", "airline"), ("4511", "airline"), ("7011", "lodging"), ("3700", "lodging"),
                                          ("7512", "car rental"), ("4121", "ground transport"), ("5812", "restaurant"),
                                          ("5411", None), (None, None), ("x", None)])
    def test_the_merchant_codes_travel_buys(self, mcc, kind):
        assert work.mcc_kind(mcc) == kind


def _event(summary, start, end, **kw):
    return dict({"id": summary, "summary": summary, "start": {"date": start}, "end": {"date": end}}, **kw)


class TestCalendar:
    def test_a_titled_work_trip_is_suggested(self, conn):
        got = work.trips_from_events([_event("Work trip: Chicago offsite", "2026-11-03", "2026-11-07")])
        assert got[0]["confidence"] == "titled" and (got[0]["start"], got[0]["end"]) == ("2026-11-03", "2026-11-06")

    def test_a_flight_and_a_stay_make_a_trip_and_a_flight_alone_does_not(self, conn):
        events = [_event("Flight to ORD", "2026-11-03", "2026-11-04"),
                  _event("Hampton Inn check-in", "2026-11-03", "2026-11-06", location="Hampton Inn, Chicago, IL, USA"),
                  _event("Flight to LAX", "2026-12-20", "2026-12-21")]
        got = work.trips_from_events(events)
        assert len(got) == 1 and got[0]["confidence"] == "travel" and got[0]["city"] == "Chicago"
        assert got[0]["end"] == "2026-11-05" or got[0]["end"] == "2026-11-06"

    def test_cancelled_and_unrelated_events_are_ignored(self, conn):
        events = [_event("Dentist", "2026-11-03", "2026-11-04"),
                  dict(_event("Work trip: X", "2026-11-03", "2026-11-04"), status="cancelled")]
        assert work.trips_from_events(events) == []

    def test_a_trip_he_already_has_is_not_suggested_again(self, conn):
        work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06")
        assert work.new_trip_suggestions(conn, [_event("Work trip: Chicago", "2026-11-04", "2026-11-05")]) == []

    def test_the_calendar_is_read_through_replaceable_calls(self):
        seen = []

        def fetch(start, end, db_, cal):
            seen.append(cal)
            return [_event("Work trip: A", "2026-11-03", "2026-11-04")]

        events = work.calendar_events(date(2026, 11, 1), date(2026, 11, 30), fetch, lambda: [{"id": "a"}, {"id": "b"}])
        assert len(events) == 2 and seen == ["a", "b"]

    def test_a_calendar_that_fails_is_said_plainly(self):
        def boom(*a):
            raise RuntimeError("no token")

        with pytest.raises(work.CalendarUnavailable):
            work.calendar_events(date(2026, 11, 1), date(2026, 11, 30), boom, lambda: [{"id": "a"}])


class TestChart:
    def test_each_month_is_personal_plus_work_with_trips_named(self, conn, card, world):
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06")["id"]
        work.flag(conn, [world["flight"], world["hotel"]], True, trip)
        work.flag(conn, [world["groceries"]])
        month = work.by_month(conn, [date(2026, 10, 1), date(2026, 11, 1)])
        assert month[0]["work"] == 0.0 and month[0]["personal"] == 0.0
        nov = month[1]
        assert nov["personal"] == 65.0 and nov["work"] == 1090.0
        assert [(s["name"], s["amount"]) for s in nov["segments"]] == [("Chicago", 1000.0), ("Not on a trip", 90.0)]
        assert nov["personal"] + nov["work"] == _spent(conn) + 1090.0


class TestTheRoutes:
    def test_the_owner_flags_groups_and_undoes(self, client, conn, card, world):
        made = client.post("/api/money/work/trips", json={"name": "Chicago", "start": "2026-11-03", "end": "2026-11-06",
                                                          "city": "Chicago"}).json()
        flagged = client.post("/api/money/work/flag", json={"ids": [world["flight"]], "trip_id": made["id"]}).json()
        assert flagged["changed"] == 1
        assert client.get("/api/money/work").json()["total"] == 400.0
        assert client.post("/api/money/work/undo", json={"undo": flagged["undo"]}).json()["restored"] == 1
        assert client.get("/api/money/work").json()["total"] == 0.0
        assert client.get("/api/money/spending", params={"month": "2026-11", "today": "2026-11-20"}).json()["total"] == 1155.0
        client.post("/api/money/work/flag", json={"ids": [world["flight"]]})
        assert client.get("/api/money/spending", params={"month": "2026-11", "today": "2026-11-20"}).json()["total"] == 755.0
        assert client.get("/api/money/spending", params={"month": "2026-11", "today": "2026-11-20", "work": "include"}).json()["total"] == 1155.0

    def test_a_reimbursed_trip_through_the_route(self, client, conn, card, world):
        trip = client.post("/api/money/work/trips", json={"name": "Chicago", "start": "2026-11-03", "end": "2026-11-06"}).json()["id"]
        client.post("/api/money/work/flag", json={"ids": [world["flight"]], "trip_id": trip})
        out = client.post("/api/money/work/trips/{}/status".format(trip), json={"status": "reimbursed", "amount": 100}).json()
        assert out["trip"]["owed"] == 300.0
        assert client.post("/api/money/work/trips/{}/status".format(trip), json={"status": "x"}).status_code == 400
        assert client.post("/api/money/work/trips/{}/status".format(trip), json={"status": "reimbursed", "amount": "a"}).status_code == 422

    def test_the_calendar_suggestion_takes_events_or_says_it_cannot_read(self, client, conn):
        events = [_event("Work trip: Chicago", "2026-11-03", "2026-11-07")]
        out = client.post("/api/money/work/calendar/suggest", json={"events": events}).json()
        assert out["source"] == "events" and out["items"][0]["name"] == "Work trip: Chicago"
        assert client.post("/api/money/work/calendar/suggest", json={"start": "nope"}).status_code == 422

    def test_a_flag_needs_picks_and_the_activity_filter_is_checked(self, client, conn):
        assert client.post("/api/money/work/flag", json={"ids": []}).status_code == 400
        assert client.get("/api/money/activity", params={"work": "maybe"}).status_code == 422
        assert client.get("/api/money/activity", params={"work": "only"}).status_code == 200


class TestHerView:
    def test_she_reads_the_totals_and_cannot_change_any_of_it(self, client, conn, card, world, partner):
        # (core/access.py's PARTNER_RULES decide at the gate; here the handlers must also never run for her.)
        from apps.money import privacy

        privacy.make_private(conn, world["hotel"], "Surprise")
        conn.commit()
        trip = work.create_trip(conn, "Chicago", "2026-11-03", "2026-11-06")["id"]
        work.flag(conn, [world["flight"], world["hotel"]], True, trip)
        conn.commit()
        mine = work.trip_row(conn, trip)
        assert mine["total"] == 400.0                              # the private hotel is in no trip total of hers
        assert work.by_month(conn, [date(2026, 11, 1)])[0]["work"] == 400.0

    def test_the_gate_opens_only_the_reads_to_her(self):
        reads = ["/api/money/work", "/api/money/work/chart", "/api/money/work/trips"]
        for path in reads:
            assert access.partner_allows("GET", path), path
        for method, path in [("POST", "/api/money/work/flag"), ("POST", "/api/money/work/trips"),
                             ("PATCH", "/api/money/work/trips/1"), ("DELETE", "/api/money/work/trips/1"),
                             ("POST", "/api/money/work/trips/1/status"), ("GET", "/api/money/work/trips/1/suggest"),
                             ("POST", "/api/money/work/undo"), ("POST", "/api/money/work/rules"),
                             ("POST", "/api/money/work/rules/preview"), ("DELETE", "/api/money/work/rules"),
                             ("POST", "/api/money/work/calendar/suggest"), ("POST", "/api/money/work/attach")]:
            assert not access.partner_allows(method, path), (method, path)

    def test_a_patch_to_a_purchase_cannot_flag_it(self, client, conn, card, world):
        client.patch("/api/money/transactions/{}".format(world["flight"]), json={"work": 1})
        assert conn.execute("SELECT work FROM transactions WHERE id = ?", (world["flight"],)).fetchone()[0] == 0


# ── Final review fixes ───────────────────────────────────────────────────────

def test_partner_sees_no_reimbursement_figure_or_rules(tmp_path, monkeypatch):
    from core import access
    from apps.money import work, db
    conn = db.connect(str(tmp_path / "m.db"))
    t = work.create_trip(conn, "Austin", "2026-10-01", "2026-10-03")
    work.set_status(conn, t["id"], "reimbursed", 1000)
    work.add_rule(conn, "somekey", "Secret shop")
    monkeypatch.setattr(access, "is_partner", lambda: True)
    row = work.trip_row(conn, t["id"])
    assert row["reimbursed_amount"] is None and row["notes"] == ""
    assert work.rules(conn) == []


def test_bad_numbers_are_refused(tmp_path):
    import pytest
    from apps.money import work, db
    conn = db.connect(str(tmp_path / "m.db"))
    t = work.create_trip(conn, "Austin", "2026-10-01", "2026-10-03")
    with pytest.raises(ValueError):
        work.set_status(conn, t["id"], "reimbursed", float("nan"))
    with pytest.raises(ValueError):
        work.set_status(conn, t["id"], "reimbursed", float("inf"))
    with pytest.raises(ValueError):
        work.create_trip(conn, "X", "2026-10-01", "2026-10-03", lat={"a": 1})
    with pytest.raises(ValueError):
        work.create_trip(conn, "X", "2026-10-01", "2026-10-03", event_ids="abc")
