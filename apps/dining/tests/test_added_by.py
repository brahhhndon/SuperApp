"""Who added each restaurant and night, and who last changed it (the owner,
2026-11-11), kept beside the entries and never shown in the app yet."""

from __future__ import annotations

from datetime import timedelta

import pytest

from core import attribution, notion_hub

from app.database import SessionLocal, create_all
from app.models import Restaurant
from app.services import notion_sync
from app.services.booking_window import today_local
from test_notion_sync import FakeClient, notion_row

HER = "22222222-2222-2222-2222-222222222222"
BOT = "99999999-9999-9999-9999-999999999999"


@pytest.fixture(autouse=True)
def who(monkeypatch):
    monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "{}=partner".format(HER))
    monkeypatch.setenv("NOTION_BOT_USER_ID", BOT)
    monkeypatch.setattr(notion_sync, "inline", True)


def added_by(client, **params):
    return client.get("/api/added-by", params=params)


def entry(client, kind, entry_id, history=False):
    items = added_by(client, kind=kind, id=str(entry_id), history=history).json()["items"]
    return items[0] if items else None


class TestMadeInTheApp:
    def test_a_restaurant_the_owner_adds_is_his_via_the_app(self, client):
        made = client.post("/api/restaurants", json={"name": "Attributed Owner"}).json()
        item = entry(client, "restaurant", made["id"])
        assert (item["added"]["person"], item["added"]["via"]) == ("me", "app")
        assert (item["last_edited"]["person"], item["last_edited"]["via"]) == ("me", "app")

    def test_a_restaurant_the_partner_adds_is_hers(self, client):
        with attribution.as_person("partner"):
            made = client.post("/api/restaurants", json={"name": "Attributed Partner"}).json()
        item = entry(client, "restaurant", made["id"])
        assert (item["added"]["person"], item["last_edited"]["person"]) == ("partner", "partner")

    def test_who_last_changed_it_and_the_history(self, client):
        made = client.post("/api/restaurants", json={"name": "Attributed Edited"}).json()
        with attribution.as_person("partner"):
            client.patch("/api/restaurants/{}".format(made["id"]), json={"tip": "Bar seats"})
        item = entry(client, "restaurant", made["id"], history=True)
        assert (item["added"]["person"], item["last_edited"]["person"]) == ("me", "partner")
        assert [e["person"] for e in item["edits"]][0] == "partner"

    def test_an_import_says_it_was_one(self, client):
        body = {"restaurants": [{"name": "Attributed Imported"}], "dry_run": False}
        assert client.post("/api/restaurants/import", json=body).json()["created"] == 1
        row = next(r for r in added_by(client, kind="restaurant").json()["items"]
                   if r["added"]["via"] == "import")
        assert row["added"]["person"] == "me"

    def test_a_night_added_and_changed(self, client):
        day = (today_local() + timedelta(days=40)).isoformat()
        with attribution.as_person("partner"):
            night = client.post("/api/planned-nights", json={"date": day, "custom_name": "Somewhere"}).json()
        assert entry(client, "night", night["id"])["added"]["person"] == "partner"
        client.patch("/api/planned-nights/{}".format(night["id"]), json={"notes": "booked"})
        item = entry(client, "night", night["id"])
        assert (item["added"]["person"], item["last_edited"]["person"]) == ("partner", "me")
        client.delete("/api/planned-nights/{}".format(night["id"]))


class TestOwnerOnly:
    def test_the_partner_is_refused(self, client):
        with attribution.as_person("partner"):
            assert added_by(client).status_code == 403

    def test_the_owner_reads_every_kind(self, client):
        out = added_by(client).json()
        assert {"started_at", "added_by", "items"} <= set(out)

    def test_nothing_in_a_restaurant_the_web_reads_says_who_added_it(self, client):
        made = client.post("/api/restaurants", json={"name": "Attributed Quiet"}).json()
        assert not {"added_by", "added", "last_edited", "attribution"} & set(made)


# ── Notion ───────────────────────────────────────────────────────────────────

class NotionClient(FakeClient):
    """FakeClient whose pages say who made them and when, as Notion's do."""

    def __init__(self, rows=(), meta=None):
        super().__init__(rows)
        self.meta = meta or {}

    def query(self, source, filter=None, archived=False):
        for page in super().query(source, filter):
            page.update(self.meta.get(page["id"], {}))
            yield page

    def create_page(self, source, properties, children=None):
        page = super().create_page(source, properties, children)
        page.update({"created_time": "2099-01-01T00:00:00.000Z", "last_edited_time": "2099-01-01T00:00:00.000Z",
                     "created_by": {"id": BOT}, "last_edited_by": {"id": BOT}})
        return page


