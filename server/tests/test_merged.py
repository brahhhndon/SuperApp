"""The merged app: three sections, one process.

These are the tests that could not exist before Phase 4, because the failures
they cover only happen when the three apps share an interpreter. Two of them
found real bugs on the first run and are here to keep those closed:

  * dining and kitchen both read `DB_PATH`, so one variable pointed them at the
    same file — and both define a `schema_migrations` table with incompatible
    schemas, so whichever migrated first won and the other broke.
  * The SPA catch-all sits after every router, so an unmatched `/api/...` path
    answered 200 with index.html instead of 404.

Each section's own suite still covers its behavior. This one covers only what
the merge itself decides: where things are mounted, what is gated, and what the
process refuses to do.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys
import time

import pytest
from fastapi.testclient import TestClient

def copy_sources():
    """Every path the Dockerfile copies out of the repo, and the repo root.

    Module level rather than a method, because two test classes need it and a
    second copy of a parser is a second thing to keep in step — which is the
    failure mode half this file exists to catch.
    """
    root = pathlib.Path(__file__).resolve().parents[2]
    text = (root / "Dockerfile").read_text(encoding="utf-8")
    # Line continuations first, so multi-line COPYs read as one.
    text = re.sub(r"\\\s*\n", " ", text)
    sources = []
    for line in text.splitlines():
        line = line.strip()
        if not line.upper().startswith("COPY "):
            continue
        parts = line.split()[1:]
        # --from=... copies from an earlier stage, not from the repo.
        if any(p.startswith("--from") for p in parts):
            continue
        parts = [p for p in parts if not p.startswith("--")]
        sources.extend(parts[:-1])          # last token is the destination
    return root, sources


REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "server") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "server"))


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    """A clean environment with the two databases genuinely separate."""
    root = tmp_path_factory.mktemp("merged")
    values = {
        "DINING_DB_PATH": str(root / "dining.db"),
        "KITCHEN_DB_PATH": str(root / "kitchen.db"),
        "PUSH_DB_PATH": str(root / "push.db"),
        "DIGEST_DIR": str(root / "digests"),
        # Or the suite writes schedule overrides into the repo's own data/
        # directory and they outlive the run — a test that changes the schedule
        # of a real job, permanently, on the machine it ran on.
        "SCHEDULES_DB_PATH": str(root / "schedules.db"),
        # The same mistake for a new section's database: without this the
        # suite creates apps/trip/data/trip.db inside the repo.
        "TRIP_DB_PATH": str(root / "trip.db"),
        "MONEY_DB_PATH": str(root / "money.db"),
        "MONEY_SYNC_ENABLED": "false",
        # And the app's own records, or /api/vitals tests write data/mirror.db.
        "MIRROR_DB_PATH": str(root / "mirror.db"),
        "SEED_ON_STARTUP": "false",
        "BACKUP_ENABLED": "false",
        "BRIEF_PUSH_ENABLED": "false",
        "MODEL_CHECK_ENABLED": "false",
    }
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    yield values
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture(scope="module")
def client(env):
    import main

    # As the app does on every call (web/src/shared/api.js): the gate refuses a
    # write without it (core/access.py csrf_ok).
    with TestClient(main.app, headers={"X-Requested-With": "XMLHttpRequest"}) as c:
        yield c


# ── Mounting ─────────────────────────────────────────────────────────────────



def _flat_routes(app):
    """Every route in the assembled app as `(path, route)`, prefixes applied.

    FastAPI 0.146 (Starlette 1.9) stopped flattening `include_router` into
    `app.routes`: an included router is now one `_IncludedRouter` entry that
    carries the original router and the prefix it was mounted under, and the
    routes inside are resolved on the first request. Three guards here walked
    `app.routes` directly and saw fifteen routes instead of a hundred and
    seventy — on Python 3.12 only, because the 3.9 virtualenvs cannot install
    that FastAPI. The image runs 3.12, so this is the shape that ships.
    """
    out = []

    def walk(routes, prefix=""):
        for route in routes:
            inner = getattr(route, "original_router", None)
            if inner is not None:
                context = getattr(route, "include_context", None)
                walk(inner.routes, prefix + (getattr(context, "prefix", "") or ""))
                continue
            path = getattr(route, "path", None)
            if path is None:
                continue
            out.append((prefix + path, route))

    walk(app.routes)
    return out


def test_the_launch_pad_script_asks_an_address_this_app_serves(client, monkeypatch):
    """The Mac's script runs outside the app, so nothing noticed when the merge
    moved Date Night under /api/dining and it kept asking the old address."""
    import importlib.util
    import urllib.request

    path = os.path.join(REPO, "apps", "dining", "scripts", "launchpad_daemon.py")
    spec = importlib.util.spec_from_file_location("launchpad_daemon_merged", path)
    daemon = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(daemon)
    asked = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return client.get(asked[-1].split("//app", 1)[1]).content

    def urlopen(request, timeout=None):
        asked.append(request.full_url)
        return Reply()

    monkeypatch.setattr(daemon, "BASE_URL", "http://app/")
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert "entry" in daemon.fetch_next()

class TestSectionsAreMounted:
    @pytest.mark.parametrize("path", [
        "/api/dining/restaurants",
        "/api/dining/settings",
        "/api/kitchen/recipes",
        "/api/kitchen/pantry",
        "/api/city/boroughs",
        "/api/city/access-shadow",
    ])
    def test_each_section_answers_under_its_own_prefix(self, client, path):
        assert client.get(path).status_code == 200

    def test_no_section_answers_at_the_bare_api_prefix(self, client):
        """The standalone paths must NOT also work here.

        If they did, the section prefixes would be decorative and two sections
        with a same-named route would collide — which is exactly what
        `/api/recipes` and `/api/restaurants` would do.
        """
        for path in ["/api/restaurants", "/api/recipes", "/api/boroughs"]:
            assert client.get(path).status_code == 404, path

    def test_the_oauth_callback_stays_at_the_root(self, client):
        """Registered with Google as an authorized redirect URI. It cannot move
        under a section prefix without breaking calendar sync in production, and
        it would break silently — nobody reconnects often.

        Asserted by requesting the paths rather than reading `app.routes`: the
        first version of this test did introspect, and it passed on one Starlette
        version and reported an empty route list on another. What matters is that
        the URL resolves, which is also what Google will be doing.

        400, not 200 — both halves reject a request with no credentials and no
        consent state. The distinction being made here is 404 (not mounted)
        against anything else (mounted).
        """
        for path in ["/auth/google/start", "/auth/google/callback"]:
            assert client.get(path, follow_redirects=False).status_code != 404, path

        # The status endpoint is API, so it *does* move under the prefix.
        assert client.get("/api/dining/auth/google/status").status_code == 200
        assert client.get("/auth/google/status").status_code == 404

    def test_every_section_is_represented(self, env):
        import main

        # From inside the host, as the container's own check calls it: the counts are not for an outsider.
        body = TestClient(main.app, client=("127.0.0.1", 5000)).get("/healthz").json()
        assert body["ok"] is True
        assert sorted(body["sections"]) == ["career", "city", "dining", "kitchen", "money", "trip"]


class TestHealthzReadsTheData:
    """`/healthz` queries all three, and that is the point.

    "The process is up" is not the same as "all three sections can reach their
    data", and the difference matters more here than with three containers: a
    broken section used to take its own container down, where you would notice.
    Now it would sit quietly inside a healthy one.
    """

    @pytest.fixture
    def local(self, env):
        """The container's own check, and the deploy check: a peer inside the host (the
        counts are only for them: an outsider gets `{"ok": true}`, see below)."""
        import main

        # Not `with TestClient(...)`: that would run the app's startup a second time and register its jobs twice.
        yield TestClient(main.app, client=("127.0.0.1", 5000), headers={"X-Requested-With": "XMLHttpRequest"})

    def test_each_section_reports_a_number_only_a_query_could_produce(self, local):
        client = local
        sections = client.get("/healthz").json()["sections"]
        assert isinstance(sections["kitchen"]["recipes"], int)
        assert isinstance(sections["dining"]["restaurants"], int)
        assert isinstance(sections["city"]["digests"], int)
        assert isinstance(sections["trip"]["stops"], int)

    def test_an_outsider_gets_no_counts(self, env):
        """Anyone who reaches the hostname can call /healthz (the gate exempts it), the partner
        included: Career's size is not hers (security review F3)."""
        import main

        response = TestClient(main.app, client=("203.0.113.9", 5000)).get("/healthz")
        assert response.status_code == 200 and response.json() == {"ok": True}

    def test_every_answer_says_how_a_browser_may_treat_it(self, env):
        import main

        inside = TestClient(main.app, client=("127.0.0.1", 5000))
        for response in (inside.get("/"), inside.get("/healthz"), inside.get("/api/nothing-here"),
                         inside.get("/", headers={"Host": "elsewhere.example"})):
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert response.headers["X-Frame-Options"] == "DENY"
            assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
            assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    def test_a_broken_section_is_degraded_not_a_dead_container(self, local):
        """503 with `"status": "degraded"`, not a cheerful 200 with a broken
        section inside it: readiness, for check-merged.sh and a monitor.

        And **not** what Docker reads (#30). This used to be the container's
        HEALTHCHECK, and autoheal restarted all six sections every few minutes
        over one locked database. `/livez` stays 200 and `/api/status` says
        which section is down."""
        client = local
        from sqlalchemy import text

        from kitchen import deps

        engine = deps.ensure_configured()
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE recipes RENAME TO recipes_hidden"))
        try:
            response = client.get("/healthz")
            body = response.json()
            assert response.status_code == 503
            assert body["ok"] is False
            assert body["status"] == "degraded"
            assert body["failed"] == ["kitchen"]
            # The process is fine, and the check autoheal reads says so.
            assert client.get("/livez").status_code == 200
            status = client.get("/api/status")
            assert status.status_code == 200
            assert status.json()["status"] == "degraded"
            assert status.json()["failed"] == ["kitchen"]
            assert status.json()["sections"]["kitchen"] == {"error": "OperationalError"}
            assert "error" in body["sections"]["kitchen"]
            # The exception's type only: /healthz is outside the gate, and the
            # text of a SQL error carries the query and the file's path.
            assert body["sections"]["kitchen"]["error"] == "OperationalError"
            assert "recipes" not in json.dumps(body["sections"]["kitchen"])
            # The other two still report, so the body says *which* one broke.
            assert "restaurants" in body["sections"]["dining"]
        finally:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE recipes_hidden RENAME TO recipes"))

        assert client.get("/healthz").status_code == 200
        assert client.get("/healthz").json()["status"] == "ok"
        status = client.get("/api/status").json()
        assert status == {"status": "ok", "sections": status["sections"], "failed": []}

    def test_the_container_check_is_liveness_not_section_health(self):
        """Both places that define the container's healthcheck ask `/livez`.
        Either one pointing at `/healthz` brings the restart loop back."""
        dockerfile = open(os.path.join(REPO, "Dockerfile"), encoding="utf-8").read()
        import yaml

        services = yaml.safe_load(open(os.path.join(REPO, "docker-compose.yml"), encoding="utf-8"))["services"]
        check = [line for line in dockerfile.splitlines() if "CMD curl" in line]
        assert check and all("/livez" in line for line in check), check
        assert "http://127.0.0.1:8080/livez" in services["super-app"]["healthcheck"]["test"]
        # The embedder's own check is llama.cpp's liveness route.
        assert "http://127.0.0.1:8080/health" in services["embedder"]["healthcheck"]["test"]

    def test_docker_keeps_five_log_files(self):
        """A single json-file lost the night before to a noisy morning. Five
        rotated files, agreed Nov 13."""
        import yaml

        compose = yaml.safe_load(open(os.path.join(REPO, "docker-compose.yml"), encoding="utf-8"))
        logging_ = compose["services"]["super-app"]["logging"]
        assert logging_["driver"] == "json-file"
        assert logging_["options"]["max-file"] == "5"
        assert logging_["options"]["max-size"].endswith("m")

    @pytest.mark.parametrize("built_with, body", [
        (None, {"ok": True}),
        ("", {"ok": True}),
        ("1a2b3c4", {"ok": True, "commit": "1a2b3c4"}),
        (" 1A2B3C4D\n", {"ok": True, "commit": "1a2b3c4d"}),
        ("a" * 40, {"ok": True, "commit": "a" * 40}),
        # Not a commit id: left out, never passed on.
        ("unknown", {"ok": True}),
        ("1a2b3c", {"ok": True}),
        ("$(git rev-parse --short HEAD)", {"ok": True}),
    ])
    def test_livez_needs_no_sign_in_and_tells_only_the_commit(self, env, monkeypatch, built_with, body):
        import main

        if built_with is None:
            monkeypatch.delenv("GIT_COMMIT", raising=False)
        else:
            monkeypatch.setenv("GIT_COMMIT", built_with)
        # An outside address, and the Docker bridge the Release Planner arrives from.
        for ip in ("203.0.113.9", "172.23.0.1"):
            response = TestClient(main.app, client=(ip, 5000)).get("/livez")
            assert response.status_code == 200 and response.json() == body

    def test_the_commit_reaches_the_image(self):
        """Compose hands GIT_COMMIT to the build, and the image keeps it. Not in the
        container's settings: an older image must report its own commit."""
        import yaml

        service = yaml.safe_load(open(os.path.join(REPO, "docker-compose.yml"), encoding="utf-8"))["services"]["super-app"]
        assert service["build"]["args"] == {"GIT_COMMIT": "${GIT_COMMIT:-}"}
        assert "GIT_COMMIT" not in service["environment"]
        final = open(os.path.join(REPO, "Dockerfile"), encoding="utf-8").read().rsplit("\nFROM ", 1)[1]
        assert final.index('\nARG GIT_COMMIT=""\n') < final.index("\nENV GIT_COMMIT=${GIT_COMMIT}\n")

    def test_every_written_deploy_line_names_the_commit_after_the_pull(self):
        """A deploy line without it builds an image that can't say what it runs."""
        root = pathlib.Path(REPO)
        docs = [root / "CLAUDE.md", root / "README.md", *(root / "docs").rglob("*.md")]
        lines = [line for path in docs for line in path.read_text(encoding="utf-8").splitlines()
                 if "git pull" in line and "up -d --build" in line]
        assert len(lines) >= 5
        for line in lines:
            assert "git pull && GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build" in line, line


# ── The frontend ─────────────────────────────────────────────────────────────


