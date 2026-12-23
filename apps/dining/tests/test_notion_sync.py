"""The restaurant list with Notion as the record, through a fake client.

What is pinned: the first run exports; a person's field typed in Notion comes
back and wins; the app's own fields (the link check) go the other way; a row
added in Notion is created here and given its id; an edit in the app goes to
Notion as it is made, and a delete takes the row with it.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from core import notion_hub

from app.database import SessionLocal, create_all
from app.models import Restaurant
from app.services import notion_sync


def _rt(value):
    return [{"type": "text", "plain_text": value, "text": {"content": value}}]


def _stored(properties):
    out = {}
    for name, prop in properties.items():
        (kind, value), = prop.items()
        if kind in ("title", "rich_text"):
            value = [{"plain_text": p["text"]["content"]} for p in value]
        out[name] = {"type": kind, kind: value}
    return out


def notion_row(pid, **fields):
    """A row as Notion returns it, from plain values."""
    props = {}
    for name, value in fields.items():
        if name == "Name":
            props[name] = {"type": "title", "title": _rt(value)}
        elif isinstance(value, bool):
            props[name] = {"type": "checkbox", "checkbox": value}
        elif isinstance(value, (int, float)):
            props[name] = {"type": "number", "number": value}
        elif isinstance(value, list):
            props[name] = {"type": "multi_select", "multi_select": [{"name": v} for v in value]}
        elif isinstance(value, tuple):
            props[name] = {"type": "select", "select": {"name": value[0]} if value[0] else None}
        elif isinstance(value, dict):
            props[name] = {"type": "date", "date": value}
        else:
            props[name] = {"type": "rich_text", "rich_text": _rt(value)}
    return pid, props


class FakeClient:
    def __init__(self, rows=()):
        self.pages = dict(rows)
        self.created = []
        self.updated = []
        self.trashed = []

    def query(self, source, filter=None):
        for pid, props in list(self.pages.items()):
            if filter:
                want = filter["number"]["equals"]
                if (props.get("App id") or {}).get("number") != want:
                    continue
            yield {"object": "page", "id": pid, "url": "u", "last_edited_time": "t", "properties": props}

    def create_page(self, source, properties, children=None):
        pid = "page-{}".format(len(self.pages) + 1)
        self.pages[pid] = _stored(properties)
        self.created.append(properties)
        return {"id": pid}

    def update_page(self, page_id, properties=None, in_trash=None):
        if in_trash:
            self.trashed.append(page_id)
            self.pages.pop(page_id, None)
        if properties:
            self.pages.setdefault(page_id, {}).update(_stored(properties))
            self.updated.append((page_id, properties))
        return {"id": page_id}

    def close(self):
        pass


@pytest.fixture
def db(monkeypatch):
    create_all()
    monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)
    session = SessionLocal()
    session.query(Restaurant).delete()
    session.commit()
    try:
        yield session
    finally:
        session.rollback()
        session.query(Restaurant).delete()
        session.commit()
        session.close()


def a_restaurant(db, **over):
    fields = dict(name="Raoul's", neighborhood="SoHo", borough="Manhattan", cuisine="French", price_tier="$$$",
                  michelin="*", difficulty="very_hard", platform="resy", drop_type="rolling", days_out=30,
                  drop_hour=9, drop_minute=0, open_days="[0, 5, 6]", speed_tier=1, prime_speed_tier=0,
                  booking_url="https://resy.com/r", link_verified=True, tip="Bar seats at 5.", starred=True,
                  link_status="ok", link_checked_at=datetime(2026, 10, 18, 2, 40))
    fields.update(over)
    r = Restaurant(**fields)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


class TestTheShapes:
    def test_a_restaurant_round_trips_through_notions_names(self, db):
        r = a_restaurant(db)
        props = notion_sync.props_of(r)
        assert props["Michelin"]["select"] == {"name": "★"}
        assert props["Difficulty"]["select"] == {"name": "Very hard"}
        assert props["Platform"]["select"] == {"name": "Resy"}
        assert props["Drop type"]["select"] == {"name": "Rolling"}
        assert [o["name"] for o in props["Open days"]["multi_select"]] == ["Sun", "Fri", "Sat"]
        assert props["Link checked"]["date"]["start"] == "2026-10-18T06:40:00Z"
        assert props["App id"]["number"] == r.id
        back = notion_sync.local_of({"props": {k: _flat(v) for k, v in props.items()}})
        for name in notion_sync.HUMAN:
            assert back[name] == getattr(r, name), name


def _flat(prop):
    (kind, value), = prop.items()
    if kind in ("title", "rich_text"):
        return "".join(p["text"]["content"] for p in value)
    if kind == "select":
        return value["name"] if value else None
    if kind == "multi_select":
        return [o["name"] for o in value]
    if kind == "date":
        return value
    return value


class TestTheSync:
    def test_the_first_run_exports_every_restaurant(self, db):
        a_restaurant(db)
        fake = FakeClient()
        counts = notion_sync.sync(db, notion_hub.Hub(fake))
        assert counts["exported"] == 1 and counts["pulled"] == 0
        assert fake.created[0]["Name"]["title"][0]["text"]["content"] == "Raoul's"
        again = notion_sync.sync(db, notion_hub.Hub(fake))
        assert again == {"pulled": 0, "imported": 0, "exported": 0, "written": 0, "unchanged": 1}

    def test_a_field_typed_in_notion_comes_back_and_wins(self, db):
        r = a_restaurant(db)
        fake = FakeClient([notion_row("page-1", **{"Name": "Raoul's", "App id": r.id, "Tip": "Ask for the garden.",
                                                   "Starred": False, "Michelin": ("★★",), "Platform": ("OpenTable",),
                                                   "Drop type": ("Monthly on the 1st",), "Open days": ["Mon", "Tue"],
                                                   "Link status": "ok", "Prime speed tier": 0,
                                                   "Booking link": "https://resy.com/r",
                                                   "Link checked": {"start": "2026-10-18T06:40:00.000+00:00"}})])
        counts = notion_sync.sync(db, notion_hub.Hub(fake))
        assert counts["pulled"] == 1 and counts["written"] == 0
        db.refresh(r)
        assert (r.tip, r.starred, r.michelin, r.platform, r.drop_type, r.open_days) == (
            "Ask for the garden.", False, "**", "opentable", "monthly_1", "[1, 2]")

    def test_the_research_jobs_sources_and_date_come_in(self, db):
        """Notion's Sources and Last researched (2026-11-06)."""
        r = a_restaurant(db)
        evidence = "Days out: 30 — Resy (2026-11-06) \"Reservations open 30 days ahead\""
        fake = FakeClient([notion_row("page-1", **{"Name": "Raoul's", "App id": r.id, "Tip": "Bar seats at 5.",
                                                   "Starred": True, "Michelin": ("★",), "Platform": ("Resy",),
                                                   "Drop type": ("Rolling",), "Open days": ["Sun", "Fri", "Sat"],
                                                   "Sources": evidence,
                                                   "Last researched": {"start": "2026-11-06"},
                                                   "Link status": "ok", "Prime speed tier": 0,
                                                   "Booking link": "https://resy.com/r",
                                                   "Link checked": {"start": "2026-10-18T06:40:00.000+00:00"}})])
        notion_sync.sync(db, notion_hub.Hub(fake))
        db.refresh(r)
        assert (r.sources, r.researched_on) == (evidence, "2026-11-06")

    def test_the_app_never_writes_the_research_columns(self, db):
        """A save in the app writes the whole row; an older Sources must
        never go back over a research job's newer one."""
        r = a_restaurant(db, sources="old evidence", researched_on="2026-10-01")
        props = notion_sync.props_of(r)
        assert "Sources" not in props and "Last researched" not in props

    def test_an_empty_text_column_is_not_a_change(self, db):
        """What the first real sync got wrong: '' here and '' from Notion
        counted as a change and twelve rows were "pulled"."""
        r = a_restaurant(db, flag_note="", speed_note="", neighborhood="", michelin="")
        fake = FakeClient([notion_row("page-1", **{"Name": "Raoul's", "App id": r.id, "Tip": "Bar seats at 5.",
                                                   "Starred": True, "Flag note": "", "Speed note": "",
                                                   "Neighborhood": "", "Michelin": (None,), "Cuisine": "French",
                                                   "Borough": ("Manhattan",), "Price": ("$$$",),
                                                   "Difficulty": ("Very hard",), "Platform": ("Resy",),
                                                   "Drop type": ("Rolling",), "Days out": 30, "Drop hour": 9,
                                                   "Drop minute": 0, "Open days": ["Sun", "Fri", "Sat"],
                                                   "Speed tier": 1, "Booking link": "https://resy.com/r",
                                                   "Link verified": True, "Link status": "ok",
                                                   "Prime speed tier": 0,
                                                   "Link checked": {"start": "2026-10-18T06:40:00.000+00:00"}})])
        counts = notion_sync.sync(db, notion_hub.Hub(fake))
        assert counts == {"pulled": 0, "imported": 0, "exported": 0, "written": 0, "unchanged": 1}

    def test_seconds_notion_does_not_keep_are_not_a_change(self, db):
        """Live, 2026-10-25: a link checked at 18:41:44 reads back from Notion
        as 18:41:00, and comparing seconds rewrote that row every hour."""
        r = a_restaurant(db, link_checked_at=datetime(2026, 10, 21, 18, 41, 44, 891846))
        fake = FakeClient([notion_row("page-1", **{"Name": "Raoul's", "App id": r.id, "Link status": "ok",
                                                   "Prime speed tier": 0,
                                                   "Link checked": {"start": "2026-10-21T22:41:00.000+00:00"}})])
        assert notion_sync._app_fields_differ(r, notion_sync.flatten(
            {"properties": fake.pages["page-1"]})) is False

    def test_the_apps_own_fields_go_to_notion(self, db):
        r = a_restaurant(db, link_status="404", prime_speed_tier=2)
        fake = FakeClient([notion_row("page-1", **{"Name": "Raoul's", "App id": r.id, "Tip": "Bar seats at 5.",
                                                   "Starred": True, "Link status": "ok",
                                                   "Booking link": "https://resy.com/r"})])
        counts = notion_sync.sync(db, notion_hub.Hub(fake))
        assert counts["written"] == 1
        page_id, props = fake.updated[0]
        assert page_id == "page-1"
        assert set(props) == set(notion_sync.APP_OWNED)
        assert props["Link status"]["rich_text"][0]["text"]["content"] == "404"
        assert props["Prime speed tier"]["number"] == 2
        db.refresh(r)
        assert r.link_status == "404", "Notion's stale link status must not come back"

    def test_a_measured_days_out_shows_its_date_until_days_out_changes(self, db):
        """Measure on Resy is the final word on a Resy place's window, and
        research jobs read "Days out measured" to know to leave it alone."""
        r = a_restaurant(db, days_out=29, measured_days_out=29, measured_at=datetime(2026, 11, 3, 21, 5))
        assert notion_sync.props_of(r)["Days out measured"] == {"date": {"start": "2026-11-03"}}
        r.days_out = 30
        assert notion_sync.props_of(r)["Days out measured"] == {"date": None}

    def test_a_job_overwriting_a_measured_days_out_clears_the_date_in_notion(self, db):
        r = a_restaurant(db, days_out=29, measured_days_out=29, measured_at=datetime(2026, 11, 3, 21, 5))
        fake = FakeClient([notion_row("page-1", **{"Name": "Raoul's", "App id": r.id, "Days out": 30,
                                                   "Link status": "ok", "Prime speed tier": 0,
                                                   "Link checked": {"start": "2026-10-18T06:40:00.000+00:00"},
                                                   "Days out measured": {"start": "2026-11-03"}})])
        notion_sync.sync(db, notion_hub.Hub(fake))
        db.refresh(r)
        assert r.days_out == 30, "Notion still wins a person's field"
        assert fake.updated[0][1]["Days out measured"] == {"date": None}

    def test_an_unchanged_measured_date_is_not_rewritten(self, db):
        r = a_restaurant(db, days_out=29, measured_days_out=29, measured_at=datetime(2026, 11, 3, 21, 5))
        fake = FakeClient([notion_row("page-1", **{"Name": "Raoul's", "App id": r.id, "Link status": "ok",
                                                   "Prime speed tier": 0,
                                                   "Link checked": {"start": "2026-10-18T06:40:00.000+00:00"},
                                                   "Days out measured": {"start": "2026-11-03"}})])
        assert notion_sync._app_fields_differ(r, notion_sync.flatten({"properties": fake.pages["page-1"]})) is False

    def test_a_row_added_in_notion_is_created_here_and_given_its_id(self, db):
        fake = FakeClient([notion_row("page-9", **{"Name": "Borgo", "Cuisine": "Italian", "Platform": ("Resy",),
                                                   "Drop type": ("Rolling",), "Days out": 14, "Starred": True})])
        counts = notion_sync.sync(db, notion_hub.Hub(fake))
        assert counts["imported"] == 1
        borgo = db.query(Restaurant).filter_by(name="Borgo").one()
        assert (borgo.platform, borgo.drop_type, borgo.days_out, borgo.starred) == ("resy", "rolling", 14, True)
        assert fake.updated == [("page-9", {"App id": {"number": borgo.id}})]

    def test_a_nameless_row_is_left_alone(self, db):
        fake = FakeClient([notion_row("page-9", **{"Name": "", "Cuisine": "Italian"})])
        counts = notion_sync.sync(db, notion_hub.Hub(fake))
        assert counts["imported"] == 0 and db.query(Restaurant).count() == 0


