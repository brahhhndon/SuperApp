"""Google Calendar: OAuth, reading events into calendar_blocks, writing holds.

Two ways in, both ending at the same token file:

  * scripts/authorize.py runs the loopback flow on a machine with a browser
    (a *Desktop* OAuth client) and writes token.json. Copy it to ./data on the
    server. This is the bootstrap path — the container never needs a browser.
  * /auth/google/start runs the same consent in-app against a *Web* OAuth
    client, for re-consenting if the refresh token is ever revoked.

Once a token exists the container only refreshes it, which needs no browser and
no user present.

Reading is deliberately conservative. A day is marked busy only when something
actually eats the evening; an all-day event that might just be a note gets
'maybe' rather than writing the night off. Rows written here are tagged
source='google_sync' and are the only rows sync will ever modify or delete —
anything you entered by hand is left exactly as you left it.
"""

import hashlib
import json
import logging
import os
import re
import tempfile
from datetime import date as date_type
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import CalendarBlock, PlannedNight
from app.schemas import AuthStatus, SyncResult
from app.services.booking_window import app_tz, today_local
from app.services.settings_store import get_calendars, get_write_calendar_id

log = logging.getLogger(__name__)

# calendar.events covers reading and writing events — the sync, holds and drop
# alarms. It does NOT cover listing which calendars the account has: the
# calendar picker needs calendarlist.readonly on top, which was learned the
# hard way when "Choose calendars" 403'd on a token that did everything else.
SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
]

# Marks events this app created, so sync can recognize its own writes. A hold
# is a real dinner and should read as 'booked'; a drop alarm is a note to
# yourself at 9 AM and must be ignored entirely, or the next sync would read it
# back as a busy day and dim the very night it's advertising.
APP_TAG_KEY = "dateNightTracker"
APP_TAG_VALUE = "hold"
ALARM_TAG_VALUE = "alarm"

# The hours that matter. A meeting at 11 AM does not stop you having dinner.
EVENING_START_HOUR = 17
EVENING_END_HOUR = 23

# All-day events, read semantically. Travel and houseguests kill an evening;
# arrival and departure days are ambiguous, so they get 'maybe' and you decide.
BUSY_KEYWORDS = (
    "trip", "travel", "traveling", "traveling", "visiting", "visit",
    "staying", "here", "vacation", "holiday", "wedding", "conference",
    "offsite", "retreat", "boat day", "out of town", "ooo", "away",
    "camping", "festival", "reunion", "anniversary trip",
)
MAYBE_KEYWORDS = (
    "fly home", "flying home", "flight home", "fly back", "arrive", "arrives",
    "arriving", "depart", "departs", "departing", "return", "returns",
    "returning", "landing", "lands", "tentative", "maybe", "tbd", "hold",
    "possible", "half day", "morning only",
)
BOOKED_KEYWORDS = (
    "date night", "dinner", "reservation", "resy", "opentable", "tock",
)


class GoogleCalendarError(RuntimeError):
    """Anything the user needs to read and act on, rather than a stack trace."""


# ── Credentials ──────────────────────────────────────────────────────────────


def _require_libraries():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError as exc:  # pragma: no cover - only when deps are missing
        raise GoogleCalendarError(
            "Google client libraries aren't installed. "
            "pip install -r requirements.txt"
        ) from exc
    return Credentials, Request, build


def token_available() -> bool:
    return os.path.exists(settings.token_path)


def connection_id() -> str:
    """Which consent the stored token came from: a short hash of its refresh
    token, which Google's hourly refreshes keep. "" when there is none.

    A new consent may be another Google account, where none of the events the
    app has written exist. The ledgers (drop alarms, the trip) keep the
    connection they were last checked under, and check every event again when
    it changes, whichever way the token arrived (in the app, or copied over)."""
    try:
        with open(settings.token_path, encoding="utf-8") as fh:
            token = json.load(fh).get("refresh_token") or ""
    except (OSError, ValueError, AttributeError):
        return ""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16] if token else ""