class TestStaticAndSpa:
    def test_the_shell_is_served_at_the_root(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert b'id="root"' in response.content

    @pytest.mark.parametrize("path", ["/dining", "/kitchen", "/city", "/kitchen/anything"])
    def test_client_routes_fall_back_to_the_shell(self, client, path):
        """A reload on a client-side route has to return index.html. There is no
        file behind `/dining`, and `StaticFiles(html=True)` only handles `/`."""
        response = client.get(path)
        assert response.status_code == 200
        assert b'id="root"' in response.content

    @pytest.mark.parametrize("path", ["/api/dining/nope", "/api/city/nope", "/auth/nope"])
    def test_an_unmatched_api_path_is_a_404_not_the_shell(self, client, path):
        """Found on the first run of this suite.

        The catch-all sits after every router, so without an explicit check a
        withdrawn or mistyped endpoint answered 200 with index.html — and the
        caller, expecting JSON, failed on `<!doctype` with an error naming
        neither the path nor the status.
        """
        response = client.get(path)
        assert response.status_code == 404
        assert response.json()["error"] == "not found"

    def test_a_missing_asset_is_a_404(self, client):
        assert client.get("/assets/does-not-exist.js").status_code == 404


class TestSearchWordsStayPrivate:
    """Sweep, 2026-11-05: the words went in the address (the access log and
    the phone's kept copies) and, for meaning, to a free embedding model even
    when they were about Career."""

    def test_words_never_go_in_an_address(self, client):
        assert client.get("/api/search", params={"q": "Quarter Sessions"}).status_code in (404, 405)
        assert client.post("/api/search", json={"q": "Quarter Sessions"}).status_code == 200

    def test_a_bad_body_is_refused_plainly(self, client):
        assert client.post("/api/search", json={"q": 5}).status_code == 422
        assert client.post("/api/search", json={"q": "x", "limit": 0}).status_code == 422
        assert client.post("/api/search", json={"q": "x" * 201}).status_code == 422

    def test_career_words_never_reach_the_free_embedder(self, client, monkeypatch):
        from apps.career import repo as career_repo
        from server import meaning

        sent = []
        monkeypatch.setattr(meaning, "nearest",
                            lambda term, limit=5, **kw: sent.append(term) or {"ok": True, "hits": {}, "note": ""})
        role = career_repo.add_role({"company": "Zyntrax Holdings", "title": "Director of Growth",
                                     "started_on": "2024-01"})
        try:
            # The phrase matches a role; one word of an employer; a title word.
            for words in ("Zyntrax Holdings", "zyntrax salary band", "growth offer letter"):
                body = client.post("/api/search", json={"q": words}).json()
                assert "Career" in body["meaning"]["note"], words
            assert sent == []
            # An ordinary search still asks by meaning.
            client.post("/api/search", json={"q": "taco place in Roma"})
            assert sent == ["taco place in Roma"]
        finally:
            career_repo.drop_role(role)

    def test_if_career_cannot_be_read_the_words_are_not_sent(self, client, monkeypatch):
        from apps.career import repo as career_repo
        from server import meaning

        sent = []
        monkeypatch.setattr(meaning, "nearest",
                            lambda term, limit=5, **kw: sent.append(term) or {"ok": True, "hits": {}, "note": ""})
        monkeypatch.setattr(career_repo, "profile", lambda: (_ for _ in ()).throw(RuntimeError("locked")))
        body = client.post("/api/search", json={"q": "taco place in Roma"}).json()
        assert sent == [] and "Career" in body["meaning"]["note"]
        # And with Career readable again, the same words are asked.
        monkeypatch.undo()
        monkeypatch.setattr(meaning, "nearest",
                            lambda term, limit=5, **kw: sent.append(term) or {"ok": True, "hits": {}, "note": ""})
        client.post("/api/search", json={"q": "taco place in Roma"})
        assert sent == ["taco place in Roma"]

    def test_on_the_server_career_words_are_asked_too(self, client, monkeypatch):
        """The on-server embedder sends nothing anywhere (server/meaning.py),
        so a query that touches Career is asked by meaning there, and a hit
        opens where its section's word hits do."""
        from apps.career import repo as career_repo
        from server import meaning

        sent = []
        monkeypatch.setenv("LOCAL_EMBED_URL", "http://embedder:8080")
        monkeypatch.setattr(meaning, "nearest", lambda term, limit=5, **kw: sent.append(term) or {
            "ok": True, "note": "", "hits": {"career": [{"section": "career", "title": "Grew paid signups 40%",
                                                          "subtitle": "", "kind": "achievement", "how": "meaning"}]}})
        role = career_repo.add_role({"company": "Zyntrax Holdings", "title": "Director of Growth",
                                     "started_on": "2024-01"})
        try:
            body = client.post("/api/search", json={"q": "zyntrax salary band"}).json()
            assert sent == ["zyntrax salary band"] and body["meaning"] == {"ok": True, "note": ""}
            hit = next(r for r in body["results"]["career"] if r.get("how") == "meaning")
            assert hit["href"] == "/career#history"
        finally:
            career_repo.drop_role(role)

    def test_on_the_server_personal_words_are_indexed(self, client, monkeypatch):
        """The same planted rows as the Gemini test above: on the server a
        tip and a friend's words are what a place is found by."""
        import json as _json

        from apps.trip import db as trip_db
        from server import meaning

        client.post("/api/dining/restaurants", json={"name": "Meaning Local", "neighborhood": "Tribeca",
                                                      "cuisine": "Thai", "tip": "Ask for Ploy at the bar."})
        conn = trip_db.connect()
        conn.execute("INSERT OR REPLACE INTO pages (source, id, url, edited, props) VALUES ('places', 'mean-3', NULL, NULL, ?)", (_json.dumps(
            {"Name": "Nicos", "Type": "Restaurants", "Neighborhood": "Azcapotzalco", "Blake": "a friend's birthday spot"}),))
        conn.commit()
        conn.close()
        try:
            public, _ = meaning.collect()
            personal, failed = meaning.collect(personal=True)
            public_text = " ".join(t["text"] for t in public)
            personal_text = " ".join(t["text"] for t in personal)
            for words in ("Ploy", "birthday"):
                assert words in personal_text and words not in public_text, words
            assert failed == []
        finally:
            conn = trip_db.connect()
            conn.execute("DELETE FROM pages WHERE id = 'mean-3'")
            conn.commit()
            conn.close()


class TestOneSearchAcrossAllFour:
    """The second thing no single section could answer.

    None of them may import another, so "where did I put that" had no home
    until this file. Four sections behind one hostname with no way to ask
    across them is four apps sharing a nav bar.
    """

    def test_an_empty_query_asks_nothing_rather_than_everything(self, client):
        body = client.post("/api/search", json={"q": ""}).json()
        assert body["total"] == 0
        assert body["errors"] == {}
        # Present but empty, so the shape does not change between the first
        # render and the first search.
        assert set(body["results"]) == {"dining", "kitchen", "city", "career"}

    @pytest.fixture(scope="class")
    def rows(self, client):
        """Data this test owns.

        `SEED_ON_STARTUP` is false for this fixture, so these databases are
        empty — asserting against seeded names would pass here only by
        coincidence and fail the moment the seed changed.
        """
        client.post("/api/dining/restaurants", json={
            "name": "Quarter Sessions", "neighborhood": "Park Slope",
            "cuisine": "Sardinian"})
        client.post("/api/kitchen/recipes", json={
            "title": "Braised fennel with anchovy", "cat": "Dinner",
            "status": "want-to-make", "cuisine": "Italian", "protein": "None"})
        return True

    def test_it_finds_a_restaurant_by_name(self, client, rows):
        body = client.post("/api/search", json={"q": "Quarter Sessions"}).json()
        assert [row["title"] for row in body["results"]["dining"]] == ["Quarter Sessions"]
        assert body["total"] >= 1

    def test_a_closed_restaurant_is_not_found(self, client, rows):
        made = client.post("/api/dining/restaurants", json={
            "name": "Shuttered Sessions", "neighborhood": "Park Slope", "closed": True}).json()
        body = client.post("/api/search", json={"q": "Sessions"}).json()
        assert [row["title"] for row in body["results"]["dining"]] == ["Quarter Sessions"]
        client.delete("/api/dining/restaurants/{}".format(made["id"]))

    def test_it_reaches_into_more_than_one_section(self, client, rows):
        """The whole point. One term, and whichever sections have it answer."""
        body = client.post("/api/search", json={"q": "Italian"}).json()
        assert body["results"]["kitchen"], "the recipe was not found"

    def test_it_searches_fields_a_person_would_have_typed(self, client, rows):
        """Not just the name — the neighborhood and the cuisine are what you
        remember when you cannot remember the name."""
        for term in ("Park Slope", "Sardinian"):
            body = client.post("/api/search", json={"q": term}).json()
            assert body["results"]["dining"], "nothing found for {!r}".format(term)

    def test_matching_ignores_case(self, client, rows):
        lower = client.post("/api/search", json={"q": "quarter sessions"}).json()["total"]
        upper = client.post("/api/search", json={"q": "QUARTER SESSIONS"}).json()["total"]
        assert lower == upper >= 1

    def test_the_trip_is_searched_by_name_area_and_a_friends_words(self, client):
        """875 places is the list "where did I see that taquería" is asked of,
        and a friend's note is how a place is remembered."""
        import json as _json

        from apps.trip import db as trip_db

        conn = trip_db.connect()
        conn.execute("INSERT OR REPLACE INTO pages (source, id, url, edited, props) VALUES ('places', 'srch-1', NULL, NULL, ?)", (_json.dumps(
            {"Name": "Nicos", "Type": "Restaurants", "Neighborhood": "Azcapotzalco", "Blake": "THE GEM of the city."}),))
        conn.execute("INSERT OR REPLACE INTO pages (source, id, url, edited, props) VALUES ('itinerary', 'srch-2', NULL, NULL, ?)", (_json.dumps(
            {"Stop": "Lunch at Nicos", "Day": "Thu Oct 29", "Time": "13:30"}),))
        conn.commit()
        conn.close()
        try:
            by_name = client.post("/api/search", json={"q": "nicos"}).json()["results"]["trip"]
            assert {(h["title"], h["kind"]) for h in by_name} == {("Nicos", "place"), ("Lunch at Nicos", "stop")}
            assert by_name[0]["subtitle"] == "Restaurants · Azcapotzalco"
            by_words = client.post("/api/search", json={"q": "the gem"}).json()["results"]["trip"]
            assert [h["title"] for h in by_words] == ["Nicos"]
            assert client.post("/api/search", json={"q": "azcapotzalco"}).json()["results"]["trip"][0]["title"] == "Nicos"
        finally:
            conn = trip_db.connect()
            conn.execute("DELETE FROM pages WHERE id IN ('srch-1', 'srch-2')")
            conn.commit()
            conn.close()

    def test_search_by_meaning_indexes_public_fields_only(self, client):
        """Free Gemini may train on what it is sent (server/meaning.py): a
        place's name, type and area go; a friend's words, a stop's notes and a
        restaurant's tip never do."""
        import json as _json

        from apps.trip import db as trip_db
        from server import meaning

        client.post("/api/dining/restaurants", json={"name": "Meaning Test", "neighborhood": "Tribeca",
                                                      "cuisine": "Thai", "tip": "Ask for Ploy, door code 4417."})
        conn = trip_db.connect()
        conn.execute("INSERT OR REPLACE INTO pages (source, id, url, edited, props) VALUES ('places', 'mean-1', NULL, NULL, ?)", (_json.dumps(
            {"Name": "Nicos", "Type": "Restaurants", "Neighborhood": "Azcapotzalco",
             "Blake": "a friend's birthday spot", "Notes": "conf ABC123"}),))
        conn.execute("INSERT OR REPLACE INTO pages (source, id, url, edited, props) VALUES ('itinerary', 'mean-2', NULL, NULL, ?)", (_json.dumps(
            {"Stop": "Lunch at Nicos", "Day": "Thu Oct 29", "Notes": "Booked under Rivera, conf XYZ789"}),))
        conn.commit()
        conn.close()
        try:
            things, failed = meaning.collect()
            texts = " ".join(t["text"] for t in things)
            assert "Nicos" in texts and "Azcapotzalco" in texts and "Meaning Test" in texts and "Thai" in texts
            for private in ("Ploy", "4417", "birthday", "ABC123", "Rivera", "XYZ789"):
                assert private not in texts, private
            assert failed == []
        finally:
            conn = trip_db.connect()
            conn.execute("DELETE FROM pages WHERE id IN ('mean-1', 'mean-2')")
            conn.commit()
            conn.close()

    def test_a_result_says_enough_to_recognize_it(self, client, rows):
        """Results do not deep-link — the sections route internally — so each
        row has to carry enough to be recognized where it stands."""
        row = client.post("/api/search", json={"q": "Quarter Sessions"}).json()["results"]["dining"][0]
        assert row["section"] == "dining"
        assert row["kind"] == "restaurant"
        assert "Park Slope" in row["subtitle"]

    def test_a_wildcard_is_searched_for_rather_than_obeyed(self, client, rows):
        """`%` and `_` are LIKE wildcards. Unescaped, a search for "100%"
        matched every row in every section and "_" matched every row with at
        least one character — which reads as a broken filter rather than as a
        query being taken literally.

        Escaped rather than stripped: someone searching for a percent sign
        should find the one in the text.
        """
        for wildcard in ("%", "_", "%%%"):
            body = client.post("/api/search", json={"q": wildcard}).json()
            assert body["total"] == 0, "{!r} matched {} rows".format(wildcard, body["total"])

        # And an ordinary term still works, so the escaping did not break it.
        assert client.post("/api/search",
                          json={"q": "Quarter Sessions"}).json()["total"] >= 1

    def test_a_term_that_matches_nothing_says_so_without_erroring(self, client):
        body = client.post("/api/search", json={"q": "zzzz-not-a-thing"}).json()
        assert body["total"] == 0
        assert body["errors"] == {}

    def test_the_per_section_limit_is_honored(self, client, rows):
        body = client.post("/api/search", json={"q": "e", "limit": 2}).json()
        assert all(len(rows) <= 2 for rows in body["results"].values())

    def test_a_broken_section_is_named_rather_than_looking_empty(self, client, rows, monkeypatch):
        """"No results" is an answer people believe, so a section that could
        not be searched must say so. Same rule /api/day and /healthz follow."""
        import main

        monkeypatch.setattr(main.city, "_saved_conn",
                            lambda: (_ for _ in ()).throw(RuntimeError("saved db is gone")))
        body = client.post("/api/search", json={"q": "Quarter Sessions"}).json()

        assert "saved db is gone" in body["errors"]["city"]
        # And the sections that did work still answered.
        assert body["results"]["dining"]

    def test_one_broken_section_does_not_take_the_others_down(self, client, monkeypatch):
        import main

        monkeypatch.setattr(main.city, "_saved_conn",
                            lambda: (_ for _ in ()).throw(RuntimeError("nope")))
        response = client.post("/api/search", json={"q": "Quarter Sessions"})
        assert response.status_code == 200


class TestTheAiLogCarriesDollars:
    """/ai-log's dollars (AI review Nov 19, #4): per call, per day, and the cap."""

    def test_the_route_sends_dollars_and_the_cap(self, client):
        from core import ai_log

        ai_log.record("gist", "claude-haiku-5-5", "p", "r", 1, "ok", tokens_out=1_000_000)
        body = client.get("/api/ai-log").json()
        assert body["calls"][0]["cost_usd"] == pytest.approx(0.50)
        assert body["days"][0]["cost_usd"] >= 0.50
        assert body["cap"]["daily_usd"] == 3.0
        assert body["cap"]["spent_today_usd"] >= 0.50


class TestBrief:
    """`GET /api/brief`: today in one sentence, from the real databases."""

    def test_a_planned_night_leads_the_sentence(self, client):
        day = "2026-12-03"
        client.post("/api/dining/planned-nights", json={"date": day, "custom_name": "Brief Test Bistro"})
        body = client.get("/api/brief", params={"today": day}).json()
        assert body["sentence"].startswith("Dinner") and "Brief Test Bistro" in body["sentence"]
        assert body["sentence"].endswith("nothing else planned here.")
        assert client.get("/api/brief", params={"today": "soon"}).status_code == 400

    def test_the_day_carries_its_sentence_when_asked(self, client):
        # Today draws both from one answer, so the sentence cannot arrive
        # late and push the day down (Lighthouse caught the shift).
        day = "2026-12-04"
        client.post("/api/dining/planned-nights", json={"date": day, "custom_name": "One Answer Bistro"})
        body = client.get("/api/day/{}".format(day), params={"brief": "true"}).json()
        assert body["dining"]["planned"]["name"] == "One Answer Bistro"
        assert "One Answer Bistro" in body["brief"]["sentence"]
        assert body["brief"] == client.get("/api/brief", params={"today": day}).json()
        assert "brief" not in client.get("/api/day/{}".format(day)).json()


class TestTodayBrief:
    """`/api/day/{today}?brief=true` carries Today's mode and the brief's cards
    (server/today_mode.py, server/today_brief.py); `/api/today/*` keeps what was
    done with them (server/today_store.py)."""

    DAY = "2031-10-01"

    def at(self, hhmm):
        return "{}T{}:00-04:00".format(self.DAY, hhmm)

    def day(self, client, hhmm):
        r = client.get("/api/day/{}".format(self.DAY), params={"brief": "true", "at": self.at(hhmm)})
        assert r.status_code == 200, r.text
        return r.json()

    def test_the_morning_brief_triage_the_mode_and_the_shutdown(self, client):
        night = client.post("/api/dining/planned-nights", json={"date": self.DAY, "custom_name": "Mode Test Bistro"})
        assert night.status_code == 201, night.text
        try:
            body = self.day(client, "08:00")
            assert body["mode"]["id"] == "morning" and body["mode"]["auto"] == "morning"
            (card,) = [c for c in body["today"]["brief"]["top"] if c["kind"] == "confirm"]
            assert card["headline"] == "Tonight at Mode Test Bistro isn't confirmed"
            assert body["today"]["end"]["title"] == "That's it for today"
            assert body["today"]["end"]["label"] == "Tomorrow, Thu Oct 2"

            done = client.post("/api/today/triage", json={"day": self.DAY, "card_id": card["id"], "action": "done",
                                                          "kind": card["kind"], "headline": card["headline"]})
            assert done.status_code == 200, done.text
            body = self.day(client, "08:00")
            assert body["today"]["brief"]["handled"][0]["id"] == card["id"]
            assert body["mode"]["id"] == "day"          # every card handled: Morning is over
            assert body["today"]["lead"]["title"] == "Dinner at Mode Test Bistro"   # no time: "Later today"

            assert client.post("/api/today/triage/undo", json={"day": self.DAY, "card_id": card["id"]}).json() == {"undone": True}
            less = client.post("/api/today/triage", json={"day": self.DAY, "card_id": card["id"], "action": "less"})
            assert less.status_code == 400 and "reason" in less.json()["error"]
            less = client.post("/api/today/triage", json={"day": self.DAY, "card_id": card["id"], "action": "less",
                                                          "reason": "already-knew", "kind": "confirm"})
            row = less.json()["row"]
            log = client.get("/api/today/feedback").json()
            assert log["rows"][0]["reason_label"] == "Already knew" and "wrong-time" in log["reasons"]
            assert client.delete("/api/today/feedback/{}".format(row["id"])).json() == {"deleted": True}
            assert client.delete("/api/today/feedback/{}".format(row["id"])).status_code == 404

            evening = self.day(client, "18:00")
            assert evening["mode"]["id"] == "evening"
            assert evening["today"]["lead"]["title"] == "Dinner at Mode Test Bistro"
            assert evening["today"]["shutdown"]["planned"] == ["Dinner at Mode Test Bistro"]   # no time: not said to be over

            assert client.put("/api/today/shutdown", json={"day": self.DAY, "done": True}).json()["shutdown_at"]
            closed = self.day(client, "21:00")
            assert closed["mode"]["id"] == "closed" and closed["today"]["shutdown"]["done"] is True
            assert closed["today"]["lead"]["eyebrow"] == "Done for the day"

            assert client.put("/api/today/mode", json={"day": self.DAY, "mode": "day"}).json()["mode"] == "day"
            tapped = self.day(client, "21:00")
            assert tapped["mode"]["id"] == "day" and tapped["mode"]["overridden"] is True
            assert client.put("/api/today/mode", json={"day": self.DAY, "mode": "party"}).status_code == 400
            client.put("/api/today/mode", json={"day": self.DAY, "mode": None})
            client.put("/api/today/shutdown", json={"day": self.DAY, "done": False})
        finally:
            client.delete("/api/dining/planned-nights/{}".format(night.json()["id"]))

    def test_a_bad_moment_is_refused_and_another_day_has_no_mode(self, client):
        assert client.get("/api/day/{}".format(self.DAY), params={"brief": "true", "at": "soon"}).status_code == 400
        other = client.get("/api/day/2031-10-05", params={"brief": "true", "at": self.at("08:00")}).json()
        assert "brief" in other and "mode" not in other and "today" not in other
        assert "mode" not in client.get("/api/day/{}".format(self.DAY), params={"at": self.at("08:00")}).json()

    def test_bad_triage_is_refused(self, client):
        for body in [{}, {"day": self.DAY}, {"day": self.DAY, "card_id": "x", "action": "snooze"},
                     {"day": "soon", "card_id": "x", "action": "done"}]:
            assert client.post("/api/today/triage", json=body).status_code == 400, body
        assert client.put("/api/today/shutdown", json={"day": "soon"}).status_code == 400
        assert client.delete("/api/today/feedback/nope").status_code == 400


class TestTimers:
    """`/api/timers`: a cook timer's push, armed and canceled from the phone."""

    def test_arm_list_and_cancel(self, client):
        import time

        from core import cook_timers

        try:
            ok = client.put("/api/timers/merged-1", json={"name": "Simmer", "ends_at": time.time() + 120})
            assert ok.status_code == 200, ok.text
            assert [t["id"] for t in client.get("/api/timers").json()["timers"]] == ["merged-1"]
            assert client.delete("/api/timers/merged-1").json() == {"cancelled": True}
            assert client.get("/api/timers").json()["timers"] == []
            assert client.put("/api/timers/merged-2", json={"name": "x", "ends_at": 1}).status_code == 400
        finally:
            cook_timers.disarm_all()


class TestReview:
    """`/api/review`, the Sunday review and goals (server/review.py covers
    the rules; this covers the gathering and the two writes)."""

    SUNDAY, MONDAY = "2026-11-08", "2026-11-09"

    def test_four_steps_and_two_goals_on_an_empty_install(self, client):
        body = client.get("/api/review", params={"today": self.SUNDAY}).json()
        assert body["week"]["key"] == self.SUNDAY and body["due"] is True
        assert list(body["steps"]) == ["inbox", "back", "ahead", "someday"]
        assert [g["id"] for g in body["goals"]] == ["cooked", "dates"]
        assert "errors" not in body, body.get("errors")

    def test_last_week_s_meal_counts_and_shows(self, client):
        recipe = client.post("/api/kitchen/recipes", json={
            "title": "Review Test Tagine", "cat": "Dinner", "status": "Want to try", "cuisine": "Moroccan",
            "ingredients": "lamb", "instructions": "Braise the lamb in the tagine.",
        }).json()
        planned = client.post("/api/kitchen/planned", json={"date": "2026-11-05", "recipeId": recipe["id"]}).json()
        try:
            body = client.get("/api/review", params={"today": self.SUNDAY}).json()
            assert any(r["title"] == "Review Test Tagine" for r in body["steps"]["back"])
            assert "Review Test Tagine" in body["steps"]["someday"]["recipes"]
        finally:
            # The fixed date was bound to become a real day: on 2026-11-05 the
            # leftover meal was "tonight" for TestHome and failed it.
            client.delete("/api/kitchen/planned/{}".format(planned["id"]))
            client.delete("/api/kitchen/recipes/{}".format(recipe["id"]))

    def test_only_a_logged_cook_counts_and_on_its_local_day(self, client, monkeypatch):
        """#22. A planned meal is not a cooked one; a cook logged at 8:30pm on
        Saturday (01:30 UTC Sunday) is Saturday's, so it counts on Saturday."""
        monkeypatch.setenv("TZ", "America/New_York")
        saturday = "2026-11-07"

        def cooked():
            body = client.get("/api/review", params={"today": saturday}).json()
            return next(g for g in body["goals"] if g["id"] == "cooked")["count"]

        recipe = client.post("/api/kitchen/recipes", json={
            "title": "Review Test Stew", "cat": "Dinner", "status": "Want to try", "cuisine": "Other",
            "ingredients": "beef", "instructions": "Braise the beef in the Dutch oven.",
        }).json()
        before = cooked()
        planned = client.post("/api/kitchen/planned", json={"date": "2026-11-04", "recipeId": recipe["id"]}).json()
        try:
            assert cooked() == before
            log = client.post("/api/kitchen/recipes/{}/cook-log".format(recipe["id"]),
                              json={"cookedOn": "2026-11-08T01:30:00Z"}).json()
            assert log["cookedDay"] == saturday
            assert cooked() == before + 1
        finally:
            client.delete("/api/kitchen/planned/{}".format(planned["id"]))
            client.delete("/api/kitchen/recipes/{}".format(recipe["id"]))

    def test_a_skipped_step_comes_back_on_monday_then_finishing_clears_it(self, client):
        done = client.post("/api/review/done", json={"today": self.SUNDAY, "skipped": ["someday"]}).json()
        assert done["due"] is False and done["done"]["skipped"] == ["someday"]
        assert client.get("/api/review", params={"today": self.MONDAY}).json()["due"] is True
        client.post("/api/review/done", json={"today": self.MONDAY, "skipped": []})
        assert client.get("/api/review", params={"today": self.MONDAY}).json()["due"] is False

    def test_bad_writes_are_refused(self, client):
        assert client.post("/api/review/done", json={"skipped": ["everything"]}).status_code == 400
        # A non-string date is a 400, not a TypeError's 500 (review Nov 15).
        for bad in (20261108, ["2026-11-08"], {"d": 1}):
            assert client.post("/api/review/done", json={"today": bad}).status_code == 400, bad
        assert client.put("/api/review/goals", json={"cooked": 99}).status_code == 400
        goals = client.put("/api/review/goals", json={"dates": 3}).json()["goals"]
        assert next(g for g in goals if g["id"] == "dates")["target"] == 3


class TestMcp:
    """`POST /api/mcp`, SuperApp for Claude (server/mcp.py covers the
    protocol; this covers the reads reaching the real databases)."""

    @staticmethod
    def ask(client, name, arguments):
        meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {}}
        response = client.post("/api/mcp", json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": arguments, "_meta": meta},
        }, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call", "Mcp-Name": name})
        assert response.status_code == 200, response.text
        return response.json()["result"]

    def test_claude_reads_a_recipe_and_tonight_from_the_real_databases(self, client):
        from datetime import date as date_type, timedelta

        # A month out: the module shares one database, and TestHome plans tonight.
        today = (date_type.today() + timedelta(days=30)).isoformat()
        recipe = client.post("/api/kitchen/recipes", json={
            "title": "MCP Test Pozole", "cat": "Dinner", "status": "In rotation", "cuisine": "Mexican",
            "ingredients": "hominy\npork shoulder", "instructions": "Simmer the pork shoulder in a Dutch oven.",
        }).json()
        client.post("/api/kitchen/planned", json={"date": today, "recipeId": recipe["id"]})
        client.post("/api/dining/planned-nights", json={"date": today, "custom_name": "MCP Test Bistro"})

        found = self.ask(client, "get_recipe", {"name": "mcp test pozole"})
        assert found["isError"] is False
        assert found["structuredContent"]["ingredients"] == "hominy\npork shoulder"

        day = self.ask(client, "whats_on", {"from": today})["structuredContent"]["days"][0]
        assert day["dining"]["name"] == "MCP Test Bistro"
        assert "MCP Test Pozole" in day["meals"]
        assert day["unavailable"] == []

        hits = self.ask(client, "search", {"query": "pozole"})["structuredContent"]["hits"]
        assert any(h["title"] == "MCP Test Pozole" for h in hits)

    def test_a_restaurant_reads_as_a_place(self, client):
        client.post("/api/dining/restaurants", json={"name": "MCP Test Trattoria", "cuisine": "Italian"})
        place = self.ask(client, "get_place", {"name": "mcp test trattoria"})
        assert place["isError"] is False, place
        assert place["structuredContent"]["section"] == "dining"
        assert place["structuredContent"]["details"]["cuisine"] == "Italian"

    def test_post_only(self, client):
        assert client.get("/api/mcp").status_code == 405
        assert client.delete("/api/mcp").status_code == 405


class TestHome:
    """`GET /api/home`, the phone's launcher (server/home.py words it; this
    covers the gathering): six tiles whatever is in the databases, and what
    was planned today reaching both its tile and the hero."""

    def test_every_tile_and_a_hero_on_an_empty_install(self, client):
        body = client.get("/api/home").json()
        assert list(body["tiles"]) == ["today", "trip", "dining", "kitchen", "city", "career", "money"]
        assert body["hero"]["kind"]
        assert all(t["href"].startswith("/") for t in body["tiles"].values())
        # Nothing failed to read: an empty install is quiet, not broken.
        assert "errors" not in body, body.get("errors")

    def test_tonight_reaches_the_tiles_and_the_hero(self, client):
        from datetime import date as date_type

        today = date_type.today().isoformat()
        recipe = client.post("/api/kitchen/recipes", json={
            "title": "Home Test Ragù", "cat": "Dinner", "status": "In rotation",
            "cuisine": "Italian", "ingredients": "pasta", "instructions": "x",
        }).json()
        client.post("/api/kitchen/planned", json={"date": today, "recipeId": recipe["id"]})
        client.post("/api/dining/planned-nights", json={"date": today, "custom_name": "Home Test Bistro"})

        # As of this evening, so a trip snapshot or the clock cannot change the hero.
        body = client.get("/api/home", params={"at": today + "T18:30:00"}).json()
        # Tonight's table leads; its tile does not repeat it, and the meal's does.
        assert body["hero"]["title"] == "Home Test Bistro"
        assert body["tiles"]["dining"]["line"] != "Tonight · Home Test Bistro"
        assert body["tiles"]["kitchen"]["line"] == "Tonight · Home Test Ragù"

    def test_a_bad_as_of_time_is_refused(self, client):
        assert client.get("/api/home", params={"at": "teatime"}).status_code == 400

    def test_a_broken_section_is_named_and_the_rest_still_answer(self, client, monkeypatch):
        import main

        monkeypatch.setattr(main.city, "_saved_conn",
                            lambda: (_ for _ in ()).throw(RuntimeError("saved db is gone")))
        body = client.get("/api/home").json()
        assert "saved db is gone" in body["errors"]["city"]
        assert body["tiles"]["city"]["line"] == "Couldn't load"
        assert body["tiles"]["kitchen"]["line"] != "Couldn't load"