class TestAnEditDuringThePass:
    def test_an_app_edit_made_while_the_pass_runs_is_not_set_back(self, db):
        """The pass reads Notion, then the rows. A tip edited and committed in
        between is newer than Notion's copy, which must not be written over
        it (review of 2026-11-20, L6); the next pass reads Notion again."""
        rid = a_restaurant(db).id
        snapshot = notion_row("page-1", **{"Name": "Raoul's", "App id": rid, "Tip": "Bar seats at 5.",
                                           "Starred": True, "Michelin": ("★",), "Platform": ("Resy",),
                                           "Drop type": ("Rolling",), "Open days": ["Sun", "Fri", "Sat"],
                                           "Link status": "ok", "Prime speed tier": 0,
                                           "Booking link": "https://resy.com/r",
                                           "Link checked": {"start": "2026-10-18T06:40:00.000+00:00"}})

        class EditMidPass(FakeClient):
            def query(self, source, filter=None):
                pages = list(super().query(source, filter))     # Notion answered: the snapshot is taken
                other = SessionLocal()          # then a request, on its own session, saves a tip
                row = other.get(Restaurant, rid)
                row.tip = "Ask for the garden."
                other.commit()
                other.close()
                yield from pages

        db.expire_all()                         # the scheduled pass starts on a fresh session
        notion_sync.sync(db, notion_hub.Hub(EditMidPass([snapshot])))
        db.expire_all()
        assert db.get(Restaurant, rid).tip == "Ask for the garden."

    def test_a_row_untouched_since_the_pass_began_is_still_pulled(self, db):
        r = a_restaurant(db)
        fake = FakeClient([notion_row("page-1", **{"Name": "Raoul's", "App id": r.id, "Tip": "From Notion.",
                                                   "Link status": "ok", "Prime speed tier": 0,
                                                   "Booking link": "https://resy.com/r",
                                                   "Link checked": {"start": "2026-10-18T06:40:00.000+00:00"}})])
        assert notion_sync.sync(db, notion_hub.Hub(fake))["pulled"] == 1
        db.refresh(r)
        assert r.tip == "From Notion."


