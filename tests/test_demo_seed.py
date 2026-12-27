"""scripts/demo-seed.py still records the demo copy.

Nothing ran it between recordings, so it broke without anyone knowing: by December three separate
changes to the server each stopped it (review Dec 24). It writes to a scratch file here, never to
web/demo/api.json, which every screenshot is made from.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]


def test_it_records_every_answer_the_committed_copy_has(tmp_path):
    kept = json.loads((REPO / "web" / "demo" / "api.json").read_text(encoding="utf-8"))
    out = tmp_path / "api.json"
    # The recorded day, so the paths that carry a date match.
    result = subprocess.run([sys.executable, "scripts/demo-seed.py", "--today", kept["today"], "--out", str(out)],
                            cwd=REPO, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, (result.stdout + result.stderr)[-3000:]
    made = json.loads(out.read_text(encoding="utf-8"))
    assert made["today"] == kept["today"]
    assert sorted(set(kept["responses"]) - set(made["responses"])) == []
