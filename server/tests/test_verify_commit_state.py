"""verify-deploy.sh says which commit the running image names, and warns when it names none or another."""

from __future__ import annotations

import pathlib
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "verify-deploy.sh"
HELPERS = ('FAIL=0\nsay()  { printf "  %-6s %-34s %s\\n" "$1" "$2" "${3:-}"; }\n'
           'bad()  { FAIL=1; say "FAIL" "$@"; }\nwarn() { say "warn" "$@"; }\n')
HEAD = "1a2b3c4d" + "0" * 32


def _run(image, head=HEAD):
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("commit_state()")
    end = text.index("\n}\n", start) + 3
    script = HELPERS + text[start:end] + '\ncommit_state "$1" "$2"\necho "FAIL=$FAIL"\n'
    return subprocess.run(["bash", "-c", script, "-", image, head], capture_output=True, text=True, timeout=20).stdout


@pytest.mark.parametrize("image", ["1a2b3c4", "1a2b3c4d", HEAD])
def test_the_checkouts_own_commit_is_ok(image):
    out = _run(image)
    assert "ok" in out and image in out and "warn" not in out


@pytest.mark.parametrize("image, head, says", [
    ("", HEAD, "GIT_COMMIT=$(git rev-parse --short HEAD)"),
    ("9f8e7d6", HEAD, "the image says 9f8e7d6, the checkout is at 1a2b3c4d"),
    ("9f8e7d6", "", "the image says 9f8e7d6"),
])
def test_no_commit_or_another_is_a_warning_not_a_failure(image, head, says):
    out = _run(image, head)
    assert "warn" in out and says in out and "FAIL=0" in out
