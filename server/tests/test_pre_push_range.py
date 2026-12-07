"""pre-push checks what is pushed, for every ref pushed (Nov 20; second review the same night).

Three holes: the checks ran on the working tree, so a broken commit pushed with its fix unstaged
passed; the loop over pushed refs kept only the last ref's range, so `git push origin dining trip`
ran Playwright for Trip's routes alone; and a new branch with no base on main diffed one commit
against the working tree. The hook runs for real here, in a scratch repository, with stand-ins for
check-all.sh, npm and npx that record what they were asked.

The second review found the rest: every check ran on HEAD whatever was pushed, so `git push origin
dining trip` from trip tested trip only; an untracked module counted as clean; a deletion or a tag push
ran every suite (or was refused on a dirty tree); and audit-lock's exit 2, which the hook let through,
also came from a found advisory, a missing script and an empty lock."""

from __future__ import annotations

import os
import pathlib
import shutil
import stat
import subprocess
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOK = ROOT / "scripts" / "git-hooks" / "pre-push"
ZERO = "0" * 40

_REPO_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY",
              "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR")

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="no git here (the image); the hooks run where git is")


def _executable(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _git(repo, *args, env):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=env).stdout.strip()


def _commit(repo, path, env, text="x\n"):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    _git(repo, "add", path, env=env)
    _git(repo, "commit", "-q", "-m", path, env=env)
    return _git(repo, "rev-parse", "HEAD", env=env)


@pytest.fixture
def repo(tmp_path):
    repo, bin_dir = tmp_path / "repo", tmp_path / "bin"
    env = {k: v for k, v in os.environ.items() if k not in _REPO_VARS}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com", PATH=f"{bin_dir}{os.pathsep}{env.get('PATH', '')}")
    _git(tmp_path, "init", "-q", "-b", "main", str(repo), env=env)
    _executable(repo / "scripts" / "git-hooks" / "pre-push", HOOK.read_text())
    ran = tmp_path / "check-all.log"
    _executable(repo / "scripts" / "check-all.sh", f'#!/bin/bash\necho ran >> "{ran}"\necho all pass\n')
    # The audit stand-in exits with whatever the test leaves in audit-exit (0 when there is none).
    (repo / "scripts" / "audit-lock.py").write_text(
        "import pathlib, sys\nprint('audit stand-in')\n"
        f"p = pathlib.Path({str(tmp_path / 'audit-exit')!r})\n"
        "sys.exit(int(p.read_text()) if p.exists() else 0)\n")
    (repo / "web").mkdir()
    log = tmp_path / "npx.log"
    _executable(bin_dir / "npm", "#!/bin/bash\nexit 0\n")
    _executable(bin_dir / "npx", f'#!/bin/bash\necho "$*" >> "{log}"\n')
    # A stand-in gh: a passing hook posts its commit status through it (Dec 7). The real one, on PATH,
    # tried to post for these scratch commits for two minutes each.
    _executable(bin_dir / "gh", f'#!/bin/bash\necho "$*" >> "{tmp_path / "gh.log"}"\n')
    env["TMPDIR"] = str(tmp_path)
    # Committed, so the working tree is clean; the hook copies are what runs.
    _git(repo, "add", "-A", env=env)
    _git(repo, "commit", "-q", "-m", "base", env=env)
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD", env=env)
    return repo, env, log


def _ran_suites(repo) -> bool:
    return (repo.parent / "check-all.log").exists()


def _push(repo, env, lines):
    return subprocess.run(["bash", "scripts/git-hooks/pre-push", "origin", "url"], cwd=repo, input="".join(lines),
                          capture_output=True, text=True, timeout=60, env=env)


@needs_git
def test_every_pushed_ref_decides_the_routes(repo):
    # One commit pushed to two branches: the new branch's range covers dining and trip, the other only
    # trip. Keeping the last ref's range alone ran Playwright for Trip's routes.
    repo, env, log = repo
    _git(repo, "checkout", "-q", "-b", "trip", env=env)
    dining = _commit(repo, "web/src/sections/dining/a.js", env)
    trip = _commit(repo, "web/src/sections/trip/a.js", env)

    run = _push(repo, env, [f"refs/heads/trip {trip} refs/heads/trip-copy {ZERO}\n",
                            f"refs/heads/trip {trip} refs/heads/trip {dining}\n"])

    assert run.returncode == 0, run.stdout + run.stderr
    asked = log.read_text()
    assert "--grep date-night|trip" in asked, asked