def _write_token(credentials) -> None:
    """Write token.json atomically — a half-written token locks you out."""
    path = settings.token_path
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    handle, tmp_path = tempfile.mkstemp(dir=parent, prefix=".token-", suffix=".json")
    try:
        with os.fdopen(handle, "w") as fh:
            fh.write(credentials.to_json())
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def load_credentials(refresh: bool = True):
    """Return usable credentials, or None if nobody has authorized yet."""
    Credentials, Request, _ = _require_libraries()

    if not token_available():
        return None

    try:
        # Deliberately not passing SCOPES: forcing the current list onto an
        # older token makes google-auth refuse to refresh it at all ("not all
        # requested scopes were granted"). A token with only calendar.events
        # still runs the sync, holds and alarms — the picker degrades alone.
        credentials = Credentials.from_authorized_user_file(settings.token_path)
    except (ValueError, json.JSONDecodeError) as exc:
        raise GoogleCalendarError(
            "token.json at {} is unreadable ({}). Re-run scripts/authorize.py.".format(
                settings.token_path, exc
            )
        )

    if refresh and not credentials.valid:
        if credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(Request())
                _write_token(credentials)
            except Exception as exc:
                raise GoogleCalendarError(
                    "Refreshing the Google token failed ({}). The refresh token may "
                    "have been revoked — re-authorize via /auth/google/start or "
                    "scripts/authorize.py.".format(exc)
                )
        else:
            raise GoogleCalendarError(
                "The stored Google token has no refresh token. Re-run "
                "scripts/authorize.py with prompt=consent."
            )
    return credentials


def _service():
    _, _, build = _require_libraries()
    credentials = load_credentials()
    if credentials is None:
        raise GoogleCalendarError(
            "Not authorized with Google yet. Run scripts/authorize.py and copy "
            "token.json into the data directory, or visit /auth/google/start."
        )
    # cache_discovery=False: the file cache wants a writable home dir, and the
    # container deliberately doesn't have a real one.
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)


def calendar_id(db: Optional[Session] = None) -> str:
    """Where this app *writes* — holds and drop alarms.

    Reading spans several calendars; writing has to pick one.
    """
    if db is not None:
        return get_write_calendar_id(db)
    return settings.google_calendar_id or "primary"


def read_calendars(db: Optional[Session] = None) -> List[Dict[str, str]]:
    """Every calendar the sync reads, each with a label for `origins`."""
    if db is not None:
        return get_calendars(db)
    return [{"id": settings.google_calendar_id or "primary", "label": "Primary"}]


def list_available_calendars(db: Optional[Session] = None) -> List[Dict[str, Any]]:
    """What the authorized account can see, for the picker.

    Beats typing calendar ids by hand — a secondary calendar's id is a 60-odd
    character string nobody should be transcribing.
    """
    service = _service()
    selected = {entry["id"] for entry in read_calendars(db)}
    write_target = calendar_id(db)

    out: List[Dict[str, Any]] = []
    page_token = None
    while True:
        try:
            response = (
                service.calendarList().list(pageToken=page_token, maxResults=250).execute()
            )
        except Exception as exc:
            # A token minted before the calendarlist scope was added can do
            # everything else this app needs — say what's missing rather than
            # relaying Google's 403.
            if "insufficientPermissions" in str(exc) or "Insufficient Permission" in str(exc):
                raise GoogleCalendarError(
                    "The stored Google token can read and write events but can't "
                    "list your calendars — it predates that permission. Re-run "
                    "scripts/authorize.py and copy the new token.json over; sync "
                    "and holds keep working in the meantime."
                )
            raise
        for item in response.get("items", []):
            out.append(
                {
                    "id": item["id"],
                    "label": item.get("summaryOverride") or item.get("summary") or item["id"],
                    "primary": bool(item.get("primary")),
                    "access_role": item.get("accessRole"),
                    "selected": item["id"] in selected,
                    "is_write_target": item["id"] == write_target,
                }
            )
        page_token = response.get("nextPageToken")
        if not page_token:
            break

    out.sort(key=lambda entry: (not entry["primary"], entry["label"].lower()))
    return out


