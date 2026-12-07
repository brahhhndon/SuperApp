"""Search by meaning (phase 4.12): "that taco place near the museum".

`/api/search` matches the words typed. That finds "Orinoco" and misses "the
taco place in Roma" when the row says *Taquería* and *Roma Norte*. This adds
the second half: every searchable thing is turned into a vector once, the
query is turned into one per search, and the nearest are added after the
word matches, labeled as such.

**Two embedders, and what is indexed depends on which** (`llm.embed_backend`):

- **On the server** (`LOCAL_EMBED_URL`, the `embedder` service: EmbeddingGemma
  300M behind llama.cpp, since Nov 19 2026). Nothing it is sent leaves the
  box, so the personal fields are indexed too: a restaurant's tip, a recipe's
  notes, swaps and ingredients, what a friend said about a trip place, a
  stop's notes, and Career's roles and achievements. Any query may be asked.
- **Free Gemini**, when no local embedder is set. A free tier may train on
  what it is sent (`docs/specs/ai.md`), so **only public fields**: a
  restaurant's name, area and cuisine; a recipe's title, category, cuisine and
  protein; a saved event's title and venue; a trip place's name, type and
  area; a trip stop's name and day. Never a tip, a note, a friend's words or
  anything from Career, and a query that touches Career (a role matches, or a
  word of an employer or title), or arrives when Career couldn't be read, is
  not sent at all (`/api/search` decides, server/main.py).

A set local embedder that is down is never stood in for by Gemini: the index
it built holds personal words, and the query may too. Vectors from the two are
not comparable, so the index remembers which built it and starts over when
that changes. The partner is never searched by meaning (server/main.py): the
index holds his saved events, his notes and his Career.

The index sits beside the schedules database (`meaning.db`): a row per thing,
keyed by section and the text it was made from, so a thing whose text did not
change is not sent again. It is refreshed in the background when a search finds
it older than six hours (or empty); the first search after a deploy has word
matches only, and the next has both. Query vectors are kept in memory for the
process's life, so retyping a query costs nothing.

A failure here — no key, Gemini or the embedder down, the day's quota spent —
leaves the word matches as they were and says so in the answer's `meaning`
field. Never a reason for a search to fail.
"""

from __future__ import annotations

import array
import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core import llm
from core import schedules as coreschedules

log = logging.getLogger("server.meaning")

STALE_SECONDS = 6 * 3600
PER_MINUTE = 90          # under the free tier's 100 a minute, leaving room for searches
PACE_SECONDS = 61.0
RETRY_SECONDS = 15 * 60
QUERY_TIMEOUT = 3.0
# How close is close enough, set from the live index on 2026-10-25 (276 things,
# nine queries). Every score sits between about 0.55 and
# 0.80: a nonsense query still tops out at 0.58, and "jazz show" or "fancy
# sushi counter", which have nothing to find, reach 0.64-0.65. What marks a
# real match is standing clear of the rest, so a hit needs both: at least
# THRESHOLD, and within BAND of the query's best. "taco place in Roma" then
# shows the four Roma taquerías (0.78-0.80), "something with salmon and rice"
# four salmon recipes, "mezcal bar" three mezcalerías; the three with nothing
# to find show nothing.
THRESHOLD = 0.66
BAND = 0.04
# EmbeddingGemma's, measured Nov 19 on the live index (1,217 things, personal
# fields included; scripts/meaning-calibrate.py) and per backend so neither
# moves the other. Its scores sit lower and wider: real matches run 0.37-0.61,
# and nonsense tops out at 0.31. The first guess, 0.45, hid real matches for
# short queries: "cookies" tops out at 0.43 with four cookie recipes at
# 0.39-0.43, and "jazz show" finds the jazz clubs (0.37-0.42), which only the
# personal index has. 0.36 keeps those and leaves nonsense 0.05 below.
# The band stays at 0.06. "taco place in Roma" would want a narrower one (an
# Italian spot in Roma scores 0.568 among taquerías at 0.56-0.60), and "mezcal
# bar" a wider one (two more mezcalerías at 0.52-0.53 against a best of 0.61).
LOCAL_THRESHOLD = 0.36
LOCAL_BAND = 0.06
# A thing's words are cut here: each of the embedder's four slots holds 2,048
# tokens (embedder/Dockerfile: CTX_SIZE 8192 over N_PARALLEL 4, and UBATCH
# 2048), and llama-server refuses an input longer than that. Words, as the name
# says: it was a slice of 1,200 characters until Nov 20 (review L5), so long
# notes pushed a recipe's ingredients out of the index entirely. 1,200 words
# could overflow a slot (Gemma splits a quantity-heavy ingredient line at about
# 1.7 tokens a word), so the cut is 800 words, about 1,400 tokens at that rate,
# and the whole text, prefix included, stops at MAX_CHARS in case of long
# unbroken strings (a URL, a pasted list without spaces). What still overflows
# is refused alone: refresh sends a failed chunk again one text at a time.
MAX_WORDS = 800
MAX_CHARS = 4500
_SEPARATOR = " · "
MIN_QUERY = 3
_QUERIES_KEPT = 256

