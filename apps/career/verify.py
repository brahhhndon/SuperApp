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
     rendered text. Literal, case-insensitive substring — not a regex, because
     a regex that is slightly wrong fails open and the failure mode here is
     publishing something meant to be withheld.
  3. **Sensitivity.** An `internal` claim needs an explicit opt-in per
     document, never a default.
  4. **Evidence.** A `remembered` or `estimated` figure may appear, but not in
     the opening bullets and never in a cover letter — the places a reader
     takes as the strongest thing you have.
  5. **Unsourced numbers.** For prose the model really did write, every number
     must appear in a cited row. This is the cover-letter check, and it is the
     only one that reads the generated sentence rather than comparing it.

Nothing here talks to a model, a database or a file. It takes a document and
the rows it claims to be built from, and returns problems.
"""

from __future__ import annotations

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
# "9.5" — the claim is the whole token.
_NUMBER = re.compile(
    r"[$€£]?\d[\d,]*(?:\.\d+)?\s*(?:%|[kKmMbB]\b|\+)?"
)


def numbers_in(text: str) -> List[str]:
    """Every numeric claim in a string, normalized for comparison."""
    return [normalize(m.group()).replace(" ", "") for m in _NUMBER.finditer(text or "")]


# ── the checks ───────────────────────────────────────────────────────────────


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

    Run against everything the reader will see, joined — a phrase split across
    a summary and a bullet is not a match, and should not be: the rule is about
    what appears, not about what could be assembled.
    """
    haystack = normalize(rendered)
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


def check_unsourced_numbers(
    document: Dict[str, Any],
    sources: Dict[int, Dict[str, Any]],
    record: Optional[Iterable[str]] = None,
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
    draw on, which in practice is the talks. That mattered immediately: the
    real opening cites "30+ conference appearances", a figure that lives in
    the talks and in no achievement at all.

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
        for number in numbers_in(text):
            if number in allowed:
                continue
            problems.append(Problem(
                "unsourced_number",
                "{} contains {!r}, {}".format(field, number, reasons[field]),
                field=field, number=number))
    return problems


# ── the whole thing ──────────────────────────────────────────────────────────


def rendered_text(document: Dict[str, Any]) -> str:
    """Everything a reader will see, joined. What exclusions are checked against."""
    parts = [document.get("summary") or "", document.get("body") or ""]
    parts += [b.get("text") or "" for b in document.get("bullets") or []]
    parts += [t.get("text") or "" for t in document.get("talks") or []]
    parts += [document.get("headline") or ""]
    return "\n".join(p for p in parts if p)


def check(
    document: Dict[str, Any],
    achievements: Iterable[Dict[str, Any]],
    exclusions: Optional[Iterable[Dict[str, Any]]] = None,
    *,
    allow_internal: bool = False,
    lead: int = LEAD_BULLETS,
    record: Optional[Iterable[str]] = None,
) -> List[Problem]:
    """Every check, in one call. Empty list means the document may be shown.

    Returns rather than raises: a caller wants all the problems at once — one
    per round trip through a model is a slow way to find four — and the route
    turns a non-empty list into a refusal.
    """
    sources = _achievements_by_id(achievements)
    problems: List[Problem] = []
    problems += check_provenance(document, sources)
    problems += check_exclusions(rendered_text(document), exclusions or [])
    problems += check_sensitivity(document, sources, allow_internal=allow_internal)
    problems += check_evidence(document, sources, lead=lead)
    problems += check_unsourced_numbers(document, sources, record)
    return problems
