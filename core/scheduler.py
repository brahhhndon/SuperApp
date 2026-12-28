"""One scheduler, and the jobs every feature registers with it.

dining had an APScheduler wrapper with three jobs hardcoded into it. kitchen had
a single `node-cron` line. city had nothing at all, which is why its saved
digests have never been backed up.

This keeps dining's operational settings, which were chosen for a home server
that sleeps and is not obvious from the API:

  * **`coalesce=True`** — if the box was asleep through several scheduled runs,
    do *one* now rather than a burst of catch-up runs.
  * **`max_instances=1`** — a slow run must never overlap its own next start.
  * **`misfire_grace_time=3600`** — an hour late is still worth doing; a day
    late is not, and quietly skipping is better than a stampede.

Every job body is wrapped so a failure is logged and the scheduler survives it.
That was already true of dining's backup job by hand; making it a property of
registration means the next feature cannot forget.
"""

from __future__ import annotations

import functools
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger(__name__)

# Defaults for a box that sleeps. See the module docstring.
JOB_DEFAULTS = {"max_instances": 1, "coalesce": True, "misfire_grace_time": 3600}


@dataclass
class Job:
    """One registered job, and the last thing it did.

    `last_result` exists because a scheduled job that swallows its failures is
    invisible: something has to be able to answer "did the backup run last
    night, and did it work".
    """

    id: str
    feature: str
    func: Callable[[], Any]
    trigger: str
    description: str
    kwargs: Dict[str, Any] = field(default_factory=dict)
    # A job that runs every few seconds (a retry that mostly finds nothing to do) logs
    # a success at debug: at info it was 34,000 lines a day. Failures and
    # transitions are reported the same either way.
    quiet: bool = False
    # Paused rather than removed, so turning a job back on does not require
    # remembering what its schedule was.
    enabled: bool = True
    # Seconds after a start at which a run the app was down for is made up
    # (`Scheduler._make_up`), or None to let it go.
    catch_up: Optional[int] = None
    # Set for the whole of a run, scheduled or manual. The screen reads it to
    # say "running" and to know when to look again, and `start_now` reads it to
    # refuse a second concurrent run of the same job — `max_instances=1` only
    # protects the scheduled path, so without this a "Run now" during a nightly
    # backup would have two writers on one database.
    running: bool = False
    # What the code that registered this job asked for, before any stored
    # override was laid over it. Kept because "put it back" otherwise cannot
    # be answered: `trigger` and `kwargs` have already been overwritten by the
    # time anyone asks, and the default lives in a function that has run.
    default_trigger: str = ""
    default_kwargs: Dict[str, Any] = field(default_factory=dict)
    last_result: Optional[Dict[str, Any]] = None
    # When a quiet job's success was last written to the run history. A job
    # that runs every few seconds would otherwise write a row every few
    # seconds; see `Scheduler._remember_end`.
    last_persisted: float = 0.0
    persisted_ok: Optional[bool] = None


# How often a quiet job's *success* reaches the run history. Failures, and the
# first success after a failure, are always written.
QUIET_HISTORY_SECONDS = 600


