"""Planned nights and Notion both ways, through a fake Notion.

Pinned: the first pass exports; a night typed in Notion is created here; an
edit on either side reaches the other; a move onto a planned date is refused
and said; a moved night with a calendar hold is raised, never re-held by the
sync; a delete on either side reaches the other.
"""

from __future__ import annotations

from datetime import date

import pytest

from core import notion_hub, sync_notes, two_way
from core.notion import NotionError

from app.database import SessionLocal, create_all
from app.models import PlannedNight, Restaurant
from app.services import planned_nights_sync as nights

TODAY = date(2026, 10, 25)
SCHEMAS = {
    "ds-Planned nights": {"Name": "title", "Date": "date", "Restaurant": "relation", "Status": "select",
                          "Reservation time": "rich_text", "Notes": "rich_text", "Calendar hold": "checkbox",
                          "App id": "number"},
    "ds-Restaurants": {"Name": "title", "App id": "number"},
}
EMPTY = {"title": [], "rich_text": [], "select": None, "number": None, "checkbox": False, "date": None,
         "relation": []}


def _rt(value):
    return [{"type": "text", "plain_text": value, "text": {"content": value}}]


class FakeNotion:
    def __init__(self):
        self.pages = {s: {} for s in SCHEMAS}
        self.created, self.updated, self.trashed = [], [], []
        self.n = 0

    def _source_of(self, pid):
        return next(s for s, pages in self.pages.items() if pid in pages)

    def query(self, source, filter=None):
        for pid, props in list(self.pages[source].items()):
            full = {k: props.get(k) or {"type": t, t: EMPTY[t]} for k, t in SCHEMAS[source].items()}
            yield {"id": pid, "url": "u", "last_edited_time": "t", "properties": full}

    def create_page(self, source, properties, children=None):
        self.n += 1
        pid = "page-{}".format(self.n)
        self.pages[source][pid] = {}
        self._put(pid, properties)
        self.created.append(pid)
        return {"id": pid}

    def update_page(self, pid, properties=None, in_trash=None):
        if in_trash:
            self.trashed.append(pid)
            self.pages[self._source_of(pid)].pop(pid)
        if properties:
            self._put(pid, properties)
            self.updated.append((pid, properties))
        return {"id": pid}

    def _put(self, pid, properties):
        source = self._source_of(pid)
        assert not set(properties) - set(SCHEMAS[source])
        for name, prop in properties.items():
            (kind, value), = prop.items()
            if kind in ("title", "rich_text"):
                value = [{"plain_text": p["text"]["content"]} for p in value]
            self.pages[source][pid][name] = {"type": kind, kind: value}

    def add(self, source, **props):
        self.n += 1
        pid = "page-{}".format(self.n)
        self.pages["ds-" + source][pid] = {}
        self.edit(pid, **props)
        return pid

    def edit(self, pid, **props):
        source = self._source_of(pid)
        for key, value in props.items():
            name = key.replace("_", " ")
            kind = SCHEMAS[source][name]
            if kind in ("title", "rich_text"):
                value = _rt(value) if value else []
            elif kind == "select":
                value = {"name": value} if value else None
            elif kind == "date":
                value = {"start": value} if value else None
            elif kind == "relation":
                value = [{"id": v} for v in value]
            self.pages[source][pid][name] = {"type": kind, kind: value}

    def props(self, pid):
        return notion_hub.flatten({"properties": self.pages[self._source_of(pid)][pid]})["props"]

    def night_page(self, night_id):
        return next(p for p in self.pages["ds-Planned nights"] if self.props(p).get("App id") == night_id)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setattr(two_way, "_deleted", {})        # nights other modules deleted through the routes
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
