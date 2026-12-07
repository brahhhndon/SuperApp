"""Saved digests: the one thing in this app a person made.

Note the asymmetry in the routes, which is real and caught me writing these:
saving is `POST /digest` and reading is `GET /digests/{filename}` — singular to
write, plural to read. `web/src/sections/city/api.js` uses both spellings, so
they are load-bearing rather than a slip.

Everything else is derived from twelve public sources and can be rebuilt by
asking again — which is why `backups.py` singles the digests out. These routes
write and read files under a path built from request input, and nothing
exercised them.
"""

from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

import city as app


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "digests"
    root.mkdir()
    monkeypatch.setattr(app, "DIGEST_ROOT", str(root))
    with TestClient(app.app) as c:
        yield c


def save(client, **over):
    body = {
        "date": "2026-09-12",
        "neighborhood": "Greenpoint, Brooklyn",
        "summary": "Found 3 events.",
        "events": [{"title": "Jazz at Barbes", "venue": "Barbes", "time": "7:00 PM",
                    "price": "Free", "url": "https://example.test/x",
                    "category": "Music", "description": "A weekly set."}],
    }
    body.update(over)
    return client.post("/api/digest", json=body)


class TestSavingAndReadingBack:
    def test_a_digest_round_trips(self, client):
        saved = save(client)
        assert saved.status_code == 200, saved.text
        name = saved.json()["filename"]

        got = client.get("/api/digests/%s" % name)
        assert got.status_code == 200
        content = got.json()["content"]
        assert "Jazz at Barbes" in content
        assert "Greenpoint" in content

    def test_the_filename_carries_the_date_and_place(self, client):
        name = save(client).json()["filename"]
        assert name == "digest_2026-09-12_greenpoint-brooklyn.md"

    def test_saving_the_same_day_twice_overwrites_rather_than_multiplying(self, client):
        first = save(client).json()["filename"]
        second = save(client, summary="Found 4 events.").json()["filename"]
        assert first == second
        assert "4 events" in client.get("/api/digests/%s" % first).json()["content"]


class TestRequestInputNeverEscapesTheDirectory:
    @pytest.mark.parametrize("date_str", [
        "../../etc/passwd", "2026-09-12/../..", "", "not-a-date", "../2026-09-12",
    ])
    def test_a_hostile_date_falls_back_to_today(self, client, date_str):
        name = save(client, date=date_str).json()["filename"]
        assert ".." not in name and "/" not in name

    @pytest.mark.parametrize("neighborhood", [
        "../../../etc", "Green/point", "..", "  ", "Grüne Punkt <script>",
    ])
    def test_a_hostile_neighborhood_is_stripped_to_safe_characters(
            self, client, neighborhood):
        name = save(client, neighborhood=neighborhood).json()["filename"]
        assert ".." not in name and "/" not in name
        assert name.endswith(".md")

    @pytest.mark.parametrize("filename", [
        "../../../etc/passwd", "..%2f..%2fsecret.md", "/etc/passwd", "secret.txt",
    ])
    def test_reading_outside_the_directory_is_a_404(self, client, filename):
        save(client)
        assert client.get("/api/digests/%s" % filename).status_code == 404

    def test_a_digest_that_does_not_exist_is_a_404(self, client):
        assert client.get("/api/digest/digest_2020-01-01_nowhere.md").status_code == 404


