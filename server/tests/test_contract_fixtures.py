"""Verify checked-in frontend API contract fixtures match the live FastAPI responses."""
from __future__ import annotations

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_checked_in_contract_fixtures_match_server():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate-contract-fixtures.py"), "--check"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Contract fixtures failed verification:\n{proc.stdout}\n{proc.stderr}"
    )