@needs_git
def test_a_pushed_branch_that_is_not_checked_out_is_refused(repo):
    # `git push origin dining trip` with trip checked out ran every suite on trip; dining went out untested.
    repo, env, log = repo
    base = _git(repo, "rev-parse", "HEAD", env=env)
    _git(repo, "checkout", "-q", "-b", "dining", env=env)
    dining = _commit(repo, "web/src/sections/dining/a.js", env)
    _git(repo, "checkout", "-q", "-b", "trip", base, env=env)
    trip = _commit(repo, "web/src/sections/trip/a.js", env)

    run = _push(repo, env, [f"refs/heads/dining {dining} refs/heads/dining {ZERO}\n",
                            f"refs/heads/trip {trip} refs/heads/trip {base}\n"])

    assert run.returncode == 1, run.stdout + run.stderr
    assert "refs/heads/dining" in run.stderr and "one branch at a time" in run.stderr
    assert not _ran_suites(repo) and not log.exists()


@needs_git
def test_pushing_an_older_commit_of_the_checked_out_branch_is_refused(repo):
    # `git push origin HEAD~1:main`: the suites ran on HEAD, a commit that isn't pushed.
    repo, env, log = repo
    older = _commit(repo, "web/src/sections/trip/a.js", env)
    _commit(repo, "web/src/sections/trip/b.js", env)

    run = _push(repo, env, [f"HEAD~1 {older} refs/heads/main {ZERO}\n"])

    assert run.returncode == 1, run.stdout + run.stderr
    assert "not the checked-out commit" in run.stderr
    assert not _ran_suites(repo)


@needs_git
def test_a_deletion_runs_nothing_even_on_a_dirty_tree(repo):
    repo, env, log = repo
    (repo / "scripts" / "check-all.sh").write_text("#!/bin/bash\necho edited, not committed\n")

    run = _push(repo, env, [f"(delete) {ZERO} refs/heads/fix20-dining {'a' * 40}\n"])

    assert run.returncode == 0, run.stdout + run.stderr
    assert "nothing to check" in run.stderr
    assert not _ran_suites(repo) and not log.exists()


@needs_git
def test_a_tag_only_push_runs_nothing(repo):
    repo, env, log = repo
    head = _git(repo, "rev-parse", "HEAD", env=env)
    _git(repo, "tag", "v1", env=env)
    _git(repo, "checkout", "-q", "-b", "elsewhere", env=env)
    _commit(repo, "web/src/sections/trip/a.js", env)

    run = _push(repo, env, [f"refs/tags/v1 {head} refs/tags/v1 {ZERO}\n"])

    assert run.returncode == 0, run.stdout + run.stderr
    assert not _ran_suites(repo)


@needs_git
def test_a_branch_pushed_with_a_tag_is_still_checked(repo):
    repo, env, log = repo
    head = _commit(repo, "web/src/sections/trip/a.js", env)
    _git(repo, "tag", "v1", env=env)

    run = _push(repo, env, [f"refs/tags/v1 {head} refs/tags/v1 {ZERO}\n",
                            f"refs/heads/main {head} refs/heads/main {ZERO}\n"])

    assert run.returncode == 0, run.stdout + run.stderr
    assert _ran_suites(repo) and "--grep trip" in log.read_text()


@needs_git
def test_an_untracked_file_refuses_the_push(repo):
    # A module the commit imports but nobody `git add`ed: green here from disk, an ImportError in CI.
    repo, env, log = repo
    head = _commit(repo, "apps/money/uses.py", env, text="from apps.money import newthing\n")
    (repo / "apps" / "money" / "newthing.py").write_text("x = 1\n")

    run = _push(repo, env, [f"refs/heads/main {head} refs/heads/main {ZERO}\n"])

    assert run.returncode == 1, run.stdout + run.stderr
    assert "?? apps/money/newthing.py" in run.stderr and "refused" in run.stderr
    assert not _ran_suites(repo)