class TestNoWriteWaitsOnNotion:
    def test_the_pass_holds_no_write_lock_across_a_notion_call(self, db):
        """Each first sight of a page writes its attribution, and a pull writes
        the row, and the pass committed only at its end: SQLite's write lock was
        held through every later Notion call, so a request's write in that window
        waited 5 s and failed with "database is locked" (second review of
        2026-11-20, L5). Every Notion call now finds the lock free."""
        import sqlite3

        from app.config import settings

        pulled = a_restaurant(db, name="Raoul's")
        stale = a_restaurant(db, name="Torrisi", link_status="dead: HTTP 404")
        a_restaurant(db, name="Only here")
        rows = [
            notion_row("page-1", **{"Name": "Raoul's", "App id": pulled.id, "Tip": "From Notion.",
                                    "Link status": "ok", "Prime speed tier": 0, "Booking link": "https://resy.com/r",
                                    "Link checked": {"start": "2026-10-18T06:40:00.000+00:00"}}),
            notion_row("page-2", **{"Name": "Torrisi", "App id": stale.id, "Link status": "ok"}),
            notion_row("page-3", **{"Name": "Borgo", "Cuisine": "Italian"}),
        ]
        free = []

        def lock_is_free():
            other = sqlite3.connect(settings.db_path, timeout=0)
            try:
                other.execute("BEGIN IMMEDIATE")
                other.rollback()
                return True
            except sqlite3.OperationalError:
                return False
            finally:
                other.close()

        class Watching(FakeClient):
            def update_page(self, page_id, properties=None, in_trash=None):
                free.append(("update", page_id, lock_is_free()))
                return super().update_page(page_id, properties, in_trash)

            def create_page(self, source, properties, children=None):
                free.append(("create", properties["Name"]["title"][0]["text"]["content"], lock_is_free()))
                return super().create_page(source, properties, children)

        counts = notion_sync.sync(db, notion_hub.Hub(Watching(rows)))
        assert counts["pulled"] >= 1 and counts["written"] >= 1
        assert (counts["imported"], counts["exported"]) == (1, 1)
        assert len(free) >= 3 and all(ok for *_, ok in free), free

    def test_a_failed_app_id_write_leaves_no_copy_to_import_twice(self, db):
        """The new row is committed before Notion is given its id; when that
        call fails the row goes again, or the next pass, finding the page still
        without an App id, would import it a second time."""
        class Refusing(FakeClient):
            def update_page(self, page_id, properties=None, in_trash=None):
                raise RuntimeError("Notion answered 502")

        with pytest.raises(RuntimeError):
            notion_sync.sync(db, notion_hub.Hub(Refusing([notion_row("page-9", **{"Name": "Borgo"})])))
        db.rollback()
        assert db.query(Restaurant).filter_by(name="Borgo").count() == 0


