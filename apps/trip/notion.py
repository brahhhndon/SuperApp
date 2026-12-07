"""The trip's Notion client — now the shared one, under its old name.

**Notion is where the trip is stored; the app is where it is used.** It began
read-only, decided eleven days before the trip because a second place to plan
in is a second place for the plan to be wrong. That was reopened on 2026-10-18
at the owner's request — the app is the portal, Notion the backend — so it now
makes a handful of narrow writes (`edits.py`), each one straight to Notion,
never held locally as a second copy.

The client itself moved to `core/notion.py` on 2026-10-19, when the other four
sections gained databases of their own under the SuperApp page and needed the
same requests. Everything the trip imports from here is re-exported, so
`apps.trip.notion.Client` is `core.notion.Client` and a test that patches
`notion.time.sleep` still patches the one the client calls.
"""

from __future__ import annotations

import time  # noqa: F401  — tests patch `notion.time.sleep`; it is the same module object

from core.notion import (  # noqa: F401
    API,
    MAX_RETRIES,
    MAX_WAIT,
    PAGE_SIZE,
    TIMEOUT,
    VERSION,
    Client,
    NotionError,
    _explain,
    _text,
    flatten,
    log,
    normalize_id,
    title_of,
    token,
    value,
)

__all__ = ["API", "MAX_RETRIES", "MAX_WAIT", "PAGE_SIZE", "TIMEOUT", "VERSION", "Client", "NotionError",
           "flatten", "normalize_id", "title_of", "token", "value"]