class TestItCanBeInstalledOnAPhone:
    """The manifest, the icons, and the links that reach them.

    A phone is the first-class target here, and the failure mode is silent in
    both directions: a manifest that does not parse is simply ignored by the
    browser, and one listing an icon that 404s installs with a blank tile. Both
    look exactly like never having added a manifest at all.
    """

    def _manifest(self):
        import json
        import pathlib as _pathlib

        root = _pathlib.Path(__file__).resolve().parents[2]
        path = root / "web" / "public" / "manifest.webmanifest"
        return json.loads(path.read_text(encoding="utf-8")), root

    def test_the_manifest_parses_and_says_it_is_installable(self):
        manifest, _ = self._manifest()
        # `standalone` is the line that removes the browser chrome. Without it
        # the icon opens a tab, which is a bookmark rather than an app.
        assert manifest["display"] == "standalone"
        assert manifest["start_url"] == "/"
        assert manifest["name"]

    def test_every_icon_it_names_actually_exists(self):
        """The catalog-versus-reality problem, in miniature: the manifest
        lists what it *would like* to exist."""
        manifest, root = self._manifest()
        public = root / "web" / "public"
        referenced = [icon["src"] for icon in manifest["icons"]]
        for shortcut in manifest.get("shortcuts", []):
            referenced += [icon["src"] for icon in shortcut.get("icons", [])]

        missing = [src for src in referenced
                   if not (public / src.lstrip("/")).is_file()]
        assert not missing, "the manifest names icons that are not there: {}".format(missing)

    def test_there_is_a_maskable_icon(self):
        """Android crops an `any` icon to whatever shape the launcher uses, and
        a mark drawn to the edge loses its corners. A maskable one declares
        that its mark sits inside the safe zone."""
        manifest, _ = self._manifest()
        purposes = {icon.get("purpose", "any") for icon in manifest["icons"]}
        assert "maskable" in purposes

    def test_the_shell_links_the_manifest_and_the_ios_icon(self):
        """iOS ignores the manifest's icons and reads `apple-touch-icon`, so
        the two have to be wired separately or the install is half-done."""
        import pathlib as _pathlib

        root = _pathlib.Path(__file__).resolve().parents[2]
        html = (root / "web" / "index.html").read_text(encoding="utf-8")
        assert 'rel="manifest"' in html
        assert 'rel="apple-touch-icon"' in html
        assert 'name="theme-color"' in html

    def test_the_icons_are_what_the_generator_produces(self):
        """The generator is the source of truth, not the bytes.

        An icon committed as a blob is a file nobody can regenerate — the next
        size means opening a design tool and matching a color by eye. This
        fails if someone edits an SVG by hand, or if a palette token moves in
        palette.css without the icons being rebuilt, or if any PNG is missing
        or has the wrong dimensions.
        """
        import importlib.util
        import pathlib as _pathlib
        import struct

        root = _pathlib.Path(__file__).resolve().parents[2]
        spec = importlib.util.spec_from_file_location(
            "make_icons", root / "scripts" / "make-icons.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        public = root / "web" / "public"
        svgs = module.render_svgs(write=False)
        for name, expected in svgs.items():
            on_disk = (public / name).read_text(encoding="utf-8")
            assert on_disk == expected, (
                "{} is not what scripts/make-icons.py produces — either "
                "it was edited by hand, or palette.css changed and "
                "the icons were not rebuilt".format(name))

        expected_sizes = {
            "icon-192.png": (192, 192),
            "icon-192-light.png": (192, 192),
            "icon-512.png": (512, 512),
            "icon-maskable-512.png": (512, 512),
            "apple-touch-icon.png": (180, 180),
            "favicon-32.png": (32, 32),
            "favicon-32-light.png": (32, 32),
        }
        for w, h, dpr in module.LAUNCH_SCREENS:
            expected_sizes["launch/{}".format(module.launch_name(w, h, dpr))] = (w * dpr, h * dpr)

        for rel, (exp_w, exp_h) in expected_sizes.items():
            data = (public / rel).read_bytes()
            assert data[:8] == b"\x89PNG\r\n\x1a\n", "{} is not a valid PNG".format(rel)
            got_w, got_h = struct.unpack(">II", data[16:24])
            assert (got_w, got_h) == (exp_w, exp_h), "{} is {}x{}, expected {}x{}".format(
                rel, got_w, got_h, exp_w, exp_h)


# ── The gate ─────────────────────────────────────────────────────────────────


class TestOneGate:
    def test_whoami_answers_so_a_403_is_debuggable(self, client):
        body = client.get("/whoami").json()
        assert "rule" in body and "enforcement_on" in body

    def test_the_shell_is_not_gated(self, client):
        """The page that has to render in order to *show* a 403 cannot be behind
        it. Refusing the shell means a blank tab rather than an explanation."""
        assert client.get("/").status_code == 200
        assert client.get("/dining").status_code == 200

    def test_there_is_exactly_one_gate_in_the_process(self, client):
        """dining and kitchen each carried their own copy of this middleware and
        city carried none — three answers to one question, which is what
        core/access.py was written to end. Their middleware belongs to their app
        objects, not their routers, so none of it came along with the mount.

        Counted through the shadow report rather than by inspecting the
        middleware stack: one request must be observed exactly once. Three
        stacked gates would observe it three times, which is both the symptom
        and the thing that actually matters — a request judged more than once.
        """
        before = client.get("/api/access-shadow").json()["observed"]
        client.get("/api/kitchen/recipes")
        after = client.get("/api/access-shadow").json()["observed"]
        assert after - before == 1


# ── The collision that broke it first ────────────────────────────────────────


class TestDatabaseSeparation:
    def test_the_two_databases_are_different_files(self, env):
        from app.config import get_settings
        from kitchen.db import db_path as kitchen_db_path

        get_settings.cache_clear()
        assert os.path.realpath(get_settings().db_path) != os.path.realpath(kitchen_db_path())

    def test_starting_with_one_database_for_both_is_refused(self, env, monkeypatch):
        """The first thing that broke when these shared a process, and it broke
        in the worst available way: both apps read `DB_PATH`, both create a
        `schema_migrations` table, and the two definitions are incompatible —
        dining keys on an integer `version` with a NOT NULL `applied_at`,
        kitchen on the filename with a defaulted one. Whichever migrated first
        won the CREATE TABLE IF NOT EXISTS and the other failed on its first
        insert.

        Separate env names make it hard to do by accident. This makes it
        impossible to do silently.
        """
        import main
        from app.config import get_settings

        same = env["DINING_DB_PATH"]
        monkeypatch.setenv("DINING_DB_PATH", same)
        monkeypatch.setenv("KITCHEN_DB_PATH", same)
        get_settings.cache_clear()
        try:
            with pytest.raises(RuntimeError, match="both pointed at"):
                main._assert_separate_databases()
        finally:
            get_settings.cache_clear()

    def test_kitchen_prefers_its_own_variable_but_still_honors_DB_PATH(self, monkeypatch):
        """An existing single-app container sets only `DB_PATH` and must keep
        working with the environment it already has."""
        from kitchen.db import db_path

        monkeypatch.setenv("DB_PATH", "/tmp/legacy.db")
        monkeypatch.delenv("KITCHEN_DB_PATH", raising=False)
        assert db_path() == "/tmp/legacy.db"

        monkeypatch.setenv("KITCHEN_DB_PATH", "/tmp/explicit.db")
        assert db_path() == "/tmp/explicit.db"

    def test_the_two_schema_migrations_tables_really_are_incompatible(self, client, env):
        """Not a hypothetical — the reason the guard above exists.

        Asserted against the live databases rather than against the source, so
        this keeps telling the truth if either app changes its runner.
        """
        import sqlite3

        def definition(path):
            con = sqlite3.connect(path)
            try:
                row = con.execute(
                    "SELECT sql FROM sqlite_master WHERE name='schema_migrations'"
                ).fetchone()
                return (row[0] if row else "") or ""
            finally:
                con.close()

        # Both apps bind an engine once per process: dining's is built when
        # `app.database` is first imported, kitchen's by `deps.ensure_configured()`
        # at its first start. Each takes whatever its path variable said at that
        # moment; `env` only says what *this module* asked for. When another
        # module booted the app first in the same process the two differ and the
        # file `env` names was never opened, so read the files the apps are
        # actually bound to.
        from app.database import engine as dining_engine
        from kitchen import deps as kitchen_deps

        dining_sql = definition(dining_engine.url.database)
        kitchen_sql = definition(kitchen_deps.engine().url.database)
        assert dining_sql and kitchen_sql
        assert "version" in dining_sql          # dining keys on an integer version
        assert "version" not in kitchen_sql     # kitchen keys on the filename
        assert dining_sql != kitchen_sql


# ── Shadow mode ──────────────────────────────────────────────────────────────


class TestShadowMode:
    """The gate starts in shadow, and that default is load-bearing.

    Auth is the one change here that can lock you out of your own server from
    outside your network. This deploy also changes the shape of the setup
    underneath it — one hostname, one Access application, one AUD where there
    were three — so the first boot is exactly when the configuration is most
    likely to be wrong, and a wrong AUD looks like a correct one until a real
    token arrives.
    """

    def test_shadow_is_the_default(self, client):
        body = client.get("/api/access-shadow").json()
        assert body["shadow_mode"] is True

    def test_nothing_is_refused_while_shadow_is_on(self, client):
        """No token, no trusted network, and every section still answers."""
        for path in ["/api/dining/restaurants", "/api/kitchen/recipes", "/api/city/boroughs"]:
            assert client.get(path).status_code == 200, path

    def test_ordinary_traffic_is_observed(self, client):
        before = client.get("/api/access-shadow").json()["observed"]
        client.get("/api/kitchen/recipes")
        after = client.get("/api/access-shadow").json()["observed"]
        assert after > before

    def test_the_shadow_endpoint_does_not_count_itself(self, client):
        """It is in UNOBSERVED_PATHS. Counting the check inflates the report with
        the act of reading it — which happened once already, on city."""
        before = client.get("/api/access-shadow").json()["observed"]
        client.get("/api/access-shadow")
        client.get("/api/access-shadow")
        assert client.get("/api/access-shadow").json()["observed"] == before

    def test_healthz_is_not_observed(self, client):
        """The container healthcheck runs every 30s. Counting it made city report
        43 of 43 would-refusals from its own healthcheck."""
        before = client.get("/api/access-shadow").json()["observed"]
        for _ in range(3):
            client.get("/healthz")
            client.get("/livez")
        assert client.get("/api/access-shadow").json()["observed"] == before

    def test_a_diagnostic_probe_is_not_observed(self, client):
        """check-merged.sh probes six real API paths from the host with no Access
        token — exactly what the gate would refuse. Without the header, running
        the health check leaves permanent refusals in the log it exists to read,
        and would_refuse can never fall back to zero."""
        before = client.get("/api/access-shadow").json()
        for path in ["/api/dining/restaurants", "/api/kitchen/recipes",
                     "/api/city/boroughs", "/api/dining/nonexistent"]:
            client.get(path, headers={"X-Diagnostic-Probe": "check-merged.sh"})
        after = client.get("/api/access-shadow").json()
        assert after["observed"] == before["observed"]
        assert after["would_refuse"] == before["would_refuse"]

    def test_a_suppressed_probe_is_still_counted_somewhere(self, client):
        """Suppression must not be invisibility. Anything on the LAN can send the
        header, so the report says how many requests it excluded — a count that
        climbs when you did not run the script is worth seeing."""
        before = client.get("/api/access-shadow").json()["diagnostic_probes"]
        client.get("/api/kitchen/recipes", headers={"X-Diagnostic-Probe": "1"})
        client.get("/api/kitchen/recipes", headers={"X-Diagnostic-Probe": "1"})
        after = client.get("/api/access-shadow").json()["diagnostic_probes"]
        assert after == before + 2

    def test_the_probe_header_is_not_a_way_past_the_gate(self):
        """It is read inside the shadow branch only. When the gate is enforcing,
        a request carrying it is refused like any other — otherwise the header
        would be an unauthenticated bypass anyone could send."""
        import ast
        import inspect
        import textwrap

        import server.main as main

        source = inspect.getsource(main.access_gate)
        tree = ast.parse(textwrap.dedent(source))
        uses = [n for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and n.value == "X-Diagnostic-Probe"]
        assert uses == [], "the header must be referenced by constant, not spelled out"

        # It appears exactly once, and under `if _shadow is not None`.
        shadow_branch = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.If)
            and isinstance(n.test, ast.Compare)
            and getattr(n.test.left, "id", None) == "_shadow"
        ]
        assert len(shadow_branch) == 1
        named = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Name) and n.id == "DIAGNOSTIC_HEADER"]
        inside = [n for n in ast.walk(shadow_branch[0])
                  if isinstance(n, ast.Name) and n.id == "DIAGNOSTIC_HEADER"]
        assert len(named) == 1 and len(inside) == 1, (
            "DIAGNOSTIC_HEADER is read outside the shadow branch — it would "
            "become a bypass once ACCESS_SHADOW_MODE=false"
        )

    def test_check_merged_sends_the_header_on_every_request(self):
        """The suppression is useless if the script forgets it on one request. It
        already forgot to exclude its own probes once.

        The script's requests now run *inside* the container — from the host they
        arrive as the docker bridge gateway, which the gate refuses — so they go
        through `cin`, a thin `docker exec ... curl` wrapper. `cin` takes the
        header from its callers rather than adding it, so the check is on every
        line that makes a request: each `cin -...` invocation, and the one
        remaining host-side curl.
        """
        script = pathlib.Path(REPO, "scripts", "check-merged.sh").read_text()
        requests = []
        for line in script.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            # The wrapper's own definition is plumbing, not a request.
            if stripped.startswith("cin()"):
                continue
            if "curl " in stripped or re.search(r"\bcin\s+-", stripped):
                requests.append(stripped)
        assert requests, "no requests found — did the script move?"
        missing = [r for r in requests if "$PROBE_HEADER" not in r]
        assert missing == [], (
            "a request without the diagnostic header:\n" + "\n".join(missing))

    def test_check_merged_reaches_the_app_from_inside_the_container(self):
        """From the host it arrives as the bridge gateway (172.23.0.1, measured),
        which the gate refuses and must go on refusing — cloudflared on the host
        arrives as that same address, so trusting it would admit every tunnel
        request with no token.

        The only host-side request left is `/healthz`, which the gate exempts, and
        it is there to prove the published port actually maps.
        """
        script = pathlib.Path(REPO, "scripts", "check-merged.sh").read_text()
        host_curls = [line.strip() for line in script.splitlines()
                      if "curl " in line.strip()
                      and not line.strip().startswith("#")
                      and not line.strip().startswith("cin()")]
        assert len(host_curls) == 1, host_curls
        assert "/healthz" in host_curls[0], host_curls[0]

    def test_would_refuse_is_the_number_that_matters(self, client):
        """Every field the runbook tells you to read is present."""
        body = client.get("/api/access-shadow").json()
        for key in ("observed", "agreements", "would_refuse", "by_rule"):
            assert key in body, key


# ── The two sections talking to each other ───────────────────────────────────


class TestCitySeedsDining:
    """A city search feeds dining's discoveries, with no model call.

    This is the first thing in the estate that only works because the sections
    share a process — neither app imports the other, and `server/main.py` is
    what connects them. Standalone, city's listener list stays empty.
    """

    def test_the_listener_is_registered(self, client):
        import city

        assert len(city.EVENT_LISTENERS) >= 1

    def test_a_city_search_creates_discovery_candidates(self, client):
        """End to end through the merged app: publish events the way a finished
        search does, and find rows on dining's side."""
        import city
        from app.database import SessionLocal
        from app.models import Discovery
        from sqlalchemy import select

        events = [{
            "title": "Taco pop-up all weekend",
            "venue": "A Place Dining Has Never Heard Of",
            "address": "123 Franklin St, Brooklyn, NY 11222",
            "zip_code": "11222",
            "category": "Food",
            "source": "Do NYC",
            "url": "https://example.test/e/1",
            "_event_date": "2026-09-12",
            "neighborhood_keys": ["greenpoint"],
        }]
        city._publish_events(events, "2026-09-12")

        session = SessionLocal()
        try:
            rows = session.scalars(
                select(Discovery).where(Discovery.name == "A Place Dining Has Never Heard Of")
            ).all()
            assert len(rows) == 1
            assert rows[0].source_name.startswith("NYC Today")
            assert rows[0].priority_tier == "greenpoint"
        finally:
            session.close()

    def test_a_manhattan_venue_is_seeded_at_the_manhattan_tier(self, client):
        """This only started working when geo_nyc gained Manhattan's
        neighborhoods.

        `city_seed` places a venue with `geo_nyc.neighborhoods_of`, falling back
        to the keys city stamped — and until today both were empty for every
        Manhattan address, so every Manhattan venue was counted
        `skipped_unplaceable` and dining never heard about it. A whole borough's
        candidates, dropped with no error anywhere: the counter went up and
        nothing reads the counter.
        """
        import city
        from app.database import SessionLocal
        from app.models import Discovery
        from sqlalchemy import select

        events = [{
            "title": "New wine bar opening night",
            "venue": "A Chelsea Place Dining Has Never Heard Of",
            "address": "7th Ave & 32nd St, New York, NY 10001",
            "zip_code": "10001",
            "category": "Food",
            "source": "Do NYC",
            "url": "https://example.test/e/2",
            "_event_date": "2026-09-12",
            # Deliberately no `neighborhood_keys`. A real city event outside
            # Brooklyn carried none, because city stamps them from geo_nyc too —
            # so supplying them here would route around the gap this test is
            # about and the test would pass with or without the fix.
        }]
        city._publish_events(events, "2026-09-12")

        session = SessionLocal()
        try:
            row = session.scalars(
                select(Discovery).where(
                    Discovery.name == "A Chelsea Place Dining Has Never Heard Of")
            ).one()
            assert row.priority_tier == "manhattan"
        finally:
            session.close()

    def test_a_borough_dining_does_not_cover_is_skipped_deliberately(self, client):
        """dining's Discoveries screen renders greenpoint | brooklyn | manhattan.
        A Queens venue has nowhere to land, so `_tier_for` returns None and the
        row is not created — which is right, and is different from failing to
        place it. The distinction is worth pinning now that city can place all
        five boroughs."""
        import city
        from app.database import SessionLocal
        from app.models import Discovery
        from sqlalchemy import select

        events = [{
            "title": "Something in Queens",
            "venue": "An Astoria Place Dining Has Never Heard Of",
            "address": "5-25 46th Ave, Long Island City, NY 11101",
            "zip_code": "11101",
            "category": "Food",
            "source": "Do NYC",
            "url": "https://example.test/e/3",
            "_event_date": "2026-09-12",
            "neighborhood_keys": ["long-island-city"],
        }]
        city._publish_events(events, "2026-09-12")

        session = SessionLocal()
        try:
            rows = session.scalars(
                select(Discovery).where(
                    Discovery.name == "An Astoria Place Dining Has Never Heard Of")
            ).all()
            assert rows == []
        finally:
            session.close()

    def test_a_listener_that_raises_cannot_break_a_city_search(self, client):
        """A subscriber's failure is its own problem. Publishing happens inside
        a city request, so an exception escaping here would turn a working
        search into a 500 for a feature the reader did not ask for."""
        import city

        def explode(events, date_str):
            raise RuntimeError("seeder is broken")

        city.EVENT_LISTENERS.append(explode)
        try:
            city._publish_events([], "2026-09-12")      # must not raise
        finally:
            city.EVENT_LISTENERS.remove(explode)


class TestPersistedPaths:
    """Everything that must survive a rebuild lives under /data.

    The Dockerfile sets these and compose repeats them, so this is really a
    test that neither drifts. It exists because TOKEN_PATH did not: it defaults
    to a path *relative to the working directory*, which lands inside the
    container's own filesystem and is destroyed by the next `up --build`. The
    symptom — "no Google token yet" — is indistinguishable from never having
    authorized at all, so it would have read as an OAuth problem every time.
    """

    def test_the_dockerfile_puts_every_durable_path_on_the_volume(self):
        import re

        dockerfile = open(os.path.join(REPO, "Dockerfile"), encoding="utf-8").read()
        env = dict(re.findall(r"([A-Z][A-Z0-9_]*)=(\S+)", dockerfile))
        # Hand-maintained, which is the weakness of this test: CAREER_DB_PATH
        # was absent when the career section shipped, so its database defaulted
        # to a path inside the image and would have been destroyed by the next
        # `up --build` — the exact failure TOKEN_PATH taught us about. A new
        # section must be added here.
        for name in ("DINING_DB_PATH", "KITCHEN_DB_PATH", "CAREER_DB_PATH",
                     "CAREER_IMPORT_PATH", "TRIP_DB_PATH", "MONEY_DB_PATH", "TOKEN_PATH",
                     "DIGEST_DIR", "BACKUP_DIR", "CACHE_DIR"):
            assert name in env, "{} is not set in the Dockerfile".format(name)
            assert env[name].startswith("/data/"), (
                "{} is {!r}, which is not on the mounted volume".format(name, env[name])
            )

    def test_compose_agrees_with_the_dockerfile(self):
        import re

        compose = open(os.path.join(REPO, "docker-compose.yml"), encoding="utf-8").read()
        for name in ("DINING_DB_PATH", "KITCHEN_DB_PATH", "CAREER_DB_PATH",
                     "CAREER_IMPORT_PATH", "TRIP_DB_PATH", "MONEY_DB_PATH", "TOKEN_PATH", "DIGEST_DIR"):
            assert re.search(r"^\s+{}: /data/".format(name), compose, re.M), (
                "{} is missing from docker-compose.yml or not under /data".format(name)
            )

    def test_backup_hour_is_not_set_for_everyone_at_once(self):
        """All three sections read BACKUP_HOUR with different defaults (3, 3
        and 4), so one value here would collapse the staggering into a single
        hour — the same shape of collision as DB_PATH, and just as invisible."""
        compose = open(os.path.join(REPO, "docker-compose.yml"), encoding="utf-8").read()
        assert "BACKUP_HOUR:" not in compose


