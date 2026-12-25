"""Test setup.

The app reads its configuration once at import, so the environment has to be
pointed at a scratch database before anything under app/ is imported.
"""

import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="date-night-tests-")
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["SCHEDULES_DB_PATH"] = os.path.join(_TMP, "schedules.db")
os.environ["TOKEN_PATH"] = os.path.join(_TMP, "token.json")
os.environ["APP_TIMEZONE"] = "America/New_York"
os.environ["SEED_ON_STARTUP"] = "true"
os.environ["SYNC_ON_STARTUP"] = "false"
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""
# Blank so the existing 3-tier test suite never hits the real default feeds
# over the network — see discoveries.py's run_discovery_pipeline, which
# skips the curated direct-source pass entirely when this is empty.
os.environ["DISCOVERY_DIRECT_FEED_URLS"] = ""
# Off by default in tests: the validation pass issues a second LLM call per
# batch, which would double-consume the call_free_provider mocks most
# pipeline tests sequence by call count. Validation tests opt in via
# monkeypatch.setattr(settings, "discovery_validation_enabled", True).
os.environ["DISCOVERY_VALIDATION_ENABLED"] = "false"
# Off for the same reason: with it on, every persisted active row without a
# solid date becomes research-eligible, and the extra fetch/provider calls
# break the many pipeline tests whose stubs are sequenced by call count.
# Research tests opt in via monkeypatch.setattr(settings, ...).
os.environ["DISCOVERY_RESEARCH_ENABLED"] = "false"
# Blank for the same reason as the direct feeds: the research pass asks each
# of these publishers' site search about every row it looks at, and a test
# that patches only fetch_google_news_rss would otherwise reach the real
# network. Tests exercising publisher search patch search_publisher_feed.
os.environ["DISCOVERY_RESEARCH_SEARCH_DOMAINS"] = ""
# Blank for the same reason again: the curated-page pass fetches real URLs
# directly, so leaving the defaults in place would put the whole suite on
# the network. Page tests set their own list via monkeypatch.
os.environ["DISCOVERY_PAGE_URLS"] = ""
os.environ["DISCOVERY_PAGE_URL_PATTERNS"] = ""
# Off unless a test opts in, so a real .env on a developer's machine can't
# quietly put the suite on the live web.
os.environ["WEB_SEARCH_SEARXNG_URL"] = ""
os.environ["BRAVE_SEARCH_API_KEY"] = ""
os.environ["TAVILY_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal, create_all  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_all  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db():
    create_all()
    session = SessionLocal()
    try:
        seed_all(session)
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _no_leftover_tasks():
    """A task registry per test.

    `core.tasks` is a module-level dict, so a finished run's result is still
    there for the next test to read — and a test asserting "no run has
    happened" would see the previous one's. Same reasoning as the search cache
    below: a singleton keyed on nothing is shared state between tests.
    """
    from core import tasks

    tasks.reset()
    yield
    tasks.reset()


@pytest.fixture(autouse=True)
def _isolated_search_cache(tmp_path, monkeypatch):
    """A cache per test, and never the real one.

    The cache is a module-level singleton keyed on a path from the environment,
    so without this a result stored by one test is served to the next — which
    is exactly the behavior the cache is *for*, and exactly what makes tests
    of the failover meaningless.
    """
    from app.services import web_search

    monkeypatch.setenv("SEARCH_CACHE_PATH", str(tmp_path / "search-cache.db"))
    web_search.reset_cache()
    yield
    web_search.reset_cache()


@pytest.fixture(autouse=True)
def _own_sync_memory(tmp_path, monkeypatch):
    """What the sync last agreed with Notion (notion-base.db, beside the schedules
    file) and the Needs-you notes, per test. Without it they were kept in ./data,
    where a row of one test was "agreed" for the next one's reused id."""
    from core import two_way

    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    monkeypatch.setattr(two_way, "_deleted", {})


@pytest.fixture(autouse=True)
def _no_alarm_sync_timers(monkeypatch):
    """A change to a night reconciles his calendar's alarms five seconds later
    on a timer thread (drop_alarms.after_change). In a test that thread would
    outlive the test that started it, so it is off unless a test opts in
    (tests/test_review_nov15.py keeps the real one)."""
    from app.services import drop_alarms

    monkeypatch.setattr(drop_alarms, "after_change", lambda: None)


# tests/support, loaded by path: `tests` also names other packages.
def _support(module):
    import importlib.util
    import pathlib
    import sys

    name = "superapp_" + module
    if name not in sys.modules:
        path = pathlib.Path(__file__).resolve().parents[3] / "tests" / "support" / (module + ".py")
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


def _network_guard():
    return _support("no_network")


_support("fake_notion")     # as `superapp_fake_notion`, for the sync's tests


no_real_network = _network_guard().no_real_network


def pytest_configure(config):
    config.addinivalue_line("markers", _network_guard().MARKER)
