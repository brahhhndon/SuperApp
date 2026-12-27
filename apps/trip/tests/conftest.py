import pytest


@pytest.fixture(autouse=True)
def no_scheduler(monkeypatch):
    """boot() starts the backup and the morning digest; a test suite should not."""
    monkeypatch.setenv("BACKUP_ENABLED", "false")
    monkeypatch.setenv("TRIP_DIGEST_ENABLED", "false")
    monkeypatch.setenv("TRIP_PUSH_ALERTS_ENABLED", "false")
    monkeypatch.setenv("TRIP_WATCH_ENABLED", "false")
    monkeypatch.setenv("TRIP_FLIGHTS_ENABLED", "false")


# No real network: the repo-root conftest.py blocks it for the whole core run, both httpx
# transports (Nov 20).


@pytest.fixture(autouse=True)
def one_google_calendar(monkeypatch):
    """The write calendar and the sign-in are Date Night's to say (its database, its token): fixed here."""
    from apps.trip import calendar_sync

    monkeypatch.setattr(calendar_sync, "CALENDAR", lambda: "primary")
    monkeypatch.setattr(calendar_sync, "CONNECTION", lambda: "")


@pytest.fixture(autouse=True)
def fresh_trip_config():
    """A trip's settings are kept for half a minute (config.py): not from one test into the next."""
    from apps.trip import config

    from apps.trip import trips

    config.clear_cache()
    trips.clear_caches()
    yield
    config.clear_cache()
    trips.clear_caches()
