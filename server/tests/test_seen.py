"""Planned nights and saved events are read through server/seen.py.

What the partner may see of them is decided there. A screen that reads either
table by hand has to remember the rules itself, and one that forgets shows the
partner a surprise. So a new reader fails here until it uses `seen`, or is
listed below with the reason the partner never meets it.
"""

from __future__ import annotations

import re
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
TABLES = re.compile(r"\b(PlannedNight|saved_events)\b(?!\()")

BY_HAND = {
    "seen.py": "the one reader",
    "nights.py": "the owner's scheduled alerts, sent to each person by its own rules",
    "mail_nights.py": "matches the owner's booking emails to a night, and answers no screen",
    "capture.py": "saves an event and undoes it, always under the asker's own key",
}


def _names_a_table(path: Path) -> bool:
    code = [line.split("#", 1)[0] for line in path.read_text().splitlines()]
    return any(TABLES.search(line) for line in code)


def test_only_the_one_reader_names_the_tables():
    found = {p.name for p in SERVER.glob("*.py") if _names_a_table(p)}
    assert found == set(BY_HAND)