def auth_status(db: Optional[Session] = None) -> AuthStatus:
    configured = settings.google_configured
    if not token_available():
        return AuthStatus(
            configured=configured,
            authorized=False,
            calendar_id=calendar_id(db),
            can_start_web_flow=configured and bool(settings.oauth_redirect_uri),
            message=(
                "No Google token yet. Run scripts/authorize.py on a machine with a "
                "browser and copy token.json into the data directory"
                + (", or visit /auth/google/start." if configured else ".")
            ),
        )
    try:
        credentials = load_credentials()
    except GoogleCalendarError as exc:
        return AuthStatus(
            configured=configured,
            authorized=False,
            calendar_id=calendar_id(db),
            can_start_web_flow=configured and bool(settings.oauth_redirect_uri),
            message=str(exc),
        )

    return AuthStatus(
        configured=configured,
        authorized=credentials is not None and credentials.valid,
        calendar_id=calendar_id(db),
        scopes=list(getattr(credentials, "scopes", []) or []),
        can_start_web_flow=configured and bool(settings.oauth_redirect_uri),
        message="Authorized. The sync job can read your calendar and create holds.",
    )


# ── The in-app web consent flow ──────────────────────────────────────────────


def _web_client_config() -> Dict[str, Any]:
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.oauth_redirect_uri],
        }
    }


def build_web_flow(state: Optional[str] = None):
    try:
        from google_auth_oauthlib.flow import Flow
    except ImportError as exc:  # pragma: no cover
        raise GoogleCalendarError(
            "google-auth-oauthlib isn't installed. pip install -r requirements.txt"
        ) from exc

    if not settings.google_configured:
        raise GoogleCalendarError(
            "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET aren't set, so the in-app "
            "consent flow can't run. Use scripts/authorize.py instead."
        )
    if not settings.oauth_redirect_uri:
        raise GoogleCalendarError(
            "OAUTH_REDIRECT_URI isn't set. It must exactly match a redirect URI "
            "registered on the Web OAuth client."
        )

    flow = Flow.from_client_config(_web_client_config(), scopes=SCOPES, state=state)
    flow.redirect_uri = settings.oauth_redirect_uri
    return flow


def web_authorization_url() -> Tuple[str, str, str]:
    """The consent URL, plus the two things the callback will need back.

    Returns `(url, state, code_verifier)`. The verifier is the part that is
    easy to drop: `authorization_url()` generates one, derives the
    `code_challenge` it sends to Google from it, and leaves it on the flow
    object — which this function then discards. The callback builds a *new*
    flow, so unless the verifier is carried across, the token exchange fails
    with "(invalid_grant) Missing code verifier" after consent has already been
    granted. `state` alone is not enough; PKCE needs both halves.
    """
    flow = build_web_flow()
    # offline + consent: we need a refresh token, and Google only re-issues one
    # when consent is forced. include_granted_scopes is off, as in the Gmail and
    # partner flows: with it on, Google adds what the same account granted those
    # (gmail.readonly) to this token, and the exchange then refuses the reply as
    # "Scope has changed", every time (review 2026-12-24).
    url, state = flow.authorization_url(
        access_type="offline", include_granted_scopes="false", prompt="consent"
    )
    return url, state, flow.code_verifier


def finish_web_flow(
    authorization_response_url: str,
    state: Optional[str] = None,
    code_verifier: Optional[str] = None,
) -> None:
    flow = build_web_flow(state=state)
    if code_verifier:
        # Restores the half of the PKCE pair that was generated when the
        # consent URL was built. Assigned rather than passed to fetch_token
        # because that is where the library reads it from.
        flow.code_verifier = code_verifier
    try:
        flow.fetch_token(authorization_response=authorization_response_url)
    except Warning as exc:
        # Not the permissions asked for. Never stored: token.json is not sealed,
        # so it must not carry more than the calendar's.
        granted = set(getattr(exc, "new_scope", None) or [])
        if set(SCOPES) - granted:
            raise GoogleCalendarError(
                "Calendar access was not granted in full. Connect again and tick every "
                "calendar box on Google's screen."
            ) from None
        raise GoogleCalendarError(
            "Google sent back more access than the calendar needs, so nothing was "
            "stored. Connect again."
        ) from None
    _write_token(flow.credentials)


# ── Reading ──────────────────────────────────────────────────────────────────


