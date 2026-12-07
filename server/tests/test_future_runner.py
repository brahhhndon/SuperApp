"""scripts/test-in-the-future.sh says when a suite fails in the future (Nov 20).

It piped each pytest through `tail` inside a function that then ended with `echo`, so it exited 0
whatever happened, and it had no Money or Trip lines, the two suites with the most date logic. It
runs for real here, in a scratch directory, with stand-in interpreters that record what they ran."""

from __future__ import annotations

import os
import pathlib
import stat
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
RUNNER = ROOT / "scripts" / "test-in-the-future.sh"

_REPO_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY",
              "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR")


def _executable(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _repo(tmp_path: pathlib.Path, failing: str = "") -> pathlib.Path:
    repo = tmp_path / "repo"
    _executable(repo / "scripts" / "test-in-the-future.sh", RUNNER.read_text())
    # Each stand-in logs the paths it was asked to test, and fails for the one named.
    stand_in = (
        "#!/bin/bash\n"
        'echo "$@" >> "$(dirname "$0")/../../ran.log"\n'
        f'case "$*" in *"{failing or "nothing-fails"}"*) echo "1 failed in 0.1s"; exit 1 ;; esac\n'
        'echo "3 passed in 0.1s"\n')
    for venv in (".venv", "apps/dining/.venv", "apps/city/.venv", "apps/kitchen/.venv-py"):
        _executable(repo / venv / "bin" / "python", stand_in)
    probe = repo / ".venv" / "bin" / "python"
    try:
        subprocess.run([str(probe)], timeout=10, check=True, capture_output=True)
    except OSError:
        pytest.skip("this tmp directory is mounted noexec (the image's tmpfs), so stand-in venvs can't run")
    return repo


def _run(repo: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in _REPO_VARS and k != "FUTURE_PYTHON"}
    return subprocess.run(["bash", "scripts/test-in-the-future.sh", *args], cwd=repo, capture_output=True,
                          text=True, timeout=60, env=env)


def _ran(repo: pathlib.Path) -> str:
    logs = list(repo.rglob("ran.log"))
    return "".join(p.read_text() for p in logs)


def test_a_suite_that_fails_in_the_future_fails_the_run(tmp_path):
    repo = _repo(tmp_path, failing="apps/money")
    run = _run(repo, "45")
    assert run.returncode == 1, run.stdout + run.stderr
    assert "money FAILED at +45 days" in run.stdout


def test_money_and_trip_are_run(tmp_path):
    repo = _repo(tmp_path)
    run = _run(repo, "45")
    assert run.returncode == 0, run.stdout + run.stderr
    ran = _ran(repo)
    assert "apps/money" in ran and "apps/trip" in ran, ran


def test_a_suite_with_no_virtualenv_is_not_a_pass(tmp_path):
    repo = _repo(tmp_path)
    (repo / "apps" / "city" / ".venv" / "bin" / "python").unlink()
    run = _run(repo, "45", "city")
    assert run.returncode == 1, run.stdout + run.stderr
    assert "no virtualenv" in run.stdout