_lock = threading.Lock()
_refreshing = threading.Event()
_queries: Dict[str, List[float]] = {}
_queries_lock = threading.Lock()


def path() -> str:
    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "meaning.db")


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path())), exist_ok=True)
    conn = sqlite3.connect(path())
    conn.execute("CREATE TABLE IF NOT EXISTS things (id TEXT PRIMARY KEY, section TEXT NOT NULL, "
                 "kind TEXT NOT NULL, title TEXT NOT NULL, subtitle TEXT NOT NULL, hash TEXT NOT NULL, "
                 "vector BLOB NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return conn


def _first_words(parts: List[str], limit: int) -> str:
    """`parts` joined by the separator, cut after `limit` words in all (the
    separators are not words)."""
    out: List[str] = []
    left = limit
    for part in parts:
        if left <= 0:
            break
        words = part.split()
        out.append(" ".join(words[:left]))
        left -= len(words)
    return _SEPARATOR.join(out)


def thing(section: str, kind: str, title: str, subtitle: str, *about: Optional[str]) -> Dict[str, str]:
    """One searchable thing. `about` is the words it is found by: public ones
    only, unless the section was asked for its personal words too."""
    words = _first_words([a.strip() for a in about if a and a.strip()], MAX_WORDS)
    text = "title: {} | text: {}".format(title.strip() or "none", words or title.strip())[:MAX_CHARS]
    return {"id": "{}:{}:{}".format(section, kind, title.strip().casefold()), "section": section, "kind": kind,
            "title": title.strip(), "subtitle": subtitle or "", "text": text,
            "hash": hashlib.sha256(text.encode()).hexdigest()[:16]}


# ── What is indexed ──────────────────────────────────────────────────────────

def _restaurants(personal: bool = False) -> List[Dict[str, str]]:
    from app.database import SessionLocal
    from app.models import Restaurant

    db = SessionLocal()
    try:
        return [thing("dining", "restaurant", r.name, " · ".join(x for x in (r.neighborhood, r.cuisine) if x),
                      "restaurant", r.cuisine, r.neighborhood, r.borough, "New York",
                      *((r.tip,) if personal else ()))
                for r in db.query(Restaurant).all() if r.name and not r.closed]
    finally:
        db.close()


def _recipes(personal: bool = False) -> List[Dict[str, str]]:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from kitchen import deps
    from kitchen.db import Recipe

    with Session(deps.ensure_configured()) as session:
        return [thing("kitchen", "recipe", r.title, " · ".join(x for x in (r.category, r.cuisine, r.protein) if x),
                      "recipe", r.category, r.cuisine, None if (r.protein or "") == "n/a" else r.protein,
                      *((r.notes, r.swaps, r.time_saver, r.ingredients) if personal else ()))
                for r in session.scalars(select(Recipe)) if r.title]


def _events(personal: bool = False) -> List[Dict[str, str]]:
    import city

    conn = city._saved_conn()
    if conn is None:
        return []
    try:
        # Only the owner searches by meaning (the partner is refused it), so the
        # index holds his saved events and never hers.
        scope, args = city.access_gate.saved_scope("owner")
        rows = conn.execute("SELECT title, venue, event_date, category FROM saved_events WHERE 1" + scope,
                            args).fetchall()
    finally:
        conn.close()
    # Nothing in a saved event is personal; on the server its category joins
    # (Gemini's set stays as it was calibrated: title and venue).
    return [thing("city", "saved event", r[0], " · ".join(x for x in (r[1], r[2]) if x), "event", r[1],
                  "New York", *((r[3],) if personal else ())) for r in rows if r[0]]


def _trip(personal: bool = False) -> List[Dict[str, str]]:
    from apps.trip import config as trip_config
    from apps.trip import db as trip_db
    from apps.trip import rating as trip_rating

    conn = trip_db.connect()
    try:
        rows = conn.execute("SELECT source, props, trip_id FROM pages WHERE source IN ('places', 'itinerary')").fetchall()
        # Each hit is labelled with its own trip's city (Mexico City's for its own, as ever).
        cities = {tid: trip_config.get(tid, conn).city for tid in {r["trip_id"] for r in rows}}
    finally:
        conn.close()
    out = []
    for row in rows:
        props = json.loads(row["props"])
        where = cities.get(row["trip_id"])
        if row["source"] == "places" and props.get("Name"):
            area = props.get("Neighborhood") or props.get("Zone")
            said = tuple(props.get(k) for k in (*trip_rating.friends(), "Notes")) if personal else ()
            out.append(thing("trip", "place", props["Name"], " · ".join(x for x in (props.get("Type"), area) if x),
                             props.get("Type"), area, where, *said))
        elif row["source"] == "itinerary" and props.get("Stop"):
            out.append(thing("trip", "stop", props["Stop"],
                             " · ".join(x for x in (props.get("Day"), props.get("Time")) if x),
                             "a stop on the trip", props.get("Day"), where,
                             *((props.get("Notes"),) if personal else ())))
    return out


def _career(personal: bool = False) -> List[Dict[str, str]]:
    """Roles and achievements, as Career's word search finds them
    (server/main.py). Personal through and through: only ever indexed by the
    on-server embedder."""
    if not personal:
        return []
    from apps.career import repo as career_repo

    out = []
    for role in (career_repo.profile().get("roles") or []):
        if role.get("archived"):
            continue
        where = "{} — {}".format(role.get("company", ""), role.get("presented_as") or role.get("title", ""))
        when = " ".join(x for x in (role.get("started_on"), role.get("ended_on") or "now") if x)
        out.append(thing("career", "role", where, when, "a role", role.get("title"), role.get("presented_as"),
                         role.get("company")))
        for achievement in (role.get("achievements") or []):
            body = (achievement.get("body") or "").strip()
            if body and not achievement.get("archived"):
                out.append(thing("career", "achievement", body[:120], where, body))
    return out


SOURCES = {"dining": _restaurants, "kitchen": _recipes, "city": _events, "trip": _trip, "career": _career}


def collect(personal: bool = False) -> Tuple[List[Dict[str, str]], List[str]]:
    """Every thing, and the sections that could not be read (left as indexed).
    `personal` adds each section's personal words (the on-server embedder only)."""
    things: Dict[str, Dict[str, str]] = {}
    failed = []
    for name, source in SOURCES.items():
        try:
            for t in source(personal=personal):
                things.setdefault(t["id"], t)
        except Exception as exc:                       # noqa: BLE001 — one section never empties the rest
            log.warning("meaning: %s could not be read: %s: %s", name, type(exc).__name__, exc)
            failed.append(name)
    return list(things.values()), failed


# ── The index ────────────────────────────────────────────────────────────────

def _pack(vector: List[float]) -> bytes:
    return array.array("f", vector).tobytes()


def _unpack(blob: bytes) -> array.array:
    out = array.array("f")
    out.frombytes(blob)
    return out


def refresh(config: Optional[llm.LLMConfig] = None) -> Dict[str, int]:
    """Bring the index in line with what the sections hold. Sends only things
    that are new or whose words changed, `PER_MINUTE` at a time, and keeps
    each batch as it lands: the free tier counts every text as a request
    (100 a minute, measured 2026-10-25 from its 429), so a first build of
    ~1,000 things takes about twelve minutes, and a quota that stops it part
    way keeps what it has for the next refresh to continue."""
    config = config or llm.LLMConfig.from_env()
    backend = llm.embed_backend(config)
    if backend is None:
        raise llm.ProviderError("GEMINI_API_KEY is not configured")
    local = backend == "local"
    things, failed = collect(personal=local)
    conn = _connect()
    sent = 0
    try:
        built_by = conn.execute("SELECT value FROM meta WHERE key = 'backend'").fetchone()
        if (built_by[0] if built_by else "gemini") != backend:
            # Vectors from another model are not comparable, and one built
            # from personal words must not survive a move back to Gemini.
            with _lock:
                conn.execute("DELETE FROM things")
                conn.execute("DELETE FROM meta WHERE key = 'refreshed'")
                conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('backend', ?)", (backend,))
                conn.commit()
            log.info("meaning: index started over for the %s embedder", backend)
        have = dict(conn.execute("SELECT id, hash FROM things").fetchall())
        keep = {t["id"] for t in things}
        gone = [i for i in have if i not in keep and i.split(":", 1)[0] not in failed]
        with _lock:
            conn.executemany("DELETE FROM things WHERE id = ?", [(i,) for i in gone])
            conn.commit()
        new = [t for t in things if have.get(t["id"]) != t["hash"]]
        # The free tier's minute only binds Gemini; the embedder takes the
        # batches as fast as it answers them.
        step = llm.LOCAL_EMBED_BATCH if local else PER_MINUTE
        for start in range(0, len(new), step):
            if start and not local:
                time.sleep(PACE_SECONDS)
            chunk = new[start:start + step]
            try:
                vectors = llm.embed([t["text"] for t in chunk], config)
            except llm.ProviderError:
                if not local or len(chunk) == 1:
                    raise
                chunk, vectors = _one_at_a_time(chunk, config)
            with _lock:
                conn.executemany(
                    "INSERT OR REPLACE INTO things (id, section, kind, title, subtitle, hash, vector) "
                    "VALUES (?,?,?,?,?,?,?)",
                    [(t["id"], t["section"], t["kind"], t["title"], t["subtitle"], t["hash"], _pack(v))
                     for t, v in zip(chunk, vectors)])
                conn.commit()
            sent += len(chunk)
        with _lock:
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('refreshed', ?)", (str(time.time()),))
            conn.commit()
        return {"sent": sent, "removed": len(gone), "total": len(keep)}
    finally:
        conn.close()


def _one_at_a_time(chunk: List[Dict[str, str]], config) -> Tuple[List[Dict[str, str]], List[List[float]]]:
    """The embedder refused a batch: llama-server fails the whole request when
    one input is longer than a slot. Send each text alone and leave out, with a
    log line, the ones it still refuses, so one long thing can't keep every
    later one out of the index. Those are tried again (alone) next refresh. If
    none lands the embedder itself is down, and that is raised as before."""
    kept: List[Dict[str, str]] = []
    vectors: List[List[float]] = []
    first: Optional[llm.ProviderError] = None
    for t in chunk:
        try:
            vectors.extend(llm.embed([t["text"]], config))
        except llm.ProviderError as exc:
            first = first or exc
            log.warning("meaning: the embedder refused a %s %s (%d characters); left out of the index: %s",
                        t["section"], t["kind"], len(t["text"]), exc)
            continue
        kept.append(t)
    if not kept and first is not None:
        raise first
    return kept, vectors


def _age() -> Optional[float]:
    conn = _connect()
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'refreshed'").fetchone()
    finally:
        conn.close()
    return time.time() - float(row[0]) if row else None


def _built_by() -> str:
    """Which embedder made the index's vectors (Gemini's, from before the
    on-server embedder, carry no mark)."""
    conn = _connect()
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'backend'").fetchone()
    finally:
        conn.close()
    return row[0] if row else "gemini"


_last_try = [0.0]


def refresh_soon() -> None:
    """Refresh on a thread if the index is old or empty; one at a time, and
    not again for fifteen minutes after one that did not finish (a spent
    quota is not fixed by asking on every keystroke). An index another
    embedder built counts as empty, however fresh."""
    age = _age()
    current = _built_by() == llm.embed_backend(llm.LLMConfig.from_env())
    if (current and age is not None and age < STALE_SECONDS) or _refreshing.is_set():
        return
    if time.time() - _last_try[0] < RETRY_SECONDS:
        return
    _last_try[0] = time.time()
    _refreshing.set()

    def run() -> None:
        try:
            result = refresh()
            log.info("meaning: index refreshed: %s", result)
        except Exception as exc:                       # noqa: BLE001 — a thread must not die silently
            log.warning("meaning: could not refresh the index: %s: %s", type(exc).__name__, exc)
        finally:
            _refreshing.clear()

    threading.Thread(target=run, name="meaning-refresh", daemon=True).start()


def _query_vector(term: str, config: llm.LLMConfig) -> List[float]:
    key = "{}:{}".format(llm.embed_backend(config), term.casefold())
    with _queries_lock:
        cached = _queries.get(key)
    if cached is not None:
        return cached
    vector = llm.embed(["task: search result | query: {}".format(term)], config, timeout=QUERY_TIMEOUT)[0]
    # Under a lock: searches run on the threadpool, and two evicting at once
    # could pop the same oldest key and raise KeyError (review Nov 20). The
    # embed call stays outside it.
    with _queries_lock:
        while len(_queries) >= _QUERIES_KEPT:
            _queries.pop(next(iter(_queries)))
        _queries[key] = vector
    return vector


def is_local(config: Optional[llm.LLMConfig] = None) -> bool:
    """True when the on-server embedder does the work, so a query may carry
    anything (server/main.py asks before it holds back a Career query)."""
    return llm.embed_backend(config or llm.LLMConfig.from_env()) == "local"


def nearest(term: str, limit: int = 5, config: Optional[llm.LLMConfig] = None,
            threshold: Optional[float] = None) -> Dict[str, Any]:
    """`{"ok", "hits": {section: [hit…]}, "note"}` for a query. Hits carry
    `how: "meaning"` and their score."""
    term = (term or "").strip()
    if len(term) < MIN_QUERY:
        return {"ok": True, "hits": {}, "note": ""}
    config = config or llm.LLMConfig.from_env()
    backend = llm.embed_backend(config)
    if backend is None:
        return {"ok": False, "hits": {}, "note": "GEMINI_API_KEY is not set"}
    if threshold is None:
        threshold = LOCAL_THRESHOLD if backend == "local" else THRESHOLD
    band = LOCAL_BAND if backend == "local" else BAND
    refresh_soon()
    conn = _connect()
    try:
        rows = conn.execute("SELECT section, kind, title, subtitle, vector FROM things").fetchall()
    finally:
        conn.close()
    built_by = _built_by()
    if not rows or built_by != backend:
        # Rows another embedder made are not comparable to this query's vector.
        return {"ok": False, "hits": {}, "note": "the index is still being built"}
    try:
        q = _query_vector(term, config)
    except llm.ProviderError as exc:
        return {"ok": False, "hits": {}, "note": str(exc)}
    except Exception as exc:                           # noqa: BLE001 — the word matches still stand
        return {"ok": False, "hits": {}, "note": "{}: {}".format(type(exc).__name__, exc)}
    scored = []
    for section, kind, title, subtitle, blob in rows:
        v = _unpack(blob)
        scored.append((sum(a * b for a, b in zip(q, v)), section, kind, title, subtitle))
    scored.sort(reverse=True)
    cutoff = max(threshold, scored[0][0] - band)
    scored = [s for s in scored if s[0] >= cutoff]
    hits: Dict[str, List[Dict[str, Any]]] = {}
    for score, section, kind, title, subtitle in scored:
        bucket = hits.setdefault(section, [])
        if len(bucket) < limit:
            bucket.append({"section": section, "title": title, "subtitle": subtitle, "kind": kind,
                           "how": "meaning", "score": round(score, 3)})
    return {"ok": True, "hits": hits, "note": ""}


def merge(results: Dict[str, List[Dict[str, Any]]], found: Dict[str, List[Dict[str, Any]]],
          limit: int) -> Dict[str, List[Dict[str, Any]]]:
    """Word matches first, then the nearest not already there, up to `limit`
    more per section."""
    out = {section: list(rows) for section, rows in results.items()}
    for section, hits in found.items():
        rows = out.setdefault(section, [])
        seen = {r["title"].casefold() for r in rows}
        added = 0
        for hit in hits:
            if hit["title"].casefold() in seen or added >= limit:
                continue
            rows.append(hit)
            seen.add(hit["title"].casefold())
            added += 1
    return out


__all__: Iterable[str] = ["collect", "is_local", "merge", "nearest", "refresh", "refresh_soon", "thing"]
