"""Follows: an artist or a venue, and the shows they announce.

docs/specs/nyc-today.md: "following a venue or artist puts their new
announcements in the morning brief." A follow is a name and a kind, kept per
person (`user_key`, the same key saved events use, so the partner's follows
are hers and the owner's are everyone's but hers: `access_gate.saved_scope`).

**No model anywhere.** A name matches an event by a deterministic
normalization (`normalize`): case, punctuation, accents, "&", a leading "the"
and a "feat." tail. A one-word name must be a whole part of the title or a
whole line-up entry ("Air" is not "Open Air Cinema"); a longer name may sit
anywhere in either, on word boundaries.

**New means new to that follow.** Everything already listed for a follow
when it is made is its baseline: listed under it, never announced. Following
a venue with forty shows on sale does not make forty pieces of news, and the
event you followed from is not news to you. The baseline is kept per date
(`follow_baseline`, one row per follow and date): the first time the nightly
look asks a date for a follow, what it finds there is known; once a date has
been seen, a show that appears on it later is new, and goes in that person's
morning brief and one push (`note_asked`, `seen`). So a new follow starts
finding news on the dates it has already looked at, the next rotation, rather
than after its whole window (review, Nov 15: up to two weeks of silence), and
a date that first comes into the window eight weeks out is never "announced"
just because the calendar rolled forward. One exception (`first_look_is_news`): an artist
followed since before that date came into the window. Their show there may have
been announced months ahead, as most concerts are, and nothing else would ever
say so (review, Dec 24), so it is news, worded "Coming up" because when it was
announced is not known. A venue has a show most nights, so its dates stay
silent. A Lidarr import of hundreds of
artists is the same: every follow it makes is silent on every date until that
date has been looked at once.

**A tribute is not the act.** "A Tribute to Prince", "The Pink Floyd
Experience", "The Music of Taylor Swift" and "Taylor Swift Night" are not
Prince, Pink Floyd or Taylor Swift (`_is_tribute`).

Pure apart from SQLite: city.py owns the routes and the fetching, and passes
the connection and an HTTP `get` in. That keeps the matching testable without
a network and this module importable without the app.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import time as _time
import unicodedata
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

KINDS = ("artist", "venue")
NAME_LIMIT = 200
# How long a found show counts as news on the Following list ("New").
NEW_FOR_DAYS = 7
# Kept this long past its date, then dropped: a show you missed is not worth a row.
KEEP_PAST_DAYS = 30

# Letters NFKD leaves whole (they are letters of their own, not accented ones).
_FOLD = str.maketrans({
    "ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe", "ß": "ss",
    "ł": "l", "Ł": "l", "đ": "d", "Đ": "d", "þ": "th", "Þ": "th", "ð": "d",
})
_FEAT = re.compile(r"\b(feat|ft|featuring)\b.*$")
# Where a title or a line-up string divides into acts.
_SPLIT = re.compile(
    r"[:|/+,&@()\[\]{}–—]|\s-\s|\s\*\s"
    r"|\b(?:with|w/|feat\.?|ft\.?|featuring|presents|pres\.|b2b|vs\.?|x|and|plus|support)(?=\s|$)",
    re.IGNORECASE)
_AND = re.compile(r"\band\b|&|\s\+\s", re.IGNORECASE)
# Said after an act's name, not part of it: "Bonobo DJ set", "Arca live".
_TAIL_WORDS = ("dj set", "live set", "in concert", "live", "dj", "album release", "release party", "tour")
# What may follow a one-word act at the start of a title and still be that act
# billed: "Bicep Live in Brooklyn", "Bonobo at Brooklyn Steel", "Khruangbin
# Tour 2027". Anything else ("Caribou Coffee", "Air Supply") is another name.
_ONE_WORD_NEXT = re.compile(
    r"^(?:live|at|in|tour|world tour|all night(?: long)?|returns|presents|residency|"
    r"album release|release show|dj set|\d{4})\b")
# A field that says it is somebody else playing an act's songs.
_TRIBUTE = re.compile(
    r"\b(?:tribute|tributes|salute to|music of|songs of|celebration of|"
    r"in the style of|cover band|covers band|covers night|covers|plays the hits of|"
    r"performed by|vs)\b")
# Said right after an act's name, it makes a theme night of it: "Taylor Swift
# Night", "The Pink Floyd Experience", "Drake Dance Party".
_THEMED_AFTER = ("experience", "night", "party", "dance party", "karaoke", "brunch",
                 "singalong", "sing along", "tribute", "show band", "revue")


def normalize(text: Any) -> str:
    """Lowercase ASCII words separated by one space: "Beyoncé & The Band!" → "beyonce and the band"."""
    return _normalized(str(text or ""))


# Remembered, because every follow is matched against the same titles and
# line-ups: worked out again for each, 60 follows took five times as long.
@lru_cache(maxsize=8192)
def _normalized(text: str) -> str:
    s = unicodedata.normalize("NFKD", text.translate(_FOLD))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("&", " and ")
    s = re.sub(r"\s\+\s", " and ", s)   # "Florence + the Machine" is billed "and" too
    s = re.sub(r"['’`]", "", s)          # "Guns N' Roses" → "guns n roses"
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def _drop_the(s: str) -> str:
    return s[4:] if s.startswith("the ") else s


def _drop_tail(s: str) -> str:
    for word in _TAIL_WORDS:
        if s.endswith(" " + word):
            return s[: -len(word) - 1]
    return s


def match_key(name: Any) -> str:
    """The form a follow is stored and compared in: normalized, no leading
    "the", no "feat." tail. "" for a name with nothing to match on."""
    s = _FEAT.sub("", normalize(name)).strip()
    return _drop_the(s)


@lru_cache(maxsize=8192)
def _split_acts(text: str, and_too: bool = False) -> Tuple[str, ...]:
    """The acts a title or line-up names; `and_too` keeps "A and B" whole."""
    parts = _SPLIT.split(_AND.sub(" ", text) if and_too else text)
    return tuple(seg for seg in (_drop_tail(_drop_the(normalize(part))) for part in parts) if seg)


def _segments(text: Any, and_too: bool = False) -> Tuple[str, ...]:
    return _split_acts(str(text or ""), and_too)


def _compact(s: str) -> str:
    return s.replace(" ", "")


# Said before a theme word, it is the act's own night: "album release party".
_OWN_PARTY = ("release", "album release", "record release", "birthday")


def _is_tribute(key: str, text: str, field: Any = None) -> bool:
    """Whether a normalized field bills somebody else playing this act: a
    tribute word anywhere ("vs", "performed by", "covers" among them: a
    "Drake vs. Kendrick" party is neither), "The <act> Show", or a theme word
    after the act's name in the same part of the title ("Taylor Swift Eras
    Dance Party"), unless that word is part of the name itself ("Jimi Hendrix
    Experience") or the act's own release party."""
    if _TRIBUTE.search(text) and not _TRIBUTE.search(key):
        return True
    padded = " {} ".format(text)
    if " the {} show ".format(key) in padded or padded.startswith(" {} show ".format(key)):
        return True
    parts = _SPLIT.split(str(field)) if field is not None else [text]
    for part in parts:
        seg = " {} ".format(_drop_the(normalize(part)))
        at = seg.find(" {} ".format(key))
        if at < 0:
            continue
        after = seg[at + len(key) + 1:]
        for word in _THEMED_AFTER:
            if key.endswith(" " + word) or key == word:
                continue
            hit = after.find(" {} ".format(word))
            if hit < 0:
                continue
            before = after[:hit].strip()
            if any(before.endswith(own) for own in _OWN_PARTY):
                continue
            return True
    return False


