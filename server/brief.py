"""The day in one sentence, fact first (docs/specs/today.md, "Phone, top to
bottom": "one bold sentence, fact first. Example: 'Dinner 8 pm at Lilia ·
Thai Diner releases 9:00 · nothing else planned here.'"), and the morning push that
carries it ("One push at the owner's set time, carrying the summary sentence").

This is the deterministic part of the brief, the part phase 3 asks for: no
model, the same facts every screen reads. The ranked AI cards are phase 4.

  - Tonight's table, else tonight's meal at home; a canceled night is not one.
    A surprise is never named where it can be overheard: the partner's Today
    says it is a surprise, and the owner's lock-screen push says only "Date
    night tonight" and the time (the restaurant is inside the app).
  - An evening his calendar marks busy, as "Busy this evening" and nothing
    more: never what it is, since the push is read on a locked phone. Only with
    no table that night, as Today's schedule shows one or the other.
  - A starred restaurant releasing tables today (from Needs-you's drops).
  - A saved NYC event today.
  - How many things need you now.
  - A show announced by an artist or venue you follow (NYC Today's follows),
    on screen only: the 07:10 follows job already pushed it, to that person.
  - "nothing else planned here" closes a day with something in it; a day with
    nothing says so instead. "Here" because it is all this app can know: a
    dentist at 3 is on another calendar, and "nothing else fixed" denied it.

The push is quiet by design: none on a day with nothing fixed, none on a trip
day (the trip's own morning digest and its alerts carry those), and once a
day at most. It is the "brief" kind, which a phone can switch off.

Pure apart from `run_brief_job`, which main.py's facts feed (main.py is the
only file that may reach every section).
"""

from __future__ import annotations

import logging
import os
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from server.home import clock, releases, trip_phase
from server.widgets import quiet_releases

log = logging.getLogger("super.brief")

HOUR = 7
MINUTE = 30


SURPRISE_FOR_HER = "Date night tonight: it's a surprise"
BUSY = "Busy this evening"
BUSY_BLOCKS = ("busy", "booked")      # a "maybe" evening is not taken (Date Night's calendar)


def _night(night: Dict[str, Any], lock_screen: bool) -> str:
    when = clock(night.get("time"))
    if night.get("locked"):
        # The partner's view of his surprise (seen.night_view): no name, no time.
        return SURPRISE_FOR_HER
    if night.get("surprise") and lock_screen:
        return "Date night tonight{}".format(", " + when if when else "")
    return "Dinner {}at {}".format(when + " " if when else "", night.get("name") or "a restaurant")


def parts(**facts: Any) -> List[str]:
    """The day's facts (`named`), each a short phrase."""
    return [text for text, _ in named(**facts)]


def named(*, today: date, built: Dict[str, Any], attention: Optional[Dict[str, Any]],
          nights: List[Dict[str, Any]], meals: List[Dict[str, Any]],
          saved: List[Dict[str, Any]], announced: Optional[List[Dict[str, Any]]] = None,
          block: Optional[str] = None, lock_screen: bool = False) -> List[Tuple[str, str]]:
    """The day's facts, most fixed first, each a short phrase and the title of
    the one plan it is about ("" for none), by which Today leaves out what its
    top card already names. `block` is the day's calendar block by its type
    alone. `lock_screen` words them for the push, which anyone near the phone
    can read."""
    iso = today.isoformat()
    out: List[Tuple[str, str]] = []
    if trip_phase(built, today) == "active":
        name = (built.get("trip") or {}).get("name") or "the trip"
        out.append(("In {}".format(name), ""))
    night = next((n for n in nights if str(n.get("date"))[:10] == iso and n.get("status") != "cancelled"), None)
    if night:
        out.append((_night(night, lock_screen), "" if night.get("locked") else night.get("name") or ""))
    else:
        meal = next((m for m in meals if str(m.get("date"))[:10] == iso), None)
        if meal:
            out.append(("Cooking {}".format(meal.get("title") or "at home"), meal.get("title") or ""))
        if block in BUSY_BLOCKS:
            out.append((BUSY, ""))
    # On the lock screen a surprise night's release names no restaurant, as on
    # his widget (Neon review 2026-11-22, #11). Only the drops that say they
    # are a surprise's (server/attention.dining_drops), so this stays pure.
    drops = releases(quiet_releases(attention, hidden=set()) if lock_screen else attention)
    if drops:
        first = drops[0].get("title") or "A table releases today"
        out.append((first, first) if len(drops) == 1 else ("{} (+{} more)".format(first, len(drops) - 1), ""))
    event = next((s for s in saved if str(s.get("date"))[:10] == iso), None)
    if event:
        when = clock(event.get("time"))
        out.append(("{}{}".format(event.get("title") or "An event", " " + when if when else ""), event.get("title") or ""))
    if announced and not lock_screen:
        first = announced[0].get("said") or "New: {} announced".format(announced[0].get("title") or "a show")
        out.append((first if len(announced) == 1 else "{} (+{} more)".format(first, len(announced) - 1), ""))
    now = ((attention or {}).get("counts") or {}).get("now") or 0
    if now:
        only = next((i for i in (attention or {}).get("items") or [] if i.get("level") == "now"), None) if now == 1 else None
        out.append(("1 thing needs you" if now == 1 else "{} things need you".format(now), (only or {}).get("title") or ""))
    return out


def _listed(names: List[str]) -> str:
    return names[0] if len(names) == 1 else "{} and {}".format(", ".join(names[:-1]), names[-1])


def ending(unread: Optional[List[str]] = None) -> str:
    """How a day with something in it closes."""
    return "{} couldn't be read".format(_listed(unread)) if unread else "nothing else planned here"