class TestEverySettingIsADecision:
    """Every variable first-party code reads is forwarded, or listed here.

    The .env.example guard below only covers variables somebody remembered to
    document. ENABLED_BOROUGHS was read by city, absent from compose, and
    absent from .env.example — so it passed every check while being impossible
    to set, and the app ran Brooklyn-only for the life of the merged deploy.

    This closes that: adding `os.environ.get("NEW_THING")` to app code fails
    here until someone either wires it through compose or writes down why it
    does not need wiring. The point is that it becomes a decision instead of an
    oversight.
    """

    # Read by code, deliberately not forwarded. Each needs a reason, because
    # "we forgot" and "it does not need forwarding" look identical otherwise.
    INTENTIONALLY_DEFAULTED = {
        "HEALTH_DB":                    "derived from DIGEST_DIR, which is forwarded",
        "RESTORE_DRILL_REPORT":         "where the drill keeps its last report; derived from "
                                        "BACKUP_DIR, which is forwarded",
        "SEARCH_CACHE_PATH":            "derived from the data volume layout",
        "CACHE_TTL_SECONDS":            "in-process cache tuning, no operator reason to change",
        "STATIC_DIR":                   "set by the Dockerfile; changing it breaks the image",
        "ALLOW_CORS":                   "local development only — never wanted in this deploy",
        "HEALTH_MAX_DATE_OFFSET_DAYS":  "health bookkeeping, not a deployment choice",
        "HEALTH_MIN_RUNS":              "health bookkeeping, not a deployment choice",
        "DB_PATH":                      "deliberately NOT forwarded — dining and kitchen both "
                                        "read it with incompatible schema_migrations tables, so "
                                        "one value for both breaks whichever migrates second",
        "PUBLIC_DIR":                   "the retired Express server's static dir; the merged app "
                                        "serves web/dist through STATIC_DIR instead",
        "BACKUP_HOUR":                  "deliberately NOT forwarded — each section defaults to a "
                                        "different hour and one value would collapse the "
                                        "staggering; test_backup_hour_is_not_set_for_everyone_at_once "
                                        "asserts it stays out of compose",
    }

    def test_every_env_var_read_is_forwarded_or_justified(self):
        import re
        root = pathlib.Path(__file__).resolve().parents[2]

        # Every directory holding first-party code that reads the environment.
        # This list was the hole that let CAREER_DB_PATH ship unforwarded:
        # apps/career and apps/kitchen were simply never scanned, so the guard
        # was quietly checking three quarters of the app.
        sources = [root / "core", root / "server", *sorted((root / "apps" / "city").glob("*.py")),
                   root / "apps" / "dining" / "app",
                   root / "apps" / "kitchen" / "kitchen",
                   root / "apps" / "career",
                   root / "apps" / "trip",
                   root / "apps" / "money"]
        pattern = re.compile(
            r'os\.environ\.get\("([A-Z_][A-Z0-9_]*)"'
            r'|os\.getenv\("([A-Z_][A-Z0-9_]*)"'
            r'|_env_(?:flag|int|float)\("([A-Z_][A-Z0-9_]*)"'
        )
        read = set()
        for source in sources:
            files = [source] if source.is_file() else source.rglob("*.py")
            for path in files:
                if "test" in path.name:
                    continue
                for groups in pattern.findall(path.read_text(encoding="utf-8")):
                    read.update(g for g in groups if g)
        assert read, "found no env reads — did the call style change?"

        compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
        forwarded = set(re.findall(r"^\s+([A-Z][A-Z0-9_]*):", compose, re.M))

        unaccounted = read - forwarded - set(self.INTENTIONALLY_DEFAULTED)
        assert not unaccounted, (
            "these are read by app code but neither forwarded by compose nor "
            "listed as intentionally defaulted, so setting them does nothing: %s"
            % sorted(unaccounted))

    # Read by pydantic, decided by a person, and deliberately not forwarded.
    JOB_SETTINGS_LEFT_ALONE = {
        # All three sections read this one name with different defaults (3, 3
        # and 4), so forwarding it would collapse the staggering into a single
        # hour. Stated at length beside BACKUP_ENABLED in docker-compose.yml.
        "BACKUP_HOUR",
        # `TZ` is forwarded and is what actually sets the container's clock.
        # A second name for the same idea is a way for them to disagree.
        "APP_TIMEZONE",
        # A path inside the volume, pinned by compose as TOKEN_PATH.
        "TOKEN_PATH",
    }

    def test_every_setting_that_decides_a_job_is_settable(self):
        """The blind spot in the test above, found by falling into it.

        That one greps for `os.environ.get` and `_env_flag`. dining's settings
        are pydantic `BaseSettings` fields, which read their environment
        variable implicitly — so a new one is invisible to it. `DROP_PUSH_ENABLED`
        was added, defaulted to on, and could not be turned off from .env.

        Checking the whole settings class would be wrong: most of its
        sixty-six fields are internal tuning that nobody should be editing.
        The ones that matter are the ones `jobs/scheduler.py` consults to
        decide whether a job is registered at all — those are operational
        decisions, and an operational decision you cannot make is a bug.
        """
        import re

        root = pathlib.Path(__file__).resolve().parents[2]
        jobs = root / "apps" / "dining" / "app" / "jobs"
        # calendar_sync_job.py decides the same way whether the alarms are kept at all.
        source = "".join((jobs / name).read_text() for name in ("scheduler.py", "calendar_sync_job.py"))
        gating = {name.upper() for name in re.findall(r"settings\.([a-z_][a-z0-9_]*)", source)}
        assert gating, "found no settings reads — did the call style change?"

        compose = (root / "docker-compose.yml").read_text()
        forwarded = set(re.findall(r"^\s+([A-Z][A-Z0-9_]*):", compose, re.M))

        unreachable = sorted(gating - forwarded - self.JOB_SETTINGS_LEFT_ALONE)
        assert not unreachable, (
            "these decide whether a scheduled job runs and cannot be set in "
            ".env, so the decision is not yours to make: %s" % unreachable)

    def test_the_justification_list_has_not_gone_stale(self):
        # A variable that is now forwarded should leave this list, or the list
        # slowly becomes a place things go to be forgotten.
        import re
        root = pathlib.Path(__file__).resolve().parents[2]
        compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
        forwarded = set(re.findall(r"^\s+([A-Z][A-Z0-9_]*):", compose, re.M))
        both = forwarded & set(self.INTENTIONALLY_DEFAULTED)
        assert not both, (
            "listed as intentionally not forwarded, but compose forwards them: %s"
            % sorted(both))


class TestEnvExampleIsTheContract:
    """Anything .env.example offers as a setting must actually be settable.

    docker-compose.yml lists environment explicitly, so a variable documented
    here and absent there is a lie with no symptom: the operator edits .env,
    the container never sees it, and the app quietly keeps its default.

    ENABLED_BOROUGHS was exactly that for the whole life of the merged app —
    city's registry holds five boroughs and every fetcher is borough-generic,
    but the line was missing from compose, so the app ran Brooklyn-only and no
    edit could change it. The earlier version of this guard only checked
    *_MODEL, which is why it did not catch it.
    """

    def test_every_documented_variable_is_forwarded(self):
        import re
        root = pathlib.Path(__file__).resolve().parents[2]
        example = (root / ".env.example").read_text(encoding="utf-8")
        compose = (root / "docker-compose.yml").read_text(encoding="utf-8")

        # Both bare and commented-out lines: a commented VAR= in .env.example is
        # an offer ("set this if you want X"), not a note.
        documented = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", example, re.M))

        # Anything compose names, whether passed through as ${VAR} or pinned to
        # a literal — both mean the container receives it.
        forwarded = set(re.findall(r"^\s+([A-Z][A-Z0-9_]*):", compose, re.M))

        # Not settings: these configure the host side of the port publish and
        # are consumed by compose itself rather than handed to the process.
        host_side = {"BIND_ADDR", "HOST_PORT"}

        missing = documented - forwarded - host_side
        assert not missing, (
            ".env.example documents these but docker-compose.yml never passes "
            "them, so setting them does nothing: %s" % sorted(missing))


class TestComposePassesEveryModelId:
    """A setting the container never receives is worse than no setting.

    docker-compose.yml lists environment explicitly rather than using
    env_file, so a variable added to .env and not listed there reaches
    nothing — and says nothing. The provider carries on with its default as
    though you had never set it, which during a model retirement looks like
    the override not working rather than not arriving.
    """

    def test_every_overridable_model_is_forwarded(self):
        import re
        root = pathlib.Path(__file__).resolve().parents[2]
        llm_src = (root / "core" / "llm.py").read_text(encoding="utf-8")
        compose = (root / "docker-compose.yml").read_text(encoding="utf-8")

        # CLAUDE_MODEL is deliberately absent: Claude is the paid provider and
        # is not part of the free pool the container runs on.
        read = set(re.findall(r'_model\("([A-Z_]+)"', llm_src)) - {"CLAUDE_MODEL"}
        assert read, "no overridable model ids found — did _model() get renamed?"

        forwarded = set(re.findall(r'^\s+([A-Z_]+_MODEL): "\$\{', compose, re.M))
        assert not (read - forwarded), (
            "core/llm.py reads these but docker-compose.yml does not pass them: %s"
            % sorted(read - forwarded))


class TestCiRunsTheImagesPython:
    """CI's suites run on the Python the image runs.

    The Dockerfile went from 3.13 to 3.15 (Dependabot, 2026-11-04) while
    ci.yml's `python-version` stayed 3.13: the image job booted 3.15, but no
    suite ran on it, and the PR read as tested on 3.15.
    """

    def test_ci_python_matches_the_dockerfile(self):
        def read(*parts):
            return open(os.path.join(REPO, *parts), encoding="utf-8").read()

        image = re.search(r"^FROM python:(\d+\.\d+)\S* AS server", read("Dockerfile"), re.M)
        ci = re.findall(r'python-version:\s*"?(\d+\.\d+)"?', read(".github", "workflows", "ci.yml"))
        assert image and ci, "couldn't find the versions — did the Dockerfile or ci.yml change shape?"
        assert set(ci) == {image.group(1)}, "ci.yml runs {} but the image is {}".format(ci, image.group(1))


class TestCiRunsWhatCheckAllRuns:
    """review Nov 15, server-deploy F4: ci.yml said "the same suites as
    scripts/check-all.sh" and left out apps/money; and the image job skipped a
    change to requirements.lock, the file the Dockerfile installs from."""

    def _read(self, *parts):
        return open(os.path.join(REPO, *parts), encoding="utf-8").read()

    def test_every_pytest_path_check_all_runs_ci_runs(self):
        def paths(text):
            return {p for line in re.findall(r"-m pytest ([^\n\"]+?) -q", text) for p in line.split()}

        check_all = paths(self._read("scripts", "check-all.sh"))
        ci = paths(self._read(".github", "workflows", "ci.yml"))
        assert "apps/money" in check_all
        assert not (check_all - ci), "check-all.sh runs {} and CI does not".format(sorted(check_all - ci))

    def test_a_lockfile_change_builds_the_image(self):
        ci = self._read(".github", "workflows", "ci.yml")
        pattern = re.search(r"- app: super\n.*?inputs: '([^']+)'", ci, re.S).group(1)
        for path in ("Dockerfile", ".dockerignore", "requirements.lock", "apps/dining/requirements.txt",
                     "web/package-lock.json", "docker-entrypoint.sh"):
            assert re.search(pattern, path), path
        assert not re.search(pattern, "server/main.py")

    def test_an_embedder_change_builds_the_embedder(self):
        ci = self._read(".github", "workflows", "ci.yml")
        pattern = re.search(r"- app: embedder\n.*?inputs: '([^']+)'", ci, re.S).group(1)
        assert re.search(pattern, "embedder/Dockerfile") and not re.search(pattern, "Dockerfile")

    def test_ci_checks_the_size_budgets(self):
        assert "npm run size" in self._read(".github", "workflows", "ci.yml")

    def test_every_action_is_pinned_by_commit(self):
        """A tag can be moved to other code; a commit can't. The tag stays beside it, for Dependabot."""
        folder = os.path.join(REPO, ".github", "workflows")
        loose = [line.strip() for name in sorted(os.listdir(folder))
                 for line in self._read(".github", "workflows", name).splitlines()
                 if re.search(r"\buses:", line) and not re.search(r"uses: \S+@[0-9a-f]{40}  # v\d", line)]
        assert loose == []


class TestTheImageAlone:
    """What a plain `docker run` gets, which is how CI boots the image."""

    def test_every_data_path_compose_sets_has_a_default(self):
        """MIRROR_DB_PATH had none, so the change feed opened a file the app's user cannot create and
        never said hello, while /healthz answered 200 (review Dec 24)."""
        def read(name):
            return open(os.path.join(REPO, name), encoding="utf-8").read()

        compose = dict(re.findall(r'^\s+([A-Z_]+):\s*"?(/data/[^\s"]+)"?\s*$', read("docker-compose.yml"), re.M))
        image = dict(re.findall(r"([A-Z_]+)=(/data/\S+)", read("Dockerfile")))
        assert "MIRROR_DB_PATH" in compose
        assert {k: v for k, v in compose.items() if image.get(k) != v} == {}

    def test_the_tests_stay_out_of_it(self):
        ignored = open(os.path.join(REPO, ".dockerignore"), encoding="utf-8").read().splitlines()
        assert "**/tests/" in ignored and "**/pytests/" in ignored


class TestDockerfileInputsExist:
    """Every path the image copies is still in the repository.

    There is no Docker daemon in the test environment, so the build itself
    cannot run here. This asserts the next best thing: that the build's inputs
    exist. A deletion that removes something the Dockerfile copies fails here
    rather than at the next rebuild on the server, which is the only other
    place it would surface.

    Written while retiring the per-app deployments — apps/kitchen/server/ was
    on the list of things to delete, and the Dockerfile copies its migrations
    directory. Without this the mistake would have shipped and only appeared
    on a database fresh enough to need migrating.
    """

    def _copy_sources(self):
        return copy_sources()

    def test_every_copy_source_is_present(self):
        import glob
        root, sources = self._copy_sources()
        assert sources, "no COPY sources parsed — did the Dockerfile change shape?"
        missing = []
        for source in sources:
            # Docker resolves globs like web/package*.json against the context.
            if glob.glob(str(root / source)):
                continue
            missing.append(source)
        assert not missing, (
            "the Dockerfile copies these but they are not in the repo: %s" % missing)

    def test_every_module_the_app_imports_is_copied(self):
        """The other direction, and the one that catches an *addition*.

        The test above proves nothing the Dockerfile copies has been deleted.
        This proves nothing the app needs has been left out — which is the more
        likely mistake, and a much quieter one: the build succeeds, the image
        is missing a file, and the container dies on import at 3am rather than
        in CI.

        city is the exposed case. Every other section is copied as a directory
        (`COPY apps/dining/app/ ...`), so a new module there ships for free.
        city is copied by *explicit filename* — three of them — because it has
        only ever had three, so a fourth would silently not be in the image.
        """
        import pathlib as _pathlib
        import sys as _sys

        root, sources = self._copy_sources()
        # Directories copy everything beneath them; files copy themselves.
        copied_dirs = [s.rstrip("/") for s in sources if s.endswith("/")]
        copied_files = {s for s in sources if not s.endswith("/")}

        def is_copied(relative: str) -> bool:
            if relative in copied_files:
                return True
            return any(relative == d or relative.startswith(d + "/") for d in copied_dirs)

        import main  # noqa: F401  — importing it is what populates sys.modules

        missing = []
        for module in list(_sys.modules.values()):
            path = getattr(module, "__file__", None)
            if not path:
                continue
            resolved = _pathlib.Path(path).resolve()
            try:
                relative = resolved.relative_to(root).as_posix()
            except ValueError:
                continue                      # outside the repo: a dependency
            # The virtualenvs live *inside* the repo, so site-packages resolve
            # as repo-relative paths. They are dependencies, installed from
            # requirements.txt in the image, not source to copy.
            # `startswith`, not equality: kitchen's virtualenv is `.venv-py`,
            # which an exact match lets through — so a dependency loaded from
            # it would be reported as a repo module the image forgot to copy.
            # Invisible while the suite runs under the root `.venv`, and a
            # confusing failure the first time it does not.
            if any(part.startswith(".venv") for part in relative.split("/")):
                continue
            if "node_modules" in relative.split("/"):
                continue
            # Tests and tooling are deliberately not in the image. The repo-root conftest.py is
            # pytest's (the network guard, Nov 20), loaded by pytest, never by the app.
            if relative.startswith(("tests/", "scripts/")) or "/tests/" in relative or relative == "conftest.py":
                continue
            if "/pytests/" in relative or relative.startswith("pytests/"):
                continue
            if not is_copied(relative):
                missing.append(relative)

        assert missing == [], (
            "the app imports these and the Dockerfile does not copy them — the "
            "image would build and then die on import:\n  " + "\n  ".join(sorted(missing)))


    def test_every_module_the_shipped_code_imports_anywhere_is_copied(self):
        """The test above reads `sys.modules` after `import main`, so it sees only what has been
        imported by then. An import inside a function runs later: apps/trip/airports.py (Nov 15) is
        imported only inside flights.py and bookings.py functions, was left out of the trip COPY list,
        and the test above caught it only when some earlier test module had happened to import it
        (shuffled order, Nov 19). The image ran without it. This reads every import statement in
        every copied file, at any depth, so the answer doesn't depend on what ran first."""
        import ast

        root, sources = self._copy_sources()
        copied_dirs = [s.rstrip("/") for s in sources if s.endswith("/")]
        copied_files = {s for s in sources if not s.endswith("/")}

        def is_copied(relative):
            return relative in copied_files or any(relative.startswith(d + "/") for d in copied_dirs)

        def shipped():
            for path in sorted(root.rglob("*.py")):
                relative = path.relative_to(root).as_posix()
                parts = relative.split("/")
                if any(part.startswith(".venv") or part in ("node_modules", "tests", "pytests") for part in parts):
                    continue
                if is_copied(relative):
                    yield relative, path

        def repo_file(dotted):
            """The repo file a dotted module name is, from the repo root (as the image's /app runs)."""
            base = root.joinpath(*dotted.split("."))
            for candidate in (base.with_suffix(".py"), base / "__init__.py"):
                if candidate.is_file():
                    return candidate.relative_to(root).as_posix()
            return None

        missing = set()
        for relative, path in shipped():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    # `from apps.trip import airports` names a module as often as an attribute.
                    names = [node.module] + ["%s.%s" % (node.module, a.name) for a in node.names]
                for name in names:
                    found = repo_file(name)
                    if found and not is_copied(found):
                        missing.add("%s (imported by %s)" % (found, relative))

        assert not missing, (
            "shipped code imports these and the Dockerfile does not copy them; the image builds and "
            "the first call that reaches the import raises ModuleNotFoundError:\n  " + "\n  ".join(sorted(missing)))

    def test_the_kitchen_migrations_directory_is_among_them(self):
        # Named explicitly because it is the one that looks deletable: it sits
        # under a path whose name refers to the retired Express server, and
        # nothing else in the repo hints that Python reads it at startup.
        root, sources = self._copy_sources()
        migrations = [s for s in sources if "migrations" in s]
        assert migrations, "no migrations directory is copied into the image"
        for source in migrations:
            files = sorted(p.name for p in (root / source).glob("*.sql"))
            assert files, "%s contains no .sql files" % source


# ── No reachable URL is a crash ──────────────────────────────────────────────


class TestWhatABrowserIsAllowedToKeep:
    """The shell must not be cached; the hashed assets should be, forever.

    Vite content-hashes every asset, so `index-BrVHG5IC.js` is immutable by
    construction — the name changes when the bytes do. The shell is the
    opposite: it carries no hash because it *is* the file that names the hashed
    bundle, and it was served with an ETag and no `Cache-Control` at all.

    A browser given no directive invents a freshness lifetime. So after a pull
    and a rebuild it can keep serving yesterday's index.html, pointing at
    yesterday's bundle — and the whole deploy looks like it did not arrive,
    which is the class of failure this repo has been bitten by three times
    already in other forms.

    This is not hypothetical: it happened during testing. The file on disk had
    the new code, the server was serving it, and the page did not have it.
    """

    def test_the_shell_is_revalidated_every_time(self, client):
        assert client.get("/").headers["cache-control"] == "no-cache"

    def test_a_client_route_falls_back_to_the_same_headers(self, client):
        """`/today`, `/dining` and the rest are the shell under another name.
        One of them cached is the same failure."""
        for route in ("/today", "/dining", "/kitchen", "/city"):
            assert client.get(route).headers["cache-control"] == "no-cache", route

    def test_a_hashed_asset_is_kept_for_a_year(self, client):
        import glob

        import main

        assets = glob.glob(os.path.join(main.STATIC_DIR, "assets", "index-*.js"))
        assert assets, "no built script in {}".format(main.STATIC_DIR)
        name = os.path.basename(assets[0])
        headers = client.get("/assets/" + name).headers
        assert "immutable" in headers["cache-control"]
        assert "max-age=31536000" in headers["cache-control"]

    def test_no_cache_still_means_stored_and_revalidated(self, client):
        """`no-cache` is not `no-store`. The ETag has to survive, or every load
        re-downloads the shell instead of getting a cheap 304."""
        response = client.get("/")
        assert "etag" in response.headers
        assert "no-store" not in response.headers["cache-control"]


class TestNoRouteIsUnreachable:
    """A literal path segment declared after the parameter that swallows it.

    career has this guard over its own router, because that is where the bug
    was found: `PUT /talks/order` was declared after `PUT /talks/{talk_id}`,
    so every reorder arrived as a request to update a talk called "order" and
    came back 422. Nothing was checking the other three sections, or the
    shell's own routes, and the merged app has 169 of them.

    Over the assembled app rather than a router at a time, because mounting is
    what fixes the final order — a router can be internally consistent and
    still be mounted under a prefix that shadows it.
    """

    def _table(self):
        import main

        rows = []
        for path, route in _flat_routes(main.app):
            if not path:
                continue
            methods = set(getattr(route, "methods", None) or [])
            if not methods:
                continue
            rows.append((path, methods, getattr(route, "endpoint", None)))
        return rows

    def test_every_literal_segment_is_declared_before_its_parameter(self):
        rows = self._table()
        assert len(rows) > 100, "found almost no routes — did the app fail to mount?"

        seen = []
        problems = []
        for path, methods, endpoint in rows:
            parts = path.strip("/").split("/")
            for earlier_parts, earlier_methods, earlier_path, earlier_endpoint in seen:
                if len(earlier_parts) != len(parts) or not (earlier_methods & methods):
                    continue
                if not all(a == b or (a.startswith("{") and not b.startswith("{"))
                           for a, b in zip(earlier_parts, parts)):
                    continue
                # kitchen registers six handlers under both `/thing` and
                # `/thing/` on purpose, for slash tolerance. Same function, so
                # whichever matches first does the same work — that is an alias,
                # not a shadowed route.
                if earlier_endpoint is endpoint:
                    continue
                problems.append("{} {} is unreachable — {} is declared first".format(
                    sorted(methods), path, earlier_path))
            seen.append((parts, methods, path, endpoint))

        assert not problems, "\n".join(problems)

    def test_the_guard_notices_a_shadowed_route(self):
        """Proves the check above can fail, on a table built to be wrong.

        Written because the real table passes, and a guard that has only ever
        been seen passing is indistinguishable from one that cannot fail.
        """
        table = [("/api/x/{id}", {"PUT"}, object()), ("/api/x/order", {"PUT"}, object())]
        seen, problems = [], []
        for path, methods, endpoint in table:
            parts = path.strip("/").split("/")
            for ep, em, _epath, eend in seen:
                if len(ep) != len(parts) or not (em & methods):
                    continue
                if all(a == b or (a.startswith("{") and not b.startswith("{"))
                       for a, b in zip(ep, parts)) and eend is not endpoint:
                    problems.append(path)
            seen.append((parts, methods, path, endpoint))
        assert problems == ["/api/x/order"]


