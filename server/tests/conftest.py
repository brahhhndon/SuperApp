import atexit
import os
import pathlib
import shutil
import tempfile

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]


# No real network. The repo-root conftest.py blocks it for the whole core run, but server/pytest.ini
# makes server/ the root of a run of these files alone (`pytest server/tests/test_home.py`, and every
# run test_order_independence.py starts), and that never loads it. So the guard is bound here too.
def _network_guard():
    import importlib.util
    import sys

    name = "superapp_no_network"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, REPO / "tests" / "support" / "no_network.py")
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


no_real_network = _network_guard().no_real_network


def pytest_configure(config):
    config.addinivalue_line("markers", _network_guard().MARKER)
    config.addinivalue_line("markers", "sqlite_clock: compares a stamp SQLite's own clock wrote with Python's")


def _stand_in_build() -> str:
    """A folder shaped like web/dist: the real shell, pointing at one hashed script.

    server/main.py reads STATIC_DIR once, when it is imported. With web/dist as the default, 13 tests
    failed in a checkout with no build and the rest judged whatever build was lying there. What these
    tests check is how the server serves a build; web's own suites and Playwright check the build."""
    root = tempfile.mkdtemp(prefix="superapp-test-dist-")
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    dist = pathlib.Path(root)
    (dist / "assets").mkdir()
    shell = (REPO / "web" / "index.html").read_text(encoding="utf-8")
    assert "/src/main.jsx" in shell, "web/index.html no longer loads /src/main.jsx; fix the stand-in build"
    (dist / "index.html").write_text(shell.replace("/src/main.jsx", "/assets/index-T3stHash.js"), encoding="utf-8")
    (dist / "assets" / "index-T3stHash.js").write_text("export {};\n", encoding="utf-8")
    return root


# Before anything imports main. A caller that names a build is heard: scripts/unraid-test.sh passes the
# image's own.
os.environ.setdefault("STATIC_DIR", _stand_in_build())


@pytest.fixture(autouse=True, scope="session")
def test_host_is_allowed():
    """Starlette's TestClient calls itself `testserver`, a name the Host allow-list
    (core.access.host_allowed) would refuse with 421 like any other stranger. The
    deployment names its own hosts in ALLOWED_HOSTS; so does the suite. A test that
    is about the allow-list sets its own value with monkeypatch. Session-scoped, so
    class- and module-scoped fixtures that make requests see it too."""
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