def _parse_event_dates(event: Dict[str, Any]) -> Tuple[Optional[datetime], Optional[datetime], bool]:
    """Return (start, end, all_day) as naive local datetimes."""
    start_raw = event.get("start", {})
    end_raw = event.get("end", {})

    if "date" in start_raw:  # all-day
        start = datetime.fromisoformat(start_raw["date"])
        end = datetime.fromisoformat(end_raw.get("date", start_raw["date"]))
        return start, end, True

    if "dateTime" not in start_raw:
        return None, None, False

    start = datetime.fromisoformat(start_raw["dateTime"]).astimezone(app_tz()).replace(tzinfo=None)
    end_value = end_raw.get("dateTime", start_raw["dateTime"])
    end = datetime.fromisoformat(end_value).astimezone(app_tz()).replace(tzinfo=None)
    return start, end, False


def _matches(text: str, keywords) -> bool:
    """A keyword as a word of its own, or its plural: "away" is not in
    "giveaway", nor "tock" in "stock" (review 2026-12-24)."""
    return any(re.search(r"\b{}(?:e?s)?\b".format(re.escape(word)), text) for word in keywords)


def classify_event(event: Dict[str, Any]) -> Optional[Tuple[List[date_type], str, str]]:
    """(dates, block_type, label) for one event, or None if it's irrelevant.

    Timed events only count when they overlap the evening. All-day events are
    read for meaning: travel and houseguests are busy, arrival and departure
    days are 'maybe' because half the evening usually survives them.
    """
    if event.get("status") == "cancelled":
        return None
    # "I'm free that day" — the user's own word for it, so believe it.
    if event.get("transparency") == "transparent":
        return None
    for attendee in event.get("attendees", []) or []:
        if attendee.get("self") and attendee.get("responseStatus") == "declined":
            return None

    tag = (event.get("extendedProperties", {}).get("private", {}) or {}).get(APP_TAG_KEY)

    # Our own drop alarms are notes about when to be at a keyboard, not
    # commitments. Reading them back as busy would have this app quietly
    # canceling the nights it just told you to chase.
    if tag == ALARM_TAG_VALUE:
        return None

    summary = (event.get("summary") or "").strip()
    label = summary or "Busy"
    haystack = "{} {}".format(summary, event.get("description") or "").lower()

    start, end, all_day = _parse_event_dates(event)
    if start is None:
        return None

    is_our_hold = tag == APP_TAG_VALUE

    if all_day:
        # Google's all-day end date is exclusive.
        days = []
        cursor = start.date()
        last = end.date() - timedelta(days=1)
        if last < cursor:
            last = cursor
        while cursor <= last:
            days.append(cursor)
            cursor += timedelta(days=1)

        if _matches(haystack, MAYBE_KEYWORDS):
            return days, "maybe", label
        if _matches(haystack, BUSY_KEYWORDS):
            return days, "busy", label
        # An unrecognized all-day event might be a birthday reminder. Flag the
        # night as uncertain rather than deleting it from consideration.
        return days, "maybe", label

    # Timed: which evenings does it actually eat? Every day it spans is asked,
    # not only the first: a work trip entered with times (Mon 8am to Thu 6pm
    # Pacific) takes every evening it covers, and a flight leaving at 11:30pm
    # takes the next one, not its own (review of 2026-11-20, M3).
    days = []
    cursor = start.date()
    while cursor <= end.date():
        evening_start = datetime.combine(cursor, datetime.min.time()).replace(hour=EVENING_START_HOUR)
        evening_end = datetime.combine(cursor, datetime.min.time()).replace(hour=EVENING_END_HOUR)
        if end > evening_start and start < evening_end:
            days.append(cursor)
        cursor += timedelta(days=1)
    if not days:
        return None

    if is_our_hold or _matches(haystack, BOOKED_KEYWORDS):
        return days, "booked", label
    return days, "busy", label


def fetch_events(
    start: date_type,
    end: date_type,
    db: Optional[Session] = None,
    calendar: Optional[str] = None,
) -> List[Dict[str, Any]]:
    service = _service()
    tz = app_tz()
    time_min = datetime(start.year, start.month, start.day, 0, 0, tzinfo=tz).isoformat()
    time_max = datetime(end.year, end.month, end.day, 23, 59, tzinfo=tz).isoformat()

    events: List[Dict[str, Any]] = []
    page_token = None
    while True:
        response = (
            service.events()
            .list(
                calendarId=calendar or calendar_id(db),
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,  # expand recurrences into real dates
                orderBy="startTime",
                maxResults=2500,
                pageToken=page_token,
            )
            .execute()
        )
        events.extend(response.get("items", []))
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return events


