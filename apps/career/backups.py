"""career's nightly backup.

`career.db` is the one database in this app that cannot be rebuilt from
anything. dining's restaurants come back from a scan, kitchen's recipes from a
seed file, city's listings from ten public sources — a career does not come
back from asking again. It was reconstructed once, by hand, from five résumés
that disagreed with each other about nine facts.

So this exists for the same reason city's does, and it should have shipped with
the schema rather than after it: the decision to keep the master profile in a
database rather than a file came with "backed up nightly" attached, and for two
commits that was not true.

04:00, because kitchen takes 03:00, dining 03:15 and city 04:45. Four sections
in one process backing up at the same moment is a spike for no reason — and
BACKUP_HOUR is deliberately not forwarded by compose for exactly that reason,
so these defaults are the whole of the staggering.
"""

from __future__ import annotations

import logging
import os

from core.backup import SQLITE, BackupStore, BackupTarget, default_directory
from core import schedules as coreschedules
from core.scheduler import Scheduler

log = logging.getLogger("career.backups")

FEATURE = "career"


def _env_flag(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.environ.get(name) or "").strip())
    except (TypeError, ValueError):
        return default


def backup_dir() -> str:
    from apps.career import db

    return os.environ.get("BACKUP_DIR") or default_directory(db.DB_PATH)


def store() -> BackupStore:
    """Built per call so the environment can change under tests."""
    from apps.career import db

    targets = []
    # Only worth a target if it exists. A container that has never booted has
    # no database, and an every-night failure for a file that is meant to be
    # absent trains you to ignore the log.
    if os.path.isfile(db.DB_PATH):
        targets.append(
            BackupTarget("career", SQLITE, db.DB_PATH, keep=_env_int("BACKUP_KEEP", 14))
        )
    return BackupStore(directory=backup_dir(), targets=targets)


class ReviewFailed(RuntimeError):
    """The monthly review could not be built, or could not be delivered."""


class BackupIncomplete(RuntimeError):
    """At least one target did not get archived. See apps/city/backups.py."""


def _backup_once():
    """One pass of the store: the line worth reading, and what failed."""
    results = store().create_all()
    if not results:
        return "nothing to back up", {}
    ok = [name for name, r in results.items() if r["ok"]]
    failed = {name: r["message"] for name, r in results.items() if not r["ok"]}
    if failed:
        log.warning("career backup: %s ok, failures: %s", len(ok), failed)
    message = "backed up: {}{}".format(
        ", ".join(sorted(ok)) or "none",
        "; failed: {}".format(", ".join(sorted(failed))) if failed else "",
    )
    return message, failed


def run_backup() -> str:
    """Back up the database. Returns a line worth reading in a log."""
    return _backup_once()[0]


def run_backup_job() -> str:
    """The scheduled half, which raises when a target did not get archived.

    Two entry points because two callers want opposite things — see the longer
    note in apps/city/backups.py. Short version: the scheduler decides success
    by whether the body raised, so a returned string saying "failed: career"
    was recorded as a successful run and announced nothing.

    One pass of the store (review, Nov 15 2026): this used to archive twice a
    night, keeping half the nights it says, and judge one pass by the other.
    """
    message, failed = _backup_once()
    if failed:
        raise BackupIncomplete(message)
    return message


_scheduler = None


def describe() -> str:
    if _scheduler is None:
        return "not scheduled"
    return "; ".join(
        "{} ({})".format(job.id, job.description) for job in _scheduler.jobs.values()
    ) or "no jobs"


def run_review() -> str:
    """The monthly nudge. Returns a line worth reading in a log.

    Sent through `core.notify` with `send` rather than `state_changed`: this is
    not a transition, it is a standing appointment, and dressing it as an alert
    would put it in the same channel as "a backup failed" — which is how a
    person learns to dismiss both.

    Raises when the digest could not be built. This used to catch and return
    "review failed: …", on the grounds that a reminder must not take the
    scheduler down — which `core/scheduler.py` already guarantees, since
    `_wrap` catches everything. What the catch actually achieved was a run
    recorded as *successful* whose message said it had failed, so the screen
    showed "last run fine" in green above the word "failed".

    Not sending, because nothing is configured, is not a failure: there is no
    channel and the digest is at `/api/career/review` whenever you want it.
    A send that was attempted and did not arrive is.
    """
    from core import notify
    from apps.career import coach, repo

    try:
        digest = coach.review(
            repo.profile(), repo.list_notes(include_promoted=True),
            asked=repo.list_questions())
        body = coach.review_message(digest)
    except Exception as exc:                       # noqa: BLE001
        log.warning("career review could not be built: %s", exc)
        raise ReviewFailed("could not build the review: {}".format(exc)) from exc

    if not notify.configured():
        # Not the digest itself: it names employers, and a container's log is
        # read, copied and kept by more than the person it is about.
        log.info("career review not sent: no notify channel configured (read it at /api/career/review)")
        return "not sent — no channel configured"

    # The digest names an employer and the coach's questions about the record:
    # to the owner's phones only. ntfy (a topic anyone with its name can read)
    # gets a line with nothing in it (review, Nov 15 2026).
    if not notify.send("Your career record", body, tags="briefcase", url="/career",
                       ntfy_body="Your monthly career review is ready in the app."):
        # Attempted and did not arrive, which is different from having no
        # channel. `notify.send` already logs why; this is what stops the run
        # being recorded as a review that reached you.
        raise ReviewFailed("the review was built but could not be delivered")
    return "sent"


def start_scheduler():
    """Register the nightly job and start. None when backups are off.

    career owns its own Scheduler, the way city and kitchen do. A shared one
    across four sections would be tidier, but it does not exist and inventing
    it here would mean touching three working sections to add a fourth.

    Idempotent: boot() is guarded by a flag and a lock, but a double call must
    not produce two schedulers both writing backups.
    """
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    if not _env_flag("BACKUP_ENABLED", True):
        log.info("career backups are off (BACKUP_ENABLED)")
        return None

    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)
    hour = _env_int("BACKUP_HOUR", 4)
    scheduler.add(
        "career_backup",
        FEATURE,
        run_backup_job,
        "cron",
        description="nightly at {:02d}:00, keeping {}".format(
            hour, _env_int("BACKUP_KEEP", 14)
        ),
        hour=hour,
        minute=0,
        catch_up=60,
    )
    # Monthly, on the 1st. Weekly would be nagging about a thing that changes
    # on the scale of a job, and daily would be absurd — the whole point is to
    # catch what happened since last time, and nothing happens in a day.
    if _env_flag("CAREER_REVIEW_ENABLED", True):
        scheduler.add(
            "career_review",
            FEATURE,
            run_review,
            "cron",
            description="monthly on the 1st at 09:00",
            day=1, hour=9, minute=0,
        )

    # Hourly, both ways, with Notion's five Career databases as the record.
    # An edit made here already went to Notion as it was made; this brings
    # back what was typed there. Does nothing without NOTION_TOKEN.
    from apps.career import notion_sync

    if notion_sync.enabled():
        scheduler.add(
            "career_notion_sync",
            FEATURE,
            notion_sync.run_sync_job,
            "interval",
            description="hourly: the record in Notion, both ways",
            hours=1,
        )

    # Joins the cross-section registry and takes any schedule you have set
    # on screen. Applied before `start`, so a rescheduled job is already on
    # the new schedule rather than one cycle late.
    coreschedules.apply_saved(scheduler)
    scheduler.start()
    _scheduler = scheduler
    log.info("career scheduled career_backup: nightly at %02d:00", hour)
    return scheduler