@needs_git
def test_an_ignored_file_does_not_refuse_the_push(repo):
    repo, env, log = repo
    (repo / ".gitignore").write_text("*.log\n")
    head = _commit(repo, ".gitignore", env, text="*.log\n")
    (repo / "e2e-run.log").write_text("noise\n")

    run = _push(repo, env, [f"refs/heads/main {head} refs/heads/main {ZERO}\n"])

    assert run.returncode == 0, run.stdout + run.stderr


@needs_git
@pytest.mark.parametrize("code, passes", [(0, True), (3, True), (1, False), (2, False)])
def test_only_could_not_ask_osv_lets_the_audit_go_on(repo, code, passes):
    # 2 is what Python exits with when it can't open the script, and it used to mean "no network".
    repo, env, log = repo
    (repo.parent / "audit-exit").write_text(str(code))
    head = _git(repo, "rev-parse", "HEAD", env=env)

    run = _push(repo, env, [f"refs/heads/main {head} refs/heads/main {ZERO}\n"])

    assert (run.returncode == 0) is passes, run.stdout + run.stderr
    if not passes:
        assert "audit stand-in" in run.stdout + run.stderr and "blocked" in run.stderr


@needs_git
def test_a_missing_audit_script_blocks_and_says_so(repo):
    repo, env, log = repo
    _git(repo, "rm", "-q", "scripts/audit-lock.py", env=env)
    _git(repo, "commit", "-q", "-m", "no audit", env=env)
    head = _git(repo, "rev-parse", "HEAD", env=env)

    run = _push(repo, env, [f"refs/heads/main {head} refs/heads/main {ZERO}\n"])

    assert run.returncode == 1, run.stdout + run.stderr
    assert "audit-lock.py is missing" in run.stderr


@needs_git
def test_tracked_changes_not_in_the_push_refuse_it(repo):
    repo, env, log = repo
    head = _commit(repo, "web/src/sections/trip/a.js", env)
    (repo / "web" / "src" / "sections" / "trip" / "a.js").write_text("the fix, unstaged\n")

    run = _push(repo, env, [f"refs/heads/main {head} refs/heads/main {ZERO}\n"])

    assert run.returncode == 1, run.stdout + run.stderr
    assert "web/src/sections/trip/a.js" in run.stderr and "refused" in run.stderr
    assert not log.exists()


@needs_git
def test_a_new_branch_with_no_base_counts_the_files_it_has(repo):
    # It diffed the one commit against the working tree, which is clean here: no files, no Playwright.
    repo, env, log = repo
    _git(repo, "update-ref", "-d", "refs/remotes/origin/main", env=env)
    _git(repo, "checkout", "-q", "--orphan", "fresh", env=env)
    head = _commit(repo, "web/src/sections/trip/b.js", env)

    run = _push(repo, env, [f"refs/heads/fresh {head} refs/heads/fresh {ZERO}\n"])

    assert run.returncode == 0, run.stdout + run.stderr
    asked = log.read_text()
    assert "playwright test" in asked and "--grep trip" in asked, asked


@needs_git
def test_a_passing_push_posts_the_local_status_for_the_pushed_commit(repo):
    # The hook's pass shows on the pull request as its own status.
    repo, env, _ = repo
    head = _commit(repo, "server/a.py", env)

    run = _push(repo, env, [f"refs/heads/main {head} refs/heads/main {ZERO}\n"])

    assert run.returncode == 0, run.stdout + run.stderr
    gh_log = repo.parent / "gh.log"
    for _ in range(100):      # the detached poster waits 3 s before its first try
        if gh_log.exists():
            break
        time.sleep(0.1)
    posted = gh_log.read_text()
    assert f"repos/{{owner}}/{{repo}}/statuses/{head}" in posted, posted
    assert "context=local: pre-push" in posted and "state=success" in posted, posted


@needs_git
def test_a_blocked_push_posts_no_status(repo):
    repo, env, _ = repo
    head = _commit(repo, "server/a.py", env)
    (repo.parent / "audit-exit").write_text("2")

    run = _push(repo, env, [f"refs/heads/main {head} refs/heads/main {ZERO}\n"])

    assert run.returncode == 1
    time.sleep(4)
    assert not (repo.parent / "gh.log").exists()