def sentence(facts: List[str], unread: Optional[List[str]] = None) -> str:
    """"Dinner 8:00pm at Lilia · Torrisi releases tables at 10:00am · nothing else planned here."
    With a section that could not be read (`unread`) it says that instead: what
    else is fixed is not known."""
    if not facts and not unread:
        return "Nothing planned here today."
    return " · ".join(facts + [ending(unread)]) + "."


def answer(unread: Optional[List[str]] = None, **facts: Any) -> Dict[str, Any]:
    """`unread`: the sections that could not be read, by name. `titles` goes with
    `parts`, one for one, and `ending` closes them: the sentence's pieces, for a
    screen that already shows one of them (Today's top card)."""
    unread = unread or []
    today = facts["today"]
    known = named(**facts)
    found = [text for text, _ in known]
    locked = parts(**facts, lock_screen=True)
    # A morning whose only news is a follow's has nothing for this push to say:
    # the follows job sent that one ("" is the quiet answer, not a missing one).
    return {"date": today.isoformat(), "parts": found, "titles": [title for _, title in known],
            "ending": ending(unread), "sentence": sentence(found, unread), **({"unread": unread} if unread else {}),
            "push": sentence(locked, unread) if locked or not found else "",
            "trip_day": trip_phase(facts["built"], today) == "active"}


# ── The morning push ─────────────────────────────────────────────────────────

# main.py sets this to a function returning answer() for a date: the facts
# come from every section, which only main.py may reach.
GATHER: Optional[Callable[[date], Dict[str, Any]]] = None


def run_brief_job(today: Optional[date] = None, send: Optional[Callable[..., Dict[str, Any]]] = None) -> str:
    """The scheduled half. Raises when the facts could not be read, so the
    run shows red on Schedules; a day with nothing to say is not a failure."""
    if GATHER is None:
        raise RuntimeError("the brief has no facts to read (main.py did not wire GATHER)")
    today = today or date.today()
    brief = GATHER(today)
    if brief.get("trip_day"):
        return "a trip day: the trip's own digest and alerts carry it"
    if not brief.get("parts") and brief.get("unread"):
        raise RuntimeError("{} could not be read, so what is fixed today isn't known".format(_listed(brief["unread"])))
    if not brief.get("parts"):
        return "nothing fixed today, so no push"
    if send is None:
        from core import push

        send = push.send
    # Only the lock-screen wording is ever pushed: with no "push" there is
    # nothing safe to send, so it fails loudly rather than send the sentence.
    if brief.get("push") == "":
        return "only a followed show today, and its own push carried it"
    if not brief.get("push"):
        raise RuntimeError("the brief has no lock-screen wording to push")
    result = send(_title(today), brief["push"], url="/today", tag="brief",
                  once="brief:{}".format(today.isoformat()), kind="brief")
    if isinstance(result, dict) and result.get("failed") and not result.get("sent"):
        # Red, and tried again by run_retry_job: this returned "sent: {'sent': 0, 'failed': 1}".
        raise RuntimeError("the push reached no phone ({} failed)".format(result["failed"]))
    return "sent: {}".format(result)


RETRY_MINUTES = 10
RETRY_BEFORE = 12                     # the brief is the morning's: past noon it is not sent late


def run_retry_job(now: Optional[datetime] = None) -> str:
    """This morning's brief again, when its run failed (no signal to the push
    service, a section that could not be read). A run that was fine, with a push
    or with nothing to say, is not run again: a plan made at 9:00 doesn't push."""
    from core import schedules as coreschedules

    if _scheduler is None:
        return "the brief is off"
    job = _scheduler.jobs.get("today_brief")
    if job is None or not job.enabled:
        return "the brief is off"
    now = now or datetime.now()
    if now.hour >= RETRY_BEFORE:
        return "past the morning"
    last = job.last_result or coreschedules.last_runs().get(job.id)       # the history, after a restart
    if not last or last.get("ok") is not False or str(last.get("ran_at"))[:10] != now.date().isoformat():
        return "nothing to try again"
    result = _scheduler.run_now(job.id)
    return "tried again: {}".format(result.get("message"))


def _title(today: date) -> str:
    return "{}, {} {}".format(today.strftime("%A"), today.strftime("%B"), today.day)


_scheduler = None


def start_scheduler():
    """The brief's own Scheduler, shown on /schedules with the sections' jobs.
    Off with BRIEF_PUSH_ENABLED=false (the test suites set it)."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    if (os.environ.get("BRIEF_PUSH_ENABLED") or "true").strip().lower() not in ("1", "true", "yes", "on"):
        log.info("brief: the morning push is off")
        return None
    from core import schedules as coreschedules
    from core.scheduler import Scheduler

    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)
    scheduler.add("today_brief", "today", run_brief_job, "cron",
                  description="daily at {}:{:02d}am, only when something is fixed; not on trip days".format(
                      HOUR, MINUTE),
                  hour=HOUR, minute=MINUTE)
    scheduler.add("today_brief_retry", "today", run_retry_job, "interval",
                  description="every {} minutes until noon, only when that morning's brief failed".format(RETRY_MINUTES),
                  quiet=True, minutes=RETRY_MINUTES)
    # Needs you, pushed (server/needs_push.py): the brief's neighbor, since
    # both read every section and only this process can.
    from server import needs_push

    scheduler.add("needs_push", "today", needs_push.run_job, "interval",
                  description="every {} minutes: what is new in Needs you, to the phone once; "
                              "quiet hours hold it for morning".format(needs_push.EVERY_MINUTES),
                  quiet=True, minutes=needs_push.EVERY_MINUTES)
    coreschedules.apply_saved(scheduler)
    scheduler.start()
    _scheduler = scheduler
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown()
        except Exception:                          # noqa: BLE001
            log.exception("brief: the scheduler did not stop cleanly")
        _scheduler = None
