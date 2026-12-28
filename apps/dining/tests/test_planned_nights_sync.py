"""Planned nights and Notion both ways, through a fake Notion.

Pinned: the first pass exports; a night typed in Notion is created here; an
edit on either side reaches the other; a move onto a planned date is refused
and said; a moved night with a calendar hold is raised, never re-held by the
sync; a delete on either side reaches the other.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
import superapp_fake_notion

from core import notion_hub, sync_notes, two_way
from core.notion import NotionError

from app.database import SessionLocal, create_all
from app.models import PlannedNight, Restaurant
from app.services import drop_alarms
from app.services import planned_nights_sync as nights

TODAY = date(2026, 10, 25)
SCHEMAS = {
    "ds-Planned nights": {"Name": "title", "Date": "date", "Restaurant": "relation", "Status": "select",
                          "Reservation time": "rich_text", "Notes": "rich_text", "Calendar hold": "checkbox",
                          "App id": "number"},
    "ds-Restaurants": {"Name": "title", "App id": "number"},
}


class FakeNotion(superapp_fake_notion.FakeNotion):
    def __init__(self):
        super().__init__(SCHEMAS)

    def night_page(self, night_id):
        return self.page_of("Planned nights", night_id)


@pytest.fixture
def db(monkeypatch):
    create_all()
    monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)
    session = SessionLocal()
    session.query(PlannedNight).delete()
    session.query(Restaurant).delete()
    session.commit()
    try:
        yield session
    finally:
        session.rollback()
        session.query(PlannedNight).delete()
        session.query(Restaurant).delete()
        session.commit()
        session.close()


@pytest.fixture
def fake(db):
    f = FakeNotion()
    r = Restaurant(name="Raoul's")
    db.add(r)
    db.commit()
    f.raoul_id = r.id
    f.raoul_page = f.add("Restaurants", Name="Raoul's", App_id=r.id)
    return f


def run(db, fake):
    return nights.sync(db, notion_hub.Hub(fake), today=TODAY)


def plan(db, **over):
    fields = dict(date=date(2026, 10, 30), custom_name="Tacos al pastor", status="planned")
    fields.update(over)
    n = PlannedNight(**fields)
    db.add(n)
    db.commit()
    return n


def notes():
    return {n["key"]: n for n in sync_notes.open_notes()}


class TestTimes:
    @pytest.mark.parametrize("typed,stored", [("7:30pm", "19:30"), ("7 PM", "19:00"), ("19:30", "19:30"),
                                              ("12am", "00:00"), ("12:15 p.m.", "12:15"), ("soon", None),
                                              ("13pm", None), ("", None)])
    def test_read_as_typed(self, typed, stored):
        assert nights.parse_time(typed) == stored

    def test_written_in_twelve_hours(self):
        assert (nights.twelve("19:30"), nights.twelve("19:00"), nights.twelve("00:15")) == ("7:30pm", "7:00pm",
                                                                                         "12:15am")


class TestBothWays:
    def test_the_first_pass_exports_with_the_restaurant_related(self, db, fake):
        n = plan(db, restaurant_id=fake.raoul_id, custom_name=None, reservation_time="19:30")
        assert run(db, fake)["exported"] == 1
        props = fake.props(fake.night_page(n.id))
        assert props["Name"] == "Raoul's" and props["Restaurant"] == [fake.raoul_page]
        assert props["Reservation time"] == "7:30pm" and props["Status"] == "Planned"
        assert run(db, fake)["unchanged"] == 1

    def test_a_night_planned_in_notion_is_created_here(self, db, fake):
        pid = fake.add("Planned nights", Name="Raoul's", Date="2026-11-06", Restaurant=[fake.raoul_page],
                       Reservation_time="8pm")
        assert run(db, fake)["imported"] == 1
        n = db.query(PlannedNight).one()
        assert (n.date, n.restaurant_id, n.custom_name, n.reservation_time, n.status) == (
            date(2026, 11, 6), fake.raoul_id, None, "20:00", "planned")
        assert fake.props(pid)["App id"] == n.id and n.calendar_event_id is None     # no hold made
        assert run(db, fake)["imported"] == 0

    def test_edits_on_each_side(self, db, fake):
        n = plan(db)
        run(db, fake)
        pid = fake.night_page(n.id)
        fake.edit(pid, Notes="Bring cash.", Status="Confirmed")
        n.reservation_time = "18:45"
        db.commit()
        run(db, fake)
        db.refresh(n)
        assert (n.notes, n.status) == ("Bring cash.", "confirmed")
        assert fake.props(pid)["Reservation time"] == "6:45pm"
        assert notes() == {}

    def test_a_move_onto_a_planned_date_is_refused_and_said(self, db, fake):
        a = plan(db)
        plan(db, date=date(2026, 10, 31), custom_name="Pizza")
        run(db, fake)
        fake.edit(fake.night_page(a.id), Date="2026-10-31")
        run(db, fake)
        db.refresh(a)
        assert a.date == date(2026, 10, 30)
        assert "can't move to 2026-10-31" in notes()["dining:clash:{}".format(a.id)]["title"]

    def test_a_moved_night_with_a_hold_is_raised_and_the_calendar_left_alone(self, db, fake):
        n = plan(db, calendar_event_id="evt-1", reservation_time="19:00")
        run(db, fake)
        pid = fake.night_page(n.id)
        assert fake.props(pid)["Calendar hold"] is True
        fake.edit(pid, Date="2026-11-01")
        run(db, fake)
        db.refresh(n)
        assert n.date == date(2026, 11, 1) and n.calendar_event_id == "evt-1"
        note = notes()["dining:hold:{}".format(n.id)]
        assert "2026-11-01 at 7:00pm" in note["detail"] and "2026-10-30 at 7:00pm" in note["detail"]

    def test_deletes_go_both_ways(self, db, fake):
        a = plan(db)
        b = plan(db, date=date(2026, 10, 31), custom_name="Pizza")
        run(db, fake)
        page_b = fake.night_page(b.id)
        fake.update_page(fake.night_page(a.id), in_trash=True)
        db.delete(b)
        db.commit()
        result = run(db, fake)
        assert result["removed"] == 2
        assert db.query(PlannedNight).count() == 0 and page_b in fake.trashed

    @pytest.mark.parametrize("side", ("app", "notion"))
    def test_nights_gone_all_at_once_are_put_back(self, db, fake, side):
        """A restored tracker.db or an emptied Notion database is not four deletions (review 2026-12-23, 2.6)."""
        ids = [plan(db, date=date(2026, 10, 26 + i), custom_name="Night {}".format(i)).id for i in range(4)]
        run(db, fake)
        if side == "app":
            db.query(PlannedNight).delete()
            db.commit()
        else:
            fake.pages["ds-Planned nights"].clear()
        assert run(db, fake)["removed"] == 0
        assert sorted(n.id for n in db.query(PlannedNight)) == ids
        assert len(fake.pages["ds-Planned nights"]) == 4 and fake.trashed == []
        assert "dining:putback:" + side in notes()

    def _four(self, db, fake, **first):
        rows = [plan(db, date=date(2026, 10, 26 + i), custom_name="Night {}".format(i), **(first if i == 0 else {}))
                for i in range(4)]
        ids = [n.id for n in rows]
        run(db, fake)
        return ids

    @pytest.mark.parametrize("side", ("app", "notion"))
    def test_a_put_back_that_fails_half_way_goes_on_next_time(self, db, fake, monkeypatch, side):
        """What was left is too little to look like a lost table; it is remembered instead (review, 2026-12-23)."""
        ids = self._four(db, fake)
        if side == "app":
            db.query(PlannedNight).delete()
            db.commit()
        else:
            fake.pages["ds-Planned nights"].clear()
        name = "update_page" if side == "app" else "create_page"
        real, calls = getattr(fake, name), []

        def third_fails(*args, **kw):
            calls.append(1)
            if len(calls) == 3:
                raise NotionError("503")
            return real(*args, **kw)

        monkeypatch.setattr(fake, name, third_fails)
        with pytest.raises(NotionError):
            run(db, fake)
        db.rollback()
        assert run(db, fake)["removed"] == 0
        assert sorted(n.id for n in db.query(PlannedNight)) == ids and fake.trashed == []
        assert len(fake.pages["ds-Planned nights"]) == 4
        assert run(db, fake)["unchanged"] == 4

    def test_a_surprise_put_back_is_still_a_surprise(self, db, fake):
        first = self._four(db, fake, surprise=True)[0]
        assert not any("surprise" in str(props).lower() for props in fake.pages["ds-Planned nights"].values())
        db.query(PlannedNight).delete()
        db.commit()
        run(db, fake)
        assert [n.id for n in db.query(PlannedNight).filter_by(surprise=True)] == [first]
        assert not any(k.startswith("dining:surprise:") for k in notes())

    def test_a_night_with_no_record_comes_back_hidden_and_says_so(self, db, fake):
        fake.add("Planned nights", Name="Tacos", Date="2026-11-06", App_id=41)
        fake.add("Planned nights", Name="Typed in Notion", Date="2026-11-07")
        run(db, fake)
        assert {n.custom_name: n.surprise for n in db.query(PlannedNight)} == {"Tacos": True, "Typed in Notion": False}
        assert len([k for k in notes() if k.startswith("dining:surprise:")]) == 1

    def test_a_night_typed_in_notion_is_no_surprise_when_the_pass_fails_after_it(self, db, fake, monkeypatch):
        fake.add("Planned nights", Name="Typed", Date="2026-11-07")
        plan(db)                                        # still to be exported when Notion fails
        real = fake.create_page
        monkeypatch.setattr(fake, "create_page", lambda *a, **k: (_ for _ in ()).throw(NotionError("503")))
        with pytest.raises(NotionError):
            run(db, fake)
        db.rollback()
        monkeypatch.setattr(fake, "create_page", real)
        run(db, fake)
        assert {n.custom_name: n.surprise for n in db.query(PlannedNight)} == {"Typed": False, "Tacos al pastor": False}
        assert len(fake.pages["ds-Planned nights"]) == 2 and notes() == {}

    @pytest.mark.parametrize("where", ("app", "notion"))
    def test_a_new_night_never_takes_the_id_of_one_waiting_to_come_back(self, db, fake, client, where):
        ids = self._four(db, fake)
        db.query(PlannedNight).delete()
        db.commit()
        held = client.post("/api/planned-nights", json={"date": "2026-10-29", "custom_name": "On Night 3's date"}).json()
        run(db, fake)
        if where == "app":
            client.post("/api/planned-nights", json={"date": "2026-11-20", "custom_name": "Fresh"})
        else:
            fake.add("Planned nights", Name="Fresh", Date="2026-11-20")
        db.expire_all()
        run(db, fake)
        run(db, fake)
        names = [fake.props(p)["Name"] for p in fake.pages["ds-Planned nights"]]
        assert sorted(names) == ["Fresh", "Night 0", "Night 1", "Night 2", "Night 3", "On Night 3's date"]
        assert held["id"] > max(ids) and fake.trashed == []

    def test_nights_deleted_by_hand_stay_deleted_however_many(self, db, fake, client):
        ids = self._four(db, fake)
        for night_id in ids[:3]:
            assert client.delete("/api/planned-nights/{}".format(night_id)).status_code == 204
        db.expire_all()
        assert run(db, fake)["removed"] == 3
        assert [n.id for n in db.query(PlannedNight)] == ids[3:] and len(fake.trashed) == 3
        assert two_way.deletions("dining", "nights") == set()

    def test_a_put_back_night_whose_date_is_taken_keeps_its_page(self, db, fake):
        ids = self._four(db, fake)
        db.query(PlannedNight).delete()
        db.add(PlannedNight(id=max(ids) + 50, date=date(2026, 10, 27), custom_name="Something new", status="planned"))
        db.commit()
        for _ in range(3):
            assert run(db, fake)["removed"] == 0
        assert fake.trashed == []

    def test_a_new_night_in_notion_never_takes_a_lost_ones_id(self, db, fake):
        self._four(db, fake)
        db.query(PlannedNight).delete()
        db.commit()
        pid = fake.add("Planned nights", Name="Fresh", Date="2026-11-08")
        pages = fake.pages["ds-Planned nights"]
        fake.pages["ds-Planned nights"] = {pid: pages.pop(pid), **pages}      # Notion answers with it first
        run(db, fake)
        assert sorted(n.custom_name for n in db.query(PlannedNight)) == ["Fresh"] + ["Night {}".format(i) for i in range(4)]

    def test_a_database_rebuilt_in_notion_is_filled_again(self, db, fake, monkeypatch):
        plan(db)
        run(db, fake)
        monkeypatch.setitem(SCHEMAS, "ds-new", SCHEMAS["ds-Planned nights"])
        fake.pages["ds-new"] = {}
        monkeypatch.setattr(notion_hub.Hub, "source",
                            lambda self, section, title: "ds-new" if title == "Planned nights" else "ds-" + title)
        assert run(db, fake)["exported"] == 1 and db.query(PlannedNight).count() == 1

    @pytest.mark.parametrize("title", ("Planned nights", "Restaurants"))
    def test_a_missing_app_id_column_stops_the_pass(self, db, fake, monkeypatch, title):
        plan(db)
        run(db, fake)
        monkeypatch.setitem(SCHEMAS, "ds-" + title, {k: v for k, v in SCHEMAS["ds-" + title].items() if k != "App id"})
        with pytest.raises(NotionError, match="no 'App id' column"):
            run(db, fake)
        assert db.query(PlannedNight).count() == 1

    def test_old_nights_are_left_alone(self, db, fake):
        plan(db, date=date(2026, 10, 1))
        old = fake.add("Planned nights", Name="Old pizza", Date="2026-10-02")
        result = run(db, fake)
        assert (result["exported"], result["imported"]) == (0, 0)
        assert fake.props(old).get("App id") is None


class TestReviewOfDec24:
    """2.3 to 2.5: ids, replaced nights, edits made while a pass runs."""

    def test_a_duplicated_night_is_a_night_of_its_own(self, db, fake):
        n = plan(db, reservation_time="19:30")
        run(db, fake)
        copy = fake.duplicate(fake.night_page(n.id))
        run(db, fake)                                   # the same date still: said, nothing taken
        assert db.query(PlannedNight).count() == 1 and "dining:clash:new:" + copy in notes()
        fake.edit(copy, Date="2026-11-06", Name="Pizza")
        assert run(db, fake)["imported"] == 1
        by_day = {x.date.isoformat(): (x.id, x.custom_name) for x in db.query(PlannedNight)}
        assert by_day["2026-10-30"] == (n.id, "Tacos al pastor")
        new, name = by_day["2026-11-06"]
        assert name == "Pizza" and new != n.id and fake.props(copy)["App id"] == new
        assert notes() == {} and run(db, fake)["unchanged"] == 2

    def test_a_copy_of_a_surprise_is_a_surprise(self, db, fake):
        n = plan(db, surprise=True)
        run(db, fake)
        fake.edit(fake.duplicate(fake.night_page(n.id)), Date="2026-11-06")
        run(db, fake)
        assert [x.surprise for x in db.query(PlannedNight)] == [True, True]

    def test_an_id_once_used_is_never_used_again(self, db, fake, client):
        n = plan(db)
        run(db, fake)
        fake.update_page(fake.night_page(n.id), in_trash=True)
        run(db, fake)                                   # gone from both sides, and from the base
        made = client.post("/api/planned-nights", json={"date": "2026-11-20", "custom_name": "Fresh"}).json()
        client.delete("/api/planned-nights/{}".format(made["id"]))
        db.expire_all()
        assert made["id"] > n.id and nights.next_id(db) > made["id"]

    @pytest.mark.parametrize("many", (1, 4))
    def test_nights_deleted_and_planned_anew_on_the_same_dates_are_replaced(self, db, fake, many):
        rows = [plan(db, date=date(2026, 10, 26 + i), custom_name="Old {}".format(i)) for i in range(many)]
        run(db, fake)
        for n in rows:
            fake.update_page(fake.night_page(n.id), in_trash=True)
        for i in range(many):
            fake.add("Planned nights", Name="New {}".format(i), Date="2026-10-{}".format(26 + i))
        result = run(db, fake)
        assert (result["removed"], result["imported"]) == (many, many)
        assert sorted(x.custom_name for x in db.query(PlannedNight)) == ["New {}".format(i) for i in range(many)]
        again = run(db, fake)
        assert notes() == {} and (again["removed"], again["imported"], again["exported"]) == (0, 0, 0)

    @pytest.mark.parametrize("fails", (False, True))
    def test_a_night_planned_over_a_surprise_in_notion_is_still_one(self, db, fake, monkeypatch, fails):
        n = plan(db, surprise=True)
        run(db, fake)
        fake.update_page(fake.night_page(n.id), in_trash=True)
        fake.add("Planned nights", Name="Somewhere else", Date="2026-10-30")
        if fails:
            with monkeypatch.context() as m:
                m.setattr(fake, "update_page", lambda *a, **k: (_ for _ in ()).throw(NotionError("503")))
                with pytest.raises(NotionError):
                    run(db, fake)
            db.rollback()
        run(db, fake)
        assert [(x.custom_name, x.surprise) for x in db.query(PlannedNight)] == [("Somewhere else", True)]

    @pytest.mark.parametrize("between", ("nothing", "app", "app moves it", "notion", "notion moves it", "trashed", "app deletes it", "rebuilt"))
    def test_a_replaced_surprise_whose_page_got_no_id_is_that_page_next_time(self, db, fake, monkeypatch, between):
        """The write that gives the page its id failed: the next pass made a second page and noted a clash."""
        n = plan(db, surprise=True)
        run(db, fake)
        fake.update_page(fake.night_page(n.id), in_trash=True)
        page = fake.add("Planned nights", Name="Somewhere else", Date="2026-10-30")
        with monkeypatch.context() as m:
            m.setattr(fake, "update_page", lambda *a, **k: (_ for _ in ()).throw(NotionError("503")))
            with pytest.raises(NotionError):
                run(db, fake)
        db.rollback()
        name, day = "Somewhere else", date(2026, 10, 30)
        if between == "app deletes it":
            db.delete(db.query(PlannedNight).one())
            db.commit()
        elif between.startswith("app"):
            name = "Edited here"
            day = date(2026, 11, 3) if between == "app moves it" else day
            kept = db.query(PlannedNight).one()
            kept.custom_name, kept.date = name, day
            db.commit()
        elif between.startswith("notion"):
            name = "Edited there"
            day = date(2026, 11, 3) if between == "notion moves it" else day
            fake.edit(page, Name=name, Date=day.isoformat())
        elif between == "trashed":
            fake.update_page(page, in_trash=True)
        elif between == "rebuilt":              # another database: the night is written to it, not deleted
            monkeypatch.setitem(SCHEMAS, "ds-new", SCHEMAS["ds-Planned nights"])
            fake.pages["ds-new"] = {}
            monkeypatch.setattr(notion_hub.Hub, "source",
                                lambda self, section, title: "ds-new" if title == "Planned nights" else "ds-" + title)
            assert run(db, fake)["exported"] == 1 and db.query(PlannedNight).one().surprise
            return
        run(db, fake)
        assert notes() == {}
        left = [(x.id, x.custom_name, x.date, x.surprise) for x in db.query(PlannedNight)]
        live = {p: fake.props(p) for p in fake.pages["ds-Planned nights"] if p not in fake.trashed}
        if between in ("trashed", "app deletes it"):
            assert (left, live) == ([], {})
            return
        assert [x[1:] for x in left] == [(name, day, True)]
        assert list(live) == [page] and live[page]["App id"] == left[0][0] and live[page]["Name"] == name
        assert run(db, fake)["unchanged"] == 1

    def test_a_kept_surprise_outlives_a_rebuilt_database_whose_first_pass_fails(self, db, fake, monkeypatch):
        """No id for its page, then a new database, then a failed export: the next pass took it for deleted."""
        n = plan(db, surprise=True)
        run(db, fake)
        fake.update_page(fake.night_page(n.id), in_trash=True)
        fake.add("Planned nights", Name="Somewhere else", Date="2026-10-30")

        def fails(method):
            with monkeypatch.context() as m:
                m.setattr(fake, method, lambda *a, **k: (_ for _ in ()).throw(NotionError("503")))
                with pytest.raises(NotionError):
                    run(db, fake)
            db.rollback()

        fails("update_page")
        monkeypatch.setitem(SCHEMAS, "ds-new", SCHEMAS["ds-Planned nights"])
        fake.pages["ds-new"] = {}
        monkeypatch.setattr(notion_hub.Hub, "source",
                            lambda self, section, title: "ds-new" if title == "Planned nights" else "ds-" + title)
        fails("create_page")
        assert run(db, fake)["exported"] == 1
        assert [(x.custom_name, x.surprise) for x in db.query(PlannedNight)] == [("Somewhere else", True)]
        assert len(fake.pages["ds-new"]) == 1

    def test_an_edit_made_while_the_pass_runs_is_kept(self, db, fake, monkeypatch):
        n = plan(db)
        run(db, fake)
        fake.edit(fake.night_page(n.id), Status="Confirmed")
        real = fake.query

        def answers_then_edited(source, *args, **kw):
            pages = list(real(source, *args, **kw))
            if source == "ds-Planned nights":
                with SessionLocal() as other:
                    other.get(PlannedNight, n.id).notes = "Typed in the app meanwhile"
                    other.commit()
            return pages

        monkeypatch.setattr(fake, "query", answers_then_edited)
        run(db, fake)
        db.expire_all()
        got = db.get(PlannedNight, n.id)
        assert (got.notes, got.status) == ("Typed in the app meanwhile", "confirmed")
        assert fake.props(fake.night_page(n.id))["Notes"] == "Typed in the app meanwhile" and notes() == {}

    def test_a_night_removed_while_the_pass_runs_stays_removed(self, db, fake, monkeypatch):
        n = plan(db)
        run(db, fake)
        nid, real = n.id, fake.query

        def answers_then_removed(source, *args, **kw):
            pages = list(real(source, *args, **kw))
            if source == "ds-Planned nights":
                with SessionLocal() as other:
                    other.query(PlannedNight).filter_by(id=nid).delete()
                    other.commit()
            return pages

        with monkeypatch.context() as m:
            m.setattr(fake, "query", answers_then_removed)
            run(db, fake)
        page = fake.night_page(nid)
        run(db, fake)
        assert db.query(PlannedNight).count() == 0 and fake.trashed == [page]

    def test_the_pass_holds_no_write_lock_across_a_notion_call(self, db, fake, monkeypatch):
        import sqlite3

        from app.config import settings

        first = plan(db)
        run(db, fake)
        fake.edit(fake.night_page(first.id), Notes="Bring cash.", Status="Confirmed")
        first.reservation_time = "18:45"
        db.commit()
        plan(db, date=date(2026, 11, 2), custom_name="Only here")
        fake.add("Planned nights", Name="Only there", Date="2026-11-03")
        free = []

        def watched(name):
            real = getattr(fake, name)

            def call(*args, **kw):
                other = sqlite3.connect(settings.db_path, timeout=0)
                try:
                    other.execute("BEGIN IMMEDIATE")
                    other.rollback()
                    free.append(True)
                except sqlite3.OperationalError:
                    free.append(name)
                finally:
                    other.close()
                return real(*args, **kw)
            return call

        for name in ("update_page", "create_page"):
            monkeypatch.setattr(fake, name, watched(name))
        run(db, fake)
        assert free == [True, True, True]

    def test_a_place_the_app_does_not_have_leaves_the_night_its_name(self, db, fake):
        elsewhere = fake.add("Restaurants", Name="Not here yet", App_id=99999)
        fake.add("Planned nights", Name="Not here yet", Date="2026-11-06", Restaurant=[elsewhere])
        kept = plan(db, restaurant_id=fake.raoul_id, custom_name=None)
        run(db, fake)
        fake.edit(fake.night_page(kept.id), Restaurant=[elsewhere], Notes="Read")
        run(db, fake)
        got = {n.date.isoformat(): (n.restaurant_id, n.display_name) for n in db.query(PlannedNight)}
        assert got == {"2026-11-06": (None, "Not here yet"), "2026-10-30": (fake.raoul_id, "Raoul's")}

    def test_a_time_that_cannot_be_read_keeps_the_one_there(self, db, fake):
        n = plan(db, reservation_time="19:30")
        run(db, fake)
        fake.edit(fake.night_page(n.id), Reservation_time="7:30ish", Notes="Read")
        run(db, fake)
        db.refresh(n)
        assert (n.reservation_time, n.notes) == ("19:30", "Read")
        n.reservation_time = "20:00"                    # and an edit here still goes out over it
        db.commit()
        run(db, fake)
        assert fake.props(fake.night_page(n.id))["Reservation time"] == "8:00pm"

    def test_an_archived_night_is_left_alone(self, db, fake):
        n = plan(db)
        run(db, fake)
        page = fake.night_page(n.id)
        fake.archived.add(page)
        fake.edit(page, Notes="Changed before it was put away")
        assert run(db, fake)["unchanged"] == 1
        db.refresh(n)
        assert n.notes is None and fake.trashed == []

    def test_a_night_deleted_in_notion_leaves_a_note_about_its_hold(self, db, fake):
        n = plan(db, calendar_event_id="evt-1")
        run(db, fake)
        nid = n.id
        fake.update_page(fake.night_page(nid), in_trash=True)
        run(db, fake)
        assert "its calendar hold is still there" in notes()["dining:hold:{}".format(nid)]["title"]

    def test_a_skipped_drop_is_wanted_again_by_a_night_from_notion(self, db, fake, monkeypatch):
        asked = []
        monkeypatch.setattr(drop_alarms, "unskip", lambda db, night, now=None: asked.append(night.date.isoformat()))
        pid = fake.add("Planned nights", Name="Raoul's", Date="2026-11-06", Restaurant=[fake.raoul_page])
        run(db, fake)
        fake.edit(pid, Date="2026-11-07")
        run(db, fake)
        fake.edit(pid, Notes="Nothing about the drop")
        run(db, fake)
        assert asked == ["2026-11-06", "2026-11-07"]


class TestTheJob:
    @pytest.fixture
    def calls(self, db, fake, monkeypatch):
        monkeypatch.setenv("NOTION_TOKEN", "secret_test")
        monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "4c0ffee0-1234-4abc-8def-0123456789ab")
        fake.close = lambda: None
        monkeypatch.setattr(notion_hub, "Client", lambda: fake)
        out = []
        monkeypatch.setattr(drop_alarms, "drops_changed", lambda: out.append(1))
        return out

    def test_the_drops_follow_what_came_from_notion(self, db, fake, calls):
        day = (date.today() + timedelta(days=5)).isoformat()
        pid = fake.add("Planned nights", Name="Pizza", Date=day)
        nights.run_sync_job()
        assert calls == [1]
        nights.run_sync_job()
        assert calls == [1]                             # nothing changed
        fake.update_page(pid, in_trash=True)
        nights.run_sync_job()
        assert calls == [1, 1]

    def test_also_when_the_pass_fails_after_it(self, db, fake, calls, monkeypatch):
        fake.add("Planned nights", Name="Pizza", Date=(date.today() + timedelta(days=5)).isoformat())
        plan(db, date=date.today() + timedelta(days=6))
        monkeypatch.setattr(fake, "create_page", lambda *a, **k: (_ for _ in ()).throw(NotionError("503")))
        with pytest.raises(NotionError):
            nights.run_sync_job()
        assert calls == [1]

    def test_the_sections_switch_stops_the_pass_after_an_edit(self, monkeypatch, calls):
        from app.config import settings

        started = []
        monkeypatch.setattr(nights.threading, "Timer", lambda *a: started.append(a) or 1 / 0)
        monkeypatch.setattr(settings, "dining_notion_sync_enabled", False)
        nights.after_change()
        assert started == []


class TestTheRoutes:
    def test_a_change_starts_a_pass_and_a_read_does_not(self, client, monkeypatch):
        calls = []
        monkeypatch.setattr(nights, "after_change", lambda: calls.append(1))
        client.get("/api/planned-nights")
        assert calls == []
        response = client.post("/api/planned-nights", json={"date": "2026-12-01", "custom_name": "Pizza"})
        assert response.status_code == 201
        assert calls == [1]
        client.delete("/api/planned-nights/{}".format(response.json()["id"]))
        assert calls == [1, 1]
