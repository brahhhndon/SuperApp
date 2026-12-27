"""Research around the trip: opening hours re-checked online, and the
events that fall inside it (Día de Muertos's on a trip to Mexico over Nov 1, the city's own on any other).

**Everything here is a proposal.** Nothing is written to Notion and nothing
changes the plan. A finding sits beside what Notion says, with the source's own
words and a link, for a person to read and decide.

**A finding stands only on words that are really in the source.** The model is
given numbered sources and told to use nothing else, and to quote the words it
relied on. Then the quote is looked for in that source, and an answer whose
quote is not there is thrown away as unsupported. This is the guard that
matters: a model asked for a restaurant's hours will produce plausible hours
whether or not any source contains them, and plausible is exactly the failure
that gets believed on the day.

**Events must be dated 2026 by their source.** Día de Muertos is annual and
the search results are full of last year's schedule — same names, same places,
different days. A dated quote alone is not enough, because "31 de octubre"
appears every year; the source has to say 2026 somewhere.

Runs in a background thread, one per kind at a time. A run is a few dozen
searches, page fetches and model calls — minutes, not the 100 seconds
Cloudflare allows a request — so the route starts it and the screen polls.
In-process state is safe only because the app runs one worker (CLAUDE.md:
that is a correctness constraint, not a tuning choice).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from apps.trip import config as trip_config
from apps.trip import db, hours, scope, when

log = logging.getLogger("trip.research")

FEATURE = "trip"
MAX_TOKENS = 900
MODEL_DEADLINE = 60.0           # seconds for one model ladder; a background run, not a request
HOURS_PER_RUN = 12              # places re-checked in one run, worst-first
FRESH_DAYS = 3                  # a place checked more recently than this is skipped
SOURCES_PER_PLACE = 6
PAGES_PER_PLACE = 3             # results whose page text is fetched, not just the snippet
EVIDENCE_CHARS = 1600           # per source, after trimming to the relevant lines

# Pages that never yield readable hours to a plain fetch — maps, social, the
# big review sites behind bot walls. Their snippets still count.
_NO_FETCH = ("google.", "goo.gl", "instagram.com", "facebook.com", "tiktok.com",
             "tripadvisor.", "yelp.", "x.com", "twitter.com", "opentable.")


# ── The outside world, as four replaceable calls ─────────────────────────────
#
# Module-level so tests replace them and nothing in the suite touches a socket,
# a search backend or a model. The defaults import dining's search lazily: it
# is the app's one search ladder — cached, budgeted, and guarded against a
# half-working SearXNG — and a second one here would be a second set of quotas
# to double-spend.

def _search(query: str, limit: int) -> List[Dict[str, str]]:
    from app.services import web_search

    return [{"title": r.title, "url": r.url, "snippet": r.snippet or ""}
            for r in web_search.search_web(query, limit=limit)]


def _fetch(url: str) -> Optional[str]:
    from app.services import news_search

    return news_search.fetch_article_body(url)


def _ask(prompt: str) -> Tuple[str, list]:
    from core import budget as corebudget
    from core import llm as corellm

    return corellm.call_free_provider(
        prompt, MAX_TOKENS, corellm.LLMConfig.from_env(),
        within_budget=lambda provider: corebudget.within_budget(provider, feature=FEATURE),
        feature=FEATURE, deadline=MODEL_DEADLINE)


SEARCH: Callable[[str, int], List[Dict[str, str]]] = _search
FETCH: Callable[[str], Optional[str]] = _fetch
ASK: Callable[[str], Tuple[str, list]] = _ask


def available() -> Dict[str, Any]:
    """Can research run here at all? Names, never keys."""
    try:
        from app.services import web_search

        backends = web_search.configured_backends()
    except Exception as exc:                     # noqa: BLE001
        backends = []
        log.info("trip research: search unavailable: %s", exc)
    try:
        from core import llm as corellm

        models = list(corellm.LLMConfig.from_env().configured_providers())
    except Exception:                            # noqa: BLE001
        models = []
    reasons = []
    if not backends:
        reasons.append("no web search backend is configured (SearXNG, Brave or Tavily)")
    if not models:
        reasons.append("no model provider key is set")
    return {"ok": not reasons, "search": backends, "models": models, "reasons": reasons}


# ── Quotes: the check that a finding rests on real words ─────────────────────

def _plain(text: str) -> str:
    """Lowercase, accents off, dashes and quotes unified, whitespace collapsed.

    A model copying "Lunes a sábado, 13:00–23:00" back as "lunes a sabado,
    13:00-23:00" has quoted it; the comparison should not depend on which
    dash or whether the accent survived.
    """
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[‐‑‒–—―−]", "-", text)
    text = re.sub(r"[“”«»„\"]", '"', text)
    text = re.sub(r"[‘’‚`´]", "'", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .;:,")


MIN_QUOTE = 12


def quoted(quote: str, source_text: str) -> bool:
    q = _plain(quote)
    return len(q) >= MIN_QUOTE and q in _plain(source_text)


_CLOCK = re.compile(r"(\d{1,2})(?:[:.h](\d{2}))?\s*(a\.?m|p\.?m)?")
_NOON, _MIDNIGHT = re.compile(r"\bnoon\b|\bmediodia\b"), re.compile(r"\bmidnight\b|\bmedianoche\b")
_ALL_DAY = re.compile(r"24\s*(?:hours|hrs|horas|h\b|/)")


def _clocks(quote: str) -> set:
    """Every minute of the day the quote may be naming. "7" with no am or pm is both."""
    said = _plain(quote)
    out = set()
    if _NOON.search(said):
        out.add(720)
    if _MIDNIGHT.search(said) or _ALL_DAY.search(said):
        out.add(0)
    for m in _CLOCK.finditer(said):
        hour, minute, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if hour > 24 or minute > 59:
            continue
        if hour > 12 or not half:
            out.add((hour * 60 + minute) % 1440)
        if hour <= 12:
            for add in ((0,) if half and half[0] == "a" else (720,) if half else (0, 720)):
                out.add((hour % 12) * 60 + minute + add)
    return out


def supported(found: str, quote: str) -> bool:
    """Whether each opening and closing time in `found` is one the quote names. The quote being
    real is not enough: a real sentence could be handed back with hours it does not say."""
    said = _clocks(quote)
    return all(minute % 1440 in said for spans in hours.parse(found).intervals.values()
               for span in spans for minute in span)


# ── Evidence: the parts of a page worth showing a model ──────────────────────

_DAY_WORDS = (r"lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|diario|"
              r"todos los d[ií]as|mon|tue|wed|thu|fri|sat|sun|daily|weekdays|weekends")
_DAY_WORD = re.compile(r"(?i)\b(" + _DAY_WORDS + r")\w*\b")
_OPEN_WORD = re.compile(r"(?i)\b(horario|hours|abierto|open|cerrado|closed)\b")
_TIME_LIKE = re.compile(r"(?i)\d(:\d{2}|\s*(am|pm))")
_DIGIT = re.compile(r"\d")


def _says_hours(text: str) -> bool:
    """A line with a day and then a number, or "open" or "closed" and then a time. Looked for
    from the first such word on, so a long line is read once and not once for every word in it."""
    for line in text.splitlines():
        for word, then in ((_DAY_WORD, _DIGIT), (_OPEN_WORD, _TIME_LIKE)):
            said = word.search(line)
            if said and then.search(line, said.end()):
                return True
    return False


def _lines(text: str, keep: Callable[[str], bool], limit: int) -> str:
    out: List[str] = []
    size = 0
    for line in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        line = line.strip()
        if line and keep(line):
            out.append(line)
            size += len(line) + 1
            if size >= limit:
                break
    return "\n".join(out)[:limit]


@dataclass
class Source:
    number: int
    title: str
    url: str
    text: str


def _on_a_booking_platform(url: str) -> bool:
    """Whether `url` is a booking platform's page, which the dining fetch under
    FETCH refuses (it is not asked from here; Check now is how the app asks a
    platform). Dining's own test, when its `app` package is on the path, as it
    is in the server; otherwise Check now's list."""
    try:
        from app.config import on_a_booking_platform
    except ImportError:                     # trip's own suite, without dining's package
        from core import availability

        return availability.platform_of(url) is not None
    return on_a_booking_platform(url)