class TestWriteBack:
    @pytest.fixture(autouse=True)
    def _inline(self, monkeypatch):
        monkeypatch.setattr(notion_sync, "inline", True)
        monkeypatch.setenv("NOTION_TOKEN", "secret_test")
        monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "4c0ffee0-1234-4abc-8def-0123456789ab")

    def test_an_edit_here_goes_to_notion_first(self, db, monkeypatch):
        r = a_restaurant(db)
        fake = FakeClient()
        monkeypatch.setattr(notion_hub, "Client", lambda: fake)
        notion_sync.after_change(r)
        assert fake.created and fake.created[0]["App id"]["number"] == r.id
        r.tip = "New tip"
        notion_sync.after_change(r)
        assert fake.updated[-1][1]["Tip"]["rich_text"][0]["text"]["content"] == "New tip"
        notion_sync.after_change(r, deleted=True)
        assert fake.trashed == ["page-1"]

    def test_notion_being_down_does_not_fail_the_request(self, db, monkeypatch):
        from core.notion import NotionError

        r = a_restaurant(db)

        class Down:
            def query(self, *a, **k):
                raise NotionError("Could not reach Notion", None)

            def close(self):
                pass

        monkeypatch.setattr(notion_hub, "Client", lambda: Down())
        notion_sync.after_change(r)             # no exception

    def test_the_router_calls_it(self, client, monkeypatch):
        seen = []
        monkeypatch.setattr(notion_sync, "after_change", lambda r, deleted=False, fields=None: seen.append((r.name, deleted)))
        made = client.post("/api/restaurants", json={"name": "Hook test", "drop_type": "none"})
        assert made.status_code == 201, made.text
        rid = made.json()["id"]
        client.patch("/api/restaurants/{}".format(rid), json={"tip": "x"})
        client.delete("/api/restaurants/{}".format(rid))
        assert seen == [("Hook test", False), ("Hook test", False), ("Hook test", True)]


