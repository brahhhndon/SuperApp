"""city's backups. It has never had any.

Saved digests are the one thing in this app a person actually made — everything
else is derived from ten public sources and can be rebuilt by asking again. They
have been sitting in a bind mount with nothing protecting them since the feature
shipped.

Two targets, because they deserve different treatment:

  * **digests** — a directory of JSON files, archived. This is the one that
    matters.
  * **source-health** — a SQLite file of scraper telemetry. Cheap to include and
    occasionally useful for spotting when a source broke, but it rebuilds itself
    from observation, so losing it costs a fortnight of history and nothing else.

Scheduling is off unless `BACKUP_ENABLED` says otherwise, matching how dining
gates its own. Under Gunicorn this runs in the single worker's process — see
the Dockerfile's note on why there is exactly one.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Dict, Optional, Tuple

from core.backup import DIRECTORY, SQLITE, BackupStore, BackupTarget, default_directory
from core import schedules as coreschedules
from core.scheduler import Scheduler

log = logging.getLogger(__name__)

FEATURE = "city"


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


def digest_dir() -> str:
    return os.environ.get("DIGEST_DIR") or "/data/digests"


def health_db() -> str:
    """Where city.py writes it: HEALTH_DB, or beside the digests directory.
    Compose sets only DIGEST_DIR (/data/city/digests), and a fixed
    /data/source_health.db here meant the file was never backed up."""
    return os.environ.get("HEALTH_DB") or os.path.join(
        os.path.dirname(digest_dir().rstrip("/")) or ".", "source_health.db")


def saved_db() -> str:
    return os.environ.get("SAVED_DB") or "/data/saved_events.db"


def backup_dir() -> str:
    """Defaults beside the health database, which on the server is the bind
    mount — so backups outlive the container that wrote them."""
    return os.environ.get("BACKUP_DIR") or default_directory(health_db())


def store() -> BackupStore:
    """Built per call so the environment can change under tests."""
    keep = _env_int("BACKUP_KEEP", 14)
    targets = []
    # Guarded like the two below it, which it was not. The rule stated there —
    # an every-night failure for something meant to be absent trains you to
    # ignore the log — was written about this exact hazard and then not applied
    # to the first target. A container that has never had a digest saved to it
    # reported a failed backup every night, and now pushes a notification about
    # it, which is the version of this that actually gets noticed and ignored.
    #
    # `run_backup` says when it was skipped rather than staying silent, so a
    # directory that vanished is still distinguishable from one nobody has
    # written to yet.
    if os.path.isdir(digest_dir()):
        targets.append(BackupTarget("digests", DIRECTORY, digest_dir(), keep=keep))
    # Saved events belong with the digests, not with the telemetry: both are
    # things a person made and neither can be rebuilt by asking the sources
    # again. A search result is derived and disposable; the fact that you wanted
    # to go to one particular thing is not.
    if os.path.isfile(saved_db()):
        targets.append(BackupTarget("saved-events", SQLITE, saved_db(), keep=keep))
    # Only worth a target if it exists; a fresh container has never written one,
    # and an every-night failure for a file that is meant to be absent trains
    # you to ignore the log.
    if os.path.isfile(health_db()):
        targets.append(BackupTarget("source-health", SQLITE, health_db(), keep=keep))
    return BackupStore(directory=backup_dir(), targets=targets)


class BackupIncomplete(RuntimeError):
    """At least one target did not get archived.

    A distinct type so the message can say which, and so a partial failure is
    never mistaken for the whole job falling over.
    """


def run_backup() -> str:
    """Back up everything. Returns a line worth reading in a log."""
    return _backup()[0]


def _backup() -> Tuple[str, Dict[str, str]]:
    """One pass over every target: (the log line, the failures by name). The
    job and the endpoint share it, so the job's verdict and its message come
    from the same run (it used to archive everything twice a night)."""
    results = store().create_all()
    if not results:
        return "nothing to back up yet", {}
    ok = [name for name, r in results.items() if r["ok"]]
    failed = {name: r["message"] for name, r in results.items() if not r["ok"]}
    if failed:
        log.warning("city backup: %s ok, failures: %s", len(ok), failed)
    skipped = "" if os.path.isdir(digest_dir()) else "; no digests saved yet"
    return "backed up: {}{}{}".format(
        ", ".join(sorted(ok)) or "none",
        "; failed: {}".format(", ".join(sorted(failed))) if failed else "",
        skipped,
    ), failed


def run_backup_job() -> str:
    """The scheduled half, which raises when a target did not get archived.

    Two entry points because there are two callers wanting opposite things.
    `POST /api/city/backups` is a person asking what happened and wants a
    report, not a 500. `core/scheduler.py` decides whether a run succeeded by
    whether the body raised — a returned string is recorded as the *success*
    message, however grim it reads.

    So a nightly run that failed to archive the digests, the one this module
    calls the one that matters, showed as "last run fine" on the schedules
    screen and announced nothing. Safe to raise here: `_wrap` catches
    everything, which is the whole reason it exists; the "never raises" this
    file used to practice predates it.
    """
    message, failed = _backup()
    if failed:
        raise BackupIncomplete(message)
    return message


_scheduler: Optional[Scheduler] = None


def run_saved_today_job() -> str:
    """The morning of a day with a saved event: say what and when, once.

    A saved event was a star tapped on a listing weeks ago; nothing said
    anything on the day. Goes through core.notify, so it reaches ntfy and the
    phone (push), with a tap opening NYC Today. Quiet on a day with nothing.

    Each person hears about their own saves only. The owner's go through
    notify (his ntfy and his phones); the partner's go to her phones alone,
    never to ntfy, which is his record — a surprise she saved for the two of
    them must not land on his lock screen.
    """
    import city                       # see the note in `run_daily_roundup`
    from core import notify

    conn = city._saved_conn()
    if conn is None:
        return "saving is unavailable, nothing to remind"
    today = city._today().isoformat()
    picked = {}
    try:
        for person in ("owner", "partner"):
            scope, args = city.access_gate.saved_scope(person)
            picked[person] = conn.execute(
                "SELECT title, time, venue, status FROM saved_events WHERE event_date = ?" + scope
                + " ORDER BY time, saved_at", [today, *args]).fetchall()
    finally:
        conn.close()
    if not any(picked.values()):
        return "nothing saved for today"
    if not notify.configured():
        total = sum(len(rows) for rows in picked.values())
        return "{} saved for today, but nothing is listening (NOTIFY_URL unset, no phone)".format(total)

    said_out, unsent = [], ""
    for person, rows in picked.items():
        if not rows:
            continue
        title, body = _saved_today_message(rows)
        if person == "owner":
            # Raised once everyone has been told: his failing is not hers.
            if notify.send(title, body, tags="star", url="/city"):
                said_out.append("sent: " + title)
            else:
                unsent = title
        else:
            from core import push

            result = push.send(title, body, url="/city", tag="star", person="partner")
            said_out.append("partner: " + ("sent" if result.get("sent") else
                                           str(result.get("skipped") or "not sent")))
    if unsent:
        raise RuntimeError("; ".join(["the saved-events reminder did not send: " + unsent, *said_out]))
    return "; ".join(said_out)


def _saved_today_message(rows) -> tuple:
    # A show saved as cancelled or moved says so first, rather than reading as
    # tonight's plan (as of saving: nothing asks the source again).
    said = {"cancelled": "Cancelled: ", "moved": "Moved: "}
    lines = [said.get(status, "") + " · ".join(x for x in (time_, title, venue) if x)
             for title, time_, venue, status in rows]
    title = "Tonight: {}".format(rows[0][0]) if len(rows) == 1 else "Today: {} things you saved".format(len(rows))
    return title, "\n".join(lines)


def run_source_check() -> str:
    """Say something when a scraper stops producing.

    `source_health` has been able to answer this since it was written, and
    nothing ever asked it. That is precisely how Reddit stayed blocked for three
    days: every fetcher fails silently by design — right for resilience, useless
    for maintenance — and a dead source looks exactly like a quiet Tuesday
    unless something compares it to its own history.

    Transitions only, through `core/notify`, so a source that has been down for
    a week says so once rather than every morning.
    """
    from city import source_health
    from core import notify

    report = source_health()
    if not report.get("success"):
        return "source health unavailable: {}".format(report.get("error"))

    # Nothing measured is its own message, once: "healthy" was what this read
    # as, so the check stayed quiet for the whole fortnight Do NYC was dead.
    stale = bool(report.get("stale"))
    if stale:
        notify.announce(
            "city-sources:measured", False,
            "NYC Today's sources have not been checked",
            report.get("note") or "No source has run recently, so none can be judged.",
            priority="high", tags="warning",
        )
    else:
        notify.announce(
            "city-sources:measured", True,
            "NYC Today's sources are being checked again",
            "The nightly probe is recording what each source returns.",
            tags="white_check_mark",
        )

    broken = set(report.get("needs_attention") or [])
    for entry in report.get("sources") or []:
        name = entry["source"]
        ok = name not in broken
        # `announce` keeps the transition until the message has actually gone
        # out — see the note in core/notify.py. A source quietly stopping is
        # exactly the thing you find out about months later.
        if ok:
            notify.announce(
                "city-source:" + name, ok,
                "{} is producing again".format(name),
                "It is back to its usual yield.",
                tags="white_check_mark",
            )
        elif entry["status"] == "no recent runs":
            notify.announce(
                "city-source:" + name, ok,
                "{} has not been checked".format(name),
                "Nothing has asked it in the last day, so it cannot be judged. Last non-zero: {}.".format(
                    entry["last_nonzero"] or "never"),
                priority="high",
                tags="warning",
            )
        elif entry["status"] == "off-city":
            probe = entry.get("last_probe") or {}
            notify.announce(
                "city-source:" + name, ok,
                "{} is returning events outside New York".format(name),
                "{} of its {} events last night were somewhere else.".format(
                    probe.get("off_city", "?"), probe.get("count", "?")),
                priority="high",
                tags="warning",
            )
        else:
            notify.announce(
                "city-source:" + name, ok,
                "{} has stopped producing".format(name),
                "{}: {} recently against a baseline of {}. Last non-zero: {}.".format(
                    entry["status"], entry["recent_median"], entry["baseline_median"],
                    entry["last_nonzero"] or "never",
                ),
                priority="high",
                tags="warning",
            )

    said = "{} source(s) need attention: {}".format(
        len(broken), ", ".join(sorted(broken)) or "none")
    return ("nothing measured: " + said) if stale else said


def run_source_probe() -> str:
    """Ask every no-model source for tomorrow and record what came back.

    Synchronous for the scheduler's thread, like `run_daily_roundup`. Raises
    when every source came back empty, so the schedules screen shows a failed
    run rather than a fine one; a single source at zero is the 09:10 check's
    to judge against its own history.
    """
    import city                       # see the note in `run_daily_roundup`

    results = city.run_job(city.probe_sources)
    if not results:
        return "no source to probe"
    zero = sorted(k for k, v in results.items() if not v["count"])
    off = sorted(k for k, v in results.items() if v["count"] and v["off_city"])
    line = "{} sources: {} events; zero: {}; off-city: {}".format(
        len(results), sum(v["count"] for v in results.values()),
        ", ".join(zero) or "none", ", ".join(off) or "none")
    if len(zero) == len(results):
        raise RuntimeError("every source returned nothing: " + line)
    return line


def run_follows_job() -> str:
    """Look for what the people followed have announced, and tell each person once.

    city.run_follows asks tonight's slice of the weeks ahead and records the
    matches; each person's news then goes to their own phones in one push
    (core/push.py, `person=`), never to the other's and never to ntfy: a
    show she follows is hers. Raises when every source failed, so Schedules
    shows the run red rather than a quiet morning.
    """
    import hashlib

    import city                       # see the note in `run_daily_roundup`
    import follows as followlib
    from core import push

    got = city.run_follows()
    if not got["follows"]:
        return "nobody follows anyone yet"
    failed = len(got["errors"])
    if got["asked"] and failed >= got["asked"]:
        raise RuntimeError("every source failed: " + "; ".join(sorted(got["errors"].values()))[:300])

    today = city._today()
    said = ["asked {} ({} failed), {} events, {} new".format(got["asked"], failed, got["events"], len(got["news"]))]
    conn = city._follows_conn()
    if conn is None:
        raise RuntimeError("following is unavailable: the saved-events file did not open")
    try:
        for person in ("owner", "partner"):
            scope, args = city.access_gate.saved_scope(person)
            shows = followlib.unpushed(conn, today, scope, args)
            if not shows:
                continue
            title, body = followlib.push_words(shows)
            ids = [s["id"] for s in shows]
            once = "follows:{}:{}".format(person, hashlib.sha1(
                ",".join(map(str, ids)).encode()).hexdigest()[:16])
            result = push.send(title, body, url="/city?following=1", tag="follows", once=once,
                               kind="follows", person=person)
            if result.get("failed") and not result.get("sent"):
                said.append("{}: the push did not go ({})".format(person, result))
                continue
            followlib.mark_pushed(conn, ids)
            said.append("{}: {}".format(person, "sent" if result.get("sent") else
                                        str(result.get("skipped") or "not sent")))
    finally:
        conn.close()
    return "; ".join(said)


def start_scheduler() -> Optional[Scheduler]:
    """Register city's scheduled jobs and start. None when none are enabled.

    Idempotent: Gunicorn imports the module once per worker, and there is
    deliberately only one, but a double call must not produce two schedulers
    both writing backups.

    Each job has its own flag. The backup used to gate the whole scheduler,
    which meant `BACKUP_ENABLED=false` also switched off anything else
    registered here — a coupling nobody would choose and nobody would notice
    until the second job existed.
    """
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)

    if _env_flag("BACKUP_ENABLED", True):
        hour = _env_int("BACKUP_HOUR", 4)
        scheduler.add(
            "city_backup",
            FEATURE,
            run_backup_job,
            "cron",
            description="nightly at {:02d}:45, keeping {}".format(
                hour, _env_int("BACKUP_KEEP", 14)),
            hour=hour,
            minute=45,
            catch_up=60,
        )
        # 04:45 rather than dining's 03:15 on purpose: after the merge these
        # share a process, and two SQLite snapshots plus a tar at the same
        # minute is a needless spike on a box also doing nothing else at 3am.
    else:
        log.info("city backups disabled (BACKUP_ENABLED=false)")

    if _env_flag("SOURCE_CHECK_ENABLED", True):
        # 09:10, well after the first searches of the morning have given the
        # day's runs something to judge. Checking at 4am would compare a window
        # containing no runs at all.
        scheduler.add(
            "city_source_check",
            FEATURE,
            run_source_check,
            "cron",
            description="daily at 09:10",
            hour=9,
            minute=10,
        )

    if _env_flag("SOURCE_PROBE_ENABLED", True):
        # 03:30, between the 09:10 check's window opening and the nightly
        # backups, when nobody is searching. A dozen requests, no model call.
        scheduler.add(
            "city_source_probe",
            FEATURE,
            run_source_probe,
            "cron",
            description="nightly at 03:30: asks each source for tomorrow",
            hour=3,
            minute=30,
        )

    if _env_flag("SAVED_REMINDER_ENABLED", True):
        # 08:00, the morning of: a saved event's day is the day you forget it.
        scheduler.add(
            "city_saved_today",
            FEATURE,
            run_saved_today_job,
            "cron",
            description="08:00 on a day with a saved event",
            hour=8,
            minute=0,
        )

    if _env_flag("FOLLOWS_ENABLED", True):
        # 07:10: late enough to push to a phone, before the 07:30 brief that
        # names the same news on Today. A few dozen requests, no model call.
        scheduler.add(
            "city_follows",
            FEATURE,
            run_follows_job,
            "cron",
            description="daily at 07:10: new shows from who you follow, one push each",
            hour=7,
            minute=10,
        )

    # 04:30: the saved events copied into Notion (notion_snapshot.py), between
    # career's 04:00 and this section's own 04:45. Does nothing without a token.
    import notion_snapshot            # top-level, like `backups` — see run_daily_roundup

    if notion_snapshot.enabled():
        scheduler.add(
            "city_notion_snapshot",
            FEATURE,
            notion_snapshot.run_snapshot_job,
            "cron",
            description="nightly at 04:30: saved events into Notion",
            hour=4,
            minute=30,
        )

    if _env_flag("DAILY_ROUNDUP_ENABLED", False):
        # Off by default, and deliberately. A roundup is ~20 outbound requests
        # per source plus a model call, against sites that rate-limit by IP —
        # turning that on for everyone who pulls is not a default anyone chose.
        # The Schedules screen is where it gets turned on, once, on purpose.
        scheduler.add(
            "city_daily_roundup",
            FEATURE,
            run_daily_roundup,
            "cron",
            description="a saved digest for today",
            hour=_env_int("DAILY_ROUNDUP_HOUR", 7),
            minute=45,
        )

    # Joins the cross-section registry and takes any schedule you have set
    # on screen. Applied before `start`, so a rescheduled job is already on
    # the new schedule rather than one cycle late.
    coreschedules.apply_saved(scheduler)
    if scheduler.start() is None:
        log.info("city has no scheduled jobs enabled")
        return None
    _scheduler = scheduler
    for job in scheduler.describe():
        log.info("city scheduled %s: %s", job["id"], job["description"])
    return _scheduler


def describe() -> list:
    return _scheduler.describe() if _scheduler else []


def reset() -> None:
    """Test-only: drop the scheduler so the next start builds a fresh one."""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown()
    _scheduler = None


def run_daily_roundup() -> str:
    """Search today's events and leave a digest behind.

    The thing the screen does when you press the button, done while you are
    asleep. It writes the same file `POST /digest` writes — through the same
    writer, so the scheduled one and the one you save by hand cannot drift.

    Synchronous by necessity: `core/scheduler.py` runs jobs in a thread, and
    `search_events_free` is a coroutine. `asyncio.run` (through `city.run_job`,
    which gives the job a client of its own on that loop) is correct *here* and
    would be wrong inside the app — this thread has no running loop, which is
    exactly the condition that makes it safe.
    """
    # `import city`, not `from apps.city import city`. `city.py` reaches this
    # module as top-level `backups`, and the package spelling loads a *second*
    # copy of a 4,900-line module into the same process — with its own
    # `_refreshing` set, its own search cache and its own caches of everything
    # else. Measured: running this job once left two `city` module objects
    # loaded, so the nightly search populated a cache the browser never reads
    # and the stampede guard was split between the two.
    #
    # Function-level because `city.py` imports this module at its own top
    # level; by the time this runs, `city` is fully loaded.
    import city

    # Checked before searching, not after: without a configured identity there
    # is nowhere to put the result that the screen will ever read, and the
    # search costs a model call and a dozen HTTP requests to produce a file
    # nobody can see.
    owner = _digest_owner()
    if owner == "anon":
        raise RuntimeError(
            "CF_ACCESS_ALLOWED_EMAILS is not set, so this job has no digest "
            "folder to write into. A browser without an Access identity is "
            "keyed to its own cookie, so a digest written here would be saved "
            "somewhere the screen never looks. Set that variable, or turn "
            "DAILY_ROUNDUP_ENABLED off.")

    neighborhood = (os.environ.get("DAILY_ROUNDUP_NEIGHBORHOOD") or "brooklyn").strip()
    today = city._today()
    # Saturday and Sunday. city widens several sources on a weekend, and
    # asking on the wrong footing returns a thinner day than the real one.
    is_weekend = today.weekday() >= 5

    found = city.run_job(lambda: city.search_events_free(
        neighborhood, today.isoformat(), is_weekend=is_weekend))
    # `search_events_free` answers the route's envelope,
    # {"success": True, "data": {"events", "summary", ...}}; reading "events"
    # off the top level found nothing every morning (Nov 15 review).
    data = (found or {}).get("data") or {}
    events = data.get("events") or []

    if not events:
        # Not an error. A quiet Tuesday is a real answer, and writing an empty
        # digest would bury the days that have something in them.
        return "no events found for {} — nothing written".format(today)

    directory = city._user_digest_dir(owner)
    safe = re.sub(r"[^a-z0-9-]", "", neighborhood.replace(" ", "-").lower()) or "brooklyn"
    path = os.path.join(directory, "digest_{}_{}.md".format(today.isoformat(), safe))

    if os.path.exists(path):
        # One digest per day per neighborhood, and a person's beats a job's.
        #
        # `POST /digest` writes this exact filename — same directory, same
        # pattern — and `_write_digest` opens it with "w". So a digest saved by
        # hand at 6am, with the events actually worth going to picked out of a
        # search, was silently replaced by whatever this job found at 07:45.
        # Saved digests are the one thing in this app a person made rather than
        # the app deriving it, which is why they are the only thing here that
        # gets backed up.
        return "{} already exists — leaving it alone".format(os.path.basename(path))

    city._write_digest(path, neighborhood, today.isoformat(), events,
                       summary=data.get("summary") or "",
                       vibe=data.get("vibe") or "")
    return "{} events -> {}".format(len(events), os.path.basename(path))


def _digest_owner() -> str:
    """Whose digest folder a scheduled run writes into.

    There is one user, and a job has no request to derive an identity from.
    The Access email is what the app keys digests to, so it is read from the
    same setting the gate uses rather than invented here.

    Returns the literal `"anon"` when nothing is configured, which is *not* a
    usable answer and callers must refuse it: a browser with no Access identity
    is keyed to its own cookie (`a_<cookie>`), never to `anon`, so a digest
    written there is saved somewhere the screen never looks. Naming that hazard
    and then falling back to it was the original shape of this function.
    """
    import city                       # see the note in `run_daily_roundup`

    emails = (os.environ.get("CF_ACCESS_ALLOWED_EMAILS") or "").split(",")
    email = next((e.strip() for e in emails if e.strip()), "")
    return city.user_key_for(email) if email else "anon"
