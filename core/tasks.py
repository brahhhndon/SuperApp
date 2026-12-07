"""A long operation that a request starts and then stops waiting for.

Every section has at least one: dining's discovery pipeline, kitchen's recipe
generation, city's search. They are minutes of web requests and model calls,
and they all ran *inside* the request that asked for them.

That is fine on a LAN and wrong through a tunnel. Cloudflare's proxy abandons a
request after 100 seconds by default and answers 524, so a discovery run
reported failure to the browser while the pipeline carried on server-side and
succeeded — the one outcome that makes someone press the button again, which
starts a second run alongside the first.

The same bug was fixed once already, for the scheduler's "Run now"
(`core/scheduler.py`). This is that fix made general, because it was never
specific to schedules.

**The shape.** `start` returns immediately with the task marked running.
`state` is what the browser polls: whether it is still going, how long it has
been, whatever progress the work reported, and — once it finishes — the result
or the error. The answer outlives the run, so a browser that was closed, or a
phone that slept, can come back and still find out how it went.

**Sessions.** The function runs on its own thread, so it must not close over a
request-scoped database session: the request ends, the session is closed, and
the work fails on its first query. Open one inside the function and close it in
a `finally`, the way `apps/dining/app/jobs/discovery_job.py` already does for
the scheduled half of the same pipeline.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, Optional

log = logging.getLogger(__name__)


class AlreadyRunning(RuntimeError):
    """This task is in flight. Not queued, not run alongside.

    Two concurrent discovery runs would each see a half-written set of rows
    from the other, and the second would be deduplicating against a moving
    target. Refusing is the honest answer, and the caller turns it into a 409.
    """


@dataclass
class Task:
    key: str
    running: bool = False
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    progress: Dict[str, Any] = field(default_factory=dict)
    result: Any = None
    error: Optional[str] = None


_tasks: Dict[str, Task] = {}
_lock = threading.Lock()


def start(key: str, func: Callable[[], Any]) -> Task:
    """Run `func` on its own thread and return at once.

    Raises `AlreadyRunning` if this key is in flight. The test-and-set is under
    the lock because two requests arriving together would otherwise both read
    `running` as false and both start.
    """
    with _lock:
        existing = _tasks.get(key)
        if existing is not None and existing.running:
            raise AlreadyRunning("{} is already running".format(key))
        task = Task(key=key, running=True, started_at=datetime.now())
        _tasks[key] = task

    def run() -> None:
        try:
            task.result = func()
        except Exception as exc:                      # noqa: BLE001
            # Recorded, not raised: nothing is waiting on this thread, so an
            # exception that escapes here would vanish into a stack trace in
            # the log and leave the screen saying "running" for ever.
            log.exception("background task %s failed", key)
            task.error = "{}: {}".format(type(exc).__name__, exc)
        finally:
            # In a `finally` because this is what a polling screen waits on.
            task.running = False
            task.finished_at = datetime.now()

    try:
        threading.Thread(target=run, name="task:{}".format(key), daemon=True).start()
    except Exception:
        # `running` was set under the lock above, before there was a thread to
        # clear it — so a spawn that fails leaves the task marked running with
        # nothing about to finish it, and every later `start` answers 409 until
        # the process restarts. Rare (thread exhaustion, memory pressure) and
        # permanent, which is the bad combination.
        with _lock:
            task.running = False
            task.finished_at = datetime.now()
            task.error = "could not start"
        raise
    return task


def report(key: str, **fields: Any) -> None:
    """Called by the running work to say where it has got to.

    Merged rather than replaced, so a caller can report a tier now and a count
    later without restating the first. Silently ignores an unknown key: work
    that reports progress should not be able to fail because nobody started it
    through here — that is how the scheduled half of a shared pipeline would
    break when only the manual half was wired up.
    """
    with _lock:
        task = _tasks.get(key)
    if task is not None:
        task.progress.update(fields)


def state(key: str) -> Optional[Dict[str, Any]]:
    """What the browser polls. `None` if this task has never run.

    The result outlives the run on purpose. A browser that was closed, or a
    phone that locked, must still be able to find out how it went — otherwise
    backgrounding the work just moves the lost answer somewhere else.
    """
    with _lock:
        task = _tasks.get(key)
    if task is None:
        return None
    ended = task.finished_at or datetime.now()
    return {
        "key": task.key,
        "running": task.running,
        "started_at": task.started_at.isoformat() if task.started_at else None,
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
        "elapsed_seconds": round((ended - task.started_at).total_seconds(), 1)
        if task.started_at else 0.0,
        "progress": dict(task.progress),
        "result": task.result,
        "error": task.error,
    }


def running(key: str) -> bool:
    with _lock:
        task = _tasks.get(key)
    return bool(task and task.running)


def reset() -> None:
    """Forget every task. For tests."""
    with _lock:
        _tasks.clear()
