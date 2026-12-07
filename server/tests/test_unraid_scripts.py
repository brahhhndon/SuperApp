"""The Unraid test scripts refuse a scratch directory that would split in the
server's root shell (review Nov 15, server-deploy F13). Only the check is run,
sourced out of each script: the scripts themselves reach the server over ssh."""

from __future__ import annotations

import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _check(script: str, value: str) -> bool:
    text = (ROOT / "scripts" / script).read_text(encoding="utf-8")
    start = text.index("safe_ci_dir() {")
    end = text.index("\n}\n", start) + 3
    out = subprocess.run(["bash", "-c", text[start:end] + 'safe_ci_dir "$1"', "x", value],
                         capture_output=True, text=True, timeout=20)
    return out.returncode == 0


@pytest.mark.parametrize("script", ["unraid-test.sh", "unraid-playwright.sh"])
@pytest.mark.parametrize("value, ok", [
    ("/mnt/user/ci", True), ("/mnt/cache_data/ci-scratch_2", True),
    ("/mnt/user/ci scratch", False), ("/", False), ("relative/ci", False), ("/mnt/user/ci;reboot", False),
    ("/mnt/user/$(id)", False), ("/mnt/user/../boot", False), ("", False),
])
def test_only_a_plain_absolute_path(script, value, ok):
    assert _check(script, value) is ok
