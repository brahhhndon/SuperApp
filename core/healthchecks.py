"""Dead-man's-switch pings to Healthchecks.io, for the jobs that matter most.

`core/notify.py` can only say something while the process is up and its
scheduler is alive. A container that is down, hung, or has lost its scheduler
says nothing at all, and silence reads as "all fine". Healthchecks inverts
that: each job pings when it finishes, and a check that hears nothing by its
deadline alerts from outside the server.

**Off until configured.** Nothing is sent unless a URL is set:

  * ``HEALTHCHECKS_PING_BASE`` — the slug form, ``https://hc-ping.com/<ping-key>``.
    Each job adds its own slug (``/backup``, ``/nyc-source-probe``, ...).
  * ``HEALTHCHECKS_URL_<CHECK>`` — one check's full ping URL, which wins over the
    base. ``<CHECK>`` is the slug upper-cased with ``-`` as ``_``, e.g.
    ``HEALTHCHECKS_URL_OFFSITE_BACKUP=https://hc-ping.com/<uuid>``.

Pinged from `core.scheduler.Scheduler._wrap`, the one place every scheduled
job passes through, so a "Run now" pings exactly as the nightly run does. A job
that returns `Skipped` ("R2 is not configured") is not pinged either way: a
success ping for work that did not happen would keep the check green forever.

Never raises and never blocks for long. A ping that fails is logged; the job it
reports on has already finished.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Dict, Optional

log = logging.getLogger("core.healthchecks")

# Job id -> check slug. The slugs are what the Healthchecks project names its
# checks (docs/runbooks/restore.md lists them). Only the jobs whose silence is
# worth an alert: the free plan has 20 checks and the app has ~30 jobs.
JOB_CHECKS: Dict[str, str] = {
    "backup_check": "backup",
    "offsite_backup": "offsite-backup",
    "restore_drill": "restore-drill",
    "city_source_probe": "nyc-source-probe",
}

TIMEOUT_SECONDS = 10.0
# Healthchecks keeps the first 100 kB of a ping body; a status line needs far less.
BODY_LIMIT = 10000


class Skipped(str):
    """A job result meaning "nothing was done, on purpose".

    Returned (not raised) by a job that is switched off for want of
    configuration. The scheduler records it as a clean run, and this module
    sends no ping for it.
    """


def _env_name(check: str) -> str:
    return "HEALTHCHECKS_URL_" + check.upper().replace("-", "_")


def url_for(check: str) -> Optional[str]:
    """The ping URL for one check, or None when Healthchecks is not configured."""
    own = (os.environ.get(_env_name(check)) or "").strip()
    if own:
        return own.rstrip("/")
    base = (os.environ.get("HEALTHCHECKS_PING_BASE") or "").strip().rstrip("/")
    if base:
        return "{}/{}".format(base, check)
    return None


def configured(check: str) -> bool:
    return url_for(check) is not None


def describe() -> Dict[str, Any]:
    """Which checks would be pinged. Booleans only: a ping URL is a secret."""
    return {slug: configured(slug) for slug in JOB_CHECKS.values()}


def _default_post(url: str, content: bytes, timeout: float) -> Any:
    import httpx

    return httpx.post(url, content=content, timeout=timeout)


def ping(check: str, ok: bool, message: str = "",
         post: Optional[Callable[..., Any]] = None) -> bool:
    """Ping one check: success, or ``/fail``. True when Healthchecks took it."""
    url = url_for(check)
    if url is None:
        return False
    target = url if ok else url + "/fail"
    body = (message or "").encode("utf-8", "replace")[:BODY_LIMIT]
    try:
        response = (post or _default_post)(target, content=body, timeout=TIMEOUT_SECONDS)
        status = getattr(response, "status_code", 200)
        if status >= 400:
            log.warning("healthchecks: %s answered %s", check, status)
            return False
        return True
    except Exception as exc:                          # noqa: BLE001 — never the job's problem
        # The URL is not logged: it is the check's credential.
        log.warning("healthchecks: could not ping %s: %s", check, type(exc).__name__)
        return False


def ping_job(job_id: str, ok: bool, message: str = "", result: Any = None,
             post: Optional[Callable[..., Any]] = None) -> bool:
    """Ping the check for a scheduled job, if it has one and the run did something."""
    check = JOB_CHECKS.get(job_id)
    if check is None:
        return False
    if ok and isinstance(result, Skipped):
        return False
    return ping(check, ok, message, post=post)
