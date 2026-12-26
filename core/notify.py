"""One outbound channel for the things that fail quietly.

Nothing in this estate could tell you something had gone wrong. The scheduler
catches every exception so one bad job cannot stop the others — correct, and it
means a job can fail every six hours for a week with the only trace a line in
`docker logs`. That is how Reddit stayed blocked for three days and how a
Google token expiring turns into "calendar sync stopped working at some point".

**This is deliberately not a notification for everything.** Drop alarms already
reach the phone properly: they are written as real calendar events with popup
reminders, and Google pushes them. Duplicating that here would produce two
alerts for the same thing and train you to ignore both. What has no channel at
all is failure — so that is what this carries.

Two rules keep it quiet enough to stay believable:

  * **Transitions, not occurrences.** A job that fails every six hours sends one
    message, not four a day. `state_changed()` is the whole mechanism.
  * **Recovery is news too.** A channel that only ever reports breakage leaves
    you not knowing whether the last thing you heard is still true.

Unconfigured is a normal state and says so once at startup, rather than logging
a failure every time something wants to send. Set `NOTIFY_URL` to an ntfy topic
(`https://ntfy.sh/some-private-topic`) or any endpoint that accepts a POST.
"""

from __future__ import annotations

import base64
import logging
import os
import re
import threading
from typing import Dict, Optional, Tuple

log = logging.getLogger(__name__)

# How long a repeated problem stays quiet. Long enough that a job failing every
# six hours does not become a daily alert, short enough that a problem you have
# not fixed says so again eventually.
REMIND_AFTER_SECONDS = 24 * 3600

_lock = threading.Lock()
_state: Dict[str, Tuple[bool, float]] = {}      # key -> (ok, when it last spoke)


def _url() -> str:
    return (os.environ.get("NOTIFY_URL") or "").strip()


def listening(kind: Optional[str] = None) -> bool:
    """Whether a message of this kind reaches anyone: an ntfy topic takes
    everything; a phone only the kinds it has not switched off."""
    if _url():
        return True
    if not _phones():
        return False
    try:
        from core import push

        return any(push.wants(push.get_prefs(p["endpoint"]) or {}, kind) if kind else True
                   for p in push.subscriptions())
    except Exception:                                 # noqa: BLE001 — never the reason a send fails
        return False


def configured() -> bool:
    """Something is listening: an ntfy topic, or a phone with alerts on.

    Push arrived on 2026-10-18 (core/push.py). Every section that sends here
    — dining's drop alarms, kitchen's shopping list, career's and city's
    backups, the scheduler's failures — reaches the phone through it with
    nothing changed at the call site, and a deployment with no NOTIFY_URL
    but a phone subscribed is a configured one.
    """
    return bool(_url()) or _phones()


def _phones() -> bool:
    try:
        from core import push

        return push.any_phones()
    except Exception:                                 # noqa: BLE001 — never the reason a send fails
        return False


def describe() -> str:
    """For the startup log. Never prints the URL — an ntfy topic *is* the
    credential: anyone who knows it can read and post to it."""
    url = _url()
    phones = _phones()
    if not url and not phones:
        return "notifications off (NOTIFY_URL unset, no phone subscribed)"
    parts = []
    if url:
        parts.append("posting to " + url.split("//")[-1].split("/")[0])
    if phones:
        parts.append("pushing to the phone")
    return "notifications on, " + " and ".join(parts)


def send(title: str, body: str, *, priority: str = "default", tags: str = "",
         url: str = "/", kind: Optional[str] = None, tag: Optional[str] = None,
         person: Optional[str] = None, ntfy_body: Optional[str] = None,
         ntfy_title: Optional[str] = None, retry: bool = False) -> bool:
    """Post one message — to ntfy, and to every phone with alerts on. Returns
    whether it went out anywhere; never raises.

    `url` is where a tap on the phone's notification opens the app: the
    section the message is about. A notifier that can break the thing it is
    reporting on is worse than no notifier, so every failure here is
    swallowed into a log line.

    `kind` (core.push.KINDS) lets a phone that switched that kind off skip
    it; ntfy, the record, gets everything.

    `tag` is the phone's notification tag: a new push with a tag already on
    the screen replaces that notification. Without one it is the first of
    `tags`, so every message sharing an emoji shared one notification.

    `ntfy_body`, when given, is what ntfy gets instead of `body`: a topic is
    readable by anyone who has its name, so a message carrying personal detail
    sends that to the phones only and a plain line to ntfy. `ntfy_title` is the
    same for a title that names something private (a private trip's name).

    `retry` is for a caller that sends again until this is true (a table's
    release, each minute): a phone that should have had it and didn't then
    counts as not sent, even though ntfy took it, and ntfy, which had it, is
    not posted the same message again. Without it, one post to ntfy marked the
    release as told while the phone stayed silent.
    """
    phones = _push(title, body, url, tags, kind, tag, person)
    key = "{}\n{}".format(tag or tags, person or "") if retry else ""
    with _lock:
        posted = bool(key) and key in _posted
    if not posted:
        posted = _post(title if ntfy_title is None else ntfy_title,
                       body if ntfy_body is None else ntfy_body, priority, tags)
    if retry and phones is False:
        if posted:
            with _lock:
                _posted[key] = None
                while len(_posted) > POSTED_KEPT:
                    del _posted[next(iter(_posted))]
        return False
    with _lock:
        _posted.pop(key, None)
    return posted or bool(phones)