def artist_in(key: str, fields: Iterable[Any]) -> bool:
    """Whether an artist (its `match_key`) is billed in any of these strings.
    A field that is a tribute to the act never counts (`_is_tribute`)."""
    if not key:
        return False
    one_word = " " not in key
    for field in fields:
        if not field:
            continue
        text = _drop_the(normalize(field))
        if _is_tribute(key, text, field):
            continue
        # A one-word name is a whole act, and "and" does not divide acts for it:
        # "Air" is not in "Wine and Air", "Low" not in "High and Low".
        segs = _segments(field, and_too=one_word)
        if any(seg == key or _compact(seg) == _compact(key) for seg in segs):
            return True
        if one_word and any(seg.startswith(key + " ") and _ONE_WORD_NEXT.match(seg[len(key) + 1:])
                            for seg in segs):
            return True
        if not one_word and " {} ".format(key) in " {} ".format(normalize(field)):
            return True
    return False


def venue_is(key: str, venue: Any) -> bool:
    """Whether an event's venue is this one: the same name, or it with a room
    or a city after it ("Elsewhere Rooftop", "Brooklyn Steel NYC")."""
    if not key:
        return False
    v = _drop_the(normalize(venue))
    return bool(v) and (v == key or v.startswith(key + " ") or _compact(v) == _compact(key))