class TestNoGetRouteIs500:
    """Walk every GET route with plain and hostile query values.

    Not a security fuzzer. It answers one question: can a URL the client
    actually builds turn into an unhandled exception? Two did, and both had the
    same shape — a value that *parsed* cleanly, was never range-checked, and
    raised several lines later inside a constructor:

      * `GET /api/dining/planned-nights/export.ics?start_time=25:99` — parsed to
        (25, 99), reached `datetime(...)`, `hour must be in 0..23`.
      * `GET /api/dining/calendar/months?start=2026-13-45` — split and parsed to
        (2026, 13), reached `date(year, month, 1)` *outside* the try that was
        meant to catch exactly this, `month must be in 1..12`.

    Both routes had a try/except around the parse. Neither looked at the range.
    """

    # Values chosen to break a parser one step past `int()`: an impossible date,
    # an impossible clock, a number too big for a column, a traversal, a null
    # byte, and a float literal that overflows.
    HOSTILE = ["", "0", "-1", "999999999999", "25:99", "banana",
               "../../etc/passwd", "2026-13-45", "0000-01", "null", "1e999"]

    # `/api/city/events` is POST, so it is not reached here — which is the point
    # of keeping this to GET. A route that fans out to twenty live sources has
    # no business being probed by a test suite, and a probe that did it once
    # took a subreddit into rate limiting.
    def _get_routes(self, client):
        import main

        out = []
        for path, route in _flat_routes(main.app):
            if "GET" not in (getattr(route, "methods", set()) or set()):
                continue
            if not path or "{" in path or not path.startswith("/api/"):
                continue
            # A stream answers forever by design; tested on its own in
            # server/tests/test_events_api.py.
            if path == "/api/events":
                continue
            names = [q.name for q in route.dependant.query_params] if getattr(
                route, "dependant", None) else []
            out.append((path, names))
        return out

    def test_every_get_route_answers_without_query_parameters(self, client):
        bad = []
        for path, _names in self._get_routes(client):
            code = client.get(path).status_code
            if code >= 500:
                bad.append("%s -> %s" % (path, code))
        assert bad == []

    def test_no_query_value_however_absurd_produces_a_500(self, client):
        bad = []
        for path, names in self._get_routes(client):
            for name in names:
                for value in self.HOSTILE:
                    code = client.get(path, params={name: value}).status_code
                    if code >= 500:
                        bad.append("%s?%s=%r -> %s" % (path, name, value, code))
        assert bad == [], (
            "a 5xx here is an unhandled exception, not a refusal — validate the "
            "range, not just the parse:\n  " + "\n  ".join(bad))

    # Routes excluded from the write sweep, each for a stated reason.
    #
    # `/api/city/events` fans out to twelve live sources: a probe ran it once
    # and took a subreddit into rate limiting. The rest answer a deliberate 5xx
    # when no provider is configured, which is the correct answer to "the
    # upstream this needs is not set up" and not a crash.
    # Routes that reach an upstream. They answer a deliberate 5xx when no
    # provider is configured — which the assertion already tolerates — so
    # probing them proves nothing and costs thirty seconds of provider
    # failover per run. A test slow enough to be skipped is a test that stops
    # running.
    WRITE_SKIP = {
        "/api/city/events",
        "/api/kitchen/generate/ideas",
        "/api/kitchen/generate/components",
        "/api/kitchen/generate/validate",
        "/api/kitchen/recipes/{recipe_id}/audit",
        "/api/kitchen/recipes/{recipe_id}/improve",
        "/api/dining/discoveries/run",
        "/api/dining/discoveries/{discovery_id}/research",
        "/api/dining/restaurants/{restaurant_id}/research",
    }
    DELIBERATE_5XX = {502, 503}

    def _write_routes(self):
        import main

        out = []
        for path, route in _flat_routes(main.app):
            methods = getattr(route, "methods", set()) or set()
            if not path or path in self.WRITE_SKIP or not path.startswith("/api/"):
                continue
            for method in sorted(methods & {"POST", "PUT", "PATCH"}):
                out.append((method, path))
        return out

    def test_no_write_route_crashes_on_an_empty_or_malformed_body(self, client):
        """The GET walk above found two 500s this morning. This one found a
        third: `POST /api/kitchen/recipes` with only a title reached SQLite and
        came back as an IntegrityError, because `category` and `status` are NOT
        NULL and nothing validated them. It survived because the client's form
        always fills both, so nothing in normal use ever sent one without.
        """
        import re

        bodies = [{}, {"x": None}, {"date": "2026-13-45"}, {"title": "x" * 5000}]
        bad = []
        for method, path in self._write_routes():
            url = re.sub(r"\{[^}]+\}", "1", path)
            for body in bodies:
                code = client.request(method, url, json=body).status_code
                if code >= 500 and code not in self.DELIBERATE_5XX:
                    bad.append("%s %s json=%.40s -> %s" % (method, url, body, code))
        assert bad == [], (
            "a 5xx here is an unhandled exception, not a refusal — validate "
            "before the database does:\n  " + "\n  ".join(bad))

    def test_the_probe_actually_reaches_the_routes_that_broke(self, client):
        """A guard that silently stops covering the thing it was written for is
        worse than none. Both routes must still be in the walk."""
        paths = {p for p, _ in self._get_routes(client)}
        assert "/api/dining/planned-nights/export.ics" in paths
        assert "/api/dining/calendar/months" in paths


# ── One date, across all three ───────────────────────────────────────────────


class TestOneDay:
    """`GET /api/day/{date}` is the only endpoint here no section could have.

    All three already turn on a date — dining plans a night out, kitchen plans a
    night in, city knows what you said you wanted to go to — and none of them
    could see the others. Eating out on Thursday and having planned a braise for
    Thursday were two facts in two databases with nothing between them.

    Wired in this file for the same reason the city -> dining seeding is:
    neither app may import the other, and this is the only place that holds all
    three.
    """

    def test_it_answers_for_an_empty_day(self, client):
        body = client.get("/api/day/2031-09-15").json()
        assert body["date"] == "2031-09-15"
        assert set(body) >= {"date", "dining", "kitchen", "city"}

    def test_menu_route_reads_a_photo_and_refuses_a_non_photo(self, client, monkeypatch):
        """Trip's menu reader (phase 4.10): multipart in, rows out, nothing kept."""
        from core import llm

        monkeypatch.setenv("GEMINI_API_KEY", "g")
        monkeypatch.setattr(llm, "call_gemini_vision",
                            lambda prompt, image, mime, max_tokens, config, feature="vision": ("gemini-3.8-flash", [
                                {"original": "Tlayuda", "english": "Large crisp tortilla, Oaxacan", "price": 140}], False))
        ok = client.post("/api/trip/menu", files={"photo": ("menu.jpg", b"\xff\xd8\xffjpeg", "image/jpeg")})
        assert ok.status_code == 200, ok.text
        assert ok.json()["items"][0]["price"] == 140.0
        bad = client.post("/api/trip/menu", files={"photo": ("menu.pdf", b"%PDF-1.4", "application/pdf")})
        assert bad.status_code == 400 and "photo" in bad.json()["detail"]

    def test_push_routes(self, client, monkeypatch):
        """Status, a subscription kept and taken back, a test with no phone —
        all without a push service: nothing here opens a socket."""
        from core import push

        monkeypatch.setenv("PUSH_CONTACT", "mailto:me@example.com")
        status = client.get("/api/push/status").json()
        assert status["configured"] is True and status["public_key"]
        # Only the public half of the VAPID pair ever leaves (X4).
        assert "PRIVATE" not in client.get("/api/push/status").text
        assert client.post("/api/push/subscribe", json={"subscription": {"endpoint": "nope"}}).status_code == 400
        sub = {"endpoint": "https://web.push.apple.com/abc", "keys": {"p256dh": "p", "auth": "a"}}
        assert client.post("/api/push/subscribe", json={"subscription": sub, "label": "iPhone"}).json()["subscriptions"] == 1
        assert client.get("/api/push/status").json()["phones"][0]["label"] == "iPhone"
        monkeypatch.setattr(push, "_push", lambda *a, **k: "ok")
        assert client.post("/api/push/test", json={}).json()["sent"] == 1
        # Preferences (phase 2.8): read, changed, refused when wrong, unknown phone 404.
        assert client.post("/api/push/prefs", json={"endpoint": sub["endpoint"]}).json()["prefs"]["trip"] == "on"
        changed = client.post("/api/push/prefs", json={"endpoint": sub["endpoint"], "prefs": {"trip": "off"}})
        assert changed.json()["prefs"]["trip"] == "off"
        assert client.post("/api/push/prefs", json={"endpoint": sub["endpoint"], "prefs": {"trip": "maybe"}}).status_code == 400
        assert client.post("/api/push/prefs", json={"endpoint": "https://web.push.apple.com/x"}).status_code == 404
        assert client.post("/api/push/prefs", json={}).status_code == 400
        assert client.post("/api/push/unsubscribe", json={"endpoint": sub["endpoint"]}).json() == {"removed": 1, "subscriptions": 0}
        assert "skipped" in client.post("/api/push/test", json={}).json()

    def test_push_refuses_a_subscription_when_unconfigured(self, client, monkeypatch):
        monkeypatch.delenv("PUSH_CONTACT", raising=False)
        monkeypatch.delenv("CF_ACCESS_ALLOWED_EMAILS", raising=False)
        sub = {"endpoint": "https://web.push.apple.com/abc", "keys": {"p256dh": "p", "auth": "a"}}
        assert client.post("/api/push/subscribe", json={"subscription": sub}).status_code == 503

    def test_the_trip_is_asked_too(self, client):
        """A travel day belongs to the day. Nothing synced here, so the trip's
        answer is an empty list of stops — present, like kitchen's and city's,
        so a caller never has to guess whether the key exists."""
        body = client.get("/api/day/2031-09-15").json()
        assert body["trip"] == {"stops": []}

    def test_every_section_is_present_even_with_nothing_in_it(self, client):
        """A missing key and an empty one read the same to a caller that uses
        `?.` and completely differently to one that does not."""
        body = client.get("/api/day/2031-09-15").json()
        assert body["kitchen"] == {"meals": []}
        assert body["city"] == {"saved": [], "announced": []}
        assert body["dining"]["planned"] is None

    def test_a_planned_meal_shows_up(self, client):
        recipe = client.post("/api/kitchen/recipes", json={
            "title": "Braised Short Ribs", "cat": "Dinner", "status": "In rotation",
            "cuisine": "Other", "ingredients": "short ribs", "instructions": "x",
        }).json()
        client.post("/api/kitchen/planned",
                    json={"date": "2031-09-16", "recipeId": recipe["id"]})

        body = client.get("/api/day/2031-09-16").json()
        assert [m["title"] for m in body["kitchen"]["meals"]] == ["Braised Short Ribs"]

    def test_a_saved_event_shows_up(self, client):
        client.post("/api/city/saved", json={
            "title": "Sammy Virji", "_event_date": "2031-09-17",
            "venue": "Elsewhere", "time": "8:00 PM", "source": "Dice.fm",
        })
        body = client.get("/api/day/2031-09-17").json()
        assert [e["title"] for e in body["city"]["saved"]] == ["Sammy Virji"]

    def test_a_followed_artist_s_news_shows_up_in_the_day_and_the_brief(self, client):
        """NYC Today's follows (apps/city/follows.py): news found that morning
        is in that day's city block and its sentence."""
        from datetime import date as date_type

        import city as city_app
        import follows as followlib

        made = client.post("/api/city/follows", json={"kind": "artist", "name": "Caribou"}).json()["follow"]
        conn = city_app._follows_conn()
        try:
            # Its baseline is per date (2026-11-15): the date was seen before.
            followlib.note_asked(conn, [made["id"]], ["2031-10-01"])
            followlib.record(conn, [(made, {"title": "Caribou: Honey Tour", "venue": "Brooklyn Steel",
                                            "_event_date": "2031-10-01"})], date_type(2031, 9, 20))
        finally:
            conn.close()
        day = client.get("/api/day/2031-09-20").json()
        assert [a["said"] for a in day["city"]["announced"]] == ["New: Caribou announced at Brooklyn Steel, Oct 1"]
        assert "New: Caribou announced at Brooklyn Steel, Oct 1" in client.get(
            "/api/brief", params={"today": "2031-09-20"}).json()["sentence"]
        assert client.get("/api/day/2031-09-23").json()["city"]["announced"] == []
        client.delete("/api/city/follows/{}".format(made["id"]))

    def test_a_planned_night_shows_up(self, client):
        """`custom_name` rather than a restaurant id: this fixture runs with
        seeding off, so there are no restaurants to point at — and the custom
        name is the branch with a fallback in it, which is the one worth
        covering."""
        r = client.post("/api/dining/planned-nights", json={
            "date": "2031-09-18", "custom_name": "Somewhere new",
        })
        assert r.status_code in (200, 201), r.text
        body = client.get("/api/day/2031-09-18").json()
        assert body["dining"]["planned"]["name"] == "Somewhere new"

    def test_all_three_on_the_same_date(self, client):
        """The whole point. Three facts that lived in three databases."""
        recipe = client.post("/api/kitchen/recipes", json={
            "title": "Cacio e Pepe", "cat": "Dinner", "status": "In rotation",
            "cuisine": "Italian", "ingredients": "pasta", "instructions": "x",
        }).json()
        client.post("/api/kitchen/planned",
                    json={"date": "2031-09-19", "recipeId": recipe["id"]})
        client.post("/api/city/saved", json={
            "title": "Loft Show", "_event_date": "2031-09-19", "venue": "Elsewhere",
        })
        client.post("/api/dining/planned-nights", json={
            "date": "2031-09-19", "custom_name": "Torrisi",
        })

        body = client.get("/api/day/2031-09-19").json()
        assert body["kitchen"]["meals"]
        assert body["city"]["saved"]
        assert body["dining"]["planned"]

    def test_a_bad_date_is_a_400_not_a_500(self, client):
        """"2031-13-45" is the value that matters: it matches a four-two-two
        shape and is not a day, and that exact string has caused three separate
        faults in this repo.

        A traversal is deliberately not in this list — `/api/day/../../etc`
        never reaches the handler, because the client and every real proxy
        normalize the path first. Asserting on it would be testing urllib.
        """
        for bad in ["2031-13-45", "tomorrow", "2031-9-1", "0000-01-01", ""]:
            assert client.get("/api/day/" + bad).status_code in (400, 404), bad

    def test_one_broken_section_does_not_take_the_day_with_it(self, client, monkeypatch):
        """A broken recipe box must not be able to hide a reservation."""
        import kitchen.repo as kitchen_repo

        def boom(*a, **k):
            raise RuntimeError("the recipe box fell over")

        monkeypatch.setattr(kitchen_repo, "list_planned", boom)
        body = client.get("/api/day/2031-09-20").json()
        assert body["kitchen"] is None
        assert body["errors"]["kitchen"].startswith("RuntimeError")
        # The other two still answered.
        assert body["dining"] is not None
        assert body["city"] is not None

    def test_the_brief_says_which_section_could_not_be_read(self, client, monkeypatch):
        """Rather than a quiet day that isn't one."""
        import kitchen.repo as kitchen_repo

        monkeypatch.setattr(kitchen_repo, "list_planned", lambda *a, **k: 1 / 0)
        brief = client.get("/api/day/2031-09-20?brief=true").json()["brief"]
        assert brief["unread"] == ["Recipe Box"] and "Recipe Box couldn't be read" in brief["sentence"]

    def test_a_healthy_day_reports_no_errors(self, client):
        assert "errors" not in client.get("/api/day/2031-09-21").json()