def _gather(queries: Sequence[str], keep: Callable[[str], bool], per_query: int,
            pages: int, cap: int) -> List[Source]:
    seen: Dict[str, Dict[str, str]] = {}
    for q in queries:
        for r in SEARCH(q, per_query) or []:
            url = (r.get("url") or "").strip()
            if url and url not in seen:
                seen[url] = r
    sources: List[Source] = []
    fetched = 0
    for url, r in list(seen.items())[:cap]:
        parts = [r.get("snippet") or ""]
        # A page that is never fetched takes none of the `pages` slots: a Tock or Resy hit near the
        # top left the place's own site, lower down, unread (second review of 2026-11-20, L2).
        if fetched < pages and not any(bad in url for bad in _NO_FETCH) and not _on_a_booking_platform(url):
            body = FETCH(url)
            fetched += 1
            if body:
                parts.append(_lines(body, keep, EVIDENCE_CHARS))
        text = "\n".join(p for p in parts if p).strip()
        if text:
            sources.append(Source(len(sources) + 1, (r.get("title") or "").strip(), url, text))
    return sources


def _render(sources: Sequence[Source]) -> str:
    return "\n\n".join("[{}] {} — {}\n{}".format(s.number, s.title, s.url, s.text)
                       for s in sources)


def _source(sources: Sequence[Source], number: Any) -> Optional[Source]:
    try:
        n = int(number)
    except (TypeError, ValueError):
        return None
    return next((s for s in sources if s.number == n), None)