def _event_fields(event: Dict[str, Any]) -> List[Any]:
    lineup = event.get("lineup")
    if isinstance(lineup, str):
        lineup = [lineup]
    acts = event.get("_artists")
    return ([event.get("title")] + [x for x in (lineup or []) if isinstance(x, str)]
            + [x for x in (acts if isinstance(acts, list) else []) if isinstance(x, str)])


def matches(follow: Dict[str, Any], event: Dict[str, Any]) -> bool:
    if follow["kind"] == "venue":
        return venue_is(follow["match_key"], event.get("venue"))
    return artist_in(follow["match_key"], _event_fields(event))


# Segments that say nothing about who is playing, so two titles sharing only
# one of them are not the same show.
_FILLER_SEGMENTS = {"guests", "special guests", "special guest", "more", "friends", "and more",
                    "tba", "tbd", "sold out", "early show", "late show", "free", "all ages",
                    "21", "21 and over", "18", "doors", "rooftop", "the rooftop"}


# Words that say what kind of night it is, not who plays it: a segment made
# only of these ("Jazz Night", "Open Mic") is no act two titles can share.
_GENERIC_ACT_WORDS = {
    "jazz", "comedy", "music", "live", "night", "nights", "show", "showcase", "party", "dance",
    "open", "mic", "trivia", "karaoke", "dj", "djs", "late", "early", "improv", "stand", "up",
    "standup", "jam", "session", "sessions", "brunch", "happy", "hour", "weekly", "monthly",
    "edition", "vol", "special", "series", "presents", "and", "the", "a", "of", "with",
}
_PRESENTER = re.compile(r"^.*?\bpres(?:ents|\.)\s*:?\s*", re.IGNORECASE)


def _acts(title: Any, venue: Any = "") -> set:
    """The parts of a title that name who is playing: its segments, less the
    venue's own name, a presenter ("X presents: ..."), words like "guests"
    and segments that only name a kind of night."""
    v = _drop_the(normalize(venue))
    text = str(title or "")
    rest = _PRESENTER.sub("", text, count=1)
    if rest.strip() and rest != text:
        text = rest                                   # "Brooklyn Comedy Collective presents: ..."
    out = set()
    for seg in _segments(text):
        seg = re.sub(r" (?:presents|pres)$", "", seg)
        if seg in _FILLER_SEGMENTS or (v and (seg == v or v.startswith(seg + " ") or seg.startswith(v + " "))):
            continue
        if all(w in _GENERIC_ACT_WORDS or w.isdigit() for w in seg.split()):
            continue
        out.add(_compact(seg))
    return out


def same_show(a_title: Any, b_title: Any, venue: Any = "") -> bool:
    """Whether two titles on one date at one venue are one show listed twice:
    "B" and "B w/ guests", "Caribou" and "Caribou (DJ Set)", Dice's and
    Songkick's wording of one bill. Two bills with no act in common are two
    shows (an early and a late show)."""
    if normalize(a_title) == normalize(b_title):
        return True
    a, b = _acts(a_title, venue), _acts(b_title, venue)
    if a & b:
        return True
    # One title the start of the other ("Josh Baker" / "Josh Baker Live"), on
    # a word boundary. Anywhere inside merged "Jazz Night" with "Late Night
    # Jazz Night with Friends" (Nov 15 review).
    na, nb = normalize(a_title), normalize(b_title)
    short, long_ = sorted((na, nb), key=len)
    return len(_compact(short)) >= 4 and long_.startswith(short + " ")


