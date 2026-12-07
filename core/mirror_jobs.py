"""The mirror's schedule (phase 2.2): poll, hints, and the nightly sweep.

  * every 5 minutes, each source asked for what changed since the newest
    edit kept (a source never read is read whole);
  * every 15 seconds, the page ids a webhook named are fetched — the webhook
    itself only records them, so a burst of edits is one queue, paced;
  * nightly at 03:40, every source read whole, which is how rows deleted in
    Notion leave the mirror;
  * every 3 seconds, the app's edits whose 8-second Undo window has passed
    are sent (`core.outbox`).

All of it through the one paced Notion client. Off unless
`MIRROR_SYNC_ENABLED=true` (docs/runbooks/mirror.md); with no Notion token
nothing is started either way.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

from core import mirror, mirror_sources, outbox
from core import schedules as coreschedules
from core.notion import Client, NotionError
from core.notion_hub import configured
from core.scheduler import Scheduler

log = logging.getLogger("core.mirror_jobs")

FEATURE = "mirror"
POLL_MINUTES = 5
HINT_SECONDS = 15
OUTBOX_SECONDS = 3
SWEEP_HOUR, SWEEP_MINUTE = 3, 40

_scheduler: Optional[Scheduler] = None
_known: set = set()


def enabled() -> bool:
    """Off unless switched on (2026-11-14): it reads every Notion source, and the
    partner's read of it was reviewed before it was ever turned on."""
    raw = (os.environ.get("MIRROR_SYNC_ENABLED") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def state() -> Dict[str, Any]:
    """One line's worth, for /api/status, /api/mirror and scripts/verify-deploy.sh:
    switched on, running, how many sources and rows, how many failing, the newest
    poll, and where the webhook stands. Counts and times only."""
    from core import notion_webhook

    on, running = enabled(), _scheduler is not None
    try:
        sources = mirror.status()
    except Exception as exc:                          # noqa: BLE001 — a status never raises
        log.warning("mirror: status could not be read: %s", exc)
        sources = []
    polled = [s["polled_at"] for s in sources if s.get("polled_at")]
    return {
        "enabled": on,
        "running": running,
        "configured": configured(),
        "sources": len(sources),
        "rows": sum(s["rows"] for s in sources),
        "failing": sum(1 for s in sources if s.get("error")),
        "polled_at": max(polled) if polled else None,
        "webhook": notion_webhook.state(),
    }


def _each(how: str) -> Dict[str, Any]:
    """Run `poll` or `sweep` over every source that can be found; one failing
    source is recorded and the rest carry on."""
    out: List[Dict[str, Any]] = []
    client = Client()
    try:
        for source in mirror_sources.resolve(client):
            if "error" in source:
                out.append(source)
                continue
            _known.add(source["data_source"])
            try:
                fn = mirror.sweep if how == "sweep" else mirror.poll
                out.append({"label": source["label"], **fn(client, source["data_source"], source["label"])})
            except NotionError as exc:
                mirror.note_error(source["data_source"], str(exc))
                out.append({"label": source["label"], "error": str(exc)})
    finally:
        client.close()
    failed = [o for o in out if "error" in o]
    if failed:
        summary = "; ".join("{}: {}".format(o["label"], o["error"]) for o in failed)
        log.warning("mirror %s: %d of %d sources failed: %s", how, len(failed), len(out), summary)
        # Raised after the loop, so the sources that worked are kept, and the run is
        # recorded as failed: the scheduler's transition-only notice and the red row
        # on /schedules say so once, where a returned dict read as a clean run
        # (review Nov 15, core F6).
        raise MirrorJobError("{} of {} sources failed: {}".format(len(failed), len(out), summary)[:500])
    return {"sources": out}


class MirrorJobError(RuntimeError):
    """A poll or sweep in which at least one source could not be read."""


def run_poll_job() -> Dict[str, Any]:
    return _each("poll")


HISTORY_DAYS = 90


def prune_history(days: int = HISTORY_DAYS) -> Dict[str, int]:
    """Delete the mirror's history older than `days` (review Nov 15, core F2: no
    table but vitals was ever pruned). Kept: every pending edit, every open
    conflict, and the newest change (its `seq` is the cursor every client pages
    from: `MAX(seq)` must never fall back)."""
    from datetime import timedelta

    cutoff = mirror.iso(mirror.now() - timedelta(days=days))
    try:
        conn = mirror.connect()
    except Exception as exc:                          # noqa: BLE001 — housekeeping never stops the sweep
        log.warning("mirror: could not prune history: %s: %s", type(exc).__name__, exc)
        return {}
    try:
        out = {
            "changes": conn.execute("DELETE FROM changes WHERE at < ? AND seq < (SELECT MAX(seq) FROM changes)",
                                    (cutoff,)).rowcount,
            "outbox": conn.execute("DELETE FROM outbox WHERE status != 'pending' AND created_at != '' "
                                   "AND created_at < ?", (cutoff,)).rowcount,
            "conflicts": conn.execute("DELETE FROM conflicts WHERE resolved != 0 AND at < ?", (cutoff,)).rowcount,
        }
        conn.commit()
        return out
    except Exception as exc:                          # noqa: BLE001 — housekeeping never stops the sweep
        log.warning("mirror: could not prune history: %s: %s", type(exc).__name__, exc)
        return {}
    finally:
        conn.close()


def run_sweep_job() -> Dict[str, Any]:
    # Nightly housekeeping first, so a failing source never holds it up: the model
    # log is kept 90 days (core/ai_log.py RETAIN_DAYS, decided Nov 15), and so is
    # the mirror's own history.
    from core import ai_log

    ai_log.prune()
    prune_history()
    return _each("sweep")


def run_hints_job() -> Dict[str, Any]:
    conn = mirror.connect()
    try:
        waiting = conn.execute("SELECT COUNT(*) FROM hints").fetchone()[0]
    finally:
        conn.close()
    if not waiting:
        return {"fetched": 0}
    if not _known:
        # Learn which sources are kept before deciding a hinted page is not one.
        conn = mirror.connect()
        try:
            _known.update(r["data_source"] for r in conn.execute("SELECT data_source FROM sync_cursors"))
        finally:
            conn.close()
    client = Client()
    try:
        return mirror.drain_hints(client, lambda source: source in _known)
    finally:
        client.close()


def run_outbox_job() -> Dict[str, Any]:
    conn = mirror.connect()
    try:
        due = conn.execute("SELECT COUNT(*) FROM outbox WHERE status = 'pending' AND not_before <= ?",
                           (mirror.iso(mirror.now()),)).fetchone()[0]
    finally:
        conn.close()
    if not due:
        return {"pushed": 0}
    client = Client()
    try:
        return outbox.push_due(client)
    finally:
        client.close()


def start_scheduler() -> Optional[Scheduler]:
    """Register and start. Idempotent; None when switched off or unconfigured."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    if not enabled():
        log.info("mirror: MIRROR_SYNC_ENABLED is off; the mirror is not kept")
        return None
    if not configured():
        log.info("mirror: no NOTION_TOKEN; the mirror is not kept")
        return None
    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)
    scheduler.add("mirror_poll", FEATURE, run_poll_job, "interval",
                  description="every {} minutes: what changed in Notion since the last look".format(POLL_MINUTES),
                  minutes=POLL_MINUTES)
    scheduler.add("mirror_hints", FEATURE, run_hints_job, "interval",
                  description="every {} seconds: fetch the pages Notion's webhook named".format(HINT_SECONDS),
                  seconds=HINT_SECONDS, quiet=True)
    scheduler.add("mirror_outbox", FEATURE, run_outbox_job, "interval",
                  description="every {} seconds: send the app's edits once their Undo window has passed".format(
                      OUTBOX_SECONDS),
                  seconds=OUTBOX_SECONDS, quiet=True)
    scheduler.add("mirror_sweep", FEATURE, run_sweep_job, "cron",
                  description="nightly at {:02d}:{:02d}: every source read whole".format(SWEEP_HOUR, SWEEP_MINUTE),
                  hour=SWEEP_HOUR, minute=SWEEP_MINUTE)
    coreschedules.apply_saved(scheduler)
    scheduler.start()
    _scheduler = scheduler
    log.info("mirror scheduled: %s", ", ".join(scheduler.jobs))
    return scheduler