# ── Hours ────────────────────────────────────────────────────────────────────

HOURS_PROMPT = """You are checking the regular opening hours of one place in {city}, using ONLY the numbered sources below. Do not use anything you already know about this place.

Place: {name}{zone}

Sources:
{sources}

Reply with a JSON array and nothing else.
If the sources state this place's regular opening hours, reply with one object:
  {{"hours": "...", "source": <number>, "quote": "...", "as_of": "..." or null}}
- "hours": in this exact notation — English three-letter days, 24-hour clock, ranges with "-", groups separated by "; ", closed days after " · Closed: ". Example: "Mon-Sat 13:00-23:00; Sun 13:00-18:00 · Closed: Tue". Translate Spanish day names (lunes = Mon, martes = Tue, miércoles = Wed, jueves = Thu, viernes = Fri, sábado = Sat, domingo = Sun).
- "source": the number of the one source the hours come from.
- "quote": the words in that source that state the hours, copied exactly, character for character. Do not paraphrase, translate or join separate passages.
- "as_of": a date or year the source gives for these hours, or null.
If no source states this place's hours, or a source describes a different place with a similar name, reply with [].
"""


def _visits(conn, trip_id: Optional[str] = None) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[Dict[str, Any]]]]:
    """Places from one trip's snapshot, and which stops visit each one, when."""
    trip = scope.resolve(trip_id)
    places: Dict[str, Dict[str, Any]] = {}
    for r in conn.execute("SELECT id, props FROM pages WHERE source = 'places' AND trip_id = ?", (trip,)):
        props = json.loads(r["props"])
        places[r["id"]] = {"id": r["id"], "name": props.get("Name") or "",
                           "zone": props.get("Zone") or "", "priority": props.get("Priority") or "",
                           "hours": props.get("Hours") or ""}
    visits: Dict[str, List[Dict[str, Any]]] = {}
    for r in conn.execute("SELECT props FROM pages WHERE source = 'itinerary' AND trip_id = ?", (trip,)):
        props = json.loads(r["props"])
        on, begins, _ = when.span(props.get("Date"), trip)
        if on is None:
            continue
        # A clock time from the Date, in the trip's zone, beats the Time text.
        time_text = "{:02d}:{:02d}".format(begins // 60, begins % 60) if begins is not None else (props.get("Time") or "")
        for pid in props.get("Place") or []:
            if pid in places:
                visits.setdefault(pid, []).append(
                    {"date": on, "time": time_text, "stop": props.get("Stop") or ""})
    return places, visits


def compare(notion_text: str, found_text: str, visits: Sequence[Dict[str, Any]]) -> Tuple[str, str]:
    """What a found schedule means for the stops that use this place.

    Four answers, decided per visit and then summed up:

      * ``problem``    the source has it shut, or the time outside its hours,
                       on a day the plan goes there
      * ``resolves``   Notion's note could not answer (unreadable, conflicting,
                       appointment) and the source says it is open
      * ``agrees``     both say open for every visit
      * ``unreadable`` the found hours could not be read either
    """
    found = hours.parse(found_text)
    if not found.parsed:
        return "unreadable", "the hours found could not be read"
    notion = hours.parse(notion_text)
    problems, settled = [], []
    for v in visits:
        window, exact = hours.stop_window(v["time"])
        mine = hours.check(found, v["date"], window, exact)
        theirs = hours.check(notion, v["date"], window, exact)
        when = "{} {}".format(v["date"].strftime("%a %b %-d"), v["time"]).strip()
        if mine.status in ("closed", "outside", "not-listed"):
            problems.append("{}: {}".format(when, mine.detail))
        elif mine.status == "open" and theirs.status != "open":
            settled.append("{}: {}".format(when, mine.detail))
    if problems:
        return "problem", "; ".join(problems)
    if settled:
        return "resolves", "; ".join(settled)
    return "agrees", "open for every planned visit"


def _ask_list(prompt: str) -> Tuple[Optional[str], list]:
    provider, answer = ASK(prompt)
    return provider, answer if isinstance(answer, list) else []


def check_place(place: Dict[str, Any], visits: Sequence[Dict[str, Any]],
                cfg: Optional[trip_config.TripConfig] = None) -> Dict[str, Any]:
    """Research one place's hours. Returns a finding row, not yet stored.

    `cfg` is the trip's (Mexico City's when none): its city goes in the searches and the
    prompt, and its local name and language's word for hours in a second search."""
    cfg = cfg or trip_config.get()
    name = place["name"]
    base = {"kind": "hours", "subject": place["id"], "name": name, "found": None,
            "quote": None, "source_url": None, "source_title": None, "as_of": None,
            "provider": None, "detail": None}
    queries = ['"{}" {} {}'.format(name, cfg.local_city, cfg.hours_word)] if cfg.local_city and cfg.hours_word else []
    queries.append('"{}" {} hours'.format(name, cfg.city))
    sources = _gather(queries, _says_hours,
                      per_query=SOURCES_PER_PLACE, pages=PAGES_PER_PLACE, cap=SOURCES_PER_PLACE)
    # No results at all is not "nothing found online". dining's search returns
    # [] when its hourly budget is spent or every backend failed, exactly as it
    # does for a query with no answer — so a run that outlasted the budget
    # reported every remaining place as checked and empty, and then skipped
    # them for three days. Reported as its own status, and retried next run.
    if not sources:
        return {**base, "status": "no-results",
                "detail": json.dumps({"why": "the search returned nothing — it may have hit its "
                                             "hourly limit or failed; this place will be retried"})}
    # Nothing that looks like hours anywhere means nothing for a model to read,
    # and asking anyway is a call spent on an invitation to invent.
    if not any(_says_hours(s.text) for s in sources):
        return {**base, "status": "not-found",
                "detail": json.dumps({"why": "no source mentioned hours", "sources": len(sources)})}

    prompt = HOURS_PROMPT.format(city=cfg.city, name=name,
                                 zone=" ({})".format(place["zone"]) if place.get("zone") else "",
                                 sources=_render(sources))
    provider, answer = _ask_list(prompt)
    item = next((a for a in answer if isinstance(a, dict) and a.get("hours")), None)
    if item is None:
        return {**base, "status": "not-found", "provider": provider,
                "detail": json.dumps({"why": "the sources did not state this place's hours"})}

    source = _source(sources, item.get("source"))
    quote = str(item.get("quote") or "")
    if source is None or not quoted(quote, source.text):
        return {**base, "status": "unsupported", "provider": provider, "found": str(item["hours"]),
                "quote": quote or None,
                "detail": json.dumps({"why": "the quote it gave is not in the source it named"})}

    if not supported(str(item["hours"]), quote):
        return {**base, "status": "unsupported", "provider": provider, "found": str(item["hours"]), "quote": quote,
                "detail": json.dumps({"why": "the quote it gave does not say those hours"})}

    status, why = compare(place["hours"], str(item["hours"]), visits)
    return {**base, "status": status, "found": str(item["hours"]), "quote": quote,
            "source_url": source.url, "source_title": source.title,
            "as_of": str(item["as_of"])[:40] if item.get("as_of") else None, "provider": provider,
            "detail": json.dumps({"why": why, "notion": place["hours"]})}


# Worst first: what the plan cannot answer goes ahead of what it merely has.
_ORDER = {"conflict": 0, "unknown": 1, "not-listed": 2, "outside": 3, "closed": 4, "open": 5}


def hours_candidates(conn, today: date, force: bool = False,
                     trip_id: Optional[str] = None) -> List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]:
    trip = scope.resolve(trip_id)
    cfg = trip_config.get(trip, conn)
    places, visits = _visits(conn, trip)
    recent = set()
    if not force:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=FRESH_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        recent = {r["subject"] for r in conn.execute(
            "SELECT subject FROM findings WHERE kind = 'hours' AND created_at >= ? AND trip_id = ? "
            "AND status NOT IN ('error', 'no-results')", (cutoff, trip))}
    ranked = []
    for pid, vs in visits.items():
        upcoming = [v for v in vs if v["date"] >= today]
        if not upcoming or pid in recent:
            continue
        place = places[pid]
        schedule = hours.parse(place["hours"])
        worst = min(_ORDER.get(hours.check(schedule, v["date"], *hours.stop_window(v["time"], cfg.meals)).status, 5)
                    for v in upcoming)
        must = 0 if "must" in place["priority"].lower() else 1
        ranked.append(((worst, must, min(v["date"] for v in upcoming)), place, upcoming))
    ranked.sort(key=lambda r: r[0])
    return [(place, vs) for _, place, vs in ranked[:HOURS_PER_RUN]]