def _dedupe_key(follow: Dict[str, Any], event: Dict[str, Any]) -> str:
    """One row per show per follow, whichever sources list it. An artist plays
    a date once (two sets the same night are one show to hear about); a venue
    has a show per title per date."""
    day = str(event.get("_event_date") or "")
    if follow["kind"] == "artist":
        raw = day
    else:
        raw = day + "|" + normalize(event.get("title"))[:120]
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


# ── Storage ──────────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS follows (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key      TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('artist', 'venue')),
    name          TEXT NOT NULL,
    match_key     TEXT NOT NULL,
    origin        TEXT NOT NULL DEFAULT 'app',
    created_at    REAL NOT NULL,
    baseline_done INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS follows_unique ON follows (user_key, kind, match_key);
CREATE TABLE IF NOT EXISTS follow_shows (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    follow_id   INTEGER NOT NULL REFERENCES follows (id) ON DELETE CASCADE,
    user_key    TEXT NOT NULL,
    dedupe_key  TEXT NOT NULL,
    event_key   TEXT,
    title       TEXT NOT NULL,
    venue       TEXT,
    event_date  TEXT NOT NULL,
    time        TEXT,
    url         TEXT,
    source      TEXT,
    found_at    REAL NOT NULL,
    found_on    TEXT NOT NULL,
    quiet       INTEGER NOT NULL DEFAULT 0,
    pushed_at   REAL,
    coming      INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS follow_shows_unique ON follow_shows (follow_id, dedupe_key);
-- The dates the nightly look has asked for each follow: `done` once a date
-- has been seen (asked with every source answering, or asked twice). A show
-- found on a date that is not done yet is part of the baseline, not news.
CREATE TABLE IF NOT EXISTS follow_baseline (
    follow_id INTEGER NOT NULL REFERENCES follows (id) ON DELETE CASCADE,
    day       TEXT NOT NULL,
    asked     INTEGER NOT NULL DEFAULT 0,
    done      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (follow_id, day)
);
CREATE INDEX IF NOT EXISTS follow_shows_by_found ON follow_shows (user_key, found_on);
"""


def connect(path: str) -> Optional[sqlite3.Connection]:
    """The saved-events file with the follows tables built (it is backed up
    nightly with them). None if it cannot be opened."""
    import os

    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        conn = sqlite3.connect(path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        if "coming" not in {r["name"] for r in conn.execute("PRAGMA table_info(follow_shows)")}:
            conn.execute("ALTER TABLE follow_shows ADD COLUMN coming INTEGER NOT NULL DEFAULT 0")
            conn.commit()
        return conn
    except Exception as exc:                       # noqa: BLE001 — following is a convenience
        print(f"[follows] unavailable: {exc}")
        return None


def _row(r: sqlite3.Row) -> Dict[str, Any]:
    return {k: r[k] for k in r.keys()}


def add_artists(conn, user_key: str, names: Iterable[str], origin: str) -> List[int]:
    """Follow many artists in one write. The ids of the ones that are new."""
    out = [add(conn, user_key, "artist", name, origin=origin, commit=False) for name in names]
    conn.commit()
    return [follow["id"] for follow, created in out if follow and created]


def add(conn, user_key: str, kind: str, name: str, origin: str = "app",
        now: Optional[float] = None, commit: bool = True) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Follow one. Returns (the follow, whether it is new). Following twice is
    the same follow: (None, False) only for a name with nothing to match."""
    if kind not in KINDS:
        raise ValueError("kind must be artist or venue")
    name = " ".join(str(name or "").split())[:NAME_LIMIT]
    key = match_key(name)
    if not key:
        return None, False
    cur = conn.execute(
        "INSERT OR IGNORE INTO follows (user_key, kind, name, match_key, origin, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)", (user_key, kind, name, key, origin, now or _time.time()))
    if commit:
        conn.commit()
    row = conn.execute("SELECT * FROM follows WHERE user_key = ? AND kind = ? AND match_key = ?",
                       (user_key, kind, key)).fetchone()
    return _row(row), cur.rowcount == 1


def remove(conn, ids: Sequence[int], scope: str, args: Sequence[Any]) -> int:
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    cur = conn.execute("DELETE FROM follows WHERE id IN ({})".format(",".join("?" * len(ids))) + scope,
                       [*ids, *args])
    conn.commit()
    return cur.rowcount


def snapshot(conn, ids: Sequence[int], scope: str, args: Sequence[Any]) -> List[Dict[str, Any]]:
    """Everything a follow holds (the follow, its shows, its seen dates), for an
    Undo that puts it back as it was rather than as a new follow."""
    ids = [int(i) for i in ids]
    if not ids:
        return []
    out = []
    for f in conn.execute("SELECT * FROM follows WHERE id IN ({})".format(",".join("?" * len(ids))) + scope,
                          [*ids, *args]).fetchall():
        out.append({
            "follow": _row(f),
            "shows": [_row(r) for r in conn.execute("SELECT * FROM follow_shows WHERE follow_id = ?", (f["id"],))],
            "seen": [_row(r) for r in conn.execute("SELECT * FROM follow_baseline WHERE follow_id = ?", (f["id"],))],
        })
    return out


def restore(conn, snap: Sequence[Dict[str, Any]]) -> int:
    """Put back what `snapshot` kept. A follow made again since (same person,
    kind and name) is left alone. Returns how many came back."""
    back = 0
    for item in snap:
        f = item["follow"]
        if conn.execute("SELECT 1 FROM follows WHERE id = ? OR (user_key = ? AND kind = ? AND match_key = ?)",
                        (f["id"], f["user_key"], f["kind"], f["match_key"])).fetchone():
            continue
        cols = list(f)
        conn.execute("INSERT INTO follows ({}) VALUES ({})".format(",".join(cols), ",".join("?" * len(cols))),
                     [f[c] for c in cols])
        for table, rows in (("follow_shows", item["shows"]), ("follow_baseline", item["seen"])):
            for r in rows:
                rc = list(r)
                conn.execute("INSERT OR IGNORE INTO {} ({}) VALUES ({})".format(
                    table, ",".join(rc), ",".join("?" * len(rc))), [r[c] for c in rc])
        back += 1
    conn.commit()
    return back


def list_follows(conn, scope: str, args: Sequence[Any]) -> List[Dict[str, Any]]:
    rows = conn.execute("SELECT * FROM follows WHERE 1" + scope + " ORDER BY kind, name COLLATE NOCASE",
                        list(args)).fetchall()
    return [_row(r) for r in rows]


def record(conn, pairs: Iterable[Tuple[Dict[str, Any], Dict[str, Any]]], today: date,
           now: Optional[float] = None, quiet: Optional[bool] = None,
           window: int = 0, rotation: int = 0) -> List[Dict[str, Any]]:
    """Keep each (follow, event) not kept before. Returns the ones that are news:
    new to the follow, and found after its baseline or on a first look that is
    news too (`first_look_is_news`). `quiet=True` keeps them all as baseline
    (the event a follow was made from)."""
    now = now or _time.time()
    news = []
    for follow, ev in pairs:
        day = str(ev.get("_event_date") or "")
        if not day or day < today.isoformat():
            continue
        hush = bool(quiet) if quiet is not None else not seen(conn, follow["id"], day)
        coming = quiet is None and hush and first_look_is_news(follow, day, today, window, rotation)
        hush = hush and not coming
        if follow["kind"] == "venue" and _listed_already(conn, follow["id"], day, ev):
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO follow_shows (follow_id, user_key, dedupe_key, event_key, title, venue, "
            "event_date, time, url, source, found_at, found_on, quiet, coming) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (follow["id"], follow["user_key"], _dedupe_key(follow, ev), str(ev.get("event_key") or "")[:40],
             str(ev.get("title") or "")[:300], str(ev.get("venue") or "")[:200], day,
             str(ev.get("time") or "")[:60], str(ev.get("url") or "")[:500], str(ev.get("source") or "")[:60],
             now, today.isoformat(), 1 if hush else 0, 1 if coming else 0))
        if cur.rowcount == 1 and not hush:
            news.append({**_show_of(follow, ev), "id": cur.lastrowid, "coming": int(coming)})
    conn.commit()
    return news