def made(user, created, edited=None, edited_by=None):
    return {"created_time": created, "last_edited_time": edited or created,
            "created_by": {"id": user}, "last_edited_by": {"id": edited_by or user}}


@pytest.fixture
def db(monkeypatch):
    create_all()
    monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)
    session = SessionLocal()
    session.query(Restaurant).delete()
    session.commit()
    attribution.ensure(session.connection().connection)
    session.execute(attribution_tables_cleared())           # rows made through the client, under ids used again here
    session.commit()
    try:
        yield session
    finally:
        session.rollback()
        session.query(Restaurant).delete()
        session.execute(attribution_tables_cleared())
        session.commit()
        # The seeded list is shared with the rest of the suite, which runs after this file.
        from app.seed import seed_all
        seed_all(session)
        session.close()


def attribution_tables_cleared():
    from sqlalchemy import text
    return text("DELETE FROM entry_attribution")


def rows_of(db):
    return {(r["kind"], r["id"]): r for r in attribution.report(db.connection().connection)["items"]}


class TestReadFromNotion:
    def test_a_row_the_partner_added_in_notion_is_hers_via_notion(self, db):
        fake = NotionClient([notion_row("p1", Name="Her Find", **{"Neighborhood": "SoHo"})],
                            {"p1": made(HER, "2099-02-01T10:00:00.000Z")})
        notion_sync.sync(db, notion_hub.Hub(fake))
        new = db.query(Restaurant).filter_by(name="Her Find").one()
        item = rows_of(db)[("restaurant", str(new.id))]
        assert (item["added"]["person"], item["added"]["via"]) == ("partner", "notion")
        assert item["added"]["at"] == "2099-02-01T10:00:00.000Z"

    def test_a_row_that_was_there_before_is_the_owners_backfill(self, db):
        fake = NotionClient([notion_row("p2", Name="Old Favorite")],
                            {"p2": made(HER, "2020-01-01T10:00:00.000Z", "2026-10-01T10:00:00.000Z")})
        notion_sync.sync(db, notion_hub.Hub(fake))
        new = db.query(Restaurant).filter_by(name="Old Favorite").one()
        item = rows_of(db)[("restaurant", str(new.id))]
        assert (item["added"]["person"], item["added"]["via"]) == ("me", "backfill")
        assert item["last_edited"]["at"] == "2026-10-01T10:00:00.000Z"

    def test_an_edit_the_partner_makes_in_notion_is_the_last_edit(self, db):
        r = Restaurant(name="Shared Place", tip="a")
        db.add(r)
        db.commit()
        attribution.added(db.connection().connection, "restaurant", r.id, person="me", at="2020-01-01T00:00:00.000Z")
        db.commit()
        pid = "p3"
        fake = NotionClient([notion_row(pid, Name="Shared Place", **{"App id": r.id, "Tip": "a"})],
                            {pid: made(HER, "2020-01-01T00:00:00.000Z", "2020-01-01T00:00:00.000Z")})
        notion_sync.sync(db, notion_hub.Hub(fake))
        fake.meta[pid] = made(HER, "2020-01-01T00:00:00.000Z", "2099-03-01T09:00:00.000Z")
        fake.pages[pid]["Tip"] = {"type": "rich_text", "rich_text": [{"plain_text": "b", "text": {"content": "b"}}]}
        notion_sync.sync(db, notion_hub.Hub(fake))
        item = rows_of(db)[("restaurant", str(r.id))]
        assert (item["added"]["person"], item["last_edited"]["person"], item["last_edited"]["via"]) == \
            ("me", "partner", "notion")

    def test_attribution_survives_a_full_resync_that_rewrites_every_row(self, db):
        with attribution.as_person("partner"):
            attribution.added(db.connection().connection, "restaurant", 4242)
        db.commit()
        fake = NotionClient([notion_row("p4", Name="Anything")], {"p4": made(HER, "2099-02-01T10:00:00.000Z")})
        for _ in range(3):
            notion_sync.sync(db, notion_hub.Hub(fake))
        item = rows_of(db)[("restaurant", "4242")]
        assert (item["added"]["person"], item["added"]["via"]) == ("partner", "app")

    def test_a_restaurant_the_app_exports_to_notion_is_still_attributed_to_who_added_it(self, db):
        r = Restaurant(name="Made Here")
        db.add(r)
        db.commit()
        with attribution.as_person("partner"):
            attribution.added(db.connection().connection, "restaurant", r.id)
        db.commit()
        notion_sync.sync(db, notion_hub.Hub(NotionClient()))
        assert rows_of(db)[("restaurant", str(r.id))]["added"]["person"] == "partner"
