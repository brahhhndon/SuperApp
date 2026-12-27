"""Checks a generated document against the database that authorized it.

**This module is written before the generator on purpose.** A guard written
afterwards gets shaped around what the thing it guards already happens to do,
and stops being a statement about what is allowed.

The design it enforces: the tailor selects rows and orders them. It never
writes prose for a résumé, so it cannot invent a metric it was not given — and
this proves that claim about the output rather than trusting it about the
process. A model that ignored its instructions, a prompt that drifted, a bug
that dropped an id: all three produce the same symptom here, which is a
document that says something `career.db` does not.

Five checks, in the order they matter:

  1. **Provenance.** Every bullet quotes an achievement that exists, is not
     archived, and says exactly what the row says. This is the one that makes
     "it cannot invent a metric" true rather than merely intended.
  2. **Exclusions.** No active never-emit phrase appears anywhere in the
     page as printed: the document's own words, and everything the renderer
     adds around them (`printed`, from `render.printed_text`). Literal, case-insensitive substring — not a regex, because
     a regex that is slightly wrong fails open and the failure mode here is
     publishing something meant to be withheld.
  3. **Sensitivity.** An `internal` claim needs an explicit opt-in per
     document, never a default.
  4. **Evidence.** A `remembered` or `estimated` figure may appear, but not in
     the opening bullets *as printed* (`printed_order`) and never in a cover letter — the places a reader
     takes as the strongest thing you have.
  5. **Unsourced numbers.** For prose the model really did write, every number
     must appear in a cited row. This is the cover-letter check, and it is the
     only one that reads the generated sentence rather than comparing it.

Nothing here talks to a model, a database or a file. It takes a document and
the rows it claims to be built from, and returns problems.
"""

from __future__ import annotations

import datetime
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional

# How many leading bullets count as "what you are leading with". Three is what
# a reader takes in before deciding whether to keep reading, which is exactly
# where a figure recalled from memory should not be.
LEAD_BULLETS = 3

TRUSTED = "documented"


