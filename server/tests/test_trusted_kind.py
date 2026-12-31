"""check-merged.sh tells a single tailnet device from a range, and both from an
address outside the tailnet. Only that function is run, sourced out of the script:
the script itself talks to Docker on the server."""

from __future__ import annotations

import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _kind(entry: str) -> str:
    text = (ROOT / "scripts" / "check-merged.sh").read_text(encoding="utf-8")
    start = text.index("trusted_kind() {")
    end = text.index("\n}\n", start) + 3
    out = subprocess.run(["bash", "-c", text[start:end] + 'trusted_kind "$1"', "x", entry],
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0 and out.stderr == "", out.stderr
    return out.stdout.strip()


@pytest.mark.parametrize("entry, kind", [
    ("100.64.0.10/32", "device"), ("100.100.1.2/32", "device"), ("100.127.255.254", "device"),
    ("fd7a:115c:a1e0::1/128", "device"), ("fd7a:115c:a1e0::1", "device"),
    ("100.64.0.0/10", "range"), ("100.100.1.0/24", "range"), ("fd7a:115c:a1e0::/48", "range"),
    ("100.64.0.0/8", "outside"), ("100.63.0.1/32", "outside"), ("100.128.0.1/32", "outside"),
    ("172.23.0.1/32", "outside"), ("192.168.0.0/16", "outside"), ("fd7a:beef::1/128", "outside"),
    ("fd7a:115c:a1e0::/16", "outside"), ("100.64.0.1/abc", "outside"), ("100.64.0.1/33", "outside"), ("nonsense", "outside"),
])
def test_each_entry_is_named_for_what_it_is(entry, kind):
    assert _kind(entry) == kind
