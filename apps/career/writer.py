"""Turns something you wrote into something you might accept.

This is the one place in the section where a model produces prose that can end
up in the record, and the rule around it is the whole design:

    **The model may propose. Nothing enters the record until you accept it, and
    what you accept is stored exactly as written.**

So `propose` returns candidates and writes nothing. Accepting is a separate
call, made by a person, and it stores the string that was shown — not a
re-generation, not a "cleaned up" version. That distinction is what keeps
`verify.check_provenance` meaningful: the tailor still reads bullets out of the
database, and the database still only contains sentences a person approved.

Two constraints on what it may propose, both enforced after the fact rather
than only asked for:

  * **No new numbers.** A note that says "grew the team a lot" must not come
    back as "grew the team by 40%". Any figure in a candidate that is not in
    the source note is a fabrication, and `_keeps_the_facts` drops the
    candidate rather than the figure — a bullet with an invented number removed
    is still a bullet that was written by something willing to invent one.
  * **No new proper nouns.** The same reasoning: a model that adds "at
    Microsoft" to a note that never mentioned it has changed what is being
    claimed.

What it is *for* is the part a person is genuinely bad at about their own work:
turning "I was responsible for the partnership" into "reversed a competitive
standoff into the company's flagship alliance" — same fact, said as a result.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from core import llm as corellm

log = logging.getLogger("career.writer")

MAX_TOKENS = 900
MAX_CANDIDATES = 3

# Shared with verify, deliberately: a number is a number, and two definitions
# that drift would let one module approve what the other refuses.
from apps.career.verify import numbers_in  # noqa: E402

_PROPER = re.compile(r"\b([A-Z][a-zA-Z]{2,}(?:\.[a-zA-Z]+)?)\b")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")

# A handful of capitalized words that are not claims about a company, product
# or person even mid-sentence.
_COMMON = frozenset("English British American European".split())


class WriterError(RuntimeError):
    """No candidate could be produced or none survived checking."""


def _proper_nouns(text: str) -> set:
    """Capitalized words that are actually naming something.

    **The first word of every sentence is skipped**, because it is capitalized
    by grammar rather than by meaning. The first version of this did not do
    that and carried a growing list of exceptions instead — The, This, Owned,
    Led, Delivered, and so on — which rejected a candidate reading "One thing."
    for naming a company called One. A stopword list that has to keep growing
    is a rule that was wrong to begin with.

    The cost is a genuine blind spot: a candidate *opening* with an invented
    company name passes this check. That is the rarer shape — a model inserts
    "at Microsoft" into the middle of a sentence far more readily than it
    starts one with a company the note never mentioned — and the number check
    and the accept step both still stand behind it.
    """
    found = set()
    for sentence in _SENTENCE.split(text or ""):
        words = sentence.strip().split()
        for word in words[1:]:
            match = _PROPER.match(word)
            if match and match.group(1) not in _COMMON:
                found.add(match.group(1))
    return found


def _keeps_the_facts(candidate: str, source: str) -> Optional[str]:
    """Why a candidate must be dropped, or None if it may stand.

    Checked rather than merely requested. The prompt says not to invent
    figures; this is what makes that true of the output.
    """
    invented_numbers = set(numbers_in(candidate)) - set(numbers_in(source))
    if invented_numbers:
        return "introduces {}, which is not in what you wrote".format(
            ", ".join(sorted(invented_numbers)))

    invented_nouns = _proper_nouns(candidate) - _proper_nouns(source)
    if invented_nouns:
        return "introduces {}, which is not in what you wrote".format(
            ", ".join(sorted(invented_nouns)))
    return None


def build_prompt(note: str, role: Optional[Dict[str, Any]] = None,
                 count: int = MAX_CANDIDATES) -> str:
    where = ""
    if role:
        where = "\nThis is about their time as {} at {}.\n".format(
            role.get("presented_as") or role.get("title", ""), role.get("company", ""))
    return (
        "Rewrite the note below as {count} alternative résumé bullets.\n"
        "{where}\n"
        "NOTE (written by the candidate):\n{note}\n\n"
        "Rules, in order of importance:\n"
        "- Invent nothing. No figures, companies, products, or people that are "
        "not in the note. If the note has no number, the bullet has no number.\n"
        "- Say what changed, not what they were responsible for. "
        "\"Led the partnership\" is a remit; \"reversed a competitive standoff "
        "into the flagship alliance\" is a result. Same fact, better said.\n"
        "- One sentence each. No leading bullet character. Past tense for "
        "finished work, present for a current role.\n"
        "- Offer genuinely different framings, not three rewordings of one.\n\n"
        "Reply with ONLY a JSON array of strings, no prose and no markdown fence."
    ).format(count=count, where=where, note=note.strip()[:4000])


# Career prompts never go to a provider that trains on them — see the note in
# `tailor.py`. Both calls below carry the person's own words: one sends a note
# they wrote, the other a whole document they pasted.


def propose(
    note: str,
    role: Optional[Dict[str, Any]] = None,
    count: int = MAX_CANDIDATES,
    *,
    config: Optional[corellm.LLMConfig] = None,
    within_budget=None,
) -> Dict[str, Any]:
    """Candidate rewrites of `note`. Writes nothing anywhere.

    Returns the survivors and, separately, what was rejected and why. The
    rejections are shown rather than swallowed: a model that keeps inventing
    figures is worth knowing about, and silently dropping two of three
    candidates looks like a model that is merely unhelpful.
    """
    if not (note or "").strip():
        raise WriterError("there is nothing to rewrite")

    config = config or corellm.LLMConfig.from_env()
    try:
        provider, reply = corellm.call_personal(
            build_prompt(note, role, count), MAX_TOKENS, config,
            within_budget=within_budget, feature="career")
    except Exception as exc:                       # noqa: BLE001 - reported, not swallowed
        raise WriterError("Claude did not answer: {}".format(exc)) from exc

    candidates: List[str] = []
    rejected: List[Dict[str, str]] = []
    for item in reply:
        text = item if isinstance(item, str) else (item or {}).get("text") \
            if isinstance(item, dict) else None
        if not isinstance(text, str) or not text.strip():
            continue
        text = text.strip().lstrip("-•").strip()
        reason = _keeps_the_facts(text, note)
        if reason:
            log.info("writer (%s) rejected a candidate: %s", provider, reason)
            rejected.append({"text": text, "reason": reason})
            continue
        if text not in candidates:
            candidates.append(text)

    if not candidates:
        raise WriterError(
            "nothing usable came back{}".format(
                " — every candidate invented something" if rejected else ""))

    return {"provider": provider, "candidates": candidates[:count], "rejected": rejected}


# ── Extraction ───────────────────────────────────────────────────────────────


EXTRACT_TOKENS = 2000
MAX_FACTS = 12
# One fact as structured output. role_id is an integer or null, never an enum
# of the person's role ids (a schema is cached outside zero retention);
# `extract` checks it against the roles. Thinking stays on: this writes.
FACT_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"},
                   "role_id": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                   "quote": {"type": "string"}},
    "required": ["text", "role_id", "quote"],
    "additionalProperties": False,
}


def build_extract_prompt(source: str, roles: Optional[List[Dict[str, Any]]] = None,
                         limit: int = MAX_FACTS, attached: bool = False) -> str:
    """Pull résumé-worthy facts out of something already written.

    The material this is for — a performance review, a LinkedIn recommendation,
    an interview transcript, a conference abstract — is where the details live
    that nobody writes on a résumé, because you do not think of them as
    achievements. Somebody else already wrote them down about you.

    `attached`: the document is the PDF sent beside this prompt, so its text
    is not pasted in a second time.
    """
    where = ""
    if roles:
        where = "\nThe candidate's roles, for attributing each fact:\n" + "\n".join(
            "  [{}] {} — {} ({}–{})".format(
                r["id"], r.get("company", ""), r.get("presented_as") or r.get("title", ""),
                r.get("started_on", ""), r.get("ended_on") or "present")
            for r in roles) + "\n"

    return (
        "Below is a document about one person — a performance review, a "
        "recommendation, an interview transcript, or similar. Extract the "
        "concrete, résumé-worthy facts about what they did.\n"
        "{where}\n"
        "{document}\n\n"
        "Rules, in order of importance:\n"
        "- Extract only what the document says. Invent no figures, companies, "
        "products or people. If it does not give a number, do not supply one.\n"
        "- Rewrite each into the first person as a single résumé bullet, "
        "saying what changed rather than what they were responsible for.\n"
        "- Skip praise with no substance. \"A pleasure to work with\" is not a "
        "fact; \"rebuilt the onboarding flow and cut setup time\" is.\n"
        "- Skip anything already obvious from a job title.\n"
        "- At most {limit}.\n\n"
        "Reply with ONLY a JSON array of objects shaped "
        '{{"text": "<the bullet>", "role_id": <number or null>, '
        '"quote": "<the phrase in the document it came from, max 15 words>"}}.'
    ).format(where=where, limit=limit,
             document="DOCUMENT: the PDF attached above." if attached
             else "DOCUMENT:\n{}".format(source.strip()[:12000]))


def extract(
    source: str,
    roles: Optional[List[Dict[str, Any]]] = None,
    limit: int = MAX_FACTS,
    *,
    config: Optional[corellm.LLMConfig] = None,
    within_budget=None,
    pdf: Optional[bytes] = None,
) -> Dict[str, Any]:
    """Candidate facts from a document. Writes nothing.

    Same contract as `propose`: every candidate is checked against the source
    for invented figures and proper nouns, and each is accepted or discarded by
    a person one at a time. The `quote` is why — a fact you cannot find in the
    document is one you should not accept, and making it findable is cheaper
    than making you search.

    `pdf`: the uploaded file itself, sent to Claude as a document block so it
    reads the pages as laid out (tables, columns, headings), not only the
    text layer pypdf flattened. `source` is still that text layer, and every
    check below runs against it: a figure or a quote Claude read off the page
    that the text layer does not have is dropped, as it would be from a paste.
    """
    if not (source or "").strip():
        raise WriterError("there is nothing to read")

    config = config or corellm.LLMConfig.from_env()
    try:
        if pdf is not None:
            # A document block can't carry a JSON schema here (call_personal_blocks): its reply is read
            # by parse_json_array, and every check below still runs on the text layer.
            provider, reply = corellm.call_personal_blocks(
                [corellm.pdf_block(pdf, title="The document"),
                 {"type": "text", "text": build_extract_prompt(source, roles, limit, attached=True)}],
                EXTRACT_TOKENS, config, within_budget=within_budget, feature="career")
        else:
            provider, reply = corellm.call_personal(
                build_extract_prompt(source, roles, limit), EXTRACT_TOKENS, config,
                within_budget=within_budget, feature="career", schema=FACT_SCHEMA)
    except Exception as exc:                       # noqa: BLE001
        raise WriterError("Claude did not answer: {}".format(exc)) from exc

    known = {r["id"] for r in roles or []}
    facts: List[Dict[str, Any]] = []
    rejected: List[Dict[str, str]] = []

    for item in reply:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        # A pasted-PDF reply has no schema behind it, so a field can be a list or a number.
        text = text.strip().lstrip("-•").strip() if isinstance(text, str) else ""
        if not text:
            continue

        reason = _keeps_the_facts(text, source)
        if reason:
            rejected.append({"text": text, "reason": reason})
            continue

        quote = item.get("quote")
        quote = quote.strip() if isinstance(quote, str) else ""
        # A quote that is not in the document is the same failure as an
        # invented number, one layer up: it means the citation is decoration.
        # The fact is kept — it survived the fact checks — but the claim that
        # it came from a particular phrase is dropped rather than shown.
        if quote and normalize_space(quote) not in normalize_space(source):
            quote = ""

        role_id = item.get("role_id")
        try:
            role_id = int(role_id) if role_id is not None else None
        except (TypeError, ValueError):
            role_id = None
        if role_id not in known:
            role_id = None

        if not any(f["text"] == text for f in facts):
            facts.append({"text": text, "role_id": role_id, "quote": quote})

    if not facts:
        raise WriterError(
            "nothing usable came back{}".format(
                " — every candidate invented something" if rejected else ""))

    return {"provider": provider, "facts": facts[:limit], "rejected": rejected}


def normalize_space(text: str) -> str:
    """Lowercased, single-spaced. Enough to find a quote that survived being
    re-typed with different whitespace, and not so much that it finds one that
    was never there."""
    return " ".join((text or "").lower().split())
