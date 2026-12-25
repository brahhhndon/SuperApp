"""Comparing an old résumé against the record, deterministically.

Five résumés — 2017, 2019, 2022, 2025, 2026 — disagreed on nine facts, and
that disagreement is what this whole schema was a reaction to. The record now
holds one row per fact, which fixes the *future* disagreements and does
nothing about the four documents that came before it. Those documents are the
best available source of things you did and stopped mentioning: nobody writes
a bullet about work they did not do, and nobody remembers, six years later,
which bullets they dropped for space.

**No model.** The coach is deliberately model-free and so is this, for a
stronger reason: the useful output here is "the 2019 version said 35% and the
record says 28%", and a judgment about whether two sentences are the same
claim must give the same answer twice. Token overlap does. A model asked
"is this already covered?" does not, and its confident wrong answers are the
expensive kind — a claim silently marked `present` is one you never see again.

What comes out is a comparison, not a change. Every row is reviewed and
accepted one at a time, and the text that enters the record is the text you
approve, exactly as you approve it.

The four verdicts, in the order they are worth your attention:

  * **conflict** — recognizably the same claim, carrying a figure the record
    disagrees with or no longer has. The reason this module exists.
  * **missing**  — nothing in the record resembles it.
  * **changed**  — recognizably the same claim, worded differently. Usually
    noise; occasionally the older wording is better.
  * **present**  — already said, and said the same way.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

# Above this, two lines are the same claim said the same way.
PRESENT = 0.72
# Below this, nothing in the record resembles it. Between the two, the same
# claim reworded — which is where a dropped detail hides.
RELATED = 0.40

# Where a differing figure becomes a conflict rather than just a rewording.
#
# Higher than RELATED, and measured rather than chosen. Two bullets about
# genuinely different work in the same domain — "grew the alliance pipeline"
# against "built the partner certification program" — score 0.42 to 0.60 on
# shared vocabulary alone, which overlaps the range real rewordings live in.
# There is no clean line between them, and that is a property of counting
# words, not a threshold that needs more tuning.
#
# So `changed` is allowed to be a maybe — it is a review queue and a person
# reads it — and `conflict` is not. A conflict is the one verdict that asserts
# something specific about the facts, and a bucket that cries wolf at 0.42 is
# one that gets skimmed past at 0.85.
CONFLICT = 0.60

# A line shorter than this is a heading, a date, or a job title. Roughly six
# words: short enough to keep a terse bullet, long enough to drop "EXPERIENCE".
MIN_CLAIM_CHARS = 34
MIN_CLAIM_WORDS = 5

# Words carried by every résumé bullet ever written. Left in, two claims about
# entirely different work score as similar on "and the of to with".
_STOP = frozenset("""
a an and as at be been by for from in into of on or the to with within across
that this these those it its their our my his her them they we i you your
was were is are am has have had will would can could should may might must
new also more most other than then over under between during while when where
which who whom whose what how why all any both each few many much some such no
nor not only own same so too very just about after before again further once
""".split())

# What a résumé line looks like when it is not a claim: a contact block, a
# date range under a job title, a section heading in capitals.
_CONTACT = re.compile(r"@|https?://|linkedin\.com|\(\d{3}\)|\b\d{3}[-.]\d{3}[-.]\d{4}\b", re.I)
_DATE_LINE = re.compile(
    r"^\s*[\w .&,'|/–—-]{0,40}?"
    r"((jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*)?\d{4}\s*"
    r"[-–—to]+\s*"
    r"((jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*)?(\d{4}|present|current)\s*$",
    re.I)
_BULLET = re.compile(r"^\s*[•▪◦·*\-–—]+\s*")

# Scale words, so "$1.2M" and "1.2 million" are the same figure. A résumé
# rewritten three years later almost never spells a number the same way, and a
# conflict check that cannot see through that reports every rewrite as a
# changed figure — which is noise, and noise here means the real one is missed.
_SCALES = {"k": 1_000, "thousand": 1_000,
           "m": 1_000_000, "mm": 1_000_000, "million": 1_000_000,
           "b": 1_000_000_000, "bn": 1_000_000_000, "billion": 1_000_000_000}

_NUMBER = re.compile(
    r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*"
    r"(%|percent|pct|k\b|mm?\b|bn?\b|thousand|million|billion)?",
    re.I)


# How a line that wrapped goes on: mid-sentence, with a small letter or a figure.
# A capital is left alone, because the next heading or job title starts with one.
_GOES_ON = re.compile(r"^[a-z0-9$€£(&+]")
# A line wraps near the page's width. Shorter than this, it ended there.
_WRAPS_AT = 40


def _unwrapped(text: str) -> List[str]:
    """The lines of a document, with a bullet a PDF broke over several lines put
    back together. Read a line at a time, half a claim conflicts with the whole
    one in the record (its figure is on the other line), and Replace then wrote
    the half over it.

    Only a bulleted line is continued, and only by the very next line when that
    has no bullet of its own and is not a date range or a contact line.
    """
    out: List[str] = []
    wrapped = False                     # the last line of `out` is a bullet that may go on
    for raw in (text or "").splitlines():
        line = raw.strip()
        if (wrapped and _GOES_ON.match(line) and not _BULLET.match(line)
                and not _CONTACT.search(line) and not _DATE_LINE.match(line)):
            out[-1] += " " + line
        else:
            out.append(line)
            wrapped = bool(_BULLET.match(line))
        wrapped = wrapped and len(line) >= _WRAPS_AT and line[-1] not in ".!?"
    return out


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9][a-z0-9'&/+-]*", (text or "").lower())


def tokens(text: str) -> set:
    """The content words of a line, as a set.

    A set rather than a sequence because word order is not what is being
    compared: "grew pipeline 35%" and "pipeline grew by 35%" are the same
    claim, and any measure that says otherwise creates work rather than saving
    it.
    """
    out = set()
    for word in _words(text):
        if word in _STOP or len(word) < 2:
            continue
        # Crudest possible stemming, and deliberately no more: plurals and
        # gerunds only. Anything cleverer matches "delivery" to "delivered",
        # which this repo has already been bitten by once — a noun read as an
        # outcome verb.
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.add(word)
    return out


def numbers(text: str) -> set:
    """Every figure in a line, scaled so spellings agree.

    "$1.2M", "1.2 million" and "1,200,000" are one number. A percentage is
    kept distinct from the bare integer — "35%" and "35 people" are not the
    same fact, and collapsing them would invent conflicts.
    """
    found = set()
    for match in _NUMBER.finditer(text or ""):
        raw, suffix = match.group(1), (match.group(2) or "").lower().rstrip(".")
        try:
            value = float(raw.replace(",", ""))
        except ValueError:                              # pragma: no cover
            continue
        if suffix in ("%", "percent", "pct"):
            found.add(("%", round(value, 4)))
        elif suffix in _SCALES:
            found.add(("n", round(value * _SCALES[suffix], 4)))
        else:
            found.add(("n", round(value, 4)))
    return found


def similarity(left: str, right: str) -> float:
    """How much two lines say the same thing, 0..1.

    Jaccard over content words, weighted toward the shorter line. Plain
    Jaccard punishes a claim for having been *expanded* — the record's fuller
    version of a 2017 one-liner scores badly against it purely for containing
    more, which is exactly backwards.
    """
    a, b = tokens(left), tokens(right)
    if not a or not b:
        return 0.0
    shared = len(a & b)
    return shared / min(len(a), len(b)) * 0.6 + shared / len(a | b) * 0.4


def claims(text: str) -> List[str]:
    """The candidate claims in a pasted résumé.

    Line-based, because that is what a résumé is and what survives a copy out
    of a PDF, once a bullet the page wrapped is one line again. Everything dropped here is dropped for a stated reason — a
    heading, a contact block, a date range — rather than by a length rule
    alone, so a terse real bullet is not silently lost.
    """
    out: List[str] = []
    seen = set()
    for raw in _unwrapped(text):
        line = _BULLET.sub("", raw).strip()
        line = re.sub(r"\s+", " ", line)
        if len(line) < MIN_CLAIM_CHARS or len(_words(line)) < MIN_CLAIM_WORDS:
            continue
        if _CONTACT.search(line) or _DATE_LINE.match(line):
            continue
        # A heading in capitals. Checked on letters only, so "Grew ARR 40%"
        # is not read as shouting.
        letters = [c for c in line if c.isalpha()]
        if letters and sum(c.isupper() for c in letters) / len(letters) > 0.7:
            continue
        key = " ".join(sorted(tokens(line)))
        if key in seen:
            continue
        seen.add(key)
        out.append(line)
    return out


def _verdict(score: float, figures_differ: bool) -> str:
    if score >= CONFLICT and figures_differ:
        # Takes precedence over both `present` and `changed`: two lines that
        # are plainly the same claim carrying different figures is the single
        # most useful thing this module can say, and burying it under "already
        # present" would hide it exactly when it matters.
        return "conflict"
    if score >= PRESENT:
        return "present"
    if score >= RELATED:
        return "changed"
    return "missing"


# Most interesting first. `present` last because it is the bulk of a run and
# the least worth reading.
ORDER = {"conflict": 0, "missing": 1, "changed": 2, "present": 3}


def compare(text: str, achievements: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every claim in a pasted document, against everything in the record.

    O(claims × achievements), which for 25 lines against 25 rows is 625 set
    intersections and not worth indexing. If a record ever gets large enough
    for that to matter, it is large enough that the comparison should be
    happening somewhere other than a request.
    """
    rows = [dict(a) for a in achievements]
    out: List[Dict[str, Any]] = []

    for line in claims(text):
        figures = numbers(line)
        best: Optional[Dict[str, Any]] = None
        best_score = 0.0
        for row in rows:
            score = similarity(line, row.get("body") or "")
            if score > best_score:
                best, best_score = row, score

        # A conflict needs a figure on the paper to conflict *with*. Without
        # this, "we dropped the number" and "the record never had one" and
        # "neither has one" are three different situations reported as the
        # same thing — and the last of those is most bullets.
        differ = (bool(best) and best_score >= CONFLICT and bool(figures)
                  and figures != numbers(best.get("body") or ""))
        out.append({
            "text": line,
            "verdict": _verdict(best_score, differ),
            "matched_id": best["id"] if best and best_score >= RELATED else None,
            "matched_body": best.get("body", "") if best and best_score >= RELATED else "",
            "score": int(round(best_score * 100)),
        })

    out.sort(key=lambda r: (ORDER[r["verdict"]], -r["score"]))
    return out
