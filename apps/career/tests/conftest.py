import pytest


@pytest.fixture(autouse=True)
def no_scheduler_outlives_its_test():
    """Career's tests start real schedulers: they set `backups._scheduler` to None and boot, and
    `start_scheduler` builds a new one and registers it in `core.schedules`. monkeypatch puts the old
    `_scheduler` back afterwards, but the new one kept running and stayed in the process's registry, so
    a later module that lists every scheduler (test_merged's schedules API) found career's jobs twice,
    or nineteen times, and `find()` answered with a stale copy (Nov 19, shuffled module order). Every
    scheduler a test registers is shut down and forgotten when it ends."""
    from core import schedules

    before = list(schedules._registry)
    yield
    for scheduler in [s for s in list(schedules._registry) if s not in before]:
        scheduler.shutdown()
        schedules.unregister(scheduler)


@pytest.fixture(autouse=True)
def schedules_are_kept_in_scratch(tmp_path, monkeypatch):
    """A started scheduler writes its runs and reads saved overrides in `core.schedules`' database,
    which defaults to data/schedules.db under the working directory: run from the checkout, that was the
    checkout's own file (Nov 19). A test that names its own still wins."""
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
