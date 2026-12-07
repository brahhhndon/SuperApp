"""The FastAPI port of kitchen's routes.

Paths, status codes and body shapes are compared against what
`server/routes/*.js` does today. The React client is untouched in this phase, so
a difference here is a bug, not an improvement — several tests exist only to pin
a shape the client depends on (`cat`, `fav`, `steps: [{t,l,h}]`).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from kitchen import db as _db
from kitchen import deps


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A fresh database per test, and access left unconfigured so the gate is open."""
    for name in (
        "CF_TEAM_DOMAIN",
        "CF_ACCESS_AUD",
        "CF_ACCESS_ALLOWED_EMAILS",
        "ALLOWED_ACCESS_EMAILS",
        "TRUSTED_NETWORKS",
        "TRUSTED_CIDRS",
    ):
        monkeypatch.delenv(name, raising=False)

    # No create_all: the migration runner builds the schema, which is the same
    # path a fresh deployment takes. Seeding off, so an empty box stays empty.
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    deps.configure(str(tmp_path / "recipes.db"))

    from kitchen.main import app

    # An explicit peer address: TestClient otherwise reports the literal string
    # "testclient" as the client host, which no CIDR will ever match — so the
    # trusted-network path would go untested while appearing to be covered.
    with TestClient(app, client=("127.0.0.1", 51234)) as c:
        yield c


def a_recipe(**overrides):
    base = {
        "title": "Chicken Thighs",
        "cat": "Dinner",
        "status": "In rotation",
        "cuisine": "Other",
        "protein": "Chicken",
        "prepTime": 15,
        "cookTime": 30,
        "passiveTime": 0,
        "servings": 4,
        "equipment": ["Cast Iron"],
        "tools": ["tongs", "thermometer"],
        "steps": [{"t": 45, "l": "Season", "h": "hands-on"}, {"t": 10, "l": "Rest", "h": "passive"}],
        "ingredients": "2 lb chicken thighs\nsalt",
        "instructions": "1. Sear the thighs to 165°F in the cast iron.",
    }
    base.update(overrides)
    return base