# ── Día de Muertos events ────────────────────────────────────────────────────

EVENT_QUERIES = (
    "Día de Muertos 2026 Ciudad de México programa de actividades",
    "Gran Desfile de Día de Muertos 2026 CDMX fecha y hora",
    "Mega Procesión de Catrinas 2026 CDMX fecha",
    "Ofrenda Monumental Zócalo 2026 fechas",
    "Day of the Dead 2026 Mexico City events schedule",
)
MAX_EVENT_QUERIES = 8

_EVENT_LINE = re.compile(
    r"(?i)(2026|\b(2[3-9]|3[01])\s+de\s+octubre|\b[12]\s+de\s+noviembre|"
    r"october\s+(2[3-9]|3[01])|november\s+[12]\b|oct(ubre)?\.?\s+(2[3-9]|3[01])|nov(iembre)?\.?\s+[12]\b)")

EVENTS_PROMPT = """You are listing Día de Muertos events in {city} between {start} and {end}, using ONLY the numbered sources below. Do not use anything you already know: these events repeat every year, and only what these sources say about {year} counts.

Sources:
{sources}

Reply with a JSON array and nothing else, one object per event the sources date within {start} to {end}, {year}:
  {{"name": "...", "date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD" or null, "time": "HH:MM" or null, "place": "..." or null, "source": <number>, "quote": "..."}}
- "quote": the words in that source that give the event's date (and time, if stated), copied exactly, character for character.
- Leave out anything the sources do not date in {year}. If there is nothing, reply with [].
"""