# busy beats maybe; a confirmed booking beats both.
_PRECEDENCE = {"maybe": 0, "busy": 1, "booked": 2}


def sync_calendar(db: Session, lookahead_days: Optional[int] = None) -> SyncResult:
    """Pull events and reconcile the google_sync rows in calendar_blocks."""
    lookahead_days = lookahead_days or settings.sync_lookahead_days
    start = today_local()
    end = start + timedelta(days=lookahead_days)

    calendars = read_calendars(db)

    # Events the app has been told to remove (a hold whose night is gone, left
    # when Google was down): tried again now, and never read back as "booked".
    from app.services import removals

    removals.drain(db, removals.OWNER)
    leaving = set(removals.pending(db, removals.OWNER))

    # date → (block_type, label, [origin labels])
    wanted: Dict[date_type, Tuple[str, str, List[str]]] = {}

    for calendar in calendars:
        try:
            events = fetch_events(start, end, db=db, calendar=calendar["id"])
        except GoogleCalendarError as exc:
            return SyncResult(ok=False, message=str(exc), range_start=start, range_end=end)
        except Exception as exc:  # network, quota, permissions
            log.exception("calendar sync failed for %s", calendar["id"])
            return SyncResult(
                ok=False,
                message="Google Calendar request failed for {}: {}".format(
                    calendar["label"], exc
                ),
                range_start=start,
                range_end=end,
            )

        for event in events:
            if event.get("id") in leaving:
                continue
            classified = classify_event(event)
            if classified is None:
                continue
            days, block_type, label = classified
            for day in days:
                if day < start or day > end:
                    continue

                current = wanted.get(day)
                if current is None:
                    wanted[day] = (block_type, label, [calendar["label"]])
                    continue

                origins = current[2]
                if calendar["label"] not in origins:
                    origins.append(calendar["label"])

                # One row per day, so the strongest claim on the evening wins
                # the label: a booking beats a trip beats a maybe.
                if _PRECEDENCE[block_type] > _PRECEDENCE[current[0]]:
                    wanted[day] = (block_type, label, origins)

    existing = {
        row.date: row
        for row in db.scalars(
            select(CalendarBlock).where(
                CalendarBlock.date >= start, CalendarBlock.date <= end
            )
        ).all()
    }

    created = updated = removed = 0
    now = datetime.now()

    for day, (block_type, label, origins) in wanted.items():
        origins_json = json.dumps(origins)
        row = existing.get(day)
        if row is None:
            db.add(
                CalendarBlock(
                    date=day,
                    block_type=block_type,
                    label=label,
                    source="google_sync",
                    origins=origins_json,
                    synced_at=now,
                )
            )
            created += 1
        elif row.source == "google_sync":
            if (
                row.block_type != block_type
                or row.label != label
                or row.origins != origins_json
            ):
                row.block_type = block_type
                row.label = label
                row.origins = origins_json
                updated += 1
            row.synced_at = now
        # A manual row is yours. Leave it alone.

    for day, row in existing.items():
        if row.source == "google_sync" and day not in wanted:
            db.delete(row)
            removed += 1

    db.commit()

    return SyncResult(
        ok=True,
        message="Synced {} day{} from {}.".format(
            len(wanted),
            "" if len(wanted) == 1 else "s",
            calendars[0]["label"]
            if len(calendars) == 1
            else "{} calendars".format(len(calendars)),
        ),
        created=created,
        updated=updated,
        removed=removed,
        synced_at=now,
        range_start=start,
        range_end=end,
    )


# ── Writing ──────────────────────────────────────────────────────────────────


class EventGone(GoogleCalendarError):
    """The event is not on that calendar any more (404/410): deleted by hand,
    or written to another calendar. A patch can't land; a fresh one can."""

    event_gone = True


def _gone(exc: Exception) -> bool:
    """Google's own status code, never the error's text: that holds the
    request's URL, and an event or calendar id can contain "404"."""
    return getattr(getattr(exc, "resp", None), "status", None) in (404, 410)


def insert_event(db: Optional[Session], body: Dict[str, Any]) -> str:
    """Create an event, return its id."""
    service = _service()
    event = service.events().insert(calendarId=calendar_id(db), body=body).execute()
    return event["id"]


