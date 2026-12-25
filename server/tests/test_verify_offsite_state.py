"""verify-deploy.sh says when no copy of the data leaves the server, by name and never by value."""

from __future__ import annotations

import pathlib
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "verify-deploy.sh"
HELPERS = ('FAIL=0\nsay()  { printf "  %-6s %-34s %s\\n" "$1" "$2" "${3:-}"; }\n'
           'bad()  { FAIL=1; say "FAIL" "$@"; }\nwarn() { say "warn" "$@"; }\n')


@pytest.mark.parametrize("args,starts,says", [
    (["on", "-", "yes"], "ok", "configured"),
    (["off", "-", "yes"], "warn", "off"),
    (["on", "R2_BUCKET,BACKUP_ENCRYPTION_KEY", "yes"], "warn", "Missing: R2_BUCKET,BACKUP_ENCRYPTION_KEY"),
    (["on", "-", "no"], "warn", "cannot read the host .env"),
])
def test_the_line_says_whether_a_copy_leaves_the_server(args, starts, says):
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("offsite_state()")
    script = HELPERS + text[start:text.index("\n}\n", start) + 3] + '\noffsite_state "$@"\necho "FAIL=$FAIL"\n'
    out = subprocess.run(["bash", "-c", script, "-", *args], capture_output=True, text=True, timeout=20).stdout
    assert out.strip().startswith(starts) and says in out and "FAIL=0" in out