class TestTheScriptsAreRunnable:
    """Every shell script parses, and the two you run on the server say so.

    These are the only code in the repo with no test coverage of any kind, and
    they are also the code you run *on the box, by hand, when something is
    already wrong*. A stray quote in `verify-deploy.sh` is discovered at the
    least convenient moment there is.

    `bash -n` parses without executing — it cannot tell you the logic is right,
    but it catches the class of mistake actually made while editing these:
    an unbalanced quote, a missing `fi`, a heredoc that never closes. Both
    scripts were edited today.
    """

    def _scripts(self):
        import pathlib

        root = pathlib.Path(__file__).resolve().parents[2]
        found = sorted((root / "scripts").glob("*.sh"))
        assert found, "no scripts found — did the directory move?"
        return found

    def test_show_env_redacts_every_credential_it_is_handed(self):
        """It is the script whose whole job is being safe to paste.

        `CLOUDFLARE_ACCOUNT_ID` was printed in full in a real paste. It is not a
        key, which is why it slipped through — but it is half of a credential
        pair and travels in the request URL, and the person running the script had
        asked for the keys to be hidden. Widening the pattern is cheap; the thing
        that needed adding was a test, because nothing here had one.
        """
        import pathlib
        import subprocess
        import tempfile

        root = pathlib.Path(__file__).resolve().parents[2]

        redact = {
            "CLOUDFLARE_ACCOUNT_ID": "a1b2c3d40123456789abcdef01234567",
            "CLOUDFLARE_AI_API_TOKEN": "tok-" + "A" * 28,
            "GOOGLE_CLIENT_ID": "1234-abc.apps.googleusercontent.com",
            "GOOGLE_CLIENT_SECRET": "GOCSPX-" + "B" * 16,
            "NVIDIA_API_KEY": "nvapi-" + "C" * 44,
            "ANTHROPIC_API_KEY": "sk-ant-" + "D" * 32,
            "CF_ACCESS_AUD": "e" * 64,
            "CF_ACCESS_ALLOWED_EMAILS": "someone@example.invalid",
            "NOTIFY_TOKEN": "F" * 20,
            # URLs and names that are credentials too (review Nov 15, F11).
            "NOTIFY_URL": "https://ntfy.sh/private-topic-" + "G" * 12,
            "HEALTHCHECKS_PING_BASE": "https://hc-ping.com/" + "H" * 22,
            "HEALTHCHECKS_URL_BACKUP": "https://hc-ping.com/" + "I" * 22 + "/backup",
            "R2_ENDPOINT": "https://" + "j" * 32 + ".r2.cloudflarestorage.com",
            "PUSH_CONTACT": "mailto:owner@example.invalid",
            "ATTRIBUTION_NOTION_USERS": "k" * 32 + "=me",
        }
        # Readable on purpose. A model id, a limit and a hostname are not
        # credentials, and redacting them costs the follow-up question the
        # redaction was meant to save — the redirect URI especially, since
        # comparing it to what Google has registered *is* the diagnosis for
        # redirect_uri_mismatch.
        keep = {
            "NVIDIA_MODEL": "moonshotai/kimi-k3",
            "SKINT_MAX_TOKENS": "8000",
            "LOCAL_BLOGS_MAX_TOKENS": "4000",
            "TRUSTED_NETWORKS": "100.64.0.0/10",
            "TRUST_LOOPBACK": "true",
            "CF_TEAM_DOMAIN": "someteam",
            "OAUTH_REDIRECT_URI": "https://example.invalid/auth/google/callback",
            "WEB_SEARCH_SEARXNG_URL": "http://searxng:8080",
            "ENABLED_BOROUGHS": "brooklyn,manhattan",
            "WEEKLY_SHOPPING_LIST_HOUR": "9",
        }

        # **Some lines are deliberately indented.** The redaction pattern was
        # anchored at `^[A-Za-z_]`, so ` NVIDIA_API_KEY=nvapi-…` matched no rule
        # and fell through to a catch-all that printed the line — the key in full.
        # A leading space is not exotic: uncommenting in nano leaves `# FOO=bar`
        # as ` FOO=bar`, and compose tolerates it, so nothing else complains. The
        # first version of this test wrote every name flush-left and could not
        # have caught it.
        indent = {0: "", 1: " ", 2: "\t", 3: "  "}
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as handle:
            for index, (name, value) in enumerate(
                    list(redact.items()) + list(keep.items())):
                handle.write("%s%s=%s\n" % (indent[index % 4], name, value))
            handle.write("a line that is neither a comment nor an assignment\n")
            path = handle.name

        result = subprocess.run(
            ["bash", str(root / "scripts" / "show-env.sh"), path],
            capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stderr
        out = result.stdout

        leaked = [name for name, value in redact.items() if value in out]
        assert leaked == [], "show-env.sh printed these in full: %s" % leaked
        for name in redact:
            assert "%s=<set," % name in out, "%s was not redacted at all" % name

        hidden = [name for name, value in keep.items()
                  if "%s=%s" % (name, value) not in out]
        assert hidden == [], (
            "these are not credentials and must stay readable: %s" % hidden)

        # A line it cannot parse might hold anything, and printing it was the
        # mechanism of the leak above.
        assert "a line that is neither a comment nor an assignment" not in out
        assert "withheld" in out

    @staticmethod
    def _shipped_pathspec(root):
        """The `SHIPPED` array out of `verify-deploy.sh`, as git pathspecs.

        Read from the script rather than restated here. The previous version of
        this test hardcoded its own copy of the pathspec, so it went on passing
        while the real one was wrong — it was asserting agreement with itself.
        """
        import shlex
        text = (root / "scripts" / "verify-deploy.sh").read_text(encoding="utf-8")
        body = re.search(r"SHIPPED=\((.*?)\)\s*$", text, re.S | re.M)
        assert body, "verify-deploy.sh has no SHIPPED array"
        # Drop comment lines, then let the shell lexer handle the quoting.
        cleaned = "\n".join(line for line in body.group(1).splitlines()
                             if not line.strip().startswith("#"))
        return shlex.split(cleaned)

    def test_the_freshness_check_ignores_files_that_do_not_ship(self):
        """`verify-deploy.sh` compares the image's build time against the last
        commit touching shipped code — and once matched `'*.py'`, which is every
        Python file in the repo.

        A commit containing only `scripts/show-env.sh`,
        `scripts/verify-deploy.sh` and `server/tests/test_merged.py` therefore
        reported `FAIL image predates code — rebuild`, under the heading
        "Something did not arrive". None of those three files has ever been in
        the image.
        """
        root = pathlib.Path(__file__).resolve().parents[2]
        if not (root / ".git").exists():
            pytest.skip("not a git checkout")

        covered = self._git_ls(root, self._shipped_pathspec(root))
        leaked = [p for p in covered
                  if p.startswith("scripts/")
                  or re.search(r"(^|/)(tests|pytests)/", p)
                  or re.search(r"\.test\.(js|jsx)$", p)]
        assert leaked == [], (
            "the freshness check counts these as shipping code: %s" % leaked[:8])

    def test_the_freshness_check_sees_everything_the_image_ships(self):
        """The other direction, and the one that was broken.

        `SHIPPED` was `'*.py' Dockerfile requirements.txt` — so the *frontend*,
        which is compiled into `web/dist` inside the image, was not covered at
        all. A pull carrying only frontend work, deployed with `up -d` and no
        `--build`, served the old bundle while this script reported `ok`. Nine
        consecutive commits of shipped code were invisible to it.

        That is precisely the "changes that look applied and are not" class the
        script exists to close, with a hole shaped like the majority of commits.
        Two more: `apps/kitchen/lib/` ships as JavaScript and was uncovered, and
        `*/scripts/*` was *excluded* while the Dockerfile ships
        `apps/dining/scripts/`.

        So the list is checked against the Dockerfile rather than maintained by
        hand, because a hand-kept list of what ships is how it went stale.
        """
        import glob as _glob
        root, sources = copy_sources()
        if not (root / ".git").exists():
            pytest.skip("not a git checkout")

        covered = set(self._git_ls(root, self._shipped_pathspec(root)))
        uncovered = {}
        for source in sources:
            # Docker resolves globs against the build context.
            for match in _glob.glob(str(root / source)) or []:
                rel = pathlib.Path(match).relative_to(root).as_posix()
                for path in self._git_ls(root, [rel]):
                    if path in covered:
                        continue
                    # Tests inside a copied tree do not change the built output.
                    if re.search(r"(^|/)(tests|pytests)/", path): continue
                    if re.search(r"\.test\.(js|jsx)$", path): continue
                    if path.startswith("web/scripts/"): continue
                    uncovered.setdefault(source, []).append(path)

        assert uncovered == {}, (
            "the Dockerfile ships these but the freshness check cannot see "
            "them, so a change to one would not ask for a rebuild: %s"
            % {k: v[:4] for k, v in uncovered.items()})

    @staticmethod
    def _git_ls(root, pathspec):
        import subprocess
        out = subprocess.run(
            ["git", "ls-files", "--"] + list(pathspec),
            cwd=str(root), capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stderr
        return [line for line in out.stdout.splitlines() if line]

    def test_the_frontend_check_reads_the_whole_shell(self):
        """It read `get / | head -c 400` and grepped that for the mount point.

        `web/index.html` gained a manifest link, icons, a theme color and a
        service-worker registration, which moved the mount point to byte 1424 —
        past the window. A healthy deployment reported

            FAIL  / answered but does not look like the app
                  STATIC_DIR may be wrong, or web/dist was not built into the image

        while the three SPA-fallback checks below it, which only read the status
        code, all passed.

        The fix also made the check stronger than it was. Two markers now: the
        mount point says *a* shell is served, `/assets/` says it is the **built**
        one. The source `index.html` loads `/src/main.jsx`, so a missing
        `web/dist` served a page that mounts nothing — the exact fault the old
        message named and could not detect.
        """
        import pathlib
        import re

        root = pathlib.Path(__file__).resolve().parents[2]
        script = (root / "scripts" / "check-merged.sh").read_text(encoding="utf-8")

        fetch = re.search(r'^shell="\$\(get /.*$', script, re.M)
        assert fetch, "the shell fetch moved - find it before trusting this test"
        assert "head -c" not in fetch.group(0), (
            "the shell fetch is truncated again: %s" % fetch.group(0))

        for marker in ('id="root"', "/assets/"):
            assert marker in script, "the check no longer looks for %s" % marker

        # The measurement that made truncation wrong, kept as a number so it
        # cannot quietly become untrue again.
        source = (root / "web" / "index.html").read_text(encoding="utf-8")
        offset = source.find('id="root"')
        assert offset > 400, (
            "the mount point is at byte %d, back inside the old 400-byte window - "
            "that bug would no longer reproduce, so this test proves less than it "
            "claims" % offset)

        # And the two markers really do discriminate: the source shell must fail
        # the second one, or `/assets/` is not evidence of a build.
        assert "/src/main.jsx" in source
        assert "/assets/" not in source

    def test_the_shadow_verdict_handles_an_enforcing_gate(self):
        """All three branches were written for a gate in shadow mode.

        With enforcement on, `/api/access-shadow` returns only
        `{"shadow_mode": false, "note": ...}` — no counters. `observed` then
        defaulted to 0 and the script warned "no real traffic observed yet, open
        the app and click around all three sections, then re-run", which is
        advice that cannot work: there is no shadow comparison while the gate
        enforces, so the report stays empty however much traffic arrives.

        This runs the script's own report block, extracted verbatim, with the
        reporting helpers stubbed. That is how the first attempt at the fix was
        caught doing nothing: jq's alternative operator treats `false` as absent,
        so `.shadow_mode // empty` returned the empty string for precisely the
        case the new branch exists to catch, and the branch never fired.

        It exercises whichever extraction path the machine has — jq if installed,
        the sed fallback otherwise — and both must agree.
        """
        import pathlib
        import subprocess
        import tempfile

        root = pathlib.Path(__file__).resolve().parents[2]
        script = (root / "scripts" / "check-merged.sh").read_text(encoding="utf-8")
        start = script.index("# \u2500\u2500 The report ")
        end = script.index("# \u2500\u2500 Summary ")
        block = script[start:end]

        harness = (
            "PASS=0; WARN=0; FAIL=0\n"
            'say() { printf "%s|%s\\n" "$1" "$2"; }\n'
            'ok(){ say ok "$1"; }\n'
            'warn(){ say warn "$1"; }\n'
            'bad(){ say FAIL "$1"; }\n'
            "note(){ :; }\n"
            "head_(){ :; }\n"
        ) + block

        cases = [
            ('{"shadow_mode": false, "note": "the gate is enforcing"}',
             "ok", "not applicable"),
            ('{"shadow_mode": true, "observed": 0, "would_refuse": 0}',
             "warn", "no real traffic"),
            ('{"shadow_mode": true, "observed": 120, "would_refuse": 0}',
             "ok", "would_refuse is 0"),
            ('{"shadow_mode": true, "observed": 120, "would_refuse": 3}',
             "FAIL", "would_refuse is 3"),
        ]

        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as handle:
            handle.write(harness)
            path = handle.name

        for report, level, fragment in cases:
            result = subprocess.run(
                ["bash", path], cwd=str(root), capture_output=True, text=True,
                timeout=60, env={"SHADOW_BEFORE": report, "PATH": os.environ["PATH"]})
            verdicts = [line for line in result.stdout.splitlines() if "|" in line]
            assert verdicts, (report, result.stdout, result.stderr)
            got_level, got_text = verdicts[0].split("|", 1)
            assert got_level == level, (report, verdicts)
            assert fragment in got_text, (report, verdicts)

    def test_every_script_parses(self):
        import subprocess

        broken = []
        for script in self._scripts():
            result = subprocess.run(
                ["bash", "-n", str(script)], capture_output=True, text=True
            )
            if result.returncode != 0:
                broken.append("{}: {}".format(script.name, result.stderr.strip()))
        assert broken == [], "\n  ".join(broken)

    def test_every_script_says_how_to_run_it(self):
        """You reach for these months apart. A script whose first lines do not
        say what it does and how to invoke it is one you read end to end before
        daring to run."""
        thin = []
        for script in self._scripts():
            head = script.read_text(encoding="utf-8").split("\n")[:20]
            comments = [line for line in head if line.startswith("#")]
            if len("\n".join(comments)) < 80:
                thin.append(script.name)
        assert thin == [], "these have almost no header comment: {}".format(thin)

    def test_the_two_deployment_scripts_are_read_only_where_they_claim(self):
        """Both say so in their headers, and both are things you run when you
        are already unsure what state the box is in."""
        import pathlib

        root = pathlib.Path(__file__).resolve().parents[2]
        for name in ("verify-deploy.sh", "check-merged.sh"):
            text = (root / "scripts" / name).read_text(encoding="utf-8")
            # Comments only, stripped — both scripts *explain* `up -d` at
            # length, and matching prose would fail on the documentation rather
            # than on a command. Crude (a `#` inside a string counts as a
            # comment start) and crude in the safe direction: it can only ever
            # look at less text, so a real command is never hidden by it.
            commands = "\n".join(
                line.split("#", 1)[0] for line in text.splitlines()
                if not line.lstrip().startswith("#")
            )
            for destructive in ("docker compose down", "docker rm ", "rm -rf",
                                "docker compose up", "docker restart", "docker stop"):
                assert destructive not in commands, (
                    "{} runs {!r} — it is documented as read-only".format(
                        name, destructive))


class TestTheSchedulesApi:
    """Cross-section by necessity: there are four `Scheduler` instances in
    this process and the point of the screen is seeing all of them at once."""

    def test_it_lists_jobs_from_more_than_one_section(self, client):
        body = client.get("/api/schedules").json()
        features = {job["feature"] for job in body["jobs"]}
        assert len(features) > 1, features
        assert all({"id", "trigger", "kwargs", "enabled", "next_run"} <= set(j)
                   for j in body["jobs"])

    def test_no_job_body_swallows_its_own_failure(self):
        """`core/scheduler.py` decides whether a run succeeded by whether the
        body *raised*. A body that catches its own failure and returns leaves
        the scheduler unable to tell a failed run from a clean one — and every
        one of them said the same thing while doing it: "never raises, a failed
        job must not stop the scheduler". `_wrap` already guarantees that,
        which is the whole reason it exists.

        Five did it, across all four sections, and between them reported failed
        nightly backups, failed discovery runs and an expired Google token as
        successful runs. The last of those silently stops every drop alarm.

        **Read from the `add()` call sites, not from the live registry.** The
        first version of this test walked `schedules.describe()` and passed
        with a swallow deliberately reintroduced — the server test environment
        has no Google token, so `google_calendar_sync` is never registered and
        only five of the thirteen jobs were ever inspected. A guard that covers
        most of what it guards is the thing this whole class is made of.
        """
        import ast

        root = pathlib.Path(__file__).resolve().parents[2]
        jobs = {}                       # job id -> (file, function name)
        for path in sorted(root.rglob("*.py")):
            parts = path.relative_to(root).as_posix().split("/")
            if any(p.startswith(".venv") or p in ("node_modules", "tests", "pytests")
                   for p in parts):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "add"
                        and len(node.args) >= 3):
                    continue
                try:
                    job_id = ast.literal_eval(node.args[0])
                except Exception:               # noqa: BLE001 - not a literal id
                    continue
                target = node.args[2]
                if isinstance(target, ast.Name):
                    jobs[job_id] = (path, target.id)
                elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
                    # `backup_job.run_backup` — the module sits beside this file
                    sibling = path.parent / "{}.py".format(target.value.id)
                    jobs[job_id] = (sibling if sibling.exists() else path, target.attr)
                else:
                    jobs[job_id] = (path, ast.unparse(target))

        assert len(jobs) >= 13, "found only {} job registrations: {}".format(
            len(jobs), sorted(jobs))

        offenders = []
        for job_id, (path, func_name) in sorted(jobs.items()):
            if not path.exists():
                offenders.append("{}: cannot find {}".format(job_id, func_name))
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            found = [n for n in ast.walk(tree)
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.name == func_name]
            if not found:
                offenders.append("{}: {} is not a named function".format(job_id, func_name))
                continue
            for handler in ast.walk(found[0]):
                if not isinstance(handler, ast.ExceptHandler):
                    continue
                body = ast.Module(body=handler.body, type_ignores=[])
                if any(isinstance(n, ast.Raise) for n in ast.walk(body)):
                    continue                    # re-raises: honest
                text = " ".join(ast.unparse(n) for n in handler.body)
                if text.strip() == "pass" or "unlink" in text:
                    continue                    # cleanup of cleanup
                offenders.append("{} ({}:{}) swallows at line {}".format(
                    job_id, path.name, func_name, handler.lineno))

        assert not offenders, (
            "these job bodies catch their own failure and return, so the "
            "scheduler records a clean run: %s" % offenders)

    def test_no_two_sections_register_the_same_job_id(self, client):
        """`Scheduler.add` refuses a duplicate id, but there are four of them.

        Nothing stops career and kitchen both naming a job `backup`. The
        screen would show two rows reading the same, `find()` returns the first
        match, and so every edit, pause and run would silently address one of
        them while the other kept its own schedule — with no way to tell which
        row you were looking at. Cheaper to forbid than to diagnose.
        """
        import collections

        jobs = client.get("/api/schedules").json()["jobs"]
        counts = collections.Counter(job["id"] for job in jobs)
        repeated = {job_id: n for job_id, n in counts.items() if n > 1}
        assert not repeated, "the same job id in more than one scheduler: {}".format(repeated)

    def test_running_one_answers_before_the_job_finishes(self, client):
        """It used to run in the request's thread, and Cloudflare's proxy gives
        up on a request after 100 seconds. `daily_discovery` does web searches
        and model calls, so through the tunnel a run answered 524 while the job
        carried on and succeeded — the one outcome that makes someone press the
        button again and run it twice."""
        import threading

        from core import schedules as coreschedules

        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        scheduler, job = coreschedules.find(job_id)
        entered, release = threading.Event(), threading.Event()
        original = job.func

        def slow():
            entered.set()
            release.wait(5)
            return "done"

        job.func = slow
        try:
            body = client.post("/api/schedules/{}/run".format(job_id)).json()
            assert entered.wait(5), "the job never started"

            # Answered while it is still going, and says which it is.
            assert body["started"] is True
            assert body["job"]["running"] is True
            assert "result" not in body

            # A second press is refused rather than run alongside the first.
            second = client.post("/api/schedules/{}/run".format(job_id))
            assert second.status_code == 409
            assert "already running" in second.json()["detail"]
        finally:
            release.set()
            for _ in range(500):
                if not job.running:
                    break
                time.sleep(0.01)
            job.func = original

        # The result arrives where a scheduled run's does, which is the field
        # the screen already prints.
        listed = next(j for j in client.get("/api/schedules").json()["jobs"]
                      if j["id"] == job_id)
        assert listed["running"] is False
        assert listed["last_result"]["ok"] is True
        assert listed["last_result"]["message"] == "done"

    def test_a_jobs_runs_are_kept_where_a_restart_cannot_lose_them(self, client):
        """#29: the history behind `last_result`, one job at a time."""
        from core import schedules as coreschedules

        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        _scheduler, job = coreschedules.find(job_id)
        original = job.func
        job.func = lambda: "kept"
        try:
            coreschedules.find(job_id)[0].run_now(job_id)
        finally:
            job.func = original
        body = client.get("/api/schedules/{}/runs".format(job_id)).json()
        assert body["runs"][0]["ok"] is True and body["runs"][0]["message"] == "kept"
        assert body["runs"][0]["ended_at"]
        assert client.get("/api/schedules/no_such_job/runs").status_code == 404

    def test_changing_one_moves_it_and_remembers_it(self, client):
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]

        response = client.put("/api/schedules/{}".format(job_id),
                              json={"trigger": "cron",
                                    "kwargs": {"day_of_week": "sun", "hour": 6}})
        assert response.status_code == 200
        assert response.json()["job"]["kwargs"] == {"day_of_week": "sun", "hour": 6}
        assert job_id in client.get("/api/schedules").json()["overridden"]

    def test_a_trigger_the_scheduler_refuses_is_a_400(self, client):
        """And leaves the old schedule running. A stored schedule that cannot
        be applied would be reapplied on every boot and fail every time."""
        listing = client.get("/api/schedules").json()
        job_id = listing["jobs"][0]["id"]
        before = listing["jobs"][0]["kwargs"]
        # Captured rather than assumed empty: the client fixture is
        # module-scoped, so an earlier test in this class may already have
        # stored one. What matters is that a refused change adds nothing.
        overridden_before = set(listing["overridden"])

        response = client.put("/api/schedules/{}".format(job_id),
                              json={"trigger": "cron", "kwargs": {"day_of_week": "notaday"}})
        assert response.status_code == 400

        after = client.get("/api/schedules").json()
        assert next(j for j in after["jobs"] if j["id"] == job_id)["kwargs"] == before
        assert set(after["overridden"]) == overridden_before

    def test_pausing_without_naming_a_schedule_keeps_the_one_it_had(self, client):
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        before = next(j for j in client.get("/api/schedules").json()["jobs"]
                      if j["id"] == job_id)["kwargs"]

        body = client.put("/api/schedules/{}".format(job_id), json={"enabled": False}).json()
        assert body["job"]["enabled"] is False
        assert body["job"]["kwargs"] == before
        # The flag is bookkeeping; this is the observable. A paused job that
        # still reports a next run is one that is still going to run, and the
        # screen prints this field right beside the word "paused".
        assert body["job"]["next_run"] is None

    def test_a_paused_job_reports_no_next_run_and_resumes_cleanly(self, client):
        """The screen shows `next_run` next to the paused badge, so the two
        disagreeing is a row that contradicts itself."""
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]

        paused = client.put("/api/schedules/{}".format(job_id),
                            json={"enabled": False}).json()["job"]
        assert (paused["enabled"], paused["next_run"]) == (False, None)

        # Editing the schedule while paused must not turn it back on.
        edited = client.put("/api/schedules/{}".format(job_id),
                            json={"trigger": "cron", "kwargs": {"hour": 6}}).json()["job"]
        assert edited["enabled"] is False
        assert edited["next_run"] is None
        assert edited["kwargs"] == {"hour": 6}

        resumed = client.put("/api/schedules/{}".format(job_id),
                             json={"enabled": True}).json()["job"]
        assert resumed["enabled"] is True
        assert resumed["next_run"], "resuming left it without a next run"

    @pytest.mark.parametrize("trigger,kwargs", [
        ("interval", {}),                      # no duration: clamped to 1s
        ("interval", {"seconds": 0}),
        ("interval", {"hours": 0}),
        ("interval", {"minutes": 0, "seconds": 0}),
        ("interval", {"seconds": 30}),         # a real duration, still too short
        ("cron", {"second": "*"}),             # the other door, every second
        ("cron", {"second": "*/1"}),
        ("cron", {"second": "*/30"}),
    ])
    def test_a_schedule_that_would_run_constantly_is_refused(
            self, client, trigger, kwargs):
        """Two grammars, two doors to "every second".

        APScheduler does not reject an interval with no length — it clamps it
        to one second, so `{"trigger": "interval", "kwargs": {}}` rescheduled
        a nightly backup to run 86,400 times a day, writing and pruning an
        archive each time. Watched doing it.

        The first version of this guard did the arithmetic itself, closed the
        interval door and left the cron one open — `{"second": "*"}` means
        every second outright. So the check now builds the trigger and asks it
        when it would fire, which answers for any spelling.

        dining already refuses an interval of zero at registration, with a test
        saying it "would fire continuously". The guard existed; this endpoint
        went around it.
        """
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        response = client.put("/api/schedules/{}".format(job_id),
                              json={"trigger": trigger, "kwargs": kwargs})
        assert response.status_code == 400, (trigger, kwargs, response.json())
        assert "shortest" in response.json()["detail"]

    @pytest.mark.parametrize("trigger,kwargs", [
        ("interval", {"minutes": 5}),
        ("interval", {"hours": 6}),
        ("interval", {"days": 1}),
        ("interval", {"seconds": 60}),
        ("cron", {"hour": 3, "minute": 0}),
        ("cron", {"minute": "*"}),             # hourly-ish, but a minute apart
        ("cron", {"day_of_week": "sun", "hour": 17}),
        ("cron", {"day": 1, "hour": 9}),       # monthly, like career_review
    ])
    def test_an_ordinary_schedule_is_still_accepted(self, client, trigger, kwargs):
        """The floor is a judgment about what these jobs are, not a technical
        limit, so it must not be in the way of an ordinary choice — including
        the shapes the app already registers for itself."""
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        response = client.put("/api/schedules/{}".format(job_id),
                              json={"trigger": trigger, "kwargs": kwargs})
        assert response.status_code == 200, (trigger, kwargs, response.json())

    def test_a_refused_schedule_changes_nothing(self, client):
        """A rejected edit must leave the running schedule alone — the whole
        point of validating before applying."""
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        client.put("/api/schedules/{}".format(job_id),
                   json={"trigger": "cron", "kwargs": {"hour": 4, "minute": 30}})
        before = next(j for j in client.get("/api/schedules").json()["jobs"]
                      if j["id"] == job_id)

        client.put("/api/schedules/{}".format(job_id),
                   json={"trigger": "cron", "kwargs": {"second": "*"}})

        after = next(j for j in client.get("/api/schedules").json()["jobs"]
                     if j["id"] == job_id)
        assert (after["trigger"], after["kwargs"]) == (before["trigger"], before["kwargs"])

    def test_the_floor_accepts_every_schedule_the_app_registers_itself(self, client):
        """The guard must not reject a default.

        A minimum gap is a judgment, and the way a judgment like this goes
        wrong is by ruling out something the app already does — `drop_alarm_push`
        runs every five minutes, and a floor set a little higher would have made
        its own schedule unrepresentable on the screen that edits it. Read from
        the live registry rather than a list, so a job added later is covered
        without anyone remembering to add it here.
        """
        import main

        for job in client.get("/api/schedules").json()["jobs"]:
            complaint = main._fires_too_often(job["trigger"], job["kwargs"])
            assert complaint == "", "{} ({} {}): {}".format(
                job["id"], job["trigger"], job["kwargs"], complaint)

    def test_a_trigger_it_cannot_build_is_left_to_the_scheduler_to_refuse(self, client):
        """The rate check returns "no complaint" for a trigger it cannot
        construct, rather than inventing one — `reschedule` reports that case
        with a far better message than this could."""
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        response = client.put("/api/schedules/{}".format(job_id),
                              json={"trigger": "crn", "kwargs": {"hour": 3}})
        assert response.status_code == 400
        assert "crn" in response.json()["detail"]

    def test_clearing_an_override_removes_it(self, client):
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        client.put("/api/schedules/{}".format(job_id),
                   json={"trigger": "cron", "kwargs": {"hour": 6}})

        body = client.delete("/api/schedules/{}".format(job_id)).json()
        assert body["cleared"] is True
        # It used to answer "on the next restart". It does it now — see
        # `restore_default`, and the test below that pins the live schedule.
        assert job_id not in client.get("/api/schedules").json()["overridden"]

    @pytest.mark.parametrize("method,path", [
        ("put", "/api/schedules/nope"),
        ("delete", "/api/schedules/nope"),
        ("post", "/api/schedules/nope/run"),
    ])
    def test_an_unknown_job_is_a_404(self, client, method, path):
        call = getattr(client, method)
        response = call(path, json={}) if method == "put" else call(path)
        assert response.status_code == 404

    def test_a_typo_in_the_trigger_is_a_400_not_a_500(self, client):
        """APScheduler raises a bare LookupError for an alias it does not know,
        and LookupError is KeyError's parent rather than a subclass — so
        catching KeyError let this through as a broken server."""
        job_id = client.get("/api/schedules").json()["jobs"][0]["id"]
        response = client.put("/api/schedules/{}".format(job_id),
                              json={"trigger": "crn", "kwargs": {"hour": 3}})
        assert response.status_code == 400

    def test_pausing_a_default_job_does_not_mark_it_as_changed(self, client):
        """The badge means "you edited this schedule". Pausing stored a full
        override identical to the default, so a paused job was offered "back to
        the default" for a schedule nobody had touched."""
        listing = client.get("/api/schedules").json()
        job_id = next(j["id"] for j in listing["jobs"]
                      if j["id"] not in listing["overridden"])

        client.put("/api/schedules/{}".format(job_id), json={"enabled": False})

        after = client.get("/api/schedules").json()
        assert next(j for j in after["jobs"] if j["id"] == job_id)["enabled"] is False
        assert job_id not in after["overridden"], "pausing is not editing"

    def test_clearing_an_override_puts_the_live_schedule_back(self, client):
        """The badge goes the moment the stored row goes, so the running
        schedule has to go with it — otherwise the screen says a job is
        unchanged while it runs the schedule that was just cleared."""
        listing = client.get("/api/schedules").json()
        job_id = listing["jobs"][0]["id"]
        before = listing["jobs"][0]["kwargs"]

        client.put("/api/schedules/{}".format(job_id),
                   json={"trigger": "cron", "kwargs": {"day_of_week": "sun", "hour": 6}})
        body = client.delete("/api/schedules/{}".format(job_id)).json()

        assert body["job"]["kwargs"] == before
        assert body["job"]["enabled"] is True
        assert job_id not in client.get("/api/schedules").json()["overridden"]