class Scheduler:
    """A thin, testable wrapper over APScheduler.

    APScheduler is imported lazily so this module can be imported — and its
    registration logic tested — without the dependency present. That matters
    for city, which does not have it today.
    """

    def __init__(self, timezone: str = "America/New_York") -> None:
        self.timezone = timezone
        self.jobs: Dict[str, Job] = {}
        self._scheduler = None
        # Where each run is written down so it outlives the process (#29):
        # `core.schedules.register` sets it. None for a bare scheduler, which
        # is what a unit test builds, so those runs stay in memory.
        self.recorder: Any = None
        # Guards the test-and-set in `start_now`. Two requests arriving together
        # would both read `running` as false and both start a run.
        self._starting = threading.Lock()

    # ── Registration ─────────────────────────────────────────────────────────

    def add(
        self,
        job_id: str,
        feature: str,
        func: Callable[[], Any],
        trigger: str,
        description: str = "",
        quiet: bool = False,
        catch_up: Optional[int] = None,
        **kwargs: Any,
    ) -> Job:
        """Register a job. Registration is separate from starting, so a feature
        can declare what it wants without caring whether anything else has."""
        if job_id in self.jobs:
            raise ValueError("duplicate job id: {!r}".format(job_id))
        job = Job(
            id=job_id,
            feature=feature,
            func=func,
            trigger=trigger,
            description=description or job_id,
            kwargs=kwargs,
            quiet=quiet,
            catch_up=catch_up,
            default_trigger=trigger,
            default_kwargs=dict(kwargs),
        )
        self.jobs[job_id] = job
        return job

    @staticmethod
    def _announce(job: Job, ok: bool, message: str) -> None:
        """Tell someone, on a transition only.

        This wrapper is the one place every scheduled job in all three sections
        passes through, which makes it the right — and the only — place to
        notice that something has been failing. Before this, a job could fail
        every six hours for a week and leave nothing but a line in `docker
        logs`, which is a place nobody looks until they already suspect a
        problem.

        Recovery is sent too. A channel that only reports breakage leaves you
        unable to tell whether the last thing you heard is still true.

        Never raises: a notifier that can break the job it is reporting on is
        worse than no notifier, and `notify.send` swallows its own failures.
        """
        try:
            from core import notify

            # `announce`, not `state_changed` + `send`: the latter recorded the
            # transition on being *asked*, before anything had been sent. With
            # ntfy down or the token rotated, the one message that would have
            # said a nightly backup had started failing was dropped and the
            # flip was filed as announced — nothing attempted again for a day.
            if ok:
                notify.announce(
                    "job:" + job.id, ok,
                    "{} is working again".format(job.description or job.id),
                    "{} ({}) ran cleanly: {}".format(job.id, job.feature, message),
                    tags="white_check_mark",
                    url="/schedules",
                )
            else:
                notify.announce(
                    "job:" + job.id, ok,
                    "{} is failing".format(job.description or job.id),
                    "{} ({}) — {}".format(job.id, job.feature, message),
                    priority="high",
                    tags="warning",
                    url="/schedules",
                )
        except Exception:
            # `notify.send` already swallows its own failures, so this is the
            # second belt: anything at all going wrong while *reporting* a
            # problem must not become a new problem. This runs inside the job
            # wrapper whose entire purpose is that nothing escapes it.
            log.exception("could not announce the result of job %s", job.id)

    @staticmethod
    def _ping(job: Job, ok: bool, message: str, result: Any) -> None:
        """The outside-the-box half of `_announce` (core/healthchecks.py).

        Only jobs listed in `healthchecks.JOB_CHECKS`, and only when a ping
        URL is configured. Never raises, for the same reason as `_announce`.
        """
        try:
            from core import healthchecks

            healthchecks.ping_job(job.id, ok, message, result)
        except Exception:                             # noqa: BLE001
            log.exception("could not ping healthchecks for job %s", job.id)

    def _wrap(self, job: Job, claimed: bool = False) -> Callable[[], None]:
        """Record what happened, and never let it reach the scheduler.

        An unhandled exception in one job must not be able to stop the others
        from ever running again.

        `claimed`: the caller (`start_now`) already set `running` under the lock.
        Otherwise the run claims it here, and a run that finds the job already
        running (a cron fire during a "Run now") is skipped, not started
        alongside: APScheduler's `max_instances=1` counts only its own runs, so
        two copies of a backup wrote one R2 folder (review Nov 15, core F5).
        """

        @functools.wraps(job.func)
        def run() -> None:
            from datetime import datetime

            if not claimed:
                with self._starting:
                    if job.running:
                        log.warning("job %s skipped: already running", job.id)
                        return
                    job.running = True
            started = datetime.now()
            run_id = self._remember_start(job, started)
            try:
                result = job.func()
                job.last_result = {
                    "ok": True,
                    "ran_at": started,
                    "message": str(result) if result is not None else "ok",
                }
                (log.debug if job.quiet else log.info)(
                    "job %s (%s) ran in %.1fs: %s",
                    job.id, job.feature,
                    (datetime.now() - started).total_seconds(),
                    job.last_result["message"],
                )
                Scheduler._announce(job, True, job.last_result["message"])
                Scheduler._ping(job, True, job.last_result["message"], result)
            except Exception as exc:
                log.exception("scheduled job %s failed", job.id)
                job.last_result = {
                    "ok": False,
                    "ran_at": started,
                    "message": "{}: {}".format(type(exc).__name__, exc),
                }
                Scheduler._announce(job, False, job.last_result["message"])
                Scheduler._ping(job, False, job.last_result["message"], None)
            finally:
                self._remember_end(job, run_id, started)
                # In a `finally` because this is what a waiting screen polls on.
                # A job that raised past this would read as running forever, and
                # the screen would poll until someone closed the tab.
                job.running = False

        return run

    def _remember_start(self, job: Job, started: Any) -> Optional[int]:
        """Write "started" to the run history, so a run the process never
        finished (a deploy mid-backup) still shows up afterwards.

        Skipped for a quiet job: it runs every few seconds, and a row per run
        is churn for nothing. Never raises — a history that cannot be written
        must not stop the job it is recording.
        """
        if self.recorder is None or job.quiet:
            return None
        try:
            return self.recorder.started(job.id, job.feature, started)
        except Exception:                             # noqa: BLE001
            log.warning("could not record the start of job %s", job.id, exc_info=True)
            return None

    def _remember_end(self, job: Job, run_id: Optional[int], started: Any) -> None:
        if self.recorder is None or job.last_result is None:
            return
        import time as _time

        ok = bool(job.last_result.get("ok"))
        if job.quiet and run_id is None:
            # Only what is worth reading later: a failure, or the first
            # success after one, and otherwise a success every ten minutes.
            previous_ok = job.persisted_ok
            due = _time.monotonic() - job.last_persisted >= QUIET_HISTORY_SECONDS
            if ok and previous_ok is True and not due:
                return
        try:
            from datetime import datetime

            self.recorder.finished(
                run_id, job.id, job.feature, started, datetime.now(),
                ok, job.last_result.get("message") or "")
            job.last_persisted = _time.monotonic()
            job.persisted_ok = ok
        except Exception:                             # noqa: BLE001
            log.warning("could not record the result of job %s", job.id, exc_info=True)

    # ── Lifecycle ────────────────────────────────────────────────────────────

    def start(self):
        """Start, or return the running scheduler. None when nothing is registered."""
        if self._scheduler is not None:
            return self._scheduler
        if not self.jobs:
            log.info("no scheduled jobs to run")
            return None

        from apscheduler.schedulers.background import BackgroundScheduler

        scheduler = BackgroundScheduler(timezone=self.timezone)
        for job in self.jobs.values():
            options = dict(JOB_DEFAULTS)
            options.update(job.kwargs)
            if not job.enabled:
                # Added paused, not skipped. `next_run_time=None` is how
                # APScheduler spells "exists but does not fire" — the job still
                # has to be present for `reschedule` and `set_enabled` to find
                # it, and for the screen to offer a resume button.
                #
                # This loop used to ignore `enabled` entirely, which quietly
                # undid the one thing the override store exists for: a job
                # paused on the screen came back running on the next restart,
                # while `describe()` went on reporting it paused. A schedule
                # screen that disagrees with what runs is worse than no screen.
                options["next_run_time"] = None
            scheduler.add_job(self._wrap(job), job.trigger, id=job.id, **options)
            log.info(
                "scheduled %s (%s): %s%s",
                job.id, job.feature, job.description, "" if job.enabled else " [paused]",
            )

        for job in self.jobs.values():
            if job.catch_up is not None and job.enabled:
                try:
                    self._make_up(scheduler, job)
                except Exception:                     # noqa: BLE001
                    log.exception("could not tell whether job %s missed a run", job.id)

        scheduler.start()
        self._scheduler = scheduler
        return scheduler

    def _make_up(self, scheduler: Any, job: Job) -> None:
        """Run a job once, soon, if its last time to run in the past day went by without it.

        APScheduler keeps its jobs in memory, so a run due while the container
        was down (the host's 05:00 backup stops it, and so does a deploy) was
        never missed as far as it knew: the 05:00 bank sync was simply gone
        until noon. The run history knows. A run the stop cut short counts as
        missed; one that finished and failed does not.
        """
        if job.trigger != "cron" or self.recorder is None:
            return
        from datetime import datetime, timedelta

        from apscheduler.triggers.cron import CronTrigger

        trigger = CronTrigger(timezone=self.timezone, **job.kwargs)
        now = datetime.now(trigger.timezone)
        due, at = None, trigger.get_next_fire_time(None, now - timedelta(days=1))
        while at is not None and at <= now:
            due, at = at, trigger.get_next_fire_time(at, at + timedelta(seconds=1))
        if due is None:
            return
        # The history is in local time without a zone.
        if self.recorder.finished_since(job.id, due.astimezone().replace(tzinfo=None)) is not False:
            return
        log.info("job %s missed its run at %s; running it in %ss", job.id, due, job.catch_up)
        scheduler.add_job(self._wrap(job), "date", id=job.id + ":catch-up",
                          run_date=now + timedelta(seconds=job.catch_up or 0), **JOB_DEFAULTS)

    def run_now(self, job_id: str) -> Dict[str, Any]:
        """Run a job immediately, in the caller's thread.

        For a "run it now" button and for tests. Goes through the same wrapper,
        so a manual run records its result exactly as a scheduled one does.
        """
        job = self.jobs.get(job_id)
        if job is None:
            raise ValueError("no such job: {!r}".format(job_id))
        self._wrap(job)()
        return job.last_result or {}

    def start_now(self, job_id: str) -> Job:
        """Run a job in the background and return at once.

        `run_now` runs it in the caller's thread, which is right for a test and
        wrong for a request. These jobs do web searches and model calls:
        `daily_discovery` and `city_daily_roundup` can take minutes, and
        Cloudflare's proxy gives up on a request after 100 seconds by default.
        So the synchronous version answered a "Run now" pressed through the
        tunnel with a 524 while the job carried on and quietly succeeded — the
        one outcome that makes someone press the button again.

        The result goes where a scheduled run's does, on `job.last_result`,
        which the screen already reads. Nothing is returned here but the job,
        because at this moment there is nothing to say about it yet.

        Raises `RuntimeError` if it is already running, rather than starting a
        second one alongside it.
        """
        job = self.jobs.get(job_id)
        if job is None:
            raise ValueError("no such job: {!r}".format(job_id))

        with self._starting:
            if job.running:
                raise RuntimeError("{} is already running".format(job_id))
            # Set inside the lock, not in the thread: setting it there leaves a
            # window in which a second request sees `running` false and starts
            # its own run.
            job.running = True

        try:
            threading.Thread(
                target=self._wrap(job, claimed=True),
                name="run-now:{}".format(job_id),
                # Daemon, so a container stopping is not held open by a job that
                # hangs. The scheduled path has the same exposure — `shutdown` is
                # called with `wait=False`.
                daemon=True,
            ).start()
        except Exception:
            # `running` is set under the lock above, before there is a thread to
            # clear it in its `finally` — so a spawn that fails leaves the job
            # marked running for ever and "Run now" answers 409 until the
            # process restarts.
            job.running = False
            raise
        return job

    def reschedule(self, job_id: str, trigger: str, **kwargs: Any) -> Job:
        """Change when a job runs, while it is running.

        `add` only works before `start` — it builds the APScheduler jobs from
        `self.jobs` once and never looks again. That was right while a schedule
        was a line of code and a rebuild; it is not once a schedule is something
        a person edits, because the edit has to take effect without restarting a
        process that four sections share.

        The stored `Job` is updated as well as the live one. They are two
        records of the same fact — the live scheduler decides when it fires,
        `self.jobs` is what `describe()` reports and what a restart rebuilds
        from — and letting them disagree means a screen that shows one schedule
        while another one runs.
        """
        job = self.jobs.get(job_id)
        if job is None:
            raise ValueError("no such job: {!r}".format(job_id))

        options = dict(JOB_DEFAULTS)
        options.update(kwargs)
        # Not a scheduling option: APScheduler rejects what it does not know,
        # and JOB_DEFAULTS carries execution settings that belong to add_job.
        for setting in ("misfire_grace_time", "coalesce", "max_instances"):
            options.pop(setting, None)

        if self._scheduler is not None:
            # Validates the trigger before anything is kept. A cron expression
            # that does not parse should leave the old schedule running rather
            # than stopping the job and storing something unusable.
            self._scheduler.reschedule_job(job_id, trigger=trigger, **options)
            if not job.enabled:
                # `reschedule_job` assigns a next fire time, and a job with a
                # fire time is not paused any more. So editing the schedule of
                # a paused job silently resumed it, while `job.enabled` — and
                # therefore the screen — still said paused. Changing when
                # something would run if it were on is not turning it on.
                live = self._scheduler.get_job(job_id)
                if live is not None:
                    live.pause()

        job.trigger = trigger
        job.kwargs = dict(kwargs)
        return job

    def restore_default(self, job_id: str) -> Job:
        """Put a job back on the schedule its own code asked for.

        Live, not on the next boot. Clearing a stored override removes the
        "changed" badge immediately, so leaving the running job on the cleared
        schedule makes the screen contradict itself — a row reading "Sundays at
        06:00" above "built in: nightly at 03:00" with nothing to explain the
        difference.
        """
        job = self.jobs.get(job_id)
        if job is None:
            raise ValueError("no such job: {!r}".format(job_id))
        self.reschedule(job_id, job.default_trigger, **job.default_kwargs)
        self.set_enabled(job_id, True)
        return job

    def set_enabled(self, job_id: str, enabled: bool) -> Job:
        """Pause or resume a job without forgetting its schedule.

        Paused rather than removed, so turning it back on does not require
        knowing what it used to be — which is the whole reason someone turns a
        job off for a week rather than deleting it.
        """
        job = self.jobs.get(job_id)
        if job is None:
            raise ValueError("no such job: {!r}".format(job_id))
        job.enabled = enabled
        if self._scheduler is not None:
            live = self._scheduler.get_job(job_id)
            if live is not None:
                live.resume() if enabled else live.pause()
        return job

    def shutdown(self) -> None:
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None

    # ── Introspection ────────────────────────────────────────────────────────

    def next_run(self, job_id: str) -> Optional[str]:
        """When this job fires next, ISO-formatted, or None if not running."""
        if self._scheduler is None:
            return None
        live = self._scheduler.get_job(job_id)
        if live is None or live.next_run_time is None:
            return None
        return live.next_run_time.isoformat()

    def describe(self) -> List[Dict[str, Any]]:
        """What is scheduled, per feature, when it next runs, and how it last went."""
        return [
            {
                "id": job.id,
                "feature": job.feature,
                "trigger": job.trigger,
                "description": job.description,
                "kwargs": dict(job.kwargs),
                "enabled": job.enabled,
                "running": job.running,
                "next_run": self.next_run(job.id),
                "last_result": job.last_result,
            }
            for job in self.jobs.values()
        ]

    @property
    def running(self) -> bool:
        return self._scheduler is not None