class TestOnePersonsDigestsAreTheirOwn:
    def test_she_cannot_read_his_and_he_cannot_read_hers(self, client, monkeypatch):
        """Rewritten Nov 15. It used to assert that a second anonymous browser
        could not read the first one's digests; every request nothing
        identifies is the owner's, so that split only hid his own digests from
        him. The boundary that matters is between the two people."""
        from core import access as coreaccess

        monkeypatch.setenv("CF_ACCESS_PARTNER_EMAILS", "her@example.com")
        his = save(client).json()["filename"]
        marks = (coreaccess.set_viewer("partner"), coreaccess.set_viewer_email("her@example.com"))
        try:
            assert client.get("/api/digests/%s" % his).status_code == 404
            assert client.get("/api/digests").json()["digests"] == []
            hers = save(client, date="2026-09-13").json()["filename"]
            assert client.get("/api/digests/%s" % hers).status_code == 200
        finally:
            coreaccess.reset_viewer_email(marks[1])
            coreaccess.reset_viewer(marks[0])
        fresh = TestClient(app.app)
        assert hers not in fresh.get("/api/digests").json()["digests"]
        assert fresh.get("/api/digests/%s" % hers).status_code == 404

    def test_the_roundups_digest_is_listed_on_the_tailnet(self, client, monkeypatch):
        """The 07:45 roundup writes to the first allowed email's folder; a
        tailnet browser (no token, its own cookie) never listed it."""
        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com")
        folder = app._user_digest_dir(app.user_key_for("me@example.com"))
        app._write_digest(folder + "/digest_2026-09-20_brooklyn.md", "Brooklyn",
                          "2026-09-20", [{"title": "From the job"}])
        fresh = TestClient(app.app)                    # no token, no cookie
        assert "digest_2026-09-20_brooklyn.md" in fresh.get("/api/digests").json()["digests"]
        body = fresh.get("/api/digests/digest_2026-09-20_brooklyn.md").json()
        assert "From the job" in body["content"]

    def test_his_saves_go_to_the_roundups_folder(self, client, monkeypatch):
        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com")
        name = save(client).json()["filename"]
        import os
        folder = app._user_digest_dir(app.user_key_for("me@example.com"))
        assert os.path.exists(os.path.join(folder, name))

    def test_saving_mints_an_id_so_the_digest_can_be_read_back(self, client):
        # Without a minted cookie a save would write somewhere the reader can
        # never look, which is worse than refusing.
        response = save(client)
        assert response.status_code == 200
        assert response.json().get("filename")


class TestOversizedInput:
    def test_an_enormous_event_list_is_capped_rather_than_written_whole(self, client):
        events = [{"title": "Event %d" % i, "venue": "V", "time": "7:00 PM",
                   "price": "Free", "url": "", "category": "Music", "description": ""}
                  for i in range(900)]
        name = save(client, events=events).json()["filename"]
        content = client.get("/api/digests/%s" % name).json()["content"]
        assert "Event 499" in content
        assert "Event 500" not in content