# Any other trip (review 2026-11-13, #20): the events in its own city on its own dates. These searches used to
# be Mexico City's Muertos program for every trip, so a Paris trip searched CDMX and spent the budget on it.
CITY_EVENT_QUERIES = (
    "{city} events {months} {year}",
    "{city} festivals {months} {year}",
    "{city} concerts exhibitions {months} {year}",
    "what's on in {city} {months} {year}",
)
MUERTOS_CITY_QUERIES = (
    "Día de Muertos {year} {local} programa de actividades",
    "Day of the Dead {year} {city} events schedule",
)

CITY_EVENTS_PROMPT = """You are listing events in {city} between {start} and {end} (festivals, concerts, exhibitions, markets, parades, sports and holidays a visitor could go to), using ONLY the numbered sources below. Do not use anything you already know: many events repeat every year, and only what these sources say about {year} counts.

Sources:
{sources}

Reply with a JSON array and nothing else, one object per event the sources date within {start} to {end}, {year}:
  {{"name": "...", "date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD" or null, "time": "HH:MM" or null, "place": "..." or null, "source": <number>, "quote": "..."}}
- "quote": the words in that source that give the event's date (and time, if stated), copied exactly, character for character.
- Leave out anything the sources do not date in {year}. If there is nothing, reply with [].
"""

_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")


def _months_between(start: date, end: date) -> List[int]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month) and len(out) < 12:
        out.append(m)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _years(start: date, end: date) -> str:
    """"2026", or "2026 2027" for a trip over the New Year."""
    return " ".join(str(y) for y in range(start.year, end.year + 1))


