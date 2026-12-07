"""A blocked commit shows the failure that blocked it (Nov 19).

pre-commit ran `check-all.sh --quick` with its output thrown away and, only when that failed, ran it a
second time to print the tail. A test that failed once and not again blocked the commit twice while the
printed rerun said "all 4 suites pass", so nobody could see what had failed. The hook now keeps the
first run's output and shows it, and check-all.sh keeps each failing suite's whole output in a file,
because its summary names a test but not why it failed.

Both scripts run for real here, in scratch directories, with stand-ins for the suites."""

from __future__ import annotations

import os
import pathlib
import shutil
import stat
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOK = ROOT / "scripts" / "git-hooks" / "pre-commit"
CHECK_ALL = ROOT / "scripts" / "check-all.sh"

# The same as test_verify_deploy_checks.py: a hook runs this suite with these pointing at the
# repository being committed, and a `git` here must act on the scratch repository instead.
_REPO_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY",
              "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR")


def _env(tmp: pathlib.Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in _REPO_VARS}
    env["TMPDIR"] = str(tmp)
    return env


def _executable(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _kept(tmp: pathlib.Path, prefix: str) -> list:
    return sorted(p for p in tmp.iterdir() if p.name.startswith(prefix))


# The hooks run on a Mac with git, never in the image, which has no git and mounts /tmp noexec
# (scripts/unraid-test.sh runs the suites there). Skipped there, as the tools they drive are absent.
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="no git here (the image); the hooks run where git is")


def _runs_scripts_in(directory: pathlib.Path) -> bool:
    probe = directory / "probe.sh"
    probe.write_text("#!/bin/sh\nexit 0\n")
    probe.chmod(0o755)
    try:
        return subprocess.run([str(probe)], timeout=10).returncode == 0
    except OSError:
        return False
    finally:
        probe.unlink()


@needs_git
def test_a_first_pass_that_fails_once_is_what_the_blocked_commit_shows(tmp_path):
    repo, tmp = tmp_path / "repo", tmp_path / "tmp"
    tmp.mkdir()
    env = _env(tmp)
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    _executable(repo / "scripts" / "git-hooks" / "pre-commit", HOOK.read_text())
    _executable(repo / "scripts" / "privacy-check.py", (HOOK.parents[1] / "privacy-check.py").read_text())
    # A suite that fails on its first run only, like the one on Nov 19.
    _executable(repo / "scripts" / "check-all.sh", (
        "#!/bin/bash\n"
        'if [ ! -e "$(dirname "$0")/ran" ]; then touch "$(dirname "$0")/ran"\n'
        '  echo "── core     FAILED"\n'
        '  echo "     FAILED server/tests/test_x.py::test_once - assert 16 == 0"\n'
        '  echo "  FAILING: core"; exit 1\n'
        "fi\n"
        'echo "  all 4 suites pass"\n'))
    (repo / "a.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True, env=env)

    run = subprocess.run(["bash", "scripts/git-hooks/pre-commit"], cwd=repo, capture_output=True, text=True,
                         timeout=60, env=env)
    shown = run.stdout + run.stderr

    assert run.returncode == 1, shown
    assert "test_x.py::test_once - assert 16 == 0" in shown, shown
    assert "all 4 suites pass" not in shown, shown
    kept = _kept(tmp, "pre-commit-failed.")
    assert len(kept) == 1 and "test_once" in kept[0].read_text(), shown
    assert str(kept[0]) in shown


@needs_git
def test_a_passing_commit_leaves_no_file_behind(tmp_path):
    repo, tmp = tmp_path / "repo", tmp_path / "tmp"
    tmp.mkdir()
    env = _env(tmp)
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    _executable(repo / "scripts" / "git-hooks" / "pre-commit", HOOK.read_text())
    _executable(repo / "scripts" / "privacy-check.py", (HOOK.parents[1] / "privacy-check.py").read_text())
    _executable(repo / "scripts" / "check-all.sh", '#!/bin/bash\necho "  all 4 suites pass"\n')
    (repo / "a.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True, env=env)

    run = subprocess.run(["bash", "scripts/git-hooks/pre-commit"], cwd=repo, capture_output=True, text=True,
                         timeout=60, env=env)

    assert run.returncode == 0, run.stdout + run.stderr
    assert list(tmp.iterdir()) == []


def test_check_all_keeps_a_failing_suites_whole_output(tmp_path):
    """The summary names the test; the kept file has the assertion that says why."""
    if not _runs_scripts_in(tmp_path):
        pytest.skip("this tmp directory is mounted noexec (the image's tmpfs), so stand-in venvs can't run")
    repo, tmp = tmp_path / "repo", tmp_path / "tmp"
    tmp.mkdir()
    _executable(repo / "scripts" / "check-all.sh", CHECK_ALL.read_text())
    passing = '#!/bin/bash\necho "3 passed in 0.1s"\n'
    for venv in ("apps/dining/.venv", "apps/city/.venv", "apps/kitchen/.venv-py"):
        _executable(repo / venv / "bin" / "python", passing)
    _executable(repo / ".venv" / "bin" / "python", (
        "#!/bin/bash\n"
        'echo "E   assert [{\'checked_by\': \'seed\'}] == []"\n'
        'echo "FAILED server/tests/test_x.py::test_scans - assert [...] == []"\n'
        'echo "1 failed, 2 passed in 0.1s"; exit 1\n'))
    env = _env(tmp)
    env["PATH"] = os.pathsep.join([os.path.dirname(shutil.which("git") or "/usr/bin/git"), "/usr/bin", "/bin"])

    run = subprocess.run(["bash", "scripts/check-all.sh", "--quick"], cwd=repo, capture_output=True, text=True,
                         timeout=60, env=env)
    shown = run.stdout + run.stderr

    assert run.returncode == 1, shown
    assert "FAILED server/tests/test_x.py::test_scans" in shown
    kept = _kept(tmp, "check-all-core.")
    assert len(kept) == 1, shown
    assert "checked_by': 'seed'" in kept[0].read_text() and str(kept[0]) in shown
    assert _kept(tmp, "check-all-dining.") == []