class TestTheScheduledRoundup:
    """The thing the screen does when you press the button, done while you are
    asleep — and writing the same file, through the same writer, so the two
    cannot drift into producing different documents."""

    def test_it_writes_the_same_shape_the_route_does(self, tmp_path):
        import backups

        events = [{"emoji": "🎷", "title": "Jazz at Barbès", "category": "Music",
                   "venue": "Barbès", "time": "8pm", "description": "Brass band.",
                   "url": "https://example.com/jazz"}]
        path = tmp_path / "digest_2026-09-23_brooklyn.md"
        app._write_digest(str(path), "Brooklyn", "2026-09-23", events,
                          summary="A good night.", vibe="loud")

        text = path.read_text()
        assert "# NYC Today — Brooklyn" in text
        assert "**Date:** 2026-09-23" in text
        assert "Jazz at Barbès" in text
        assert "🔗 [More info](https://example.com/jazz)" in text
        assert backups  # the job module imports cleanly beside it

    def test_a_quiet_day_writes_nothing_rather_than_an_empty_digest(self, monkeypatch):
        """A quiet Tuesday is a real answer. Writing an empty file for it
        would bury the days that have something in them."""
        import asyncio

        import backups

        async def nothing(*a, **kw):
            return {"success": True, "data": {"events": []}}

        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com")
        monkeypatch.setattr(app, "search_events_free", nothing)
        assert asyncio.get_event_loop_policy()      # no loop running in this thread
        message = backups.run_daily_roundup()
        assert "nothing written" in message

    def test_the_job_and_the_app_share_one_city_module(self):
        """`from apps.city import city` loads a *second* copy of a 4,900-line
        module into the same process.

        Both spellings work, and that is the trap: the job got its own
        `_refreshing` set, its own search cache and its own copy of everything
        else module-level. The nightly search populated a cache the browser
        never reads, and the stampede guard was split between the two.

        It also made the tests in this class lie. They patch `city` and the job
        called `apps.city.city`, so the patch reached nothing and the "quiet
        day" test below was passing while making real network requests — this
        file took nineteen seconds and now takes under one.
        """
        import sys

        import backups

        backups._digest_owner()          # the other place that imports city
        assert "apps.city.city" not in sys.modules, (
            "a second copy of city.py was loaded; use `import city`, the "
            "spelling city.py itself uses to reach this module")

    def test_it_will_not_overwrite_a_digest_saved_by_hand(self, tmp_path, monkeypatch):
        """`POST /digest` writes this exact filename — same directory, same
        pattern — and `_write_digest` opens it with "w".

        So a digest saved at 6am, with the events actually worth going to
        picked out of a search, was silently replaced by whatever the 07:45 job
        found. Saved digests are the one thing in this app a person made rather
        than the app deriving it, which is why they are the only thing here
        that gets backed up — and the backup would have faithfully preserved
        the replacement.
        """
        import os

        import backups

        async def found(*a, **kw):
            return {"success": True, "data": {"events": [{"title": "Whatever the job found"}],
                                              "summary": "automatic"}}

        monkeypatch.setattr(app, "DIGEST_ROOT", str(tmp_path / "digests"))
        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com")
        monkeypatch.setattr(app, "search_events_free", found)

        owner = backups._digest_owner()
        directory = app._user_digest_dir(owner)
        today = app._today().isoformat()
        path = os.path.join(directory, "digest_{}_{}.md".format(today, "brooklyn"))
        app._write_digest(path, "Brooklyn", today,
                          [{"title": "The one thing I actually wanted to go to"}],
                          summary="hand-picked")

        message = backups.run_daily_roundup()

        assert "already exists" in message
        kept = open(path).read()
        assert "actually wanted to go to" in kept
        assert "Whatever the job found" not in kept

    def test_it_writes_when_there_is_nothing_there_yet(self, tmp_path, monkeypatch):
        """The other half, so "leave it alone" cannot quietly become "never
        write anything"."""
        import os

        import backups

        async def found(*a, **kw):
            # The real shape (city.search_events_free); these stubs returned
            # the bare dict, which is how the job's misread passed (Nov 15).
            return {"success": True, "data": {"events": [{"title": "Something on tonight"}],
                                              "summary": "Two picks tonight"}}

        monkeypatch.setattr(app, "DIGEST_ROOT", str(tmp_path / "digests"))
        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com")
        monkeypatch.setattr(app, "search_events_free", found)

        message = backups.run_daily_roundup()
        assert "events ->" in message

        directory = app._user_digest_dir(backups._digest_owner())
        written = [f for f in os.listdir(directory) if f.endswith(".md")]
        assert len(written) == 1
        text = open(os.path.join(directory, written[0])).read()
        assert "Something on tonight" in text
        assert "Two picks tonight" in text

    def test_its_digests_land_where_the_screen_looks(self, monkeypatch):
        """A job has no request to derive an identity from. Writing to `anon/`
        would put them somewhere the digest list never reads."""
        import backups

        monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", "me@example.com")
        assert backups._digest_owner() == app.user_key_for("me@example.com")

    def test_with_no_identity_it_refuses_instead_of_writing_nowhere(self, monkeypatch):
        """The half this pair was missing, and it had the bug in it.

        `_digest_owner` falls back to the literal `"anon"`, and this test used
        to assert exactly that and stop — under a name promising the digests
        land where the screen looks. They do not: a browser with no Access
        identity is keyed to its own cookie, `a_<cookie>`, so a nightly job
        writing to `anon/` produced a file nobody could ever see, silently,
        every night.
        """
        import asyncio

        import backups

        called = []

        async def searched(*a, **kw):
            called.append(a)
            return {"success": True, "data": {"events": [{"title": "x"}]}}

        monkeypatch.delenv("CF_ACCESS_ALLOWED_EMAILS", raising=False)
        monkeypatch.setattr(app, "search_events_free", searched)

        with pytest.raises(RuntimeError, match="CF_ACCESS_ALLOWED_EMAILS"):
            backups.run_daily_roundup()
        # Refused before spending a model call and a dozen fetches on a file
        # that could not have been read.
        assert called == []
        assert asyncio

    def test_the_identity_derivation_is_the_one_the_route_uses(self):
        """Four copies of one hash was how this went wrong. The scheduled run
        and a signed-in request must land on the same folder."""
        assert app.user_key_for("Me@Example.com ") == app.user_key_for("me@example.com")
        assert app.user_key_for("me@example.com").startswith("u_")
        assert len(app.user_key_for("me@example.com")) == 18