def event_search(start: date, end: date, stops: Sequence[Dict[str, Any]],
                 cfg: trip_config.TripConfig) -> Tuple[List[str], Callable[[str], bool], str]:
    """What an events run searches for, which lines of a page count as dated, and the prompt: Mexico City's
    Día de Muertos program for Mexico City; the Muertos program in the trip's own city for another Mexican
    trip over Oct 31 to Nov 2 (config.muertos_season); and for any other trip, its own city's events."""
    year = _years(start, end)
    if cfg.muertos_season(start, end):
        planned = [s for s in stops if (s.get("kind") or "").lower().startswith("día de muertos")
                   or "muertos" in (s.get("kind") or "").lower()]
        base = list(EVENT_QUERIES) if cfg.is_default else [
            q.format(year=year, city=cfg.city, local=cfg.local_city or cfg.city) for q in MUERTOS_CITY_QUERIES]
        queries = base + ['"{}" {}'.format(s["name"], year) for s in planned]
        return queries, lambda line: bool(_EVENT_LINE.search(line)), EVENTS_PROMPT
    months = _months_between(start, end)
    names = " ".join(_MONTHS[m - 1].capitalize() for m in months[:2])
    cities = [cfg.city] + ([cfg.local_city] if cfg.local_city and cfg.local_city != cfg.city else [])
    queries = [q.format(city=c, months=names, year=year) for c in cities for q in CITY_EVENT_QUERIES]
    planned = [s for s in stops if (s.get("kind") or "").lower() == "event"]
    queries += ['"{}" {}'.format(s["name"], year) for s in planned]
    dated = re.compile(r"(?i)\b({}|{})\b".format(
        "|".join({str(y) for y in range(start.year, end.year + 1)}),
        "|".join(name for m in months for name in (_MONTHS[m - 1], _MONTHS[m - 1][:3]))))
    return queries, lambda line: bool(dated.search(line)), CITY_EVENTS_PROMPT


def _norm_words(text: str) -> set:
    stop = {"de", "del", "la", "el", "los", "las", "y", "en", "the", "of", "a", "at", "on", "dia", "muertos"}
    return {w for w in re.findall(r"[a-z0-9]+", _plain(text)) if w not in stop and len(w) > 2}