def patch_event(db: Optional[Session], event_id: str, body: Dict[str, Any],
                calendar: Optional[str] = None) -> None:
    """`calendar`: the one the event was written to, when not the current."""
    service = _service()
    try:
        service.events().patch(calendarId=calendar or calendar_id(db), eventId=event_id, body=body).execute()
    except GoogleCalendarError:
        raise
    except Exception as exc:
        if _gone(exc):
            raise EventGone("event {} is no longer on that calendar".format(event_id)) from exc
        raise


def event_calendar(db: Optional[Session], row: Any) -> Dict[str, Any]:
    """The `calendar=` to reach a row's event by: only when it was written to
    a calendar other than the current write calendar (empty otherwise)."""
    made = getattr(row, "calendar_id", None)
    return {"calendar": made} if made and made != calendar_id(db) else {}


def delete_event(db: Optional[Session], event_id: str, calendar: Optional[str] = None) -> None:
    """Delete an event. Already-gone counts as success."""
    service = _service()
    try:
        service.events().delete(calendarId=calendar or calendar_id(db), eventId=event_id).execute()
    except Exception as exc:
        if _gone(exc):
            log.info("event %s was already gone from Google Calendar", event_id)
            return
        raise


# ── Writing holds ────────────────────────────────────────────────────────────


def create_hold(
    db: Session,
    night: PlannedNight,
    start_time: str = "19:00",
    end_time: str = "21:00",
    title: Optional[str] = None,
    description: Optional[str] = None,
) -> str:
    """Create a calendar event for a planned night. Returns the event id.

    Only ever called from an explicit button press — never from the sync job.
    """

    def _parse(value: str, fallback: Tuple[int, int]) -> Tuple[int, int]:
        try:
            hour, minute = value.split(":")[:2]
            return int(hour), int(minute)
        except (ValueError, AttributeError):
            return fallback

    start_hour, start_minute = _parse(start_time, (19, 0))
    end_hour, end_minute = _parse(end_time, (21, 0))

    start = datetime(night.date.year, night.date.month, night.date.day, start_hour, start_minute)
    end = datetime(night.date.year, night.date.month, night.date.day, end_hour, end_minute)
    if end <= start:
        end = start + timedelta(hours=2)

    body = {
        "summary": title or "Date night — {}".format(night.display_name),
        "description": description
        or (
            "Placeholder hold from the Date Night tracker. Confirm the actual "
            "reservation time once booked."
            + ("\n\n{}".format(night.notes) if night.notes else "")
        ),
        "start": {"dateTime": start.isoformat(), "timeZone": settings.app_timezone},
        "end": {"dateTime": end.isoformat(), "timeZone": settings.app_timezone},
        "extendedProperties": {"private": {APP_TAG_KEY: APP_TAG_VALUE}},
    }
    body.update(surprise_fields(night) if night.surprise else {})

    return insert_event(db, body)


SURPRISE_TITLE = "Busy"


def surprise_fields(night: PlannedNight) -> Dict[str, Any]:
    """What a hold says about a night, given whether it is a surprise.

    A surprise hold names nothing: "Busy", no description (the notes could
    name the place), and Google's private visibility, so anyone the calendar
    is shared with sees only that the time is taken. Turning a surprise off
    puts the night's own title back."""
    if night.surprise:
        return {"summary": SURPRISE_TITLE, "description": "", "visibility": "private"}
    confirmed = night.status == "confirmed" or bool(night.reservation_time)
    return {
        "summary": "{} — {}".format("Dinner" if confirmed else "Date night", night.display_name),
        "description": "Placeholder hold from the Date Night tracker."
        + ("\n\n{}".format(night.notes) if night.notes else ""),
        "visibility": "default",
    }


def hold_titles(night: PlannedNight) -> Tuple[str, ...]:
    """The titles this night's event may have. The time the partner records moves an
    event and leaves its title, so a booked night's may still say "Date night"."""
    if night.surprise:
        return (SURPRISE_TITLE,)
    return tuple("{} — {}".format(kind, night.display_name) for kind in ("Dinner", "Date night"))


def delete_hold(db: Session, event_id: str, calendar: Optional[str] = None) -> None:
    if calendar:
        delete_event(db, event_id, calendar=calendar)
    else:
        delete_event(db, event_id)