def first_look_is_news(follow: Dict[str, Any], day: str, today: date, window: int, rotation: int) -> bool:
    """Whether a show on a date never asked about for this follow is still
    news: an artist followed for at least a full rotation, since before the
    date came into the window. A newer follow's first look is its baseline."""
    if follow["kind"] != "artist" or window <= 0:
        return False
    made = datetime.fromtimestamp(float(follow.get("created_at") or 0)).date()
    return today >= made + timedelta(days=rotation) and day > (made + timedelta(days=window)).isoformat()


def _listed_already(conn, follow_id: int, day: str, ev: Dict[str, Any]) -> bool:
    """Whether a venue's follow already holds this show under another title
    (another source's wording, or "w/ guests" added later)."""
    rows = conn.execute("SELECT title FROM follow_shows WHERE follow_id = ? AND event_date = ?",
                        (follow_id, day)).fetchall()
    return any(same_show(r["title"], ev.get("title"), ev.get("venue")) for r in rows)


def distinct(shows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One of each show, when an artist follow and a venue follow (or two
    artists on one bill) found the same night at the same place."""
    out: List[Dict[str, Any]] = []
    for show in shows:
        venue = _drop_the(normalize(show.get("venue")))
        if any(o.get("event_date") == show.get("event_date")
               and _drop_the(normalize(o.get("venue"))) == venue
               and same_show(o.get("title"), show.get("title"), show.get("venue")) for o in out):
            continue
        out.append(show)
    return out


def _show_of(follow: Dict[str, Any], ev: Dict[str, Any]) -> Dict[str, Any]:
    return {"follow_id": follow["id"], "kind": follow["kind"], "name": follow["name"],
            "title": ev.get("title") or "", "venue": ev.get("venue") or "",
            "event_date": ev.get("_event_date") or "", "time": ev.get("time") or "",
            "url": ev.get("url") or "", "source": ev.get("source") or ""}


def match_and_record(conn, events: Sequence[Dict[str, Any]], today: date, scope: str = "",
                     args: Sequence[Any] = (), now: Optional[float] = None,
                     window: int = 0, rotation: int = 0) -> List[Dict[str, Any]]:
    """Every follow in scope against these events; the news it made."""
    follows = list_follows(conn, scope, args)
    if not follows or not events:
        return []
    pairs = [(f, ev) for ev in events if isinstance(ev, dict) for f in follows if matches(f, ev)]
    return record(conn, pairs, today, now=now, window=window, rotation=rotation)


def _in(ids: Sequence[int]) -> str:
    return "({})".format(",".join("?" * len(ids)))


def seen(conn, follow_id: int, day: str) -> bool:
    """Whether the nightly look has already seen this date for this follow."""
    return conn.execute("SELECT 1 FROM follow_baseline WHERE follow_id = ? AND day = ? AND done = 1",
                        (int(follow_id), day)).fetchone() is not None


def note_asked(conn, follow_ids: Sequence[int], days: Sequence[str], failed: Iterable[str] = ()) -> None:
    """Tonight's dates were asked, for every follow. A date every source
    answered is seen; one a source failed on is seen the second time it is
    asked, so one broken source cannot keep a date unseen for good."""
    ids, failed = [int(i) for i in follow_ids], set(failed)
    rows = [(i, day, 0 if day in failed else 1) for day in days for i in ids]
    conn.executemany(
        "INSERT INTO follow_baseline (follow_id, day, asked, done) VALUES (?, ?, 1, ?) "
        "ON CONFLICT (follow_id, day) DO UPDATE SET asked = follow_baseline.asked + 1, "
        "done = CASE WHEN excluded.done = 1 OR follow_baseline.asked >= 1 THEN 1 "
        "ELSE follow_baseline.done END", rows)
    conn.commit()


def adopt_finished(conn, today: date, window: int, rotation: int) -> int:
    """Follows whose baseline ended under the old whole-window rule
    (`baseline_done = 1`) have no per-date rows. Every date already in the
    window for a full rotation has been asked since, so those are seen; the
    newest dates are not, and are baseline on their first look. Done once:
    the follow is then marked 2. Returns how many follows were adopted."""
    ids = [r["id"] for r in conn.execute("SELECT id FROM follows WHERE baseline_done = 1")]
    if not ids:
        return 0
    days = [(today + timedelta(days=k)).isoformat() for k in range(1, max(1, window - rotation) + 1)]
    conn.executemany("INSERT OR IGNORE INTO follow_baseline (follow_id, day, asked, done) VALUES (?, ?, 1, 1)",
                     [(i, d) for i in ids for d in days])
    conn.execute("UPDATE follows SET baseline_done = 2 WHERE id IN " + _in(ids), ids)
    conn.commit()
    return len(ids)


def hush(conn, show_ids: Sequence[int]) -> None:
    """Keep these shows as known rather than news (a flood: see city.run_follows)."""
    ids = [int(i) for i in show_ids]
    if ids:
        conn.execute("UPDATE follow_shows SET quiet = 1 WHERE id IN " + _in(ids), ids)
        conn.commit()


_SHOW_COLUMNS = ("s.id, s.follow_id, f.kind, f.name, s.title, s.venue, s.event_date, s.time, s.url, "
                 "s.source, s.found_on, s.quiet, s.pushed_at, s.event_key, s.coming")


def _scoped(scope: str) -> str:
    return scope.replace("user_key", "s.user_key")


def news_for_day(conn, day: date, scope: str, args: Sequence[Any]) -> List[Dict[str, Any]]:
    """The brief's: news found this morning or yesterday, for a show still ahead."""
    since = (day - timedelta(days=1)).isoformat()
    rows = conn.execute(
        "SELECT " + _SHOW_COLUMNS + " FROM follow_shows s JOIN follows f ON f.id = s.follow_id "
        "WHERE s.quiet = 0 AND s.found_on >= ? AND s.found_on <= ? AND s.event_date >= ?" + _scoped(scope)
        + " ORDER BY s.found_at, s.event_date", [since, day.isoformat(), day.isoformat(), *args]).fetchall()
    return distinct([_row(r) for r in rows])


def upcoming(conn, today: date, scope: str, args: Sequence[Any]) -> List[Dict[str, Any]]:
    """Every show a follow has found that is still ahead, soonest first, each
    marked `new` while it is news (found in the last week, past its baseline)."""
    fresh = (today - timedelta(days=NEW_FOR_DAYS)).isoformat()
    rows = conn.execute(
        "SELECT " + _SHOW_COLUMNS + " FROM follow_shows s JOIN follows f ON f.id = s.follow_id "
        "WHERE s.event_date >= ?" + _scoped(scope) + " ORDER BY s.event_date, s.time, s.title",
        [today.isoformat(), *args]).fetchall()
    out = []
    for r in rows:
        show = _row(r)
        show["new"] = not show["quiet"] and show["found_on"] >= fresh
        out.append(show)
    return out


def unpushed(conn, today: date, scope: str, args: Sequence[Any]) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT " + _SHOW_COLUMNS + " FROM follow_shows s JOIN follows f ON f.id = s.follow_id "
        "WHERE s.quiet = 0 AND s.pushed_at IS NULL AND s.event_date >= ? AND s.found_on >= ?" + _scoped(scope)
        + " ORDER BY s.event_date, s.title",
        [today.isoformat(), (today - timedelta(days=1)).isoformat(), *args]).fetchall()
    return [_row(r) for r in rows]


