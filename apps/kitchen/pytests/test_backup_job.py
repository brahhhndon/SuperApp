"""The nightly backup, as the scheduler sees it.

It was registered as `lambda: backup_store().create_all()`, which had two
problems sharing a root: `core/scheduler.py` decides whether a run succeeded by
whether the body *raised*, and a returned value is recorded as the success
message. So a target that failed was filed as a clean run, and the message the
schedules screen printed was a Python dict repr where every other job prints a
sentence.
"""

import pytest

from kitchen import main


class _Store:
    def __init__(self, results):
        self._results = results

    def create_all(self):
        return self._results


def test_a_clean_run_says_what_it_backed_up(monkeypatch):
    monkeypatch.setattr(main, "backup_store",
                        lambda: _Store({"recipes": {"ok": True, "name": "r.db"}}))
    message = main.run_backup_job()
    assert message == "backed up: recipes"
    # A sentence, not a repr — this is what a notification carries.
    assert not message.startswith("{")


def test_a_failed_target_makes_the_run_fail(monkeypatch):
    monkeypatch.setattr(main, "backup_store",
                        lambda: _Store({"recipes": {"ok": False, "message": "disk full"}}))
    with pytest.raises(main.BackupIncomplete) as caught:
        main.run_backup_job()
    assert "recipes" in str(caught.value)


def test_a_partial_failure_still_fails_the_run(monkeypatch):
    """One target working does not make the run a success — the whole point of
    a backup is the one that did not."""
    monkeypatch.setattr(main, "backup_store", lambda: _Store({
        "recipes": {"ok": True, "name": "r.db"},
        "photos": {"ok": False, "message": "disk full"},
    }))
    with pytest.raises(main.BackupIncomplete) as caught:
        main.run_backup_job()
    said = str(caught.value)
    assert "backed up: recipes" in said and "failed: photos" in said


def test_nothing_to_back_up_is_not_a_failure(monkeypatch):
    """A container nobody has written to yet. An every-night failure for
    something meant to be absent trains you to ignore the alert."""
    monkeypatch.setattr(main, "backup_store", lambda: _Store({}))
    assert main.run_backup_job() == "nothing to back up yet"