class TestResponsesAreCompressed:
    """The trip's places reached the phone as 820KB of JSON before the gzip
    middleware existed (CLAUDE.md, "Responses are compressed"). The shell is
    large on every build; /healthz is the tiny one that must not pay for a
    header."""

    def test_a_large_answer_is_encoded_when_asked(self, client):
        response = client.get("/", headers={"Accept-Encoding": "gzip"})
        assert response.status_code == 200
        assert response.headers.get("content-encoding") == "gzip"
        assert "accept-encoding" in response.headers.get("vary", "").lower()

    def test_a_tiny_answer_is_not(self, client):
        response = client.get("/healthz", headers={"Accept-Encoding": "gzip"})
        assert response.status_code == 200
        assert "content-encoding" not in response.headers

    def test_nothing_is_encoded_unasked(self, client):
        response = client.get("/", headers={"Accept-Encoding": "identity"})
        assert "content-encoding" not in response.headers


class TestVitals:
    """The browser's measurements in, the /vitals screen's summary out."""

    def test_a_batch_round_trips_through_the_summary(self, client):
        posted = client.post("/api/vitals", json={"items": [
            {"name": "LCP", "value": 1400, "route": "/dining/restaurants", "device": "phone"},
            {"name": "nope", "value": 1},
        ]})
        assert posted.status_code == 200 and posted.json() == {"kept": 1, "skipped": 1}
        summary = client.get("/api/vitals?days=7").json()
        lcp = [m for m in summary["metrics"] if m["name"] == "LCP" and m["route"] == "/dining"]
        assert lcp and lcp[0]["p75"] == 1400
        assert "LCP" in summary["budgets"]

    def test_friction_is_kept_and_a_bad_kind_is_a_400(self, client):
        assert client.post("/api/usage", json={"kind": "friction", "route": "/kitchen"}).status_code == 200
        assert client.post("/api/usage", json={"kind": "praise"}).status_code == 400
        assert client.get("/api/vitals").json()["friction"][0]["route"] == "/kitchen"

    def test_a_body_that_is_not_a_batch_keeps_nothing(self, client):
        assert client.post("/api/vitals", json={"items": "LCP"}).json() == {"kept": 0, "skipped": 0}



# ── Quick capture: filed, saved, undone (server/capture.py) ──────────────────

class TestQuickCapture:
    """The whole loop through the real sections' databases, with the filer
    stood in for: nothing is written before Save; Save lands in the right
    section; an existing restaurant gets a note, not a twin; Undo takes it
    back; trip notes and career wins stay in the tray."""

    @pytest.fixture
    def filer(self, monkeypatch):
        from core import llm

        answers = []

        def personal(prompt, max_tokens, config, within_budget=None, effort="low", feature="personal", **kw):
            return "claude-haiku-5-5", [answers.pop(0)]

        monkeypatch.setattr(llm, "call_personal", personal)
        return answers

    def test_a_restaurant_saved_and_undone(self, client, filer):
        filer.append({"kind": "restaurant", "confidence": 0.93, "title": "Capture Kitchen",
                      "fields": {"name": "Capture Kitchen", "neighborhood": "Tribeca", "cuisine": "Thai"},
                      "why": "A restaurant to try."})
        made = client.post("/api/capture", json={"text": "Capture Kitchen in Tribeca, Thai"}).json()
        assert made["status"] == "draft" and made["filed"]["kind"] == "restaurant" and made["filed"]["match"] is None
        names = lambda: [r["name"] for r in client.get("/api/dining/restaurants").json()]
        assert "Capture Kitchen" not in names()                                  # nothing before Save
        saved = client.post("/api/capture/{}/save".format(made["id"]),
                            json={"kind": "restaurant", "fields": made["filed"]["fields"]}).json()
        assert saved["status"] == "saved" and saved["saved"]["href"] == "/dining"
        assert "Capture Kitchen" in names()
        assert client.post("/api/capture/{}/undo".format(made["id"])).json()["status"] == "draft"
        assert "Capture Kitchen" not in names()

    def test_one_already_on_the_list_gets_a_note_not_a_twin(self, client, filer):
        client.post("/api/dining/restaurants", json={"name": "Twin Check", "tip": "Bar seats."})
        filer.append({"kind": "restaurant", "confidence": 0.9, "title": "Twin Check",
                      "fields": {"name": "Twin Check", "note": "Get the duck."}})
        made = client.post("/api/capture", json={"text": "Twin Check: get the duck"}).json()
        assert made["filed"]["match"]["name"] == "Twin Check"
        client.post("/api/capture/{}/save".format(made["id"]), json={"kind": "restaurant", "fields": made["filed"]["fields"]})
        rows = [r for r in client.get("/api/dining/restaurants").json() if r["name"] == "Twin Check"]
        assert len(rows) == 1 and rows[0]["tip"].startswith("Bar seats.\n") and "Get the duck." in rows[0]["tip"]

    PAGE = {"name": "Blank Check", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": "French", "price": "$$$", "michelin": "*",
            "openDays": "Tue, Wed", "bookingUrl": "https://resy.com/cities/new-york-ny/venues/blank-check"}

    def captured(self, client, fields, text="https://guide.example/blank-check"):
        """A page's card, saved as it opens."""
        import capture

        filed = capture._filed("restaurant", 1, fields["name"], fields, "", how="schema.org")
        filed["match"] = capture.match("restaurant", filed["fields"])
        made = capture._insert("app", text, filed)
        saved = client.post("/api/capture/{}/save".format(made["id"]), json={"kind": "restaurant", "fields": filed["fields"]}).json()
        row = next(r for r in client.get("/api/dining/restaurants").json() if r["name"] == fields["name"])
        return made, saved, row

    def test_a_pages_details_are_saved_and_no_release_is_guessed(self, client):
        _, saved, row = self.captured(client, {**self.PAGE, "name": "Page Check"})
        assert (row["borough"], row["price_tier"], row["michelin"], row["open_days"], row["platform"]) == ("Brooklyn", "$$$", "*", [2, 3], "resy")
        assert row["booking_url"] == self.PAGE["bookingUrl"] and row["link_verified"] is False
        assert (row["drop_type"], row["days_out"], row["drop_hour"], row["tip"]) == (None, None, None, None)

    def test_a_saved_places_blanks_are_filled_and_the_rest_stays(self, client):
        client.post("/api/dining/restaurants", json={"name": "Blank Check", "cuisine": "Bistro", "price_tier": "$$", "tip": "Bar seats."})
        made, saved, row = self.captured(client, self.PAGE)
        assert set(made["filed"]["match"]["blanks"]) == {"neighborhood", "borough", "michelin", "openDays", "bookingUrl"}
        assert (row["cuisine"], row["price_tier"], row["tip"]) == ("Bistro", "$$", "Bar seats.")      # his, untouched
        assert (row["neighborhood"], row["michelin"], row["open_days"], row["platform"]) == ("Greenpoint", "*", [2, 3], "resy")
        assert saved["saved"]["label"] == ("Blank Check in Date Night now has its neighborhood, borough, Michelin rating, open days "
                                           "and booking link")
        # Undo blanks what it filled, and leaves what was changed since.
        client.patch("/api/dining/restaurants/{}".format(row["id"]), json={"neighborhood": "Bushwick"})
        client.post("/api/capture/{}/undo".format(made["id"]))
        row = client.get("/api/dining/restaurants/{}".format(row["id"])).json()
        assert (row["neighborhood"], row["michelin"], row["open_days"], row["booking_url"], row["platform"]) == ("Bushwick", None, None, None, None)
        assert (row["cuisine"], row["tip"]) == ("Bistro", "Bar seats.")

    def test_a_page_that_books_elsewhere_is_said_and_not_filled_in(self, client):
        client.post("/api/dining/restaurants", json={"name": "Other Platform", "platform": "opentable", "open_dates": "2027-01-04"})
        made, _, row = self.captured(client, {**self.PAGE, "name": "Other Platform"})
        assert (row["platform"], row["booking_url"], row["open_days"]) == ("opentable", None, None)
        assert "saved as booking on OpenTable, and this page books on Resy" in made["filed"]["match"]["note"]

    def test_a_page_with_no_booking_link_is_kept_as_a_note(self, client):
        _, _, row = self.captured(client, {"name": "No Link Check", "michelin": "*"})
        assert row["booking_url"] is None and row["tip"].endswith(": https://guide.example/blank-check")

    def test_a_link_with_nothing_to_fill_is_kept_as_a_note(self, client):
        client.post("/api/dining/restaurants", json={"name": "Nothing Blank"})
        _, saved, row = self.captured(client, {"name": "Nothing Blank"})
        assert row["tip"].endswith("https://guide.example/blank-check") and saved["saved"]["action"] == "appended"

    def test_a_recipe_lands_in_the_box_as_an_idea(self, client, filer):
        filer.append({"kind": "recipe", "confidence": 0.88, "title": "Capture soup",
                      "fields": {"title": "Capture soup", "notes": "From Sam's mum."}})
        made = client.post("/api/capture", json={"text": "Sam's mum's capture soup"}).json()
        saved = client.post("/api/capture/{}/save".format(made["id"]),
                            json={"kind": "recipe", "fields": made["filed"]["fields"]}).json()
        recipe = next(r for r in client.get("/api/kitchen/recipes").json() if r["title"] == "Capture soup")
        assert (recipe["status"], recipe["notes"]) == ("Idea", "From Sam's mum.")
        assert saved["saved"]["href"] == "/kitchen?open={}".format(recipe["id"])

    def test_a_recipe_page_keeps_what_the_card_has_no_box_for(self, client, monkeypatch):
        """The card posts only the fields it shows; the photo and the dish's own
        category, servings and times were lost (review, Dec 24)."""
        import capture

        ld = {"@type": "Recipe", "name": "Capture tart", "recipeCategory": "Dessert", "recipeYield": "8 servings",
              "recipeCuisine": "Sicilian", "cookTime": "PT40M", "image": "https://example.com/tart.jpg",
              "recipeIngredient": ["1 crust"], "recipeInstructions": ["y" * 5000]}
        html = '<script type="application/ld+json">{}</script>'.format(json.dumps(ld))
        filed = capture.schema_org(html, "https://example.com/tart")
        made = capture._insert("app", "https://example.com/tart", filed)
        shown = {k: filed["fields"][k] for k in ("title", "cuisine", "protein", "url", "notes", "ingredients", "instructions")}
        client.post("/api/capture/{}/save".format(made["id"]), json={"kind": "recipe", "fields": shown})
        row = next(r for r in client.get("/api/kitchen/recipes").json() if r["title"] == "Capture tart")
        got = client.get("/api/kitchen/recipes/{}".format(row["id"])).json()
        assert (got["cat"], got["servings"], got["cookTime"], got["cuisine"]) == ("Dessert", 8, 40, "Italian")
        assert got["imageUrl"] == "https://example.com/tart.jpg" and got["instructions"] == "y" * 5000

    def test_an_event_needs_its_date_and_then_is_saved_in_nyc(self, client, filer):
        filer.append({"kind": "event", "confidence": 0.9, "title": "Capture show",
                      "fields": {"title": "Capture show", "date": "", "venue": "Elsewhere"}})
        made = client.post("/api/capture", json={"text": "Capture show at Elsewhere"}).json()
        refused = client.post("/api/capture/{}/save".format(made["id"]),
                              json={"kind": "event", "fields": made["filed"]["fields"]})
        assert refused.status_code == 400 and "date" in refused.json()["detail"]
        fields = {**made["filed"]["fields"], "date": "2026-11-20", "time": "21:00"}
        assert client.post("/api/capture/{}/save".format(made["id"]),
                           json={"kind": "event", "fields": fields}).json()["status"] == "saved"
        assert "Capture show" in [e["title"] for e in client.get("/api/city/saved").json()["events"]]

    def test_undo_of_an_event_that_was_already_saved_leaves_it_saved(self, client, filer):
        """review Nov 15 F6: INSERT OR IGNORE did nothing for an event saved already,
        yet the capture said "created", and its Undo deleted the original."""
        filer.append({"kind": "event", "confidence": 0.9, "title": "Twice show",
                      "fields": {"title": "Twice show", "date": "2026-11-21", "venue": "Elsewhere"}})
        first = client.post("/api/capture", json={"text": "Twice show at Elsewhere"}).json()
        client.post("/api/capture/{}/save".format(first["id"]), json={"kind": "event", "fields": first["filed"]["fields"]})
        filer.append({"kind": "event", "confidence": 0.9, "title": "Twice show",
                      "fields": {"title": "Twice show", "date": "2026-11-21", "venue": "Elsewhere"}})
        second = client.post("/api/capture", json={"text": "Twice show, Elsewhere, Saturday"}).json()
        saved = client.post("/api/capture/{}/save".format(second["id"]),
                            json={"kind": "event", "fields": second["filed"]["fields"]}).json()
        assert saved["saved"]["action"] == "existing" and "already saved" in saved["saved"]["label"]
        client.post("/api/capture/{}/undo".format(second["id"]))
        assert "Twice show" in [e["title"] for e in client.get("/api/city/saved").json()["events"]]

    def test_a_career_win_is_kept_here_never_written_to_career(self, client, filer):
        filer.append({"kind": "career_win", "confidence": 0.9, "title": "Launch",
                      "fields": {"text": "Shipped the retention launch, 12% lift"}})
        made = client.post("/api/capture", json={"text": "Shipped the retention launch, 12% lift"}).json()
        kept = client.post("/api/capture/{}/save".format(made["id"]),
                           json={"kind": "career_win", "fields": made["filed"]["fields"]}).json()
        assert kept["status"] == "kept" and kept["saved"]["href"] == "/career"
        assert made["id"] in [c["id"] for c in client.get("/api/capture").json()["items"]]

    def test_a_photo_is_filed_into_a_draft_and_saved_like_text(self, client, monkeypatch):
        """POST /api/capture/image: a multipart photo through Claude Haiku's vision,
        then the same Save as a typed capture."""
        from core import llm

        def blocks(content, max_tokens, config, within_budget=None, effort="low", feature="personal"):
            assert content[0]["type"] == "image" and within_budget is not None
            return "claude-haiku-5-5", [{"kind": "restaurant", "confidence": 0.9, "title": "Photo Kitchen",
                                          "fields": {"name": "Photo Kitchen", "cuisine": "Thai"}}]

        monkeypatch.setattr(llm, "call_personal_blocks", blocks)
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
        made = client.post("/api/capture/image", files={"photo": ("receipt.png", png, "image/png")}).json()
        assert made["status"] == "draft" and made["filed"]["kind"] == "restaurant"
        saved = client.post("/api/capture/{}/save".format(made["id"]),
                            json={"kind": "restaurant", "fields": made["filed"]["fields"]}).json()
        assert saved["status"] == "saved"
        refused = client.post("/api/capture/image", files={"photo": ("x.heic", b"\0\0\0\x18ftypheic" + b"\0" * 8,
                                                                       "image/heic")})
        assert refused.status_code == 400 and "HEIC" in refused.json()["detail"]

    def test_discarded_leaves_the_tray_and_empty_text_is_refused(self, client, filer):
        filer.append({"kind": "unknown", "confidence": 0.3})
        made = client.post("/api/capture", json={"text": "hmm"}).json()
        client.post("/api/capture/{}/discard".format(made["id"]))
        assert made["id"] not in [c["id"] for c in client.get("/api/capture").json()["items"]]
        assert client.post("/api/capture", json={"text": "   "}).status_code == 400


# ── Section colors (core/accents.py) ─────────────────────────────────────────

class TestSectionColors:
    def test_none_chosen_at_first(self, client):
        assert client.get("/api/prefs/accents").json() == {"accents": {}}

    def test_a_choice_is_saved_and_read_back(self, client):
        put = client.put("/api/prefs/accents", json={"accents": {"career": "teal", "dining": "rose"}})
        assert put.status_code == 200
        assert put.json() == {"accents": {"career": "teal"}}
        assert client.get("/api/prefs/accents").json() == {"accents": {"career": "teal"}}
        client.put("/api/prefs/accents", json={"accents": {}})

    def test_a_body_that_is_not_a_set_of_choices_is_a_400(self, client):
        assert client.put("/api/prefs/accents", json={"accents": "teal"}).status_code == 400


class TestSavedSearches:
    def test_none_at_first(self, client):
        assert client.get("/api/prefs/searches").json() == {"searches": {}}

    def test_one_sections_searches_are_saved_without_touching_anothers(self, client):
        thai = {"id": "a1", "name": "Weeknight Thai", "value": {"cuisine": "Thai", "occasion": "casual"}}
        quick = {"id": "b2", "name": "Quick vegetarian", "value": {"cat": "Vegetarian"}}
        assert client.put("/api/prefs/searches/dining", json={"searches": [thai]}).json() == {"searches": [thai]}
        client.put("/api/prefs/searches/kitchen", json={"searches": [quick]})
        assert client.get("/api/prefs/searches").json() == {"searches": {"dining": [thai], "kitchen": [quick]}}
        client.put("/api/prefs/searches/dining", json={"searches": []})
        client.put("/api/prefs/searches/kitchen", json={"searches": []})
        assert client.get("/api/prefs/searches").json() == {"searches": {}}

    def test_an_unknown_section_or_a_body_that_is_not_a_list_is_a_400(self, client):
        assert client.put("/api/prefs/searches/nonsense", json={"searches": []}).status_code == 400
        assert client.put("/api/prefs/searches/dining", json={"searches": "Thai"}).status_code == 400


class TestLayoutsSentToOtherDevices:
    def test_a_sent_layout_is_named_for_the_device_that_sent_it(self, client):
        iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 27_0 like Mac OS X) AppleWebKit/605.1.15"
        put = client.put("/api/prefs/layouts/home", headers={"User-Agent": iphone},
                         json={"order": ["kitchen", "dining"], "hidden": ["dining", "nowhere"]})
        assert put.status_code == 200
        layout = client.get("/api/prefs/layouts").json()["layouts"]["home"]
        assert (layout["order"], layout["hidden"], layout["from"]) == (["kitchen", "dining"], ["dining"], "iPhone")

    def test_a_scope_that_is_not_a_plain_name_is_a_400(self, client):
        assert client.put("/api/prefs/layouts/Home Screen", json={"order": ["a"]}).status_code == 400
        assert client.put("/api/prefs/layouts/home", json={"order": []}).status_code == 400