def mark_pushed(conn, ids: Sequence[int], now: Optional[float] = None) -> None:
    ids = [int(i) for i in ids]
    if ids:
        conn.execute("UPDATE follow_shows SET pushed_at = ? WHERE id IN ({})".format(",".join("?" * len(ids))),
                     [now or _time.time(), *ids])
        conn.commit()


def prune(conn, today: date) -> int:
    cur = conn.execute("DELETE FROM follow_shows WHERE event_date < ?",
                       ((today - timedelta(days=KEEP_PAST_DAYS)).isoformat(),))
    conn.execute("DELETE FROM follow_baseline WHERE day < ?", (today.isoformat(),))
    conn.commit()
    return cur.rowcount


# ── Words ────────────────────────────────────────────────────────────────────


def short_date(iso: str) -> str:
    """"2027-02-12" → "Feb 12"."""
    try:
        d = datetime.strptime(str(iso)[:10], "%Y-%m-%d").date()
    except ValueError:
        return str(iso or "")
    return "{} {}".format(d.strftime("%b"), d.day)


def phrase(show: Dict[str, Any]) -> str:
    """"New: Caribou announced at Brooklyn Steel, Feb 12". An artist's news
    names the artist; a venue's names the show, at the venue. "Coming up:
    Caribou at Brooklyn Steel, Feb 12" when it may have been announced before."""
    who = show.get("name") if show.get("kind") == "artist" else show.get("title")
    where = show.get("venue") or (show.get("name") if show.get("kind") == "venue" else "")
    out = ("Coming up: {}" if show.get("coming") else "New: {} announced").format(
        who or show.get("title") or "a show")
    if where:
        out += " at {}".format(where)
    when = short_date(show.get("event_date") or "")
    return out + (", " + when if when else "")


