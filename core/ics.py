"""iCalendar (RFC 5545) primitives, shared by dining and city.

Written when city needed to hand a phone an .ics and dining already had one.
The alternative was a second implementation of escaping and folding, which are
the two parts of this format that look trivial and are not:

  * **Escaping order matters.** Backslash first, then comma and semicolon —
    the other way round turns `\\,` into `\\\\,` and the comma comes back
    literal. An unescaped comma ends the property value early and the rest of
    the name is read as another parameter.
  * **The line cap is 75 octets, not 75 characters.** A name in accented Latin
    or in Japanese is longer on the wire than it looks, and a fold that counts
    characters splits a multi-byte character in half — which does not produce a
    wrong file, it produces one that is not UTF-8 at all.
  * **Line endings are CRLF**, and a bare CR inside a content line is illegal.
    Notes pasted from Windows carry one, and parsers either truncate the value
    at that byte or drop the event.

None of that is worth discovering twice. `apps/dining/app/services/ics_export.py`
keeps the calendar dining assembles from planned nights; what moved here is only
the format.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, List, Optional, Sequence, Tuple

# 75 octets is the cap. Content is folded at 73 so a continuation's leading
# space and the CRLF still fit inside it.
_LIMIT = 73


def escape(text: str) -> str:
    """RFC 5545 text escaping, with line endings normalized first.

    CRLF and lone CR both become `\\n` before anything else, because escaping
    only `\\n` leaves the CR sitting raw in the content line.
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def fold(line: str) -> Iterable[str]:
    """Split a content line at the octet cap, never mid-character."""
    if len(line.encode("utf-8")) <= 75:
        yield line
        return
    chunk, size = "", 0
    for char in line:
        char_size = len(char.encode("utf-8"))
        if size + char_size > _LIMIT:
            yield chunk
            chunk, size = " " + char, char_size + 1
        else:
            chunk += char
            size += char_size
    if chunk:
        yield chunk


def utc_stamp(local_dt: datetime, tz) -> str:
    """A naive wall-clock datetime in `tz` → the UTC form iCalendar wants.

    `tz` must be a `ZoneInfo`, not a pytz zone: `replace(tzinfo=...)` resolves
    the offset for that date on the former and gives you LMT on the latter,
    which is how a calendar ends up several minutes off.
    """
    return local_dt.replace(tzinfo=tz).astimezone(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )


def date_value(day) -> str:
    """A date-valued DTSTART, for an event with no known start time."""
    return day.strftime("%Y%m%d")


def document(prodid: str, events: Sequence[Sequence[Tuple[str, str]]]) -> str:
    """Wrap VEVENTs in a VCALENDAR and render the whole thing.

    Each event is a sequence of (property, value) pairs, already escaped by the
    caller — because which fields need escaping and which are structural
    (`DTSTART`, `STATUS`) is the caller's knowledge, not this function's.
    """
    lines: List[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:" + prodid,
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for event in events:
        lines.append("BEGIN:VEVENT")
        lines.extend("{}:{}".format(name, value) for name, value in event)
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")

    folded: List[str] = []
    for line in lines:
        folded.extend(fold(line))
    return "\r\n".join(folded) + "\r\n"


def filename(title: str, fallback: str = "event") -> str:
    """A safe download filename. ASCII only — `Content-Disposition` with a bare
    UTF-8 filename is not reliably understood, and the name is a convenience."""
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in (title or ""))
    while "--" in safe:
        safe = safe.replace("--", "-")
    safe = safe.strip("-")[:60]
    return (safe or fallback) + ".ics"
