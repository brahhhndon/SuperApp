"""Wave C1: recipe photo URL column, validation, extraction, Notion sync, and fetch-photo."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import notion_hub  # noqa: E402
from kitchen import deps, migrate, notion_sync, repo  # noqa: E402
from kitchen.db import Base, Recipe  # noqa: E402
from kitchen.routers import recipes as recipes_router  # noqa: E402
from kitchen.shape import FIELD_COLUMNS, recipe_to_row, row_to_recipe  # noqa: E402
from server import capture  # noqa: E402


@pytest.fixture(autouse=True)
def _public_example_test_dns(monkeypatch):
    """Resolve synthetic `*.example.test` hosts to a public address while keeping
    real private/localhost/LAN IP checks enforced in tests."""
    import socket

    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if isinstance(host, str) and host.endswith(".example.test"):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in (
        "CF_TEAM_DOMAIN",
        "CF_ACCESS_AUD",
        "CF_ACCESS_ALLOWED_EMAILS",
        "ALLOWED_ACCESS_EMAILS",
        "TRUSTED_NETWORKS",
        "TRUSTED_CIDRS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    deps.configure(str(tmp_path / "recipes.db"))
    from kitchen.main import app

    with TestClient(app, client=("127.0.0.1", 51234)) as c:
        yield c


def _sample_recipe(**overrides):
    data = {
        "title": "Roast Chicken",
        "cat": "Dinner",
        "status": "In rotation",
        "cuisine": "French",
        "protein": "Chicken",
        "url": "https://recipes.example.test/roast-chicken",
    }
    data.update(overrides)
    return data


class TestMigration009AndShape:
    def test_migration_009_adds_image_url_default_empty(self, tmp_path):
        engine = create_engine("sqlite:///%s" % (tmp_path / "m.db"))
        maker = sessionmaker(bind=engine)
        with maker() as session:
            migrate.run_migrations(session)
            session.commit()
            cols = {
                row[1]
                for row in session.execute(text("PRAGMA table_info(recipes)")).all()
            }
            assert "image_url" in cols

            session.execute(
                text(
                    "INSERT INTO recipes (id, title, category, status) "
                    "VALUES ('r-mig', 'Soup', 'Dinner', 'Idea')"
                )
            )
            session.commit()
            val = session.execute(
                text("SELECT image_url FROM recipes WHERE id = 'r-mig'")
            ).scalar_one()
            assert val == ""
        engine.dispose()

    def test_shape_round_trip(self):
        assert FIELD_COLUMNS["imageUrl"] == "image_url"
        row_dict = recipe_to_row(
            "r1",
            {
                "title": "Pasta",
                "cat": "Dinner",
                "status": "Idea",
                "imageUrl": "https://cdn.example.test/pasta.jpg",
            },
        )
        assert row_dict["image_url"] == "https://cdn.example.test/pasta.jpg"

        row_obj = Recipe(**row_dict)
        shaped = row_to_recipe(row_obj, [], [], [])
        assert shaped["imageUrl"] == "https://cdn.example.test/pasta.jpg"

        empty_row = Recipe(**recipe_to_row("r2", {"title": "Tea", "cat": "Breakfast", "status": "Idea"}))
        assert row_to_recipe(empty_row, [], [], [])["imageUrl"] == ""


class TestImageUrlValidationAndFetchPhoto:
    @pytest.mark.parametrize(
        "bad_url",
        [
            "javascript:alert(1)",
            "  JAVASCRIPT:alert(1)",
            "data:image/png;base64,iVBORw0KGgo=",
            "/images/local.jpg",
            "ftp://example.test/pic.jpg",
        ],
    )
    def test_rejects_non_http_image_urls(self, client, bad_url):
        created = client.post("/api/recipes", json=_sample_recipe()).json()
        assert client.post(
            "/api/recipes", json=_sample_recipe(imageUrl=bad_url)
        ).status_code == 400
        assert client.put(
            f"/api/recipes/{created['id']}", json=_sample_recipe(imageUrl=bad_url)
        ).status_code == 400
        assert client.patch(
            f"/api/recipes/{created['id']}", json={"imageUrl": bad_url}
        ).status_code == 400

    def test_requires_public_https_image_urls_and_put_preserves_omitted(self, client):
        created = client.post(
            "/api/recipes",
            json=_sample_recipe(imageUrl="https://cdn.example.test/chicken.jpg"),
        )
        assert created.status_code == 201
        rid = created.json()["id"]
        assert created.json()["imageUrl"] == "https://cdn.example.test/chicken.jpg"

        for unsafe in (
            "http://cdn.example.test/new.jpg",
            "https://192.168.1.20:8090/pic.jpg",
            "https://127.0.0.1/pic.jpg",
            "https://localhost/pic.jpg",
            "https://[::1]/pic.jpg",
        ):
            assert client.post("/api/recipes", json=_sample_recipe(imageUrl=unsafe)).status_code == 400
            assert client.put(f"/api/recipes/{rid}", json=_sample_recipe(imageUrl=unsafe)).status_code == 400
            assert client.patch(f"/api/recipes/{rid}", json={"imageUrl": unsafe}).status_code == 400

        # Omitting imageUrl on PUT keeps the stored photo; explicit empty string clears it.
        kept = client.put(f"/api/recipes/{rid}", json=_sample_recipe())
        assert kept.status_code == 200
        assert kept.json()["imageUrl"] == "https://cdn.example.test/chicken.jpg"

        cleared = client.put(f"/api/recipes/{rid}", json=_sample_recipe(imageUrl=""))
        assert cleared.status_code == 200
        assert cleared.json()["imageUrl"] == ""

    def test_fetch_photo_missing_recipe_is_404(self, client):
        assert client.post("/api/recipes/does-not-exist/fetch-photo").status_code == 404

    def test_fetch_photo_without_source_url_is_400(self, client):
        created = client.post("/api/recipes", json=_sample_recipe(url="")).json()
        res = client.post(f"/api/recipes/{created['id']}/fetch-photo")
        assert res.status_code == 400
        assert res.json()["detail"]["error"] == "Recipe has no source URL"

    def test_fetch_photo_updates_recipe_and_triggers_sync(self, client, monkeypatch):
        created = client.post("/api/recipes", json=_sample_recipe()).json()
        rid = created["id"]

        seen_urls = []
        synced_kinds = []

        def fake_fetch(url):
            seen_urls.append(url)
            return "https://images.example.test/roast.jpg"

        monkeypatch.setattr(recipes_router, "_fetch_image_for_url", fake_fetch)
        monkeypatch.setattr(notion_sync, "after_change", lambda kind: synced_kinds.append(kind))

        res = client.post(f"/api/recipes/{rid}/fetch-photo")
        assert res.status_code == 200
        body = res.json()
        assert seen_urls == ["https://recipes.example.test/roast-chicken"]
        assert synced_kinds == ["recipes"]
        assert body["imageUrl"] == "https://images.example.test/roast.jpg"
        assert body["recipe"]["imageUrl"] == "https://images.example.test/roast.jpg"

        fetched = next(r for r in client.get("/api/recipes").json() if r["id"] == rid)
        assert fetched["imageUrl"] == "https://images.example.test/roast.jpg"

    def test_fetch_photo_when_none_found_returns_empty_without_clearing(self, client, monkeypatch):
        created = client.post(
            "/api/recipes",
            json=_sample_recipe(imageUrl="https://images.example.test/existing.jpg"),
        ).json()
        rid = created["id"]
        monkeypatch.setattr(recipes_router, "_fetch_image_for_url", lambda url: "")
        synced_kinds = []
        monkeypatch.setattr(notion_sync, "after_change", lambda kind: synced_kinds.append(kind))

        res = client.post(f"/api/recipes/{rid}/fetch-photo")
        assert res.status_code == 200
        body = res.json()
        assert body["imageUrl"] == ""
        assert body["recipe"]["imageUrl"] == "https://images.example.test/existing.jpg"
        assert synced_kinds == []


def _html_ld(payload, head=""):
    return (
        "<html><head>{}"
        '<script type="application/ld+json">{}</script>'
        "</head><body></body></html>"
    ).format(head, json.dumps(payload))


class TestCaptureImageExtraction:
    def test_schema_org_string_and_relative_url(self):
        html = _html_ld({"@type": "Recipe", "name": "Tart", "image": "/photos/tart.jpg"})
        assert (
            capture.extract_image_url(html, "https://food.example.test/recipes/tart")
            == "https://food.example.test/photos/tart.jpg"
        )
        filed = capture.schema_org(html, "https://food.example.test/recipes/tart")
        assert filed["fields"]["imageUrl"] == "https://food.example.test/photos/tart.jpg"

    def test_schema_org_list_of_strings_and_dicts(self):
        html = _html_ld(
            {
                "@type": "Recipe",
                "name": "Tacos",
                "image": ["javascript:bad()", {"url": "https://cdn.example.test/tacos.webp"}],
            }
        )
        assert (
            capture.extract_image_url(html, "https://food.example.test/tacos")
            == "https://cdn.example.test/tacos.webp"
        )

    def test_schema_org_image_object_and_at_id(self):
        html_obj = _html_ld(
            {
                "@type": "Recipe",
                "name": "Curry",
                "image": {"@type": "ImageObject", "url": "https://cdn.example.test/curry.jpg"},
            }
        )
        assert (
            capture.extract_image_url(html_obj, "https://food.example.test/curry")
            == "https://cdn.example.test/curry.jpg"
        )

        html_id = _html_ld(
            {
                "@type": "Recipe",
                "name": "Ramen",
                "image": {"@id": "https://cdn.example.test/ramen.jpg"},
            }
        )
        assert (
            capture.extract_image_url(html_id, "https://food.example.test/ramen")
            == "https://cdn.example.test/ramen.jpg"
        )

        html_graph = _html_ld(
            {
                "@graph": [
                    {"@type": "Recipe", "name": "Pho", "image": {"@id": "#primaryimage"}},
                    {"@type": "ImageObject", "@id": "#primaryimage", "url": "/img/pho.jpg"},
                ]
            }
        )
        assert (
            capture.extract_image_url(html_graph, "https://food.example.test/pho")
            == "https://food.example.test/img/pho.jpg"
        )

    def test_meta_og_and_twitter_fallback(self):
        html_og = (
            '<html><head><meta property="og:image" content="/og/pasta.jpg"></head>'
            "<body></body></html>"
        )
        assert (
            capture.extract_image_url(html_og, "https://food.example.test/pasta")
            == "https://food.example.test/og/pasta.jpg"
        )

        html_tw = (
            '<html><head><meta name="twitter:image" content="https://cdn.example.test/tw.jpg"></head>'
            "<body></body></html>"
        )
        assert (
            capture.extract_image_url(html_tw, "https://food.example.test/pasta")
            == "https://cdn.example.test/tw.jpg"
        )

        html_bad = (
            '<html><head><meta property="og:image" content="javascript:alert(1)"></head>'
            "<body></body></html>"
        )
        assert capture.extract_image_url(html_bad, "https://food.example.test/pasta") == ""

        html_lan = _html_ld(
            {"@type": "Recipe", "name": "LAN", "image": "https://192.168.1.20/photo.jpg"},
            head='<meta property="og:image" content="http://192.168.1.20/og.jpg">',
        )
        assert capture.extract_image_url(html_lan, "https://food.example.test/lan") == ""

    def test_prefers_largest_wprm_image_or_last_and_og_image_over_square(self):
        html_wprm = _html_ld(
            {
                "@type": "Recipe",
                "name": "WPRM Pasta",
                "image": [
                    "https://cdn.example.test/pasta-225x225.jpg",
                    "https://cdn.example.test/pasta-500x500.jpg",
                    "https://cdn.example.test/pasta-1200x800.jpg",
                ],
            }
        )
        assert (
            capture.extract_image_url(html_wprm, "https://food.example.test/pasta")
            == "https://cdn.example.test/pasta-1200x800.jpg"
        )

        html_last = _html_ld(
            {
                "@type": "Recipe",
                "name": "Ordered",
                "image": [
                    "https://cdn.example.test/thumb.jpg",
                    "https://cdn.example.test/full.jpg",
                ],
            }
        )
        assert (
            capture.extract_image_url(html_last, "https://food.example.test/ordered")
            == "https://cdn.example.test/full.jpg"
        )

        html_square = _html_ld(
            {
                "@type": "Recipe",
                "name": "Square thumb",
                "image": [{"@type": "ImageObject", "url": "https://cdn.example.test/square.jpg", "width": 500, "height": 500}],
            },
            head='<meta property="og:image" content="https://cdn.example.test/hero-wide.jpg">',
        )
        assert (
            capture.extract_image_url(html_square, "https://food.example.test/square")
            == "https://cdn.example.test/hero-wide.jpg"
        )

    def test_fetch_page_image_url_blocks_private_network(self):
        class NoClient:
            def stream(self, *a, **k):
                raise AssertionError("must not fetch")

            def close(self):
                pass

        with pytest.raises(capture.CaptureError):
            capture.fetch_page_image_url("http://127.0.0.1/secret", client=NoClient())


class TestNotionSyncPhotoAndCover:
    def test_cover_fallback_without_photo_column(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        engine = deps.configure(str(tmp_path / "recipes.db"))
        Base.metadata.create_all(engine)
        monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)

        from test_notion_sync import FakeNotion, RECIPE_SCHEMA

        with Session(engine) as session:
            fake_no_photo = FakeNotion(recipes=RECIPE_SCHEMA)
            pid = fake_no_photo.add("Recipes", Title="Cover Dish", Category="Dinner", Status="Idea")

            orig_query = fake_no_photo.query

            def query_with_cover(source, filter=None, archived=False):
                for p in orig_query(source, filter=filter):
                    if p["id"] == pid:
                        p["cover"] = {
                            "type": "external",
                            "external": {"url": "https://cdn.example.test/cover.jpg"},
                        }
                    yield p

            fake_no_photo.query = query_with_cover
            notion_sync.sync(session, notion_hub.Hub(fake_no_photo), ("recipes",))
            app_id = fake_no_photo.props(pid)["App id"]
            assert repo.load_full(session, app_id)["imageUrl"] == "https://cdn.example.test/cover.jpg"

    def test_photo_property_two_way_sync(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        engine = deps.configure(str(tmp_path / "recipes.db"))
        Base.metadata.create_all(engine)
        monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)

        from test_notion_sync import FakeNotion, RECIPE_SCHEMA

        schema_with_photo = {**RECIPE_SCHEMA, "Photo": "url"}
        with Session(engine) as session:
            session.add(
                Recipe(
                    id="r-export",
                    title="Export Dish",
                    category="Dinner",
                    status="Idea",
                    image_url="https://cdn.example.test/export.jpg",
                )
            )
            session.commit()

            fake_with_photo = FakeNotion(recipes=schema_with_photo)
            pid2 = fake_with_photo.add(
                "Recipes",
                Title="Photo Dish",
                Category="Dinner",
                Status="Idea",
                Photo="https://cdn.example.test/photo-prop.jpg",
            )
            notion_sync.sync(session, notion_hub.Hub(fake_with_photo), ("recipes",))
            app_id2 = fake_with_photo.props(pid2)["App id"]
            assert repo.load_full(session, app_id2)["imageUrl"] == "https://cdn.example.test/photo-prop.jpg"
            pid_exported = fake_with_photo.page_of("Recipes", "r-export")
            assert fake_with_photo.props(pid_exported)["Photo"] == "https://cdn.example.test/export.jpg"

    def test_ignores_expiring_notion_file_covers_and_never_overwrites_app_photo(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        engine = deps.configure(str(tmp_path / "recipes.db"))
        Base.metadata.create_all(engine)
        monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)

        from test_notion_sync import FakeNotion, RECIPE_SCHEMA

        with Session(engine) as session:
            fake = FakeNotion(recipes=RECIPE_SCHEMA)
            pid_file = fake.add("Recipes", Title="File Cover Dish", Category="Dinner", Status="Idea")
            pid_ext = fake.add("Recipes", Title="App Fetch Dish", Category="Dinner", Status="Idea", **{"App id": "r-app-photo"})

            pass_num = {"n": 0}
            orig_query = fake.query

            def query_with_covers(source, filter=None, archived=False):
                for p in orig_query(source, filter=filter):
                    if p["id"] == pid_file:
                        p["cover"] = {
                            "type": "file",
                            "file": {"url": f"https://cdn.example.test/signed.jpg?X-Amz-Signature=s{pass_num['n']}"},
                        }
                    elif p["id"] == pid_ext:
                        p["cover"] = {
                            "type": "external",
                            "external": {"url": "https://cdn.example.test/cover.jpg"},
                        }
                    yield p

            fake.query = query_with_covers

            # App already fetched its own photo before sync sees pid_ext.
            session.add(Recipe(
                id="r-app-photo",
                title="App Fetch Dish",
                category="Dinner",
                status="Idea",
                image_url="https://cdn.example.test/fetched.jpg",
            ))
            session.commit()

            # Run multiple sync passes with rotating signed file URLs and an external cover.
            for n in (1, 2, 3):
                pass_num["n"] = n
                res = notion_sync.sync(session, notion_hub.Hub(fake), ("recipes",))["recipes"]
                assert res["pulled"] == 0, f"pass {n} pulled unexpectedly: {res}"

            file_app_id = fake.props(pid_file)["App id"]
            assert repo.load_full(session, file_app_id)["imageUrl"] == ""
            assert repo.load_full(session, "r-app-photo")["imageUrl"] == "https://cdn.example.test/fetched.jpg"

    def test_sync_uses_shape_only_check_without_dns_and_preserves_local_edit_on_skipped_photo(self, tmp_path, monkeypatch):
        """D2: sync validates image URLs by shape only (no getaddrinfo) and never advances
        base['imageUrl'] when an invalid Notion Photo is skipped."""
        import socket

        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        engine = deps.configure(str(tmp_path / "recipes.db"))
        Base.metadata.create_all(engine)
        monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)

        from core import two_way
        from test_notion_sync import FakeNotion, RECIPE_SCHEMA

        schema_with_photo = {**RECIPE_SCHEMA, "Photo": "url"}
        dns_calls = []
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *a, **kw: dns_calls.append(a) or (_ for _ in ()).throw(OSError("DNS timeout")),
        )

        with Session(engine) as session:
            session.add(Recipe(
                id="r-dns",
                title="DNS Recipe",
                category="Dinner",
                status="Idea",
                image_url="https://cdn.example.test/keep-me.jpg",
            ))
            session.commit()

            fake = FakeNotion(recipes=schema_with_photo)
            pid = fake.add(
                "Recipes",
                Title="DNS Recipe",
                Category="Dinner",
                Status="Idea",
                Photo="https://cdn.example.test/keep-me.jpg",
                **{"App id": "r-dns"},
            )
            fake.update_page(pid, {})
            notion_sync.sync(session, notion_hub.Hub(fake), ("recipes",))
            assert repo.load_full(session, "r-dns")["imageUrl"] == "https://cdn.example.test/keep-me.jpg"
            assert dns_calls == []

            # Simulate Notion holding an invalid http:// photo while local recipe changes its URL:
            # base['imageUrl'] stays at keep-me.jpg instead of advancing unpushed.
            fake.update_page(pid, {"Photo": {"url": "http://insecure.example.test/old.jpg"}})
            row = session.get(Recipe, "r-dns")
            row.image_url = "https://cdn.example.test/new-local.jpg"
            session.commit()
            notion_sync.sync(session, notion_hub.Hub(fake), ("recipes",))
            assert repo.load_full(session, "r-dns")["imageUrl"] == "https://cdn.example.test/new-local.jpg"
            base = two_way.Base("kitchen", "recipes").get("r-dns")
            assert base["imageUrl"] == "https://cdn.example.test/keep-me.jpg"

    def test_removed_photo_stays_removed_across_cover_syncs(self, tmp_path, monkeypatch):
        """D3: explicit owner photo removal persists across Notion cover syncs until a new photo is set."""
        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        engine = deps.configure(str(tmp_path / "recipes.db"))
        Base.metadata.create_all(engine)
        monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)

        from test_notion_sync import FakeNotion, RECIPE_SCHEMA

        with Session(engine) as session:
            fake = FakeNotion(recipes=RECIPE_SCHEMA)
            pid = fake.add(
                "Recipes",
                Title="No Cover Refill",
                Category="Dinner",
                Status="Idea",
                **{"App id": "r-removed"},
            )
            orig_query = fake.query

            def query_with_cover(source, filter=None, archived=False):
                for p in orig_query(source, filter=filter):
                    if p["id"] == pid:
                        p["cover"] = {
                            "type": "external",
                            "external": {"url": "https://cdn.example.test/cover.jpg"},
                        }
                    yield p

            fake.query = query_with_cover
            session.add(Recipe(
                id="r-removed",
                title="No Cover Refill",
                category="Dinner",
                status="Idea",
                image_url="",
                photo_removed=1,
            ))
            session.commit()

            notion_sync.sync(session, notion_hub.Hub(fake), ("recipes",))
            assert repo.load_full(session, "r-removed")["imageUrl"] == ""

            # Once the owner clears photo_removed (e.g. via a new photo edit), sync leaves/sets normally.
            row = session.get(Recipe, "r-removed")
            row.photo_removed = 0
            session.commit()
            notion_sync.sync(session, notion_hub.Hub(fake), ("recipes",))
            assert repo.load_full(session, "r-removed")["imageUrl"] == "https://cdn.example.test/cover.jpg"

    def test_photo_set_in_notion_after_removal_comes_back(self, tmp_path, monkeypatch):
        """D3 follow-up (Robin, Nov 27): a removed photo keeps the cover away, but a photo
        put in Notion's Photo field afterwards comes back and clears the removal."""
        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        engine = deps.configure(str(tmp_path / "recipes.db"))
        Base.metadata.create_all(engine)
        monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)

        from test_notion_sync import FakeNotion, RECIPE_SCHEMA

        with Session(engine) as session:
            session.add(Recipe(
                id="r-back", title="Comes Back", category="Dinner", status="Idea",
                image_url="https://cdn.example.test/first.jpg",
            ))
            session.commit()

            fake = FakeNotion(recipes={**RECIPE_SCHEMA, "Photo": "url"})
            pid = fake.add(
                "Recipes", Title="Comes Back", Category="Dinner", Status="Idea",
                Photo="https://cdn.example.test/first.jpg", **{"App id": "r-back"},
            )
            orig_query = fake.query

            def query_with_cover(source, filter=None, archived=False):
                for p in orig_query(source, filter=filter):
                    if p["id"] == pid:
                        p["cover"] = {"type": "external", "external": {"url": "https://cdn.example.test/cover.jpg"}}
                    yield p

            fake.query = query_with_cover
            hub = notion_hub.Hub(fake)
            notion_sync.sync(session, hub, ("recipes",))

            # Removed in the app, as the recipe routes do: the removal reaches Notion and the cover stays away.
            row = session.get(Recipe, "r-back")
            row.image_url = ""
            row.photo_removed = 1
            session.commit()
            notion_sync.sync(session, hub, ("recipes",))
            assert repo.load_full(session, "r-back")["imageUrl"] == ""
            assert not fake.props(pid).get("Photo")
            notion_sync.sync(session, hub, ("recipes",))
            assert repo.load_full(session, "r-back")["imageUrl"] == ""

            # A new photo in Notion's Photo field is a new choice: it comes back.
            fake.update_page(pid, {"Photo": {"url": "https://cdn.example.test/second.jpg"}})
            notion_sync.sync(session, hub, ("recipes",))
            assert repo.load_full(session, "r-back")["imageUrl"] == "https://cdn.example.test/second.jpg"
            assert session.get(Recipe, "r-back", populate_existing=True).photo_removed == 0