# The messages of a `retry` caller that ntfy has and a phone does not yet, oldest first.
_posted: Dict[str, None] = {}
POSTED_KEPT = 200


def _push(title: str, body: str, url: str, tags: str, kind: Optional[str] = None,
          tag: Optional[str] = None, person: Optional[str] = None) -> Optional[bool]:
    """True: a phone has it. False: a phone should have and does not. None: no
    phone it is for (none subscribed, or each has this kind switched off)."""
    if not _phones():
        return None
    try:
        from core import push

        result = push.send(title, body, url=url or "/", tag=tag or (tags or "notify").split(",")[0], kind=kind,
                           person=person)
        if result.get("sent"):
            return True
        return False if result.get("failed") else None
    except Exception as exc:                          # noqa: BLE001
        log.warning("notify: push failed (%s: %s)", type(exc).__name__, exc)
        return False


def _header_text(text: str) -> str:
    """`text` as an HTTP header value. httpx refuses one that is not ASCII
    (the mail job's description quotes its label in curly quotes; restaurants
    have accents), and the alert was dropped, so such a title goes as one
    RFC 2047 UTF-8 word, which ntfy decodes. A line break would end the
    header, so it becomes a space."""
    text = re.sub(r"[\r\n]+", " ", text)
    if text.isascii():
        return text
    return "=?UTF-8?B?{}?=".format(base64.b64encode(text.encode("utf-8")).decode("ascii"))


def _post(title: str, body: str, priority: str, tags: str) -> bool:
    url = _url()
    if not url:
        return False

    headers = {"Title": _header_text(title[:200]), "Priority": priority}
    if tags:
        headers["Tags"] = tags
    token = (os.environ.get("NOTIFY_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = "Bearer " + token

    try:
        import httpx

        response = httpx.post(
            url, content=body[:2000].encode("utf-8"), headers=headers, timeout=5.0
        )
        if response.status_code >= 400:
            log.warning("notify: %s returned %s", url.split("//")[-1].split("/")[0],
                        response.status_code)
            return False
        return True
    except Exception as exc:
        log.warning("notify: could not send (%s: %s)", type(exc).__name__, exc)
        return False


def should_speak(key: str, ok: bool) -> bool:
    """Would this be worth saying? Reads only — nothing is remembered.

    Split from the remembering so that a message which fails to go out does not
    count as one that did. See `announce`.
    """
    import time

    now = time.time()
    with _lock:
        previous = _state.get(key)
        if previous is None:
            # First time seen. A first success is not news; a first failure is.
            return not ok
        was_ok, spoke_at = previous
        if was_ok != ok:
            return True
        return bool(not ok and now - spoke_at >= REMIND_AFTER_SECONDS)


def record(key: str, ok: bool) -> None:
    """Remember that `key` was reported as `ok`, just now."""
    import time

    with _lock:
        _state[key] = (ok, time.time())


def state_changed(key: str, ok: bool) -> bool:
    """Has `key` just flipped, or gone long enough to be worth repeating?

    The whole anti-noise mechanism. Called on every run of every job, and true
    only on a transition — or when a still-broken thing has been quiet for
    `REMIND_AFTER_SECONDS`.

    Checks *and* remembers, which is the trap: it marks a message as said
    before anyone has tried to say it. Prefer `announce`, which only remembers
    once the message has actually gone out.
    """
    speak = should_speak(key, ok)
    if speak:
        record(key, ok)
    return speak


def announce(key: str, ok: bool, title: str, body: str, **send_kwargs) -> bool:
    """Say it if it is worth saying, and only then remember having said it.

    The transition is the whole alert. `state_changed` consumed it on being
    asked, before `send` had been tried — so if ntfy was down, or the token had
    been rotated, or `NOTIFY_URL` was unset, the one notification that would
    have told you a nightly backup had started failing was dropped, the flip
    was recorded as announced, and nothing was *attempted* again for
    REMIND_AFTER_SECONDS. Measured: a job failing three nights running, one
    send attempted, none delivered, twenty-four hours of silence.

    Not remembering a failed send means the next run tries again, which is the
    behavior someone would assume they already had.
    """
    if not should_speak(key, ok):
        return False
    if send(title, body, **send_kwargs):
        record(key, ok)
        return True
    log.warning(
        "notify: %s was worth saying and did not go out — leaving it unrecorded "
        "so the next run tries again", key,
    )
    return False


def reset() -> None:
    """Forget every remembered state. For tests."""
    with _lock:
        _state.clear()
        _posted.clear()