class TestAnEditSendsOnlyWhatItChanged:
    """A star tap sent all 29 columns, so a tip or Days out corrected in
    Notion since the last hourly pull went back to the app's old copy, and
    both sides then agreed (Dec 23)."""

    @pytest.fixture
    def notion(self, db, monkeypatch):
        """One restaurant, with a tip in Notion newer than the app's."""
        monkeypatch.setattr(notion_sync, "inline", True)
        monkeypatch.setenv("NOTION_TOKEN", "secret_test")
        monkeypatch.setenv("NOTION_SUPERAPP_PAGE", "4c0ffee0-1234-4abc-8def-0123456789ab")
        r = a_restaurant(db, starred=False, flag_note="Said 9, seen at 10")
        pid, props = notion_row("p1", **{"Name": r.name, "App id": r.id, "Tip": "Newer in Notion", "Days out": 21,
                                         "Drop hour": 11})
        fake = FakeClient({pid: props})
        monkeypatch.setattr(notion_hub, "Client", lambda: fake)
        fake.restaurant = r
        return fake

    def person_columns(self, fake):
        (_, props), = fake.updated
        return set(props) - set(notion_sync.APP_OWNED)

    def test_every_column_a_person_owns_has_its_name(self, db):
        assert set(notion_sync.COLUMN) == set(notion_sync.HUMAN)
        assert set(notion_sync.COLUMN.values()) | set(notion_sync.APP_OWNED) | {"App id"} == \
            set(notion_sync.props_of(a_restaurant(db)))

    def test_a_star_sends_the_star(self, client, notion):
        r = client.patch("/api/restaurants/{}".format(notion.restaurant.id), json={"starred": True})
        assert r.status_code == 200, r.text
        assert self.person_columns(notion) == {"Starred"}
        assert notion.pages["p1"]["Days out"]["number"] == 21

    def test_the_form_sends_the_whole_row_and_only_its_change_goes(self, client, notion):
        r = notion.restaurant
        assert client.patch("/api/restaurants/{}".format(r.id), json={
            "name": r.name, "tip": r.tip, "days_out": r.days_out, "drop_type": r.drop_type, "open_days": [0, 5, 6],
            "speed_note": "Gone in a minute"}).status_code == 200
        assert self.person_columns(notion) == {"Speed note"}

    def test_an_accepted_check_that_only_clears_the_flag_leaves_the_drop_hour(self, client, notion, monkeypatch):
        from types import SimpleNamespace

        from app.routers import drop_checks

        settled = SimpleNamespace(proposes_change=False, clears_flag=True, observed="09:00")
        monkeypatch.setattr(drop_checks.drop_verify, "verdict_for", lambda db, rid: settled)
        monkeypatch.setattr(drop_checks, "_out", lambda v: {
            "restaurant_id": 1, "observations": 0, "verdict": "", "message": ""})
        client.post("/api/drop-checks/{}/accept".format(notion.restaurant.id))
        assert set(notion.updated[0][1]) == {"Flag note"}
