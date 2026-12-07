"""Every entry of Date Night's own client (web/src/sections/dining/api.js) is read by the
partner-screens scan.

Nov 15, 2026: the scan's Date Night pattern missed eight entries that were followed by a comment
or a blank line (`board`, `recordOutcome`, `firstScreen`, `voteRestaurant` and four more), so
test_partner_screens.py never asked whether her screens may call them.
"""
from __future__ import annotations

import os
import re

from server.tests.partner_screens_scan import WEB, calls

API = os.path.join(WEB, "sections", "dining", "api.js")
ENTRY = re.compile(r"\n\s+(\w+):\s*\([^)]*\)\s*=>")


def test_every_dining_client_entry_is_scanned():
    with open(API, encoding="utf-8") as handle:
        names = set(ENTRY.findall(handle.read()))
    assert len(names) > 50, "the dining client's entries were not read"
    prefix = os.path.join("sections", "dining", "api.js") + ":"
    scanned = {rel[len(prefix):] for rel, _, _ in calls() if rel.startswith(prefix)}
    assert sorted(names - scanned) == []