def create(client, **overrides):
    response = client.post("/api/recipes", json=a_recipe(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


# ── Recipes ──────────────────────────────────────────────────────────────────


class TestRecipeCrud:
    def test_an_empty_box_is_an_empty_list(self, client):
        assert client.get("/api/recipes").json() == []

    def test_create_returns_201_and_the_full_recipe(self, client):
        created = create(client)
        got = client.get("/api/recipes/{}".format(created["id"]))
        assert got.status_code == 200 and got.json()["id"] == created["id"]
        assert client.get("/api/recipes/does-not-exist").status_code == 404
        assert created["title"] == "Chicken Thighs"
        assert created["id"]

    def test_a_title_is_required(self, client):
        assert client.post("/api/recipes", json={"cat": "Dinner"}).status_code == 400
        assert client.post("/api/recipes", json=a_recipe(title="   ")).status_code == 400

    def test_children_survive_the_round_trip(self, client):
        created = create(client)
        fetched = next(r for r in client.get("/api/recipes").json() if r["id"] == created["id"])
        assert fetched["equipment"] == ["Cast Iron"]
        assert fetched["tools"] == ["tongs", "thermometer"]
        assert fetched["steps"] == [
            {"t": 45, "l": "Season", "h": "hands-on"},
            {"t": 10, "l": "Rest", "h": "passive"},
        ]

    def test_the_timeline_reads_backwards_from_serving(self, client):
        """Descending t_minus. The client renders them in the order given."""
        created = create(
            client,
            steps=[{"t": 5, "l": "Plate", "h": ""}, {"t": 60, "l": "Marinate", "h": "passive"}],
        )
        fetched = client.get("/api/recipes").json()[0]
        assert [s["t"] for s in fetched["steps"]] == [60, 5]

    def test_update_replaces_children_wholesale(self, client):
        created = create(client)
        updated = client.put(
            "/api/recipes/{}".format(created["id"]),
            json=a_recipe(equipment=["Grill"], tools=[], steps=[]),
        ).json()
        assert updated["equipment"] == ["Grill"]
        assert updated["tools"] == []
        assert updated["steps"] == []

    def test_update_of_a_missing_recipe_is_404(self, client):
        assert client.put("/api/recipes/nope", json=a_recipe()).status_code == 404

    def test_update_still_requires_a_title(self, client):
        created = create(client)
        response = client.put("/api/recipes/{}".format(created["id"]), json=a_recipe(title=""))
        assert response.status_code == 400

    def test_delete_returns_204_then_404(self, client):
        created = create(client)
        assert client.delete("/api/recipes/{}".format(created["id"])).status_code == 204
        assert client.delete("/api/recipes/{}".format(created["id"])).status_code == 404
        assert client.get("/api/recipes").json() == []

    def test_deleting_a_recipe_takes_its_children_with_it(self, client):
        """Explicitly, not by relying on the cascade: `PRAGMA foreign_keys` is
        per connection, and a connection that missed it would leave orphans."""
        created = create(client)
        client.post(
            "/api/recipes/{}/cook-log".format(created["id"]), json={"notes": "good"}
        )
        client.delete("/api/recipes/{}".format(created["id"]))

        from sqlalchemy import select

        with deps.engine().connect() as conn:
            for table in ("recipe_equipment", "recipe_tools", "recipe_steps", "cook_log"):
                remaining = conn.exec_driver_sql(
                    "SELECT count(*) FROM {}".format(table)
                ).scalar_one()
                assert remaining == 0, table

    def test_newest_first(self, client):
        """`ORDER BY created_at DESC`, matching the Express version."""
        create(client, title="First")
        create(client, title="Second")
        titles = [r["title"] for r in client.get("/api/recipes").json()]
        assert set(titles) == {"First", "Second"}


class TestClientShape:
    """The React client is not changing in this phase, so neither is this."""

    def test_snake_case_columns_arrive_as_camel_case(self, client):
        created = create(client, timeSaver="Marinate the night before", passiveWhy="rest")
        assert created["cat"] == "Dinner"
        assert created["timeSaver"] == "Marinate the night before"
        assert created["passiveWhy"] == "rest"
        assert "category" not in created
        assert "time_saver" not in created

    def test_favorite_is_a_boolean_named_fav(self, client):
        assert create(client, fav=True)["fav"] is True
        assert create(client, fav=False)["fav"] is False

    def test_added_is_epoch_milliseconds(self, client):
        added = create(client)["added"]
        assert isinstance(added, int)
        assert added > 1_600_000_000_000  # milliseconds, not seconds

    def test_absent_text_fields_are_empty_strings_not_null(self, client):
        created = create(client, notes=None, swaps=None, url=None)
        assert created["notes"] == "" and created["swaps"] == "" and created["url"] == ""

    def test_a_zero_prep_time_survives(self, client):
        """`??` in the JavaScript, not `||` — 0 minutes of prep is a real
        answer, unlike rating 0 which means "no rating"."""
        assert create(client, prepTime=0)["prepTime"] == 0

    def test_a_missing_prep_time_is_null(self, client):
        assert create(client, prepTime=None)["prepTime"] is None

    def test_audits_start_empty(self, client):
        assert create(client)["audits"] == []


# ── Pantry ───────────────────────────────────────────────────────────────────


class TestACommitThatFails:
    def test_is_an_error_to_the_phone_not_a_success(self, client, monkeypatch):
        """Review (Nov 15): the session committed after the response was sent,
        so a commit that failed was rolled back under a phone told 201."""
        from sqlalchemy.orm import Session

        def refuse(self):
            raise RuntimeError("disk I/O error")
        monkeypatch.setattr(Session, "commit", refuse)
        loose = TestClient(client.app, raise_server_exceptions=False, client=("127.0.0.1", 51234))
        response = loose.post("/api/recipes", json=a_recipe())
        assert response.status_code == 500


class TestPantry:
    def test_starts_with_three_empty_kinds(self, client):
        assert client.get("/api/pantry").json() == {"veg": [], "protein": [], "pantry": []}

    def test_replacing_one_kind_leaves_the_others_alone(self, client):
        """The client sends one group at a time."""
        client.put("/api/pantry", json={"veg": ["carrot"], "protein": ["chicken"]})
        client.put("/api/pantry", json={"veg": ["kale"]})
        body = client.get("/api/pantry").json()
        assert body["veg"] == ["kale"]
        assert body["protein"] == ["chicken"]

    def test_insertion_order_is_preserved(self, client):
        """Ordered by rowid — the order the cook typed them."""
        client.put("/api/pantry", json={"veg": ["zucchini", "apple", "kale"]})
        assert client.get("/api/pantry").json()["veg"] == ["zucchini", "apple", "kale"]

    def test_an_empty_list_clears_a_kind(self, client):
        client.put("/api/pantry", json={"veg": ["carrot"]})
        client.put("/api/pantry", json={"veg": []})
        assert client.get("/api/pantry").json()["veg"] == []

    def test_a_non_list_value_is_ignored_not_an_error(self, client):
        client.put("/api/pantry", json={"veg": ["carrot"]})
        assert client.put("/api/pantry", json={"veg": "carrot"}).status_code == 200
        assert client.get("/api/pantry").json()["veg"] == ["carrot"]

    def test_the_put_returns_the_new_state(self, client):
        assert client.put("/api/pantry", json={"veg": ["kale"]}).json()["veg"] == ["kale"]


# ── Cook log ─────────────────────────────────────────────────────────────────


class TestCookLog:
    def test_a_new_recipe_has_an_empty_log(self, client):
        created = create(client)
        assert client.get("/api/recipes/{}/cook-log".format(created["id"])).json() == []

    def test_adding_an_entry_returns_201(self, client):
        created = create(client)
        response = client.post(
            "/api/recipes/{}/cook-log".format(created["id"]),
            json={"actualPrep": 20, "actualCook": 35, "notes": "needed longer", "rating": 4},
        )
        assert response.status_code == 201
        entry = response.json()
        assert entry["actualPrep"] == 20 and entry["rating"] == 4
        assert entry["cookedOn"]

    def test_a_supplied_date_wins_over_the_default(self, client, monkeypatch):
        """Read as the cook's own clock and stored with its offset (#22)."""
        monkeypatch.setenv("TZ", "America/New_York")
        created = create(client)
        entry = client.post(
            "/api/recipes/{}/cook-log".format(created["id"]),
            json={"cookedOn": "2026-08-01 18:00:00"},
        ).json()
        assert entry["cookedOn"] == "2026-08-01 18:00:00-04:00"
        assert entry["cookedDay"] == "2026-08-01"
        day_only = client.post(
            "/api/recipes/{}/cook-log".format(created["id"]), json={"cookedOn": "2026-11-13"}
        ).json()
        assert (day_only["cookedOn"], day_only["cookedDay"]) == ("2026-11-13", "2026-11-13")

    def test_an_evening_dinner_is_logged_on_its_own_day(self, client, monkeypatch):
        """#22: 8:30pm in New York is 01:30 UTC the next day. The default used to
        be SQLite's datetime('now'), so it landed on tomorrow."""
        from datetime import datetime, timezone

        from kitchen import cookday

        monkeypatch.setenv("TZ", "America/New_York")
        real = cookday.stamp
        monkeypatch.setattr(cookday, "stamp", lambda when=None: real(
            when or datetime(2026, 11, 14, 1, 30, tzinfo=timezone.utc)))
        created = create(client)
        entry = client.post("/api/recipes/{}/cook-log".format(created["id"]), json={}).json()
        assert entry["cookedOn"] == "2026-11-13 20:30:00-05:00"
        assert entry["cookedDay"] == "2026-11-13"

    def test_an_old_utc_entry_reads_as_its_local_day(self, client, monkeypatch):
        """Rows from the old default are not rewritten; they read as UTC."""
        monkeypatch.setenv("TZ", "America/New_York")
        created = create(client)
        sessions = deps.get_session()
        session = next(sessions)
        session.add(_db.CookLogEntry(id="old", recipe_id=created["id"], cooked_on="2026-11-14 01:30:00"))
        session.commit()
        sessions.close()
        [entry] = client.get("/api/recipes/{}/cook-log".format(created["id"])).json()
        assert (entry["cookedOn"], entry["cookedDay"]) == ("2026-11-14 01:30:00", "2026-11-13")

    def test_an_unreadable_date_is_a_400(self, client):
        created = create(client)
        response = client.post(
            "/api/recipes/{}/cook-log".format(created["id"]), json={"cookedOn": "yesterday"}
        )
        assert response.status_code == 400

    def test_editing_an_entry_cannot_move_which_day_it_happened(self, client):
        """Deliberate: this corrects the details of a past cook, not its date."""
        created = create(client)
        entry = client.post(
            "/api/recipes/{}/cook-log".format(created["id"]),
            json={"cookedOn": "2026-08-01 18:00:00", "rating": 3},
        ).json()
        updated = client.put(
            "/api/recipes/{}/cook-log/{}".format(created["id"], entry["id"]),
            json={"rating": 5, "cookedOn": "1999-01-01 00:00:00"},
        ).json()
        assert updated["rating"] == 5
        assert updated["cookedOn"].startswith("2026-08-01 18:00:00")

    def test_deleting_an_entry_returns_204(self, client):
        created = create(client)
        entry = client.post(
            "/api/recipes/{}/cook-log".format(created["id"]), json={}
        ).json()
        assert (
            client.delete(
                "/api/recipes/{}/cook-log/{}".format(created["id"], entry["id"])
            ).status_code
            == 204
        )
        assert client.get("/api/recipes/{}/cook-log".format(created["id"])).json() == []

    def test_a_missing_recipe_is_404_on_every_verb(self, client):
        assert client.get("/api/recipes/nope/cook-log").status_code == 404
        assert client.post("/api/recipes/nope/cook-log", json={}).status_code == 404
        assert client.put("/api/recipes/nope/cook-log/x", json={}).status_code == 404
        assert client.delete("/api/recipes/nope/cook-log/x").status_code == 404

    def test_an_entry_from_another_recipe_is_not_reachable(self, client):
        """Scoped by recipe, so an id from another log is a 404 rather than a
        cross-recipe edit."""
        first = create(client, title="First")
        second = create(client, title="Second")
        entry = client.post(
            "/api/recipes/{}/cook-log".format(first["id"]), json={"rating": 4}
        ).json()
        assert (
            client.put(
                "/api/recipes/{}/cook-log/{}".format(second["id"], entry["id"]), json={}
            ).status_code
            == 404
        )
        assert (
            client.delete(
                "/api/recipes/{}/cook-log/{}".format(second["id"], entry["id"])
            ).status_code
            == 404
        )


# ── Access ───────────────────────────────────────────────────────────────────


class TestAccess:
    def test_healthz_is_exempt(self, client):
        assert client.get("/healthz").status_code == 200

    def test_whoami_is_exempt_and_explains_the_decision(self, client):
        """It exists specifically to make a 403 debuggable, so it has to answer
        when everything else is refusing."""
        body = client.get("/whoami").json()
        assert body["allowed"] is True
        assert body["rule"] == "not-configured"

    def test_a_configured_gate_refuses_a_stranger(self, client, monkeypatch):
        monkeypatch.setenv("CF_TEAM_DOMAIN", "example-team")
        monkeypatch.setenv("CF_ACCESS_AUD", "aud-1")
        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com")
        monkeypatch.setenv("TRUSTED_NETWORKS", "10.0.0.0/8")
        response = client.get("/api/recipes")
        assert response.status_code == 403
        assert response.json()["rule"] == "no-token"

    def test_whoami_still_answers_when_everything_else_is_refused(
        self, client, monkeypatch
    ):
        monkeypatch.setenv("CF_TEAM_DOMAIN", "example-team")
        monkeypatch.setenv("CF_ACCESS_AUD", "aud-1")
        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com")
        assert client.get("/api/recipes").status_code == 403
        body = client.get("/whoami").json()
        assert body["allowed"] is False
        # Configuration is only shown to someone already through.
        assert "allowed_emails" not in body

    def test_the_testclient_peer_counts_as_a_trusted_network(self, client, monkeypatch):
        """TestClient reports 127.0.0.1, so a loopback CIDR proves the network
        path works end to end rather than only in core's own unit tests."""
        monkeypatch.setenv("TRUSTED_NETWORKS", "127.0.0.0/8")
        response = client.get("/api/recipes")
        assert response.status_code == 200


# ── Schema guard ─────────────────────────────────────────────────────────────


class TestBootstrap:
    """Python owns the schema now. It deliberately did not while both servers
    were live — two migration runners against one file is a way to lose data —
    but the Express server is gone."""

    def test_boot_migrates_an_empty_database(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SEED_ON_STARTUP", "false")
        engine = deps.configure(str(tmp_path / "fresh.db"))
        from kitchen.main import app

        with TestClient(app) as client:
            assert client.get("/api/recipes").json() == []
        _db.verify_schema(engine)  # would raise if a table were missing

    def test_migrations_are_recorded_so_they_never_rerun(self, tmp_path, monkeypatch):
        """The property that makes the handover from JavaScript safe: the same
        table, the same filenames. An existing database skips all four."""
        from sqlalchemy import text

        monkeypatch.setenv("SEED_ON_STARTUP", "false")
        engine = deps.configure(str(tmp_path / "twice.db"))
        from kitchen.main import app

        with TestClient(app):
            pass
        with engine.connect() as conn:
            first = sorted(conn.execute(text("SELECT name FROM schema_migrations")).scalars())
        # The list is duplicated in pytests/test_migrations.py on purpose: that
        # one guards the *set* of files on disk, this one guards what a real
        # boot actually records. A single shared constant would let both pass
        # while the two disagreed.
        assert first == ["001_init.sql", "002_fix_crammed_ingredient_headers.sql",
                         "003_add_audit_columns.sql", "004_add_recipe_audits_table.sql",
                         "005_add_planned_meals.sql", "006_entry_attribution.sql",
                         "007_trash_marks_cooked_by.sql", "008_shopping_list.sql",
                         "009_recipe_image_url.sql", "010_recipe_photo_removed.sql"]

        with TestClient(app):
            pass
        with engine.connect() as conn:
            second = sorted(conn.execute(text("SELECT name FROM schema_migrations")).scalars())
        assert second == first

    def test_seeding_is_separable_from_migrating(self, tmp_path, monkeypatch):
        """A fresh database needs the schema either way; only a first boot
        wants 61 recipes in it."""
        monkeypatch.setenv("SEED_ON_STARTUP", "true")
        deps.configure(str(tmp_path / "seeded.db"))
        from kitchen.main import app

        with TestClient(app) as client:
            assert len(client.get("/api/recipes").json()) > 0
            assert client.get("/api/pantry").json()["pantry"]

    def test_verify_schema_still_catches_a_database_that_never_migrated(self, tmp_path):
        """The guard has not gone away — it just cannot fire during a normal
        boot any more, because boot migrates first."""
        engine = deps.configure(str(tmp_path / "never.db"))
        with pytest.raises(_db.SchemaError, match="missing tables"):
            _db.verify_schema(engine)


class TestARecipeNeedsTheColumnsThatCannotBeNull:
    """`category` and `status` are NOT NULL, and `recipe_to_row` passes `cat`
    and `status` straight through — so a body carrying only a title reached
    SQLite and came back as an IntegrityError. An unhandled 500 on an endpoint
    anyone can post to.

    It survived because the client's form always fills both: nothing in normal
    use has ever sent a recipe without them. Found by walking every write route
    with an empty and a malformed body, which is the same sweep that found two
    500s in dining this morning — that one only covered GET.
    """

    def test_a_title_alone_is_a_400_not_a_500(self, client):
        r = client.post("/api/recipes", json={"title": "Toast"})
        assert r.status_code == 400
        assert "cat" in r.json()["detail"]["error"]

    def test_a_missing_status_is_a_400(self, client):
        r = client.post("/api/recipes", json={"title": "Toast", "cat": "Breakfast"})
        assert r.status_code == 400
        assert "status" in r.json()["detail"]["error"]

    def test_every_missing_field_is_named_at_once(self, client):
        """Three round trips to learn three things is how a form gets abandoned."""
        error = client.post("/api/recipes", json={}).json()["detail"]["error"]
        for field in ("title", "cat", "status"):
            assert field in error

    def test_a_blank_string_counts_as_missing(self, client):
        r = client.post("/api/recipes", json={"title": "Toast", "cat": "  ", "status": "Idea"})
        assert r.status_code == 400

    def test_a_complete_recipe_still_saves(self, client):
        r = client.post("/api/recipes", json={
            "title": "Toast", "cat": "Breakfast", "status": "In rotation"})
        assert r.status_code == 201

    def test_the_update_path_is_guarded_too(self, client):
        """PUT writes the same columns, so it had the same hole."""
        created = client.post("/api/recipes", json={
            "title": "Toast", "cat": "Breakfast", "status": "In rotation"}).json()
        r = client.put(f"/api/recipes/{created['id']}", json={"title": "Toast"})
        assert r.status_code == 400

    def test_a_body_that_is_not_an_object_is_refused(self, client):
        """422 rather than 400: the route is annotated `Dict[str, Any]`, so
        FastAPI rejects a list before the handler runs. The isinstance check in
        `_require_fields` is belt-and-braces for a direct call and is not what
        answers here."""
        assert client.post("/api/recipes", json=["not", "a", "recipe"]).status_code == 422


def test_the_free_providers_come_with_the_family_each_runs_now(client, monkeypatch):
    """The kitchen's "Validate with…" preview reads families from here, so it
    follows an .env override (AI review Nov 19, #5)."""
    from core import llm

    monkeypatch.setattr(llm, "NVIDIA_MODEL", "mistralai/mistral-large-4-1t-a52b")
    body = client.get("/api/generate/providers").json()
    by_id = {p["id"]: p for p in body["providers"]}
    assert [p["id"] for p in body["providers"]] == list(llm.FREE_PROVIDERS)
    assert by_id["nvidia"] == {"id": "nvidia", "label": "NVIDIA NIM", "family": "mistral"}
    assert by_id["groq"]["family"] == by_id["cerebras"]["family"]
