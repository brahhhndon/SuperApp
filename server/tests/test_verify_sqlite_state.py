"""verify-deploy.sh fails a deploy running a SQLite with the WAL-reset bug (3.7.0 to 3.51.2, fixed in
3.51.3; sqlite.org/wal.html#walresetbug), and the Dockerfile builds one without it."""

from __future__ import annotations

import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify-deploy.sh"
HELPERS = ('FAIL=0\nsay()  { printf "  %-6s %-34s %s\\n" "$1" "$2" "${3:-}"; }\n'
           'bad()  { FAIL=1; say "FAIL" "$@"; }\nwarn() { say "warn" "$@"; }\n')


def _run(version):
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("sqlite_state()")
    end = text.index("\n}\n", start) + 3
    script = HELPERS + text[start:end] + '\nsqlite_state "$1"\necho "FAIL=$FAIL"\n'
    return subprocess.run(["bash", "-c", script, "-", version], capture_output=True, text=True, timeout=20).stdout


# 3.100.0 and 3.9.2: compared as versions, not as text.
@pytest.mark.parametrize("version", ["3.51.3", "3.53.4", "3.100.0", "4.0.0"])
def test_a_fixed_version_passes(version):
    out = _run(version)
    assert "ok" in out and version in out and "FAIL=0" in out


@pytest.mark.parametrize("version", ["3.46.1", "3.51.2", "3.9.2"])
def test_a_version_with_the_bug_fails_the_deploy(version):
    out = _run(version)
    assert "FAIL=1" in out and "WAL-reset" in out


@pytest.mark.parametrize("answer", ["", "Error response from daemon: container is not running"])
def test_no_version_is_a_warning(answer):
    out = _run(answer)
    assert "warn" in out and "could not read" in out and "FAIL=0" in out


def test_the_dockerfile_builds_a_fixed_version():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    built = re.findall(r"sqlite-(?:src|amalgamation|autoconf)-3(\d\d)(\d\d)00", text) or re.findall(
        r"SQLITE_VERSION=3(\d\d)(\d\d)00", text)
    assert built and all((int(a), int(b)) >= (51, 3) for a, b in built)
