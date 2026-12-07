"""pre-commit runs a check for every kind of file it is given (Nov 20).

A staged apps/kitchen/lib/*.js (shipped: the frontend imports it) matched no case, so it was committed
with no test run; a staged test config (web/vite.config.js, vitest.late.config.js, src/test-*.js)
changes how every web test runs and ran nothing either; and `vitest related` uses the default config,
which leaves out the late-effects run. The hook runs for real here, in a scratch repository, with
npm and npx stand-ins that record what they were asked."""

from __future__ import annotations

import os
import pathlib
import shutil
import stat
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOOK = ROOT / "scripts" / "git-hooks" / "pre-commit"

_REPO_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY",
              "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR")

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="no git here (the image); the hooks run where git is")


def _executable(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _staged(tmp_path, *paths):
    repo, bin_dir, log = tmp_path / "repo", tmp_path / "bin", tmp_path / "asked.log"
    env = {k: v for k, v in os.environ.items() if k not in _REPO_VARS}
    env.update(TMPDIR=str(tmp_path), PATH=f"{bin_dir}{os.pathsep}{env.get('PATH', '')}")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    _executable(repo / "scripts" / "git-hooks" / "pre-commit", HOOK.read_text())
    _executable(repo / "scripts" / "privacy-check.py", (HOOK.parents[1] / "privacy-check.py").read_text())
    for tool in ("npm", "npx"):
        _executable(bin_dir / tool, f'#!/bin/bash\necho "{tool} $(basename "$PWD") $*" >> "{log}"\n')
    for path in paths:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("export const x = 1;\n")
        subprocess.run(["git", "add", path], cwd=repo, check=True, env=env)
    run = subprocess.run(["bash", "scripts/git-hooks/pre-commit"], cwd=repo, capture_output=True, text=True,
                         timeout=60, env=env)
    assert run.returncode == 0, run.stdout + run.stderr
    return log.read_text() if log.exists() else ""


@needs_git
def test_kitchen_lib_js_runs_its_tests(tmp_path):
    asked = _staged(tmp_path, "apps/kitchen/lib/validate.js")
    assert "npx kitchen --no-install vitest run" in asked, asked


@needs_git
def test_a_test_config_runs_the_whole_web_suite(tmp_path):
    asked = _staged(tmp_path, "web/vitest.late.config.js")
    assert "npm web test --silent" in asked, asked
    assert "related" not in asked, asked


@needs_git
def test_a_source_file_runs_its_related_tests_late_as_well(tmp_path):
    asked = _staged(tmp_path, "web/src/shared/folds.js")
    lines = [line for line in asked.splitlines() if "vitest related" in line]
    assert len(lines) == 2 and "--config vitest.late.config.js" in lines[1], asked