def push_words(shows: Sequence[Dict[str, Any]]) -> Tuple[str, str]:
    """One push for a morning's news: (title, body). A show two follows found
    is said once."""
    shows = distinct(shows)
    if len(shows) == 1:
        return phrase(shows[0]), shows[0].get("title") or ""
    return ("{} {}shows from who you follow".format(len(shows), "" if any(s.get("coming") for s in shows) else "new "),
            "\n".join(phrase(s).split(": ", 1)[1] for s in shows[:8])
            + ("\nand {} more".format(len(shows) - 8) if len(shows) > 8 else ""))


# ── Lidarr (optional, the owner's) ───────────────────────────────────────────
#
# Lidarr's own API (src/Lidarr.Api.V1/openapi.json in the Lidarr repository):
# `GET /api/v1/artist` returns every artist in the library as an
# ArtistResource, whose `artistName` is the name; the key goes in the
# `X-Api-Key` header. Read-only: nothing here writes to Lidarr.


def lidarr_configured(env: Optional[Dict[str, str]] = None) -> bool:
    import os

    env = env if env is not None else os.environ
    return bool((env.get("LIDARR_URL") or "").strip() and (env.get("LIDARR_API_KEY") or "").strip())


async def lidarr_artists(get: Callable[..., Any], env: Optional[Dict[str, str]] = None) -> List[str]:
    """The artist names in Lidarr's library. Raises with a sentence a person
    can act on when Lidarr is unset, unreachable or refuses the key."""
    import os

    env = env if env is not None else os.environ
    base = (env.get("LIDARR_URL") or "").strip().rstrip("/")
    key = (env.get("LIDARR_API_KEY") or "").strip()
    if not base or not key:
        raise LookupError("Lidarr is not set up: LIDARR_URL and LIDARR_API_KEY are blank.")
    try:
        resp = await get(base + "/api/v1/artist", headers={"X-Api-Key": key, "Accept": "application/json"},
                         timeout=20.0)
    except Exception as exc:                       # noqa: BLE001
        raise LookupError("Lidarr did not answer ({}).".format(type(exc).__name__)) from exc
    if resp.status_code in (401, 403):
        raise LookupError("Lidarr refused the API key.")
    if resp.status_code != 200:
        raise LookupError("Lidarr answered {}.".format(resp.status_code))
    try:
        body = resp.json()
    except ValueError as exc:
        raise LookupError("Lidarr's answer was not JSON; is LIDARR_URL the Lidarr address?") from exc
    if not isinstance(body, list):
        raise LookupError("Lidarr's answer was not a list of artists.")
    names, seen = [], set()
    for artist in body:
        name = " ".join(str((artist or {}).get("artistName") or "").split()) if isinstance(artist, dict) else ""
        if name and match_key(name) and match_key(name) not in seen:
            seen.add(match_key(name))
            names.append(name)
    return names