class Problem(dict):
    """One failed check. A dict so it serializes straight to JSON for a route,
    with `code` stable enough to branch on and `message` written for a person."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(code=code, message=message, **extra)

    def __str__(self) -> str:      # pragma: no cover - debugging convenience
        return "{}: {}".format(self["code"], self["message"])


# ── text handling ────────────────────────────────────────────────────────────

_WHITESPACE = re.compile(r"\s+")

# Curly quotes and dashes: a renderer may typeset them, and the row will hold
# whichever the import wrote. Comparing raw text would fail on a difference
# that changes nothing about what is being claimed.
_EQUIVALENTS = {
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", "−": "-", " ": " ",
}


def normalize(text: str) -> str:
    """What two strings must share to count as the same claim.

    Deliberately narrow: case, whitespace, and characters a typesetter
    substitutes. Not stemming, not punctuation-stripping, not word-set
    comparison — every one of those would let "more than 25%" match "25%", and
    the difference between those two is the entire point of this module.
    """
    text = unicodedata.normalize("NFKC", text or "")
    for source, target in _EQUIVALENTS.items():
        text = text.replace(source, target)
    return _WHITESPACE.sub(" ", text).strip().lower()


# A number as a reader would recognize one: 25, 25%, 2.5, $9.5M, 40+, 1,200.
# Deliberately greedy about suffixes so "$9.5M" is one number rather than
# "9.5" — the claim is the whole token. A scale written out is part of it too:
# read as "$9.5", "$9.5 billion" was vouched for by a row saying "$9.5 million".
NUMBER = re.compile(
    r"(?P<currency>[$€£])?(?P<digits>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<scale>%|percent\b|(?:thousand|million|billion|trillion|mm|bn|[kmb])\b|\+)?"
    r"(?P<dollars>\s+dollars?\b)?",
    re.IGNORECASE)
_SCALES = {"percent": "%", "thousand": "k", "million": "m", "mm": "m",
           "billion": "b", "bn": "b", "trillion": "t"}


def numbers_in(text: str) -> List[str]:
    """Every numeric claim in a string, in one spelling: "$9.5M", "$9.5 million"
    and "9.5 million dollars" are all "$9.5m"."""
    out = []
    for m in NUMBER.finditer(text or ""):
        scale = (m["scale"] or "").lower()
        currency = m["currency"] or ("$" if m["dollars"] else "")
        out.append(currency + m["digits"].rstrip(",") + _SCALES.get(scale, scale))
    return out


# ── the checks ───────────────────────────────────────────────────────────────


def printed_order(
    bullets: Iterable[Dict[str, Any]], roles: Iterable[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """The bullets in the order the page prints them: grouped by role, the most
    recently started role first, and the order given within each role.

    The one definition, used by the renderer, the tailor and the lead check
    below. The check used to read the model's order while the page was drawn in
    this one, so a remembered figure ranked fourth could still open the page.

    A bullet whose achievement is in no role keeps its place at the end: the
    renderer does not draw it, and the checks still have to see it.
    """
    placed = {
        achievement["id"]: role
        for role in roles for achievement in role.get("achievements") or []
    }
    groups: Dict[Any, List[Dict[str, Any]]] = {}
    started: Dict[Any, str] = {}
    adrift: List[Dict[str, Any]] = []
    for bullet in bullets:
        role = placed.get(bullet.get("achievement_id"))
        if role is None:
            adrift.append(bullet)
            continue
        groups.setdefault(role["id"], []).append(bullet)
        started[role["id"]] = role.get("started_on") or ""
    ordered = sorted(groups, key=lambda role_id: started[role_id], reverse=True)
    return [b for role_id in ordered for b in groups[role_id]] + adrift


def _achievements_by_id(rows: Iterable[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    return {int(row["id"]): row for row in rows}


def check_provenance(document: Dict[str, Any], sources: Dict[int, Dict[str, Any]]) -> List[Problem]:
    """Every bullet quotes a real, live row, verbatim."""
    problems: List[Problem] = []
    for index, bullet in enumerate(document.get("bullets") or []):
        raw_id = bullet.get("achievement_id")
        text = bullet.get("text") or ""

        if raw_id is None:
            problems.append(Problem(
                "unsourced_bullet",
                "bullet {} cites no achievement".format(index + 1),
                index=index, text=text))
            continue

        row = sources.get(int(raw_id))
        if row is None:
            # The signature of a model inventing an id, and the reason ids are
            # checked against the database rather than merely being present.
            problems.append(Problem(
                "unknown_achievement",
                "bullet {} cites achievement {}, which does not exist".format(index + 1, raw_id),
                index=index, achievement_id=raw_id, text=text))
            continue

        if row.get("archived"):
            problems.append(Problem(
                "archived_achievement",
                "bullet {} cites achievement {}, which is archived".format(index + 1, raw_id),
                index=index, achievement_id=raw_id))

        if normalize(text) != normalize(row.get("body", "")):
            problems.append(Problem(
                "altered_text",
                "bullet {} does not match achievement {}".format(index + 1, raw_id),
                index=index, achievement_id=raw_id,
                rendered=text, stored=row.get("body", "")))
    return problems


def check_exclusions(rendered: str, exclusions: Iterable[Dict[str, Any]]) -> List[Problem]:
    """No never-emit phrase survives into the finished text.

    Run against everything the reader will see, a line at a time — a phrase
    split across a summary and a bullet is not a match, and should not be: the
    rule is about what appears, not about what could be assembled.
    """
    haystack = "\n".join(normalize(line) for line in (rendered or "").split("\n"))
    problems: List[Problem] = []
    for row in exclusions:
        if not row.get("active", 1):
            continue
        phrase = normalize(row.get("phrase", ""))
        if phrase and phrase in haystack:
            problems.append(Problem(
                "excluded_phrase",
                "the document contains {!r}, which is on the never-emit list".format(
                    row.get("phrase")),
                phrase=row.get("phrase"), reason=row.get("reason") or ""))
    return problems


def check_sensitivity(
    document: Dict[str, Any],
    sources: Dict[int, Dict[str, Any]],
    allow_internal: bool = False,
) -> List[Problem]:
    """`internal` is opt-in per document, and the default is off."""
    if allow_internal:
        return []
    problems: List[Problem] = []
    for index, bullet in enumerate(document.get("bullets") or []):
        row = sources.get(int(bullet.get("achievement_id") or -1))
        if row is not None and row.get("sensitivity") == "internal":
            problems.append(Problem(
                "internal_without_opt_in",
                "bullet {} is marked internal and this document did not opt in".format(index + 1),
                index=index, achievement_id=row["id"]))
    return problems


def check_evidence(
    document: Dict[str, Any],
    sources: Dict[int, Dict[str, Any]],
    lead: int = LEAD_BULLETS,
) -> List[Problem]:
    """Where a figure recalled from memory may and may not appear.

    Not a ban. Most of a career is remembered rather than documented, and a
    rule that excluded it outright would empty the page. The rule is about
    position: the opening bullets are read as the strongest thing you have, and
    a cover letter asserts in the first person — neither is the place for a
    number nobody can produce a record for.

    Position means position on the page, so `check` passes the bullets in
    `printed_order`.
    """
    problems: List[Problem] = []
    is_letter = document.get("kind") == "cover_letter"

    for index, bullet in enumerate(document.get("bullets") or []):
        row = sources.get(int(bullet.get("achievement_id") or -1))
        if row is None or row.get("confidence", TRUSTED) == TRUSTED:
            continue
        if is_letter:
            problems.append(Problem(
                "unverified_in_letter",
                "a cover letter cites achievement {}, whose evidence is {!r}".format(
                    row["id"], row.get("confidence")),
                index=index, achievement_id=row["id"], confidence=row.get("confidence")))
        elif index < lead:
            problems.append(Problem(
                "unverified_leads",
                "bullet {} leads with achievement {}, whose evidence is {!r}".format(
                    index + 1, row["id"], row.get("confidence")),
                index=index, achievement_id=row["id"], confidence=row.get("confidence")))
    return problems


# A year is not a claim about impact — it is the date beside a job, already
# checked by the role rows. Excluding them keeps the signal on the numbers this
# exists for.
_YEARS = frozenset(str(y) for y in range(1990, 2101))

# "20 years", "15+ years", "over 20 years": how long, which the role dates answer.
_YEARS_OF = re.compile(
    r"(?P<over>\b(?:over|more than)\s+)?\b(?P<n>\d{1,2})(?P<plus>\+)?[\s-]+(?:years?|yrs?)\b", re.IGNORECASE)
# "20+ years" is a fair way to say 23 and a strange way to say 40.
_YEARS_SLACK = 5


def _years_said_truly(text: str, years: Optional[int]) -> List[str]:
    """The figures in `text` that state a length of time the role dates support."""
    if years is None:
        return []
    out = []
    for m in _YEARS_OF.finditer(text or ""):
        said = int(m["n"])
        rounded_down = (m["plus"] or m["over"]) and years - _YEARS_SLACK <= said <= years
        if said == years or rounded_down:
            out.append(m["n"] + (m["plus"] or ""))
    return out


def check_unsourced_numbers(
    document: Dict[str, Any],
    sources: Dict[int, Dict[str, Any]],
    record: Optional[Iterable[str]] = None,
    years: Optional[int] = None,
) -> List[Problem]:
    """Every number must be traceable — to a *different* standard per field.

    **`body` is prose a model wrote**, so its numbers must come from a row this
    document actually cites. A letter is composed sentence by sentence and
    inventing a plausible figure is the thing models are best at.

    **`summary` is written by a person and stored**, and it legitimately
    summarizes a whole career rather than the dozen bullets one posting
    selected. Holding it to the cited rows was the first version of this check,
    and running the pipeline against real data showed why it is wrong: the
    stored opening mentions "30+ conference appearances", the six bullets
    chosen for a Field CTO posting did not include that achievement, and the
    verdict panel reported a problem on a document that had none. It would have
    done so on nearly every résumé — and a panel that always complains is a
    panel nobody reads, which costs more than the check was ever worth.

    So a summary's numbers are checked against the whole record — `record`
    carries anything beyond the achievements that a summary may legitimately
    draw on (`record_facts`: each role's own fields, the talks, education), and
    `years` how long the role dates span. That mattered immediately: the real
    opening cites "30+ conference appearances", a figure that lives in the
    talks and in no achievement at all.

    A figure that appears nowhere is still caught, which is the case worth
    catching: the record changed and the opening paragraph did not.
    """
    cited = " ".join(
        (sources.get(int(b.get("achievement_id") or -1)) or {}).get("body", "")
        for b in document.get("bullets") or []
    )
    everything = " ".join(
        [row.get("body", "") for row in sources.values()] + list(record or []))

    thresholds = {
        "body": set(numbers_in(cited)) | _YEARS,
        "summary": set(numbers_in(everything)) | _YEARS,
    }
    reasons = {
        "body": "which is in no cited achievement",
        "summary": "which appears nowhere in the record",
    }

    problems: List[Problem] = []
    for field in ("summary", "body"):
        text = document.get(field) or ""
        allowed = thresholds[field]
        if field == "summary":
            allowed = allowed | set(_years_said_truly(text, years))
        for number in numbers_in(text):
            if number in allowed:
                continue
            problems.append(Problem(
                "unsourced_number",
                "{} contains {!r}, {}".format(field, number, reasons[field]),
                field=field, number=number))
    return problems


def _count_said(n: int) -> List[str]:
    """The ways a person truthfully writes a count: 34, 34+, 30+."""
    if n <= 0:
        return []
    return [str(n), "{}+".format(n)] + ["{}+".format(n // step * step) for step in (5, 10) if n >= step]


def record_facts(profile: Dict[str, Any]) -> List[str]:
    """What the record says outside its achievements, for `check`'s `record`.

    Both the tailor and the save use this. Each used to pass the talk titles
    and nothing else, so an opening that said how large a team was, from the
    role's own field, was reported as a figure "nowhere in the record".
    """
    out: List[str] = []
    for role in profile.get("roles") or []:
        out += [role.get(k) or "" for k in ("title", "presented_as", "scope", "notes", "technologies")]
        direct, indirect = int(role.get("team_direct") or 0), int(role.get("team_indirect") or 0)
        for n in (direct, indirect, direct + indirect):
            out += _count_said(n)
    talks = [t for t in profile.get("talks") or [] if not t.get("archived")]
    for talk in talks:
        out += [talk.get("title") or "", talk.get("venue") or ""]
        out += _count_said(int(talk.get("times") or 1)) + _count_said(int(talk.get("regions") or 0))
    out += _count_said(len(talks)) + _count_said(sum(int(t.get("times") or 1) for t in talks))
    for row in profile.get("education") or []:
        out += [row.get(k) or "" for k in ("institution", "credential", "notes")]
    return [s for s in out if s]


def years_in_roles(profile: Dict[str, Any], today: str = "") -> Optional[int]:
    """Whole years from the first role's start to the last one's end (or now)."""
    def months(value: str) -> int:
        return int(value[:4]) * 12 + int(value[5:7])

    roles = [r for r in profile.get("roles") or [] if r.get("started_on")]
    if not roles:
        return None
    now = today or datetime.date.today().strftime("%Y-%m")
    first = min(months(r["started_on"]) for r in roles)
    last = max(months(r.get("ended_on") or now) for r in roles)
    return max(0, last - first) // 12


# ── the whole thing ──────────────────────────────────────────────────────────


def rendered_text(document: Dict[str, Any]) -> str:
    """The document's own words, one field to a line. `check` adds what the
    renderer prints around them."""
    parts = [document.get("summary") or "", document.get("body") or ""]
    parts += [b.get("text") or "" for b in document.get("bullets") or []]
    parts += [t.get("text") or "" for t in document.get("talks") or []]
    parts += [document.get("headline") or ""]
    return "\n".join(" ".join(p.split()) for p in parts if p)


def check(
    document: Dict[str, Any],
    achievements: Iterable[Dict[str, Any]],
    exclusions: Optional[Iterable[Dict[str, Any]]] = None,
    *,
    allow_internal: bool = False,
    lead: int = LEAD_BULLETS,
    record: Optional[Iterable[str]] = None,
    years: Optional[int] = None,
    roles: Optional[Iterable[Dict[str, Any]]] = None,
    printed: str = "",
) -> List[Problem]:
    """Every check, in one call. Empty list means the document may be shown.

    `roles` puts the lead check in the page's order; `printed` is the page's
    own text (`render.printed_text`), so a phrase in a job title, a talk or the
    contact line is caught as well as one in the document.

    Returns rather than raises: a caller wants all the problems at once — one
    per round trip through a model is a slow way to find four — and the route
    turns a non-empty list into a refusal.
    """
    sources = _achievements_by_id(achievements)
    if roles is not None:
        document = {**document, "bullets": printed_order(document.get("bullets") or [], roles)}
    problems: List[Problem] = []
    problems += check_provenance(document, sources)
    problems += check_exclusions(rendered_text(document) + "\n" + printed, exclusions or [])
    problems += check_sensitivity(document, sources, allow_internal=allow_internal)
    problems += check_evidence(document, sources, lead=lead)
    problems += check_unsourced_numbers(document, sources, record, years)
    return problems
