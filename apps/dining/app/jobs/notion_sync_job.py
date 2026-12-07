"""Hourly: the restaurant list and its Notion record, brought in line.

The body is `app/services/notion_sync.py`; this is the scheduled half, shaped
like `link_check_job.py` so the guard that reads job bodies finds it.
"""

import logging

from app.services import notion_sync, planned_nights_sync

log = logging.getLogger(__name__)


def run_sync() -> str:
    """Job body. Exceptions reach the scheduler's wrapper, which records them
    and says so; a swallowed failure here would be a sync that never happened
    and a screen that said it did."""
    return notion_sync.run_sync_job()


def run_planned_sync() -> str:
    """Every five minutes: the planned nights, both ways (same rule as above)."""
    return planned_nights_sync.run_sync_job()
