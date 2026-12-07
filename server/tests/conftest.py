import pytest


# No real network: the repo-root conftest.py blocks it for the whole core run, both httpx
# transports (Nov 20).


@pytest.fixture(autouse=True, scope="session")
def test_host_is_allowed():
    """Starlette's TestClient calls itself `testserver`, a name the Host allow-list
    (core.access.host_allowed) would refuse with 421 like any other stranger. The
    deployment names its own hosts in ALLOWED_HOSTS; so does the suite. A test that
    is about the allow-list sets its own value with monkeypatch. Session-scoped, so
    class- and module-scoped fixtures that make requests see it too."""
    import os

    saved = os.environ.get("ALLOWED_HOSTS")
    os.environ["ALLOWED_HOSTS"] = "testserver"
    yield
    if saved is None:
        os.environ.pop("ALLOWED_HOSTS", None)
    else:
        os.environ["ALLOWED_HOSTS"] = saved


# Every database a section opens, and the switches that fill or sync one at startup.
SANDBOXED = ("DINING_DB_PATH", "KITCHEN_DB_PATH", "PUSH_DB_PATH", "SCHEDULES_DB_PATH", "TRIP_DB_PATH",
             "MONEY_DB_PATH", "MIRROR_DB_PATH", "CAREER_DB_PATH", "DIGEST_DIR")
QUIET = {"SEED_ON_STARTUP": "false", "BACKUP_ENABLED": "false", "MIRROR_SYNC_ENABLED": "false",
         "MONEY_SYNC_ENABLED": "false", "BRIEF_PUSH_ENABLED": "false", "MODEL_CHECK_ENABLED": "false"}


@pytest.fixture(autouse=True, scope="session")
def databases_are_never_the_checkouts(tmp_path_factory):
    """A section binds its database the first time anything imports it, and keeps that file for the
    rest of the process: dining's engine and settings are built when `app.database` is first imported.
    A module that boots the app points those variables at its own files, but only the *first* importer
    is heard. test_wiring.py imports every module to check its names, and with nothing set it bound
    dining to `./data/tracker.db` in the checkout, with seeding on; run before test_partner_access.py,
    the partner's "no scans" check read the 16 seeded scans in that file (Nov 19), and a run wrote into
    the checkout's own database. So whatever imports first, the files it gets are scratch ones and
    nothing seeds them. A module that sets its own values (all that boot the app do) still wins."""
    import os

    root = tmp_path_factory.mktemp("sandbox")
    wanted = {name: str(root / name.lower()) for name in SANDBOXED}
    wanted["DIGEST_DIR"] = str(root / "digests")
    wanted.update(QUIET)
    saved = {name: os.environ.get(name) for name in wanted}
    for name, value in wanted.items():
        os.environ.setdefault(name, value)
    yield
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