def match_stop(event_name: str, stops: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The itinerary stop this event most plausibly is, by shared words.

    Measured against the two names' combined words, not the shorter one's.
    Against the shorter, "Desfile de Alebrijes Monumentales" was the planned
    "Gran Desfile de Día de Muertos" — one shared "desfile" out of two words —
    and an unrelated parade was reported as yours on a different date.
    """
    words = _norm_words(event_name)
    best, score = None, 0.0
    for stop in stops:
        theirs = _norm_words(stop["name"])
        if not words or not theirs:
            continue
        overlap = len(words & theirs) / len(words | theirs)
        if overlap > score:
            best, score = stop, overlap
    return best if score >= 0.5 else None


def _clock(text: Optional[str]) -> Optional[int]:
    window, exact = hours.stop_window(text)
    return window[0] if window and exact else None


def compare_event(event: Dict[str, Any], stop: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    if stop is None:
        return "not-planned", "not on the itinerary"
    if stop["date"] and event["date"] != stop["date"]:
        return "date-differs", "the plan has it on {}, the source on {}".format(stop["date"], event["date"])
    found, planned = _clock(event.get("time")), _clock(stop.get("time"))
    if found is not None and planned is not None and abs(found - planned) >= 30:
        return "time-differs", "the plan says {}, the source says {}".format(stop["time"], event["time"])
    return "on-plan", "matches the plan"


def _names_year(source: Source, year: str) -> bool:
    return year in source.text or year in source.url or year in source.title


def _until(value: Any, start: date) -> Optional[str]:
    """An event's last day, when it is a day and not before its first."""
    try:
        end = date.fromisoformat(value[:10]) if isinstance(value, str) else None
    except ValueError:
        return None
    return end.isoformat() if end and end >= start else None


def _hhmm(value: Any) -> Optional[str]:
    """A time as asked for. Anything else is dropped: these are shown where words can be links."""
    text = value.strip() if isinstance(value, str) else ""
    return text if re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", text) else None


def find_events(start: date, end: date, stops: Sequence[Dict[str, Any]],
                cfg: Optional[trip_config.TripConfig] = None) -> List[Dict[str, Any]]:
    """The trip's events in the window, verified, matched to the plan: the Día de Muertos program on a trip
    where it falls (event_search), its own city's events on any other."""
    cfg = cfg or trip_config.get()
    years = _years(start, end)
    queries, keep, prompt = event_search(start, end, stops, cfg)
    sources = _gather(queries[:MAX_EVENT_QUERIES], keep, per_query=5, pages=5, cap=10)
    # The year has to be in the source itself. Last year's program is the
    # commonest result for every one of these searches.
    sources = [s for s in sources if any(_names_year(s, y) for y in years.split())]
    if not sources:
        return []

    provider, answer = _ask_list(prompt.format(
        city=cfg.city, start=start.isoformat(), end=end.isoformat(), year=" or ".join(years.split()),
        sources=_render(sources)))
    out: Dict[str, Dict[str, Any]] = {}
    for item in answer:
        if not isinstance(item, dict) or not item.get("name") or not item.get("date"):
            continue
        try:
            on = date.fromisoformat(str(item["date"])[:10])
        except ValueError:
            continue
        if not (start <= on <= end):
            continue
        source = _source(sources, item.get("source"))
        quote = str(item.get("quote") or "")
        if source is None or not quoted(quote, source.text) or not _names_year(source, str(on.year)):
            continue
        event = {"name": str(item["name"]).strip()[:200], "date": on.isoformat(),
                 "end_date": _until(item.get("end_date"), on), "time": _hhmm(item.get("time")),
                 "place": item["place"].strip()[:200] or None if isinstance(item.get("place"), str) else None}
        stop = match_stop(event["name"], stops)
        status, why = compare_event(event, stop)
        key = "{}|{}".format(" ".join(sorted(_norm_words(event["name"]))), event["date"])
        out.setdefault(key, {
            "kind": "event", "subject": key, "name": event["name"], "status": status,
            "found": " ".join(x for x in (event["date"], event["time"] or "") if x),
            "quote": quote, "source_url": source.url, "source_title": source.title,
            "as_of": str(on.year), "provider": provider,
            "detail": json.dumps({"why": why, "event": event,
                                  "stop": stop["name"] if stop else None}, ensure_ascii=False),
        })
    return list(out.values())


# ── Runs ─────────────────────────────────────────────────────────────────────

_lock = threading.Lock()
_running: Dict[Tuple[str, str], int] = {}       # (kind, trip id) → run id: one run of a kind per trip


def _without_trip(row) -> Dict[str, Any]:
    """A table row as it was before trips had an id: payloads built from a
    whole row must not gain a column nobody asked for."""
    return {k: row[k] for k in row.keys() if k != "trip_id"}


def _store(conn, run_id: int, finding: Dict[str, Any], trip_id: Optional[str] = None) -> None:
    conn.execute(
        "INSERT INTO findings (run_id, kind, subject, name, status, found, quote, source_url, "
        "source_title, as_of, provider, detail, trip_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, finding["kind"], finding["subject"], finding["name"], finding["status"],
         finding.get("found"), finding.get("quote"), finding.get("source_url"),
         finding.get("source_title"), finding.get("as_of"), finding.get("provider"),
         finding.get("detail"), scope.resolve(trip_id)))


def _progress(conn, run_id: int, **fields) -> None:
    sets = ", ".join("{} = ?".format(k) for k in fields)
    conn.execute("UPDATE research_runs SET {} WHERE id = ?".format(sets), (*fields.values(), run_id))
    conn.commit()


def run_hours(run_id: int, today: date, force: bool = False, trip_id: Optional[str] = None) -> str:
    trip = scope.resolve(trip_id)
    conn = db.connect()
    try:
        todo = hours_candidates(conn, today, force, trip)
        cfg = trip_config.get(trip, conn)
        _progress(conn, run_id, total=len(todo))
        counts: Dict[str, int] = {}
        for i, (place, visits) in enumerate(todo, 1):
            try:
                finding = check_place(place, visits, cfg)
                _store(conn, run_id, finding, trip)
            except Exception as exc:              # noqa: BLE001 — one place must not end the run
                log.warning("trip research: %s failed: %s", place["name"], exc)
                finding = {"kind": "hours", "subject": place["id"], "name": place["name"],
                           "status": "error", "detail": json.dumps({"why": str(exc)[:300]})}
                _store(conn, run_id, finding, trip)
            counts[finding["status"]] = counts.get(finding["status"], 0) + 1
            _progress(conn, run_id, done=i)
        return ", ".join("{} {}".format(n, s) for s, n in sorted(counts.items())) or "nothing to check"
    finally:
        conn.close()