class TestDateNightAndMoney:
    """A dinner's charge is tied to its night (server/nights.py): a surprise
    night's charge is private the moment it lands, and Date Night is told what
    an ordinary night cost but never a private one's amount."""

    def _charge(self, merchant, day, amount):
        from apps.money import db as money_db
        from apps.money import sorting, store

        conn = money_db.connect()
        try:
            login = conn.execute("INSERT INTO logins (item_id, institution_name, kind, token) VALUES (?,?,?,?)",
                                 ("item-{}-{}".format(merchant, day), "Amex", "bank", "sealed")).lastrowid
            store.upsert_accounts(conn, login, [{
                "account_id": "card-{}".format(login), "name": "Gold", "official_name": None, "mask": "1004",
                "type": "credit", "subtype": "credit card",
                "balances": {"current": 0, "available": None, "limit": 5000, "iso_currency_code": "USD"}}])
            ids = store.upsert_transactions(conn, [{
                "transaction_id": "tx-{}-{}".format(merchant, day), "account_id": "card-{}".format(login),
                "amount": amount, "iso_currency_code": "USD", "unofficial_currency_code": None,
                "date": day, "authorized_date": day, "authorized_datetime": None, "datetime": None,
                "name": "TST* {}".format(merchant.upper()), "merchant_name": merchant, "merchant_entity_id": None,
                "logo_url": None, "website": None, "location": {}, "payment_channel": "in store",
                "pending": False, "pending_transaction_id": None,
                "personal_finance_category": {"primary": "FOOD_AND_DRINK", "detailed": "FOOD_AND_DRINK_RESTAURANT",
                                              "confidence_level": "VERY_HIGH"},
                "merchant_category_code": "5812", "counterparties": []}])
            sorting.sort_new(conn, ids, claude=False)
            conn.commit()
            return conn.execute("SELECT * FROM transactions WHERE id = ?", (ids[0],)).fetchone()
        finally:
            conn.close()

    def test_a_surprise_nights_charge_is_private_as_it_lands(self, client):
        night = client.post("/api/dining/planned-nights", json={
            "date": "2031-10-03", "custom_name": "Le Bernardin", "surprise": True}).json()
        tx = self._charge("Le Bernardin", "2031-10-04", 412.0)
        assert (tx["private"], tx["private_label"], tx["private_source"]) == (1, "Surprise date night", "plan")
        costs = client.get("/api/nights/costs").json()
        assert costs["nights"][str(night["id"])] == {"private": True}
        assert "412" not in str(costs) and "Bernardin" not in str(costs)

    @pytest.fixture
    def tidy(self, client):
        """Removes the nights a test planned, and their charges' ties. Every module shares this
        database: a surprise left in it is a "Busy" on the partner's Home (test_partner_access.py),
        and SQLite gives a deleted night's id to the next test's, within the second a tie is timed to."""
        from apps.money import db as money_db

        nights = lambda: {n["id"] for n in client.get("/api/dining/planned-nights?include_past=true").json()}  # noqa: E731
        before = nights()
        yield
        made = nights() - before
        for night_id in made:
            client.delete("/api/dining/planned-nights/{}".format(night_id))
        conn = money_db.connect()
        conn.executemany("DELETE FROM plan_links WHERE plan_key = ?", [("dining:{}".format(i),) for i in made])
        conn.commit()
        conn.close()

    def _planned_on(self, night_id, day):
        from datetime import datetime

        from app.database import SessionLocal
        from app.models import PlannedNight

        with SessionLocal() as session:
            session.get(PlannedNight, night_id).created_at = datetime.fromisoformat(day + "T21:30:00")
            session.commit()

    def _private(self, tx):
        from apps.money import db as money_db

        conn = money_db.connect()
        try:
            return tuple(conn.execute("SELECT private, private_label FROM transactions WHERE id = ?",
                                      (tx["id"],)).fetchone())
        finally:
            conn.close()

    def test_a_surprise_paid_for_ahead_is_private_from_the_day_it_was_planned(self, tidy, client):
        night = client.post("/api/dining/planned-nights", json={
            "date": "2032-02-14", "custom_name": "Atomix", "surprise": True}).json()
        self._planned_on(night["id"], "2032-01-10")
        assert self._charge("Atomix", "2032-01-09", 90.0)["private"] == 0
        assert self._charge("Atomix", "2032-01-10", 900.0)["private"] == 1
        assert client.get("/api/nights/costs").json()["nights"][str(night["id"])] == {"private": True}

    def test_an_ordinary_night_paid_for_ahead_is_not_claimed(self, tidy, client):
        night = client.post("/api/dining/planned-nights", json={"date": "2032-03-14", "custom_name": "Oxomoco"}).json()
        self._planned_on(night["id"], "2032-01-10")
        assert self._charge("Oxomoco", "2032-02-01", 90.0)["private"] == 0
        assert str(night["id"]) not in client.get("/api/nights/costs").json()["nights"]

    def test_dinner_where_a_surprise_is_also_planned_is_private(self, tidy, client):
        for day, surprise in (("2032-04-02", False), ("2032-04-20", True)):
            night = client.post("/api/dining/planned-nights", json={
                "date": day, "custom_name": "Crown Shy", "surprise": surprise}).json()
            self._planned_on(night["id"], "2032-03-20")
        assert self._charge("Crown Shy", "2032-04-02", 210.0)["private"] == 1

    def test_switching_surprise_on_hides_what_was_already_paid(self, tidy, client):
        from datetime import date, timedelta

        today = date.today()
        # One charge tied to its night already, and one paid ahead that no ordinary night claims.
        for name, night_day, paid in (("Tatiana", today, today), ("Semma", today + timedelta(days=40),
                                                                  today - timedelta(days=30))):
            night = client.post("/api/dining/planned-nights", json={
                "date": night_day.isoformat(), "custom_name": name}).json()
            self._planned_on(night["id"], (today - timedelta(days=31)).isoformat())
            tx = self._charge(name, paid.isoformat(), 300.0)
            assert self._private(tx) == (0, "")
            assert client.patch("/api/dining/planned-nights/{}".format(night["id"]),
                                json={"surprise": True}).status_code == 200
            assert self._private(tx) == (1, "Surprise date night"), name

    def test_a_charge_shown_again_stays_shown_after_surprise_goes_off_and_on(self, tidy, client):
        from datetime import date

        from apps.money import db as money_db
        from apps.money import privacy, sorting

        today = date.today()
        night = client.post("/api/dining/planned-nights", json={
            "date": today.isoformat(), "custom_name": "Rezdora", "surprise": True}).json()
        tx = self._charge("Rezdora", today.isoformat(), 260.0)
        assert self._private(tx)[0] == 1
        for on in (False, True):
            client.patch("/api/dining/planned-nights/{}".format(night["id"]), json={"surprise": on})
        conn = money_db.connect()
        try:
            privacy.make_public(conn, tx["id"])
            sorting.link_recent(conn, today)
            conn.commit()
        finally:
            conn.close()
        assert self._private(tx)[0] == 0

    def test_switching_surprise_on_again_hides_a_charge_shown_before(self, tidy, client):
        from datetime import date

        from apps.money import db as money_db
        from apps.money import privacy

        today = date.today().isoformat()
        night = client.post("/api/dining/planned-nights", json={
            "date": today, "custom_name": "Vesperine", "surprise": True}).json()
        tx = self._charge("Vesperine", today, 260.0)
        conn = money_db.connect()
        try:
            privacy.make_public(conn, tx["id"])
            conn.commit()
        finally:
            conn.close()
        path = "/api/dining/planned-nights/{}".format(night["id"])
        client.patch(path, json={"surprise": False})
        assert self._private(tx)[0] == 0
        client.patch(path, json={"surprise": True})
        assert self._private(tx) == (1, "Surprise date night")

    def test_what_a_place_usually_costs_leaves_out_a_private_visit(self, tidy, client):
        """Its amount could be worked out from the average."""
        rid = client.post("/api/dining/restaurants", json={"name": "Orrery Vane"}).json()["id"]
        try:
            for day, surprise, amount in (("2032-09-03", True, 300.0), ("2032-10-10", False, 100.0)):
                made = client.post("/api/dining/planned-nights", json={
                    "date": day, "restaurant_id": rid, "surprise": surprise})
                assert made.status_code == 201, made.text
                assert self._charge("Orrery Vane", day, amount)["private"] == int(surprise)
            assert client.get("/api/nights/costs").json()["places"][str(rid)] == {"usual": 100.0, "visits": 1}
        finally:
            client.delete("/api/dining/restaurants/{}".format(rid))

    def test_a_night_called_off_takes_no_charge(self, tidy, client):
        night = client.post("/api/dining/planned-nights", json={"date": "2032-11-05", "custom_name": "Tamsin Hall"}).json()
        client.patch("/api/dining/planned-nights/{}".format(night["id"]), json={"status": "cancelled"})
        self._charge("Tamsin Hall", "2032-11-05", 88.0)
        assert str(night["id"]) not in client.get("/api/nights/costs").json()["nights"]

    @pytest.mark.parametrize("ends", ["cancelled", "deleted", "replaced"])
    def test_a_late_charge_from_a_surprise_that_is_off_is_still_private(self, tidy, client, ends):
        """A no-show fee, or a deposit the bank was slow with, names the place he had planned."""
        place = {"cancelled": "Dorvane", "deleted": "Elmswick", "replaced": "Quillora"}[ends]
        day = {"cancelled": "2032-06-10", "deleted": "2032-06-11", "replaced": "2032-06-12"}[ends]
        night = client.post("/api/dining/planned-nights", json={
            "date": day, "custom_name": place, "surprise": True}).json()
        self._planned_on(night["id"], "2032-05-20")
        path = "/api/dining/planned-nights/{}".format(night["id"])
        if ends == "deleted":
            assert client.delete(path).status_code == 204
        else:
            assert client.patch(path, json={"status": "cancelled"}).status_code == 200
        if ends == "replaced":
            assert client.post("/api/dining/planned-nights", json={"date": day, "custom_name": "Tacos"}).json()["surprise"] is False
        before, fee = self._charge(place, "2032-05-19", 30.0), self._charge(place, "2032-06-13", 150.0)
        after = self._charge(place, "2032-06-20", 80.0)
        assert (fee["private"], fee["private_label"]) == (1, "Surprise date night")
        # Before it was planned, or once its evening is well past, dinner there is an ordinary dinner.
        assert (before["private"], after["private"]) == (0, 0)
        assert client.get("/api/nights/costs").status_code == 200

    def test_a_surprise_that_is_off_never_hides_dinner_on_a_night_that_is_on(self, tidy, client):
        off = client.post("/api/dining/planned-nights", json={
            "date": "2032-07-10", "custom_name": "Harrow Lane", "surprise": True}).json()
        self._planned_on(off["id"], "2032-06-20")
        client.delete("/api/dining/planned-nights/{}".format(off["id"]))
        client.post("/api/dining/planned-nights", json={"date": "2032-07-08", "custom_name": "Harrow Lane"})
        assert self._charge("Harrow Lane", "2032-07-08", 95.0)["private"] == 0

    def test_a_surprise_that_is_off_never_hides_her_own_card(self, tidy, client):
        from apps.money import db as money_db
        from apps.money import sorting

        off = client.post("/api/dining/planned-nights", json={
            "date": "2032-08-10", "custom_name": "Marrow Row", "surprise": True}).json()
        self._planned_on(off["id"], "2032-07-20")
        tx = self._charge("Marrow Row", "2032-07-19", 60.0)        # lands before it was planned: shown
        client.delete("/api/dining/planned-nights/{}".format(off["id"]))
        conn = money_db.connect()
        try:
            conn.execute("UPDATE transactions SET date = '2032-08-10', authorized_date = '2032-08-10' WHERE id = ?", (tx["id"],))
            row = lambda: conn.execute("SELECT * FROM transactions WHERE id = ?", (tx["id"],)).fetchone()  # noqa: E731
            conn.execute("UPDATE accounts SET owner = 'partner' WHERE id = ?", (tx["account_id"],))
            assert sorting.link_plans(conn, row()) is None and row()["private"] == 0
            conn.execute("UPDATE accounts SET owner = 'me' WHERE id = ?", (tx["account_id"],))
            assert sorting.link_plans(conn, row()) == "plan" and row()["private"] == 1
        finally:
            conn.rollback()
            conn.close()

    def test_a_surprise_saves_even_when_money_cannot_be_read(self, tidy, client, monkeypatch):
        from apps.money import sorting

        monkeypatch.setattr(sorting, "link_recent", lambda *a: 1 / 0)
        made = client.post("/api/dining/planned-nights", json={
            "date": "2032-05-01", "custom_name": "Dhamaka", "surprise": True})
        assert made.status_code == 201

    def test_a_new_night_does_not_take_over_a_deleted_ones_cost(self, tidy, client):
        from apps.money import db as money_db

        old = client.post("/api/dining/planned-nights", json={"date": "2032-06-01", "custom_name": "Misi"}).json()
        self._charge("Misi", "2032-06-01", 175.0)
        costs = lambda: client.get("/api/nights/costs").json()["nights"]  # noqa: E731
        assert costs()[str(old["id"])]["amount"] == 175.0
        conn = money_db.connect()
        conn.execute("UPDATE plan_links SET linked_at = '2020-01-01T00:00:00Z' WHERE plan_key = ?",
                     ("dining:{}".format(old["id"]),))
        conn.commit()
        conn.close()
        # The same dinner under a newer row (put back from Notion with its id) keeps its cost.
        assert costs()[str(old["id"])]["amount"] == 175.0
        client.delete("/api/dining/planned-nights/{}".format(old["id"]))
        new = client.post("/api/dining/planned-nights", json={"date": "2032-07-01", "custom_name": "Llama Inn"}).json()
        assert new["id"] > old["id"] and str(new["id"]) not in costs()
        # Ids were given out again until 2026-12-25, and a link made then is still there: the cost must not follow it.
        from app.database import SessionLocal
        from app.models import PlannedNight

        with SessionLocal() as db:
            db.get(PlannedNight, new["id"]).id = old["id"]
            db.commit()
        assert str(old["id"]) not in costs()

    def test_an_ordinary_night_says_what_it_cost_and_what_the_place_usually_costs(self, client):
        place = client.post("/api/dining/restaurants", json={"name": "Via Carota"})
        assert place.status_code in (200, 201), place.text
        rid = place.json()["id"]
        night = client.post("/api/dining/planned-nights", json={"date": "2031-10-10", "restaurant_id": rid}).json()
        tx = self._charge("Via Carota", "2031-10-10", 138.5)
        assert tx["private"] == 0
        costs = client.get("/api/nights/costs").json()
        assert costs["nights"][str(night["id"])] == {"amount": 138.5, "date": "2031-10-10"}
        assert costs["places"][str(rid)] == {"usual": 138.5, "visits": 1}

    def test_a_charge_at_some_other_shop_or_too_long_after_is_not_the_night(self, client):
        client.post("/api/dining/planned-nights", json={"date": "2031-10-17", "custom_name": "Lilia"})
        assert self._charge("Lilia Nails", "2031-10-17", 40.0)["private"] == 0
        before = client.get("/api/nights/costs").json()["nights"]
        self._charge("Lilia", "2031-10-24", 160.0)
        assert client.get("/api/nights/costs").json()["nights"] == before

    def test_safe_to_spend_is_none_until_a_checking_account_is_connected(self, client):
        assert client.get("/api/nights/costs").json()["safe"] is None
        assert client.get("/api/nights/costs?today=soon").status_code == 400


class TestWidgets:
    """What a Home Screen widget is given (server/widgets.py)."""

    def test_four_sections_and_the_day_but_no_money_or_career(self, client):
        body = client.get("/api/widgets").json()
        assert sorted(body["tiles"]) == ["city", "dining", "kitchen", "today", "trip"]
        assert "money" not in str(body).lower().replace("/money", "")
        assert {"date", "hero", "tiles"} <= set(body)

    def test_a_surprise_night_is_unnamed(self, client):
        client.post("/api/dining/planned-nights", json={
            "date": "2031-11-07", "custom_name": "Le Bernardin", "notes": "Corner table", "surprise": True})
        body = client.get("/api/widgets?at=2031-11-07T17:00:00").json()
        assert "Bernardin" not in str(body) and "Corner" not in str(body)
        assert "A surprise" in str(body)
        # The app itself still names it.
        assert "Bernardin" in str(client.get("/api/home?at=2031-11-07T17:00:00").json())


class TestWidgetsOffTheTailnet:
    """Away from the tailnet a widget sends an Access service token, and the
    gate lets it read the widget answer and nothing else (core/access.py
    SERVICE_TOKEN_PATHS; Nov 2)."""

    ID = "0123456789abcdef0123456789abcdef.access"

    @pytest.fixture
    def gated(self, client, monkeypatch):
        import main
        from core import access

        for name, value in {"CF_TEAM_DOMAIN": "someteam", "CF_ACCESS_AUD": "aud",
                            "CF_ACCESS_ALLOWED_EMAILS": "someone@example.invalid",
                            "TRUSTED_NETWORKS": "100.64.0.0/10",
                            "CF_ACCESS_SERVICE_TOKENS": self.ID}.items():
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("TRUST_LOOPBACK", raising=False)
        monkeypatch.setattr(main, "_shadow", None)     # enforcing, as deployed
        # Cloudflare's payload for a service token: the Client ID, no email.
        monkeypatch.setattr(access, "verify_jwt",
                            lambda token, cfg: {"type": "app", "sub": "", "common_name": self.ID})
        return client

    def test_the_widget_answer_is_read(self, gated):
        r = gated.get("/api/widgets", headers={"Cf-Access-Jwt-Assertion": "t"})
        assert r.status_code == 200 and "tiles" in r.json()

    @pytest.mark.parametrize("path", ["/api/home", "/api/money/overview", "/api/dining/planned-nights"])
    def test_nothing_else_is(self, gated, path):
        r = gated.get(path, headers={"Cf-Access-Jwt-Assertion": "t"})
        assert r.status_code == 403 and r.json()["rule"] == "service-token-path"

    def test_without_a_token_it_is_refused_as_before(self, gated):
        assert gated.get("/api/widgets").status_code == 403


def test_widget_hero_keeps_money_and_career_in_the_app():
    from server import widgets

    answer = {"date": "2031-11-07", "hero": {"kind": "needs", "section": "money", "label": "Needs you",
                                             "title": "Checking runs short on Nov 11", "detail": "$120 short"},
              "tiles": {"today": {"line": "1 thing needs you now", "href": "/today"},
                        "money": {"line": "$412 safe", "href": "/money"}}}
    out = widgets.from_home(answer)
    assert out["hero"]["title"] == "Money needs you" and "detail" not in out["hero"]
    assert "412" not in str(out) and "short" not in str(out)


class TestNothingSpillsOutsideTheGate:
    """Sweep, 2026-11-05."""

    def test_the_route_map_is_not_published(self, client):
        # Unknown paths get the app's shell (or a 404), never the route map.
        response = client.get("/openapi.json")
        assert '"paths"' not in response.text and "/api/money" not in response.text

    def test_outbound_urls_are_not_logged(self, client):
        # httpx logs every request URL at INFO, and the root logger is at INFO.
        import logging

        # Set on the logger itself: under pytest the root logger is already at
        # WARNING, so the effective level would pass without the fix.
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING


class TestWritesComeFromTheApp:
    """Sweep, 2026-11-05: a page elsewhere could forge a bodiless write (run a
    schedule, send a test push, undo) from a trusted browser. Every write must
    now carry X-Requested-With, which the app always sends and another site
    can't add."""

    NONE = {"X-Requested-With": ""}

    def test_a_write_without_the_header_is_refused_before_it_runs(self, client):
        for method, path in (("POST", "/api/push/test"), ("DELETE", "/api/timers/csrf-test"),
                             ("POST", "/api/search"), ("PUT", "/api/prefs/searches/dining")):
            response = client.request(method, path, headers=self.NONE, json={})
            assert response.status_code == 403, (method, path, response.status_code)
            assert response.json()["rule"] == "csrf", (method, path)

    def test_the_wrong_value_is_refused_too(self, client):
        response = client.post("/api/push/test", headers={"X-Requested-With": "fetch"})
        assert response.status_code == 403 and response.json()["rule"] == "csrf"

    def test_with_the_header_the_same_writes_reach_their_routes(self, client):
        assert client.post("/api/search", json={"q": "x"}).status_code == 200
        assert client.request("DELETE", "/api/timers/csrf-test").status_code != 403

    def test_reads_need_no_header(self, client):
        assert client.get("/api/schedules", headers=self.NONE).status_code == 200

    def test_mcp_and_beacons_are_guarded_their_own_way(self, client):
        # Claude's MCP clients send no such header; /api/mcp checks Origin itself.
        response = client.post("/api/mcp", headers=dict(self.NONE, **{
            "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"}),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list",
                  "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                                       "io.modelcontextprotocol/clientCapabilities": {}}}})
        assert response.status_code != 403, response.text
        # A page elsewhere still can't drive it.
        assert client.post("/api/mcp", headers=dict(self.NONE, Origin="https://evil.example"),
                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 403
        # sendBeacon can't set headers; page timings only.
        assert client.post("/api/vitals", headers=self.NONE, json={"items": []}).status_code == 200

    def test_add_to_calendar_is_a_form_and_still_works(self, client):
        """NYC Today's button submits a real form (iOS needs the navigation),
        which can't carry the header: it was refused for everyone, while the
        city app's own tests, which have no merged gate, passed (Dec 23)."""
        form = {"title": "Jazz on the Roof", "date": "2031-11-07", "time": "8:00 PM"}
        for site in ({}, {"Sec-Fetch-Site": "same-origin"}):
            response = client.post("/api/city/event.ics", headers=dict(self.NONE, **site), data=form)
            assert response.status_code == 200, response.text
            assert response.headers["content-type"].startswith("text/calendar") and "Jazz on the Roof" in response.text
        # A form on another site is still turned away, and no other route or method opened with it.
        for site in ("cross-site", "same-site", "none"):
            response = client.post("/api/city/event.ics", headers=dict(self.NONE, **{"Sec-Fetch-Site": site}), data=form)
            assert response.status_code == 403 and response.json()["rule"] == "csrf", site
        for method, path in (("DELETE", "/api/city/event.ics"), ("POST", "/api/city/venues/locate"), ("POST", "/api/search")):
            response = client.request(method, path, headers=dict(self.NONE, **{"Sec-Fetch-Site": "same-origin"}))
            assert response.status_code == 403 and response.json()["rule"] == "csrf", path


class TestBellUndo:
    """The bell's Undo for a Money action (review, Nov 13): POST
    /api/attention/act with op money-undo goes to apps.money.signals.undo."""

    def test_a_malformed_undo_is_refused(self, client):
        response = client.post("/api/attention/act", json={"op": "money-undo", "undo": {"of": "nope"}})
        assert response.status_code == 422, response.text

    def test_the_undo_reaches_money(self, client, monkeypatch):
        from apps.money import signals

        seen = []
        monkeypatch.setattr(signals, "undo", lambda payload: seen.append(payload) or {"undone": "bill", "stream_id": 3})
        undo = {"of": "bill", "stream_id": 3, "before": {"stream_id": 3}}
        response = client.post("/api/attention/act", json={"op": "money-undo", "undo": undo})
        assert response.status_code == 200, response.text
        assert response.json()["result"] == {"undone": "bill", "stream_id": 3} and seen == [undo]

    def test_a_gone_stream_is_a_404(self, client):
        response = client.post("/api/attention/act", json={"op": "money-undo",
                                                           "undo": {"of": "answer", "stream_id": 99999, "before": ""}})
        assert response.status_code == 404, response.text


class TestTheShellStaysInItsDirectory:
    """review Nov 15, server-deploy F12: `candidate.startswith(STATIC_DIR)` also
    accepted a sibling directory whose name starts the same (web/dist-demo)."""

    def test_a_sibling_with_the_same_prefix_is_not_served(self, tmp_path):
        import main

        dist = tmp_path / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "favicon.ico").write_text("icon")
        (tmp_path / "dist-demo").mkdir()
        (tmp_path / "dist-demo" / "api.json").write_text("{}")
        assert main._static_file(str(dist), "favicon.ico") == str((dist / "favicon.ico").resolve())
        assert main._static_file(str(dist), "../dist-demo/api.json") is None
        assert main._static_file(str(dist), "../../etc/passwd") is None
        assert main._static_file(str(dist), "") is None and main._static_file(str(dist), "assets") is None

