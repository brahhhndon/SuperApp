"""scripts/privacy-check.py: a commit carrying a deny-listed value is refused (Dec 7).

The repository is public. The check reads a deny list kept outside it and refuses
staged lines, staged file names and commit messages that match an entry, naming
where and which entry but never the value.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "privacy-check.py"
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
_REPO_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY",
              "GIT_COMMON_DIR")


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    env = {k: v for k, v in os.environ.items() if k not in _REPO_VARS}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com", SUPERAPP_DENYLIST=str(tmp_path / "deny.txt"))
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=env)
    (tmp_path / "deny.txt").write_text("# names\nQuillon\n\n4,321\nre:ZZ-[0-9]{4}\n")
    return repo, env


def _run(repo, env, *args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], cwd=repo, env=env,
                          capture_output=True, text=True)


def _stage(repo, env, name, text):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    subprocess.run(["git", "add", name], cwd=repo, env=env, check=True)


@needs_git
def test_a_staged_line_with_a_listed_name_is_refused_without_echoing_it(repo):
    repo, env = repo
    _stage(repo, env, "a.py", "ok = 1\nwho = 'quillon'\n")
    run = _run(repo, env, "--staged")
    assert run.returncode == 1
    assert "a.py:2: deny-list entry 2" in run.stderr
    assert "uillon" not in run.stderr.lower()


@needs_git
def test_whole_words_and_regular_expressions(repo):
    repo, env = repo
    _stage(repo, env, "a.txt", "Quillonesque and 14,321.50 are fine\n")
    assert _run(repo, env, "--staged").returncode == 0
    _stage(repo, env, "b.txt", "rent was 4,321 a month\nbooked ZZ-1234\n")
    run = _run(repo, env, "--staged")
    assert run.returncode == 1
    assert "b.txt:1: deny-list entry 4" in run.stderr and "b.txt:2: deny-list entry 5" in run.stderr


@needs_git
def test_a_file_name_counts(repo):
    repo, env = repo
    _stage(repo, env, "notes/quillon.md", "nothing here\n")
    run = _run(repo, env, "--staged")
    assert run.returncode == 1 and "(file name):0: deny-list entry 2" in run.stderr


@needs_git
def test_only_added_lines_count(repo):
    repo, env = repo
    _stage(repo, env, "a.txt", "fine\n")
    subprocess.run(["git", "commit", "-q", "--no-verify", "-m", "base"], cwd=repo, env=env, check=True)
    assert _run(repo, env, "--staged").returncode == 0


def test_a_commit_message(repo, tmp_path):
    repo, env = repo
    msg = tmp_path / "MSG"
    msg.write_text("Fix the thing\n\n# Quillon in a comment git strips is fine\n")
    assert _run(repo, env, "--message", str(msg)).returncode == 0
    msg.write_text("Fix the thing for Quillon\n")
    run = _run(repo, env, "--message", str(msg))
    assert run.returncode == 1 and "(commit message):1: deny-list entry 2" in run.stderr


@needs_git
def test_without_a_list_it_says_so_and_passes(repo, tmp_path):
    repo, env = repo
    env["SUPERAPP_DENYLIST"] = str(tmp_path / "missing.txt")
    _stage(repo, env, "a.py", "who = 'Quillon'\n")
    run = _run(repo, env, "--staged")
    assert run.returncode == 0 and "no deny list" in run.stderr


@needs_git
def test_a_staged_binary_file_is_skipped_not_a_crash(repo):
    # The first commit of the public repo staged gzip fixtures; a forced
    # text diff of them is not UTF-8 and crashed the check.
    repo, env = repo
    path = repo / "fixture.gz"
    path.write_bytes(b"\x1f\x8b\x08\x00\x8b\xff\x00 Quillon \xfe\xfa")
    subprocess.run(["git", "add", "fixture.gz"], cwd=repo, env=env, check=True)
    _stage(repo, env, "a.txt", "fine\n")
    run = _run(repo, env, "--staged")
    assert run.returncode == 0, run.stderr