def run_events(run_id: int, today: date, trip_id: Optional[str] = None) -> str:
    trip = scope.resolve(trip_id)
    conn = db.connect()
    try:
        _progress(conn, run_id, total=1)
        stops = []
        for r in conn.execute("SELECT props FROM pages WHERE source = 'itinerary' AND trip_id = ?", (trip,)):
            props = json.loads(r["props"])
            on, begins, _ = when.span(props.get("Date"), trip)
            stops.append({"name": props.get("Stop") or "", "date": on.isoformat() if on else None,
                          "time": "{:02d}:{:02d}".format(begins // 60, begins % 60) if begins is not None
                                  else (props.get("Time") or ""),
                          "kind": props.get("Kind") or ""})
        dated = sorted(s["date"] for s in stops if s["date"])
        if not dated:
            return "no dated stops to search around"
        start, end = date.fromisoformat(dated[0]), date.fromisoformat(dated[-1])
        found = find_events(start, end, stops, trip_config.get(trip, conn))
        with conn:
            # A run replaces the last run's events: an event a newer search no
            # longer finds should not linger as if it had been confirmed.
            conn.execute("DELETE FROM findings WHERE kind = 'event' AND trip_id = ?", (trip,))
            for f in found:
                _store(conn, run_id, f, trip)
        _progress(conn, run_id, done=1)
        return "{} event(s) found".format(len(found))
    finally:
        conn.close()


RUNNERS: Dict[str, Callable[..., Any]] = {"hours": run_hours, "events": run_events}


def start(kind: str, today: Optional[date] = None, force: bool = False,
          background: bool = True, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """Start a run of `kind` for one trip, or return the one already going."""
    if kind not in RUNNERS:
        raise ValueError("unknown research kind: {}".format(kind))
    trip = scope.resolve(trip_id)
    today = today or when.now(trip).date()
    with _lock:
        if (kind, trip) in _running:
            return status(_running[(kind, trip)], trip)
        conn = db.connect()
        try:
            run_id = conn.execute("INSERT INTO research_runs (kind, trip_id) VALUES (?, ?)", (kind, trip)).lastrowid
            conn.commit()
        finally:
            conn.close()
        _running[(kind, trip)] = run_id

    def body():
        conn = db.connect()
        try:
            args = (run_id, today, force, trip) if kind == "hours" else (run_id, today, trip)
            summary = RUNNERS[kind](*args)
            _progress(conn, run_id, state="done", summary=summary,
                      finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        except Exception as exc:                  # noqa: BLE001 — recorded, never swallowed
            log.exception("trip research %s failed", kind)
            _progress(conn, run_id, state="failed", error=str(exc)[:500],
                      finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        finally:
            conn.close()
            with _lock:
                _running.pop((kind, trip), None)

    if background:
        threading.Thread(target=body, name="trip-research-" + kind, daemon=True).start()
    else:
        body()
    return status(run_id, trip)


def status(run_id: Optional[int] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """One run, or the latest of each kind for one trip (Mexico City's when none is named)."""
    trip = scope.resolve(trip_id)
    conn = db.connect()
    try:
        if run_id is not None:
            row = conn.execute("SELECT * FROM research_runs WHERE id = ?", (run_id,)).fetchone()
            return _without_trip(row) if row else {}
        out = {}
        for kind in RUNNERS:
            row = conn.execute("SELECT * FROM research_runs WHERE kind = ? AND trip_id = ? ORDER BY id DESC LIMIT 1",
                               (kind, trip)).fetchone()
            out[kind] = _without_trip(row) if row else None
        return out
    finally:
        conn.close()


def latest_findings(conn, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """The newest hours finding per place, and the current events, of one trip."""
    trip = scope.resolve(trip_id)
    by_place: Dict[str, Dict[str, Any]] = {}
    for r in conn.execute("SELECT * FROM findings WHERE kind = 'hours' AND trip_id = ? ORDER BY id", (trip,)):
        row = _without_trip(r)
        row["detail"] = json.loads(row["detail"] or "{}")
        by_place[row["subject"]] = row           # later rows win
    events = []
    for r in conn.execute("SELECT * FROM findings WHERE kind = 'event' AND trip_id = ? ORDER BY id", (trip,)):
        row = _without_trip(r)
        row["detail"] = json.loads(row["detail"] or "{}")
        events.append(row)
    events.sort(key=lambda e: ((e["detail"].get("event") or {}).get("date") or "",
                               (e["detail"].get("event") or {}).get("time") or ""))
    return {"hours": by_place, "events": events}
