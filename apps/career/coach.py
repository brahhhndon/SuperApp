"""Finds what is missing from the record, and asks about it.

**The gaps are computed, not guessed.** Asking a model "what should I ask about
this career?" produces the questions a careers supplement produces — where do
you see yourself, what is your greatest weakness. Reading the record produces
"your current role has four bullets, none of them has an outcome, and it is the
first thing a reader looks at". Only one of those is worth answering, and it is
the one that needs no model at all.

So the model is not in this module. It earns its place one step later, turning
an answer you wrote into a bullet you might accept — see `propose` in the
routes. Everything here is a pure reading of the profile.

The distinction that does most of the work is **responsibility versus outcome**.

    Owns partner strategy and field enablement across the company's
    technology alliances.

is a job description: true, senior-sounding, and it tells a reader nothing that
would not also be true on your first day. Whereas

    Turned a rival vendor into a named top-3 partner, with an executive
    sponsor and joint selling, in two quarters.

is the same role with the outcome attached. Both belong in a record; only the
second is worth leading with. A bullet counts as having an outcome if it
carries a number *or* a verb of change — not merely a number, because
"coordinating more than 40 people" is a responsibility with a number in it, and
not merely a verb, because "led" is the most responsibility-shaped word there
is.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

# Bullets per year of tenure. Density rather than a count, because a count
# measures the wrong thing: two bullets is thorough for four months and almost
# nothing for two years. Measured on the real record, an absolute threshold
# flagged the four-month role — the best-documented one there is, per month —
# and said nothing about twenty months carrying a single line.
THIN_PER_YEAR = 1.5

# Below this a role is too short for density to mean anything: one bullet for
# three months is a rate of four a year, which says nothing about either.
DENSITY_NEEDS_MONTHS = 12

# A role with none at all is thin however long it lasted.
THIN_ROLE = 1

# Verbs that assert something changed. Deliberately narrower than "action
# verbs" as a résumé guide would list them: `led`, `managed` and `owned` are
# the words this check exists to catch, so they are not here.
#
# Inflected forms spelled out rather than stems, because stems matched nouns:
# the first version read "Responsible for the roadmap and *delivery* of
# releases" as an outcome, when "delivery" there is part of the remit. A stem
# list is shorter and quietly wrong; this is longer and says what it means.
_OUTCOME = re.compile(
    r"\b("
    r"increased|increasing|decreased|decreasing|reduced|reducing|"
    r"grew|grown|growing|doubled|tripled|quadrupled|halved|"
    r"launched|launching|shipped|shipping|delivered|delivering|"
    r"released|releasing|"
    r"won|winning|closed|closing|secured|securing|landed|landing|"
    r"reversed|reversing|transformed|transforming|turned|turning|"
    r"moved|moving|shifted|shifting|"
    r"saved|saving|cut|accelerated|accelerating|"
    r"established|establishing|founded|founding|created|creating|"
    r"introduced|introducing|built|building|architected|"
    r"retained|retaining|ranked|named|awarded|took|taking"
    r")\b", re.I)

_NUMBER = re.compile(r"\d")

# The shape of a sentence that describes a remit. Used only to explain *why* a
# bullet was flagged — the flag itself is the absence of an outcome, since a
# bullet with no outcome is worth asking about however it opens.
_REMIT = re.compile(
    r"^\s*(owns?|own|led|leads?|lead|manag\w*|responsib\w*|oversaw|oversees?|"
    r"direct(?:ed|s)?|acts? as|serves? as|set|sets|handl\w*|support\w*|"
    r"maintain\w*|coordinat\w*|chair\w*)\b", re.I)


def has_outcome(body: str) -> bool:
    """Whether a bullet says anything changed."""
    return bool(_NUMBER.search(body or "") or _OUTCOME.search(body or ""))


def is_remit(body: str) -> bool:
    return bool(_REMIT.match(body or ""))


# ── Coverage ─────────────────────────────────────────────────────────────────
#
# The checks above can only find holes in things that exist: a bullet with no
# outcome, a role with no metric. They are blind to a whole dimension never
# being recorded at all — you cannot detect the absence of something you have
# no representation for, and "what technologies did you use" is invisible to a
# reader of bullets that never mention any.
#
# So this is the other half: a list of what a deep record covers, and a
# detector for each. Measured against the real imported history, 32 of 72
# role/dimension pairs had nothing recorded — Pendo touched two of nine.
#
# The detectors are keyword-shaped and deliberately generous. A false positive
# costs a question that did not need asking; a false negative costs a dimension
# that stays invisible. Given which of those is worse, they err toward "this is
# covered, move on".

FACETS = [
    ("team", "team and reporting",
     r"\b(teams?|people|headcount|report(?:s|ed|ing)?|hired|hiring|direct|indirect|"
     r"staff|engineers?|analysts?|managers?|organi[sz]ation|colleagues?|"
     # Conversational forms. "there were nine of us" is how a person answers
     # the question; "a team of nine" is how the same fact reaches a bullet,
     # and a detector that only knows the second reads the first as silence.
     # Deliberately anchored on a count — bare "we" appears in almost every
     # sentence anyone writes about their own work and would suppress the
     # question everywhere.
     r"\d+\s+of\s+us|(?:two|three|four|five|six|seven|eight|nine|ten|\d+)\s+"
     r"(?:of\s+us|others|folks|persons?))\b",
     "How big was the team, and who reported to whom? Even \u201cno direct reports, "
     "but I was the only architect across forty accounts\u201d is worth having."),

    ("money", "money",
     r"(\$|revenue|budget|ARR|RARR|NARR|pipeline|quota|P&L|margin|cost|pricing|funding)",
     "What was the money? Revenue influenced, budget owned, pipeline, deal sizes, "
     "cost saved \u2014 any of them. A senior role with no figure attached reads junior."),

    ("reach", "customers and reach",
     r"\b(customers?|accounts?|users?|clients?|regions?|countries|markets?|offices?|"
     r"global|enterprise|F500|Fortune)\b",
     "Who was on the other side of the work \u2014 how many customers, which kinds, "
     "what geographies? Scale is the thing a reader cannot infer."),

    ("tech", "technology",
     r"\b(Salesforce|Apex|Visualforce|SQL|APIs?|CMDB|ITSM|ITAM|DEX|AI|platform|"
     r"integration|architecture|Flows?|Lightning|cloud|SaaS|infrastructure|data)\b",
     "What did you actually build on or with? Named systems, platforms and "
     "integrations are what a technical reader searches for first."),

    ("seniority", "who you dealt with",
     r"\b(executives?|C-level|board|CIO|CTO|CEO|CRO|VP|leadership|analysts?|"
     r"keynote|partners?|stakeholders?)\b",
     "Who did you deal with, and how senior? Briefing a board and briefing a "
     "project team are different jobs with the same verb."),

    ("before_after", "the state you found it in",
     # Including how it gets said out loud: "it started badly", "when I
     # arrived", "by the end". A before-and-after is the most common thing a
     # person narrates and the least likely to use the word "inherited".
     r"\b(from .{2,40}? to |reversed|perceived|inherited|previously|turnaround|"
     r"standoff|was seen|had been|rebuilt|re-?architected|legacy|"
     r"started (?:out |off )?|used to|at first|to begin with|by the end|"
     r"ended up|when I (?:arrived|joined|started|got there)|before I)\b",
     "What state was it in when you arrived, and what state did you leave it in? "
     "The gap between those two is the whole of what you did."),

    ("speed", "how long it took",
     # Any duration, however it is introduced. The first version wanted
     # literally "in six months" and read "took about six months" as no
     # duration at all — a pattern tuned on the polished form, applied to the
     # spoken one.
     r"\b((?:in|within|over|after|took|inside|under|about|roughly|around)\s+"
     r"(?:about\s+|roughly\s+|around\s+|a\s+|one\s+)?"
     r"(?:two|three|four|five|six|seven|eight|nine|ten|twelve|eighteen|\d+)?\s*"
     r"(?:months?|weeks?|years?|quarters?|days?)|"
     r"first year|year one|overnight|day one|from scratch)\b",
     "How long did it take? \u201cIn six months\u201d turns a result into a rate, and "
     "a rate is what tells a reader whether it was hard."),

    ("recognition", "recognition",
     r"\b(named|award(?:ed|s)?|recogni[sz]ed|finalist|promoted|promotion|top-?\d|"
     r"#1|first|only|selected|asked to)\b",
     "Was any of it recognized \u2014 a promotion, an award, being named to something, "
     "being the one asked? You are unlikely to volunteer this and it carries weight."),

    ("artifact", "what still exists",
     r"\b(launch(?:ed)?|shipped|published|built|SKU|product|paper|patent|deck|"
     r"playbook|framework|documentation|collateral|course)\b",
     "What still exists because of this work \u2014 a product, a document, a process, "
     "a piece of writing? Things that outlast you are the easiest to verify."),
]

# Compiled once. Nine patterns against every role on every read of the coach
# screen is not much, but recompiling them is pure waste.
_FACET_PATTERNS = {key: re.compile(pattern, re.I) for key, _label, pattern, _q in FACETS}

# How many dimensions to raise per role at once. Pendo has seven missing; asking
# about all seven would bury the one question about the current role that
# matters more than any of them.
FACETS_PER_ROLE = 2

# Slots kept for coverage questions in every batch, so the structural gaps
# cannot crowd them out. See next_questions.
FACET_SLOTS = 2


# What to ask next, once an answer is in hand.
#
# Same nine dimensions, different job. The coverage questions ask about a role;
# these ask about the paragraph you just wrote — and the difference matters,
# because "you did not say how long it took" is a question about *this story*
# and lands differently from "nothing in this role mentions duration".
#
# Grounded in the detectors rather than in a model. A follow-up generated from
# an answer produces the interviewer's stock second question ("and how did that
# make you feel"); one derived from what the answer does not contain produces
# the question a person who was listening would ask.
FOLLOW_UPS = {
    "team": "Who else was in this? You have not said whether anyone worked on "
            "it with you, or for you.",
    "money": "Is there a number on it — revenue, budget, pipeline, cost? "
             "Without one a reader has to take the scale on trust.",
    "reach": "How many, and who? Customers, accounts, teams, regions — the "
             "size of the thing it happened to.",
    "tech": "What was it built on or with? Naming the systems is what makes "
            "this findable by a technical reader.",
    "seniority": "Who was in the room? Briefing a board and briefing a project "
                 "team are different jobs.",
    "before_after": "What was it like before? The gap between the state you "
                    "found and the state you left is the whole of what you did.",
    "speed": "How long did it take? A result with a clock on it reads as a "
             "rate, and a rate is what says whether it was hard.",
    "recognition": "Did anyone notice — a promotion, an award, being asked to "
                   "do it again somewhere else?",
    "artifact": "What still exists because of it? A product, a document, a "
                "process someone still follows.",
}


def follow_ups(answer: str, role: Optional[Dict[str, Any]] = None,
               limit: int = 3) -> List[Dict[str, Any]]:
    """The questions a person who was listening would ask next.

    Derived from what the answer does not contain, and filtered by what the
    role already records — asking "who else was in this" about a job whose
    bullets already name a team of nine is the coach not paying attention,
    which is how a person learns to skip the whole section.
    """
    text = answer or ""
    known = coverage(role) if role else {}
    out: List[Dict[str, Any]] = []

    for key, _label, _pattern, _question in FACETS:
        # The compiled ones, not the strings in FACETS — the same trap as
        # anywhere a table holds source and a dict holds what was built from it.
        if _FACET_PATTERNS[key].search(text) or known.get(key):
            continue
        out.append({
            "facet": key,
            "body": FOLLOW_UPS[key],
            "role_id": (role or {}).get("id"),
        })
        if len(out) >= limit:
            break
    return out


def coverage(role: Dict[str, Any], notes: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, bool]:
    """Which dimensions this role's record touches at all.

    Notes count. Something captured but not yet shaped into a bullet is still
    recorded — asking about it again would be the coach failing to read its own
    inbox.
    """
    text = " ".join(
        [a.get("body", "") for a in role.get("achievements") or [] if not a.get("archived")]
        + [role.get("notes") or "", role.get("technologies") or "",
           role.get("reported_to") or "", role.get("scope") or ""]
        + [n.get("body", "") for n in notes or [] if n.get("role_id") == role.get("id")]
    )
    touched = {key: bool(pattern.search(text)) for key, pattern in _FACET_PATTERNS.items()}

    # Where a field exists, it settles the question rather than being searched
    # for words a detector happens to know. A team of nine recorded as the
    # number nine is not going to match a pattern looking for "engineers".
    if int(role.get("team_direct") or 0) or int(role.get("team_indirect") or 0):
        touched["team"] = True
    if (role.get("technologies") or "").strip():
        touched["tech"] = True
    if (role.get("reported_to") or "").strip():
        touched["seniority"] = True
    return touched


class Gap(dict):
    """One thing missing from the record.

    `severity` orders the list. It is not a judgment about the career — it is
    about how much a reader loses by the gap being there, which is why the same
    gap on a current role outranks it on one from 2012.
    """

    def __init__(self, code: str, severity: int, question: str, **extra: Any) -> None:
        super().__init__(code=code, severity=severity, question=question, **extra)
        # `code` says what kind of gap it is; `gap_key` identifies *this* gap
        # for deduplication. They differ for facets, where one code covers nine
        # dimensions — storing the code alone would make two missing dimensions
        # on one role collide on the questions table's unique index, and the
        # second would be dropped in silence.
        if code == "facet":
            self["gap_key"] = "facet:{}".format(extra["facet"])
        elif code == "talk_series":
            # One code, many talks — the same shape as facets and threads.
            self["gap_key"] = "talk_series:{}".format(extra.get("talk_id"))
        elif code == "talk_undated":
            # And again. As the bare code, one open question stood for every
            # undated talk, and dismissing it dismissed them all.
            self["gap_key"] = "talk_undated:{}".format(extra.get("talk_id"))
        elif code == "thread_unclaimed":
            # Same shape as a facet: one code, many values. Storing the bare
            # code would let the first unclaimed thread suppress every other.
            self["gap_key"] = "thread:{}".format(extra["thread"])
        else:
            self["gap_key"] = code


def _recency(role: Dict[str, Any], newest: str) -> int:
    """A crude bonus for roles a reader reaches first. Current role, then the
    most recent, then everything else."""
    if not role.get("ended_on"):
        return 30
    if role.get("started_on", "") >= newest:
        return 20
    return 0


def _this_month() -> str:
    import datetime
    return datetime.date.today().strftime("%Y-%m")


def find(profile: Dict[str, Any],
         notes: Optional[Iterable[Dict[str, Any]]] = None,
         today: str = "") -> List[Gap]:
    """Every gap in the record, most costly first.

    `today` is the month a still-current role is measured up to. It exists so
    the whole digest speaks as of one date: `review` honored its own `today`
    when describing the arc and not when measuring how long a role had run, so
    a review generated for September could report a role as thirty-one months
    long because that was true of the real calendar.
    """
    roles = [r for r in profile.get("roles") or [] if not r.get("archived")]
    newest = max((r.get("started_on", "") for r in roles), default="")
    gaps: List[Gap] = []

    for role in roles:
        where = "{} — {}".format(
            role.get("company", ""), role.get("presented_as") or role.get("title", ""))
        bump = _recency(role, newest)
        live = [a for a in role.get("achievements") or [] if not a.get("archived")]

        months = months_between(
            role.get("started_on", ""), role.get("ended_on") or today or _this_month())
        if len(live) < THIN_ROLE:
            gaps.append(Gap(
                "role_thin", 55 + bump,
                "There is nothing recorded for {} at all. What did you actually "
                "do there?".format(where),
                role_id=role["id"], where=where, detail={"bullets": len(live)}))
        elif months and months >= DENSITY_NEEDS_MONTHS and (
                len(live) / (months / 12.0)) < THIN_PER_YEAR:
            # Said in months rather than as a rate. "0.6 bullets per year" is a
            # statistic; "twenty months and one line" is a thing you look at
            # and immediately know is wrong.
            gaps.append(Gap(
                "under_documented", 56 + bump,
                "{} ran for {} months and has {} line{} in the record. Two years "
                "of work does not compress to that — what else happened?".format(
                    where, months, len(live), "" if len(live) == 1 else "s"),
                role_id=role["id"], where=where,
                detail={"bullets": len(live), "months": months}))

        if live and not any(has_outcome(a["body"]) for a in live):
            # The strongest signal in the whole module: a role that reads
            # entirely as a remit. It is also the most fixable.
            gaps.append(Gap(
                "role_no_outcome", 70 + bump,
                "Nothing in {} says what changed because you were there. "
                "What is the one result from this role you would want a reader "
                "to remember?".format(where),
                role_id=role["id"], where=where))
        elif live and not any(_NUMBER.search(a["body"]) for a in live):
            gaps.append(Gap(
                "role_no_metric", 45 + bump,
                "No bullet in {} carries a number. What is the size of the thing "
                "— team, budget, customers, revenue, time saved?".format(where),
                role_id=role["id"], where=where))

        for achievement in live:
            if has_outcome(achievement["body"]):
                continue
            opener = "It reads as a remit" if is_remit(achievement["body"]) else "It describes the work"
            gaps.append(Gap(
                "no_outcome", 40 + bump,
                "“{}” — {}, not a result. What happened because of it?".format(
                    achievement["body"][:110], opener.lower()),
                role_id=role["id"], achievement_id=achievement["id"], where=where))

        for achievement in live:
            if not achievement.get("targets"):
                gaps.append(Gap(
                    "untagged", 25 + bump,
                    "“{}” is tagged to no target, so the tailor will never "
                    "surface it for any kind of role. Which lanes does it belong to?".format(
                        achievement["body"][:90]),
                    role_id=role["id"], achievement_id=achievement["id"], where=where))

        if achievement_count_unverified(live):
            for achievement in live:
                if achievement.get("confidence", "documented") == "documented":
                    continue
                gaps.append(Gap(
                    "unverified", 30 + bump,
                    "“{}” is marked {}. Is there a record you could point at — "
                    "a deck, a review, a dashboard? Documented claims are allowed "
                    "to lead a résumé; this one is not.".format(
                        achievement["body"][:90], achievement.get("confidence")),
                    role_id=role["id"], achievement_id=achievement["id"], where=where))

        # Dimensions this role has never touched. Capped per role: Pendo has
        # seven missing, and asking about all seven would bury the one question
        # about the current role that matters more than any of them.
        touched = coverage(role, notes)
        asked_here = 0
        for key, label, _pattern, question in FACETS:
            if touched.get(key) or asked_here >= FACETS_PER_ROLE:
                continue
            asked_here += 1
            gaps.append(Gap(
                "facet", 35 + bump,
                "{} \u2014 nothing recorded about {}. {}".format(where, label, question),
                role_id=role["id"], facet=key, where=where))

    # ── The arc: questions no single role can raise ──────────────────────────
    #
    # Everything above reads one role or one bullet. These come from the shape
    # of the whole thing, which is the part a person is worst at seeing about
    # themselves because they lived it one job at a time.
    shape = arc(profile)

    for stint in shape["short"]:
        gaps.append(Gap(
            "short_tenure", 60,
            "{} lasted {} months. Somebody will ask, and the answer is much "
            "better prepared than assembled in the room. What happened?".format(
                stint["where"], stint["months"]),
            role_id=stint["role_id"], where=stint["where"]))

    for hole in shape["gaps"]:
        if hole["kind"] == "gap":
            gaps.append(Gap(
                "history_gap", 58,
                "There are {} months between {} and {}. Whatever it was — a "
                "sabbatical, a search, something you did not put down — it is "
                "better on the record than left to be guessed at.".format(
                    hole["months"], hole["after"], hole["before"]),
                where="{} → {}".format(hole["after"], hole["before"])))
        else:
            gaps.append(Gap(
                "history_overlap", 40,
                "{} and {} overlap by {} months. If that is right it is worth a "
                "word; if it is a typo it will read as one.".format(
                    hole["after"], hole["before"], hole["months"]),
                where="{} / {}".format(hole["after"], hole["before"])))

    # A thread running through three or more roles that neither opening
    # mentions. This is the one observation in the whole module that is about
    # the story rather than the record: six years of one thing, invisible in
    # the paragraph a reader reads first.
    openings = " ".join((s.get("body") or "") for s in profile.get("summaries") or [])
    for thread in shape["threads"]:
        # Three roles or more, and a subject rather than a category. "IT"
        # spans four roles and is not a through-line anybody would write about
        # — it is the industry.
        #
        # Named rather than measured: the first rule here was a minimum length,
        # which drops "IT" and drops "AI", "PM" and "GTM" with it. Length was
        # never what made "IT" generic.
        if thread["roles"] < 3 or thread["term"] in _GENERIC_THREADS:
            continue
        # Word boundaries, not a substring. `"IT" in "with"` is true, and
        # matching that way silently suppresses exactly the short, meaningful
        # acronyms — AI, PM, GTM — that a summary is most likely to omit.
        if re.search(r"\b{}\b".format(re.escape(thread["term"])), openings, re.I):
            continue
        gaps.append(Gap(
            "thread_unclaimed", 52,
            "{} runs through {} of your roles, {}–{}, and neither of your "
            "openings mentions it. Is that a through-line you want a reader to "
            "see, or one you have deliberately moved on from?".format(
                thread["term"], thread["roles"], thread["from"], thread["to"]),
            thread=thread["term"], where=thread["term"]))

    have_summary = {s.get("target_key") for s in profile.get("summaries") or []}
    for target in profile.get("targets") or []:
        if not target.get("active", 1) or target["key"] in have_summary:
            continue
        gaps.append(Gap(
            "target_no_summary", 50,
            "There is no opening written for {}. A résumé pitched at it falls "
            "back to the default, which is written for someone else. In two "
            "sentences, what should that reader take away?".format(target["label"]),
            target_key=target["key"], where=target["label"]))

    for talk in profile.get("talks") or []:
        if talk.get("archived"):
            continue
        # A series recorded as a single appearance. The count is the entire
        # reason a roadshow is worth listing — "spoke at the World Tour" and
        # "spoke at the World Tour fifteen times across five regions" are
        # different claims, and only one of them is impressive.
        if (_SERIES_TITLE.search(talk.get("title", "") or "")
                and int(talk.get("times") or 1) <= 1):
            gaps.append(Gap(
                "talk_series", 35,
                "“{}” reads like something that happens more than once. How many "
                "times have you done it, and over what span? A count is the "
                "reason a roadshow is worth listing at all.".format(
                    talk.get("title", "")),
                talk_id=talk.get("id"), where=talk.get("venue") or talk.get("title", "")))
        if talk.get("happened_on"):
            continue
        gaps.append(Gap(
            "talk_undated", 15,
            "“{}” has no date, so a résumé lists it without saying when. When "
            "was it?".format(talk.get("title", "")),
            talk_id=talk.get("id"), where=talk.get("venue") or talk.get("title", "")))

    gaps.sort(key=lambda g: (-g["severity"], g.get("where") or ""))
    return gaps


def achievement_count_unverified(achievements: Iterable[Dict[str, Any]]) -> int:
    return sum(1 for a in achievements if a.get("confidence", "documented") != "documented")


# ── The arc ──────────────────────────────────────────────────────────────────
#
# Everything above reads one role or one bullet. A career has a shape that
# neither can see: what got bigger, what you kept choosing, what a reader is
# supposed to conclude from the order of it. That is the part a person is worst
# at describing about themselves, because they lived it one job at a time.
#
# All of it is arithmetic over dates and text. None of it needs a model, and a
# model would be worse at it — asked to summarize a career it produces the
# blurb on the back of a book, where counting says "Salesforce runs through
# three roles over six years and none of your openings mention it".

# Under a year reads as a stint rather than a job, and an interviewer will ask.
# The number is not a judgment — it is the point at which a reader starts
# composing a question you should have an answer ready for.
SHORT_TENURE_MONTHS = 12

# A break this long between two roles is a thing to have a sentence about.
# Anything shorter is a notice period.
EXPLAINABLE_GAP_MONTHS = 3

# Words that start a sentence, or are grammar rather than subject matter. The
# first version of the thread finder reported "Led" and "Administrated" as
# career-spanning themes, which is the same mistake writer.py made about proper
# nouns: a capital letter at the start of a sentence means nothing.
_NOT_A_THEME = frozenset("""
The This That These Those And But For Nor Yet With From Into Over Under After
Before During Since Until Because Although However Owned Owns Led Leads Managed
Manages Built Building Delivered Grew Launched Reduced Increased Created
Established Reversed Turned Moved Secured Won Took Ran Set Drove Acted Chaired
Directed Coordinated Retained Named Ranked Awarded Shipped Released Introduced
Saved Cut Accelerated Doubled Wrote Spoke Presented Advised Partnered Designed
Architected Rebuilt Scaled Consolidated Migrated Automated Administrated
Responsible Primary Global Senior Director Manager Every Each Both All Two
Three Four Five Six Seven Eight Nine Ten
""".split())

# Words that name an industry rather than a thread through a career.
_GENERIC_THREADS = frozenset(
    "IT Tech Technology Business Enterprise Digital Solutions Services".split())

# Titles that describe a series rather than an occasion. A "World Tour"
# recorded once is almost certainly recorded wrong — and the count is the
# whole reason it is worth listing.
_SERIES_TITLE = re.compile(
    r"\b(world tour|series|summit|roadshow|tour|annual|quarterly|user group|"
    r"chapter|regional|road show)\b", re.I)

_SINGLE = re.compile(r"^([A-Z][A-Za-z0-9.]{1,}|[A-Z]{2,6})$")


def months_between(start: str, end: str) -> Optional[int]:
    """Whole months between two YYYY-MM strings. None if either is unusable."""
    try:
        (sy, sm) = (int(x) for x in (start or "").split("-"))
        (ey, em) = (int(x) for x in (end or "").split("-"))
    except (ValueError, TypeError):
        return None
    return (ey - sy) * 12 + (em - sm)


def _terms(text: str) -> set:
    """Subject matter mentioned in a piece of prose.

    Sentence-initial words are skipped, for the reason writer.py learned about
    proper nouns: a capital letter at the start of a sentence is grammar, not
    meaning. Without it the strongest "theme" in a career is the word "Led".
    """
    found = set()
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        words = sentence.strip().split()
        if len(words) < 2:
            continue
        # Scanned over the sentence with its first word removed, rather than
        # word by word. Matching each word alone made the two-word half of the
        # pattern dead code, so "Service Cloud" came back as "Service" and
        # "Cloud" — two themes where there is one product.
        tail = " ".join(words[1:])
        # Both singles and adjacent pairs, because neither alone is right.
        # Pairs only: "Salesforce ITSM integration" becomes the term
        # "Salesforce ITSM", which is two things standing next to each other
        # rather than one product, and "Salesforce" then vanishes from a career
        # it runs through. Singles only: "Service Cloud" becomes "Service" and
        # "Cloud", two themes where there is one. So both are collected and
        # `_drop_fragments` decides afterwards, when it can see how often each
        # actually occurs.
        parts = [w.strip(",;:()") for w in tail.split()]
        for i, word in enumerate(parts):
            single = _SINGLE.match(word)
            if not single or single.group(1) in _NOT_A_THEME:
                continue
            found.add(single.group(1))
            if i + 1 < len(parts):
                nxt = _SINGLE.match(parts[i + 1])
                if nxt and nxt.group(1) not in _NOT_A_THEME:
                    found.add("{} {}".format(single.group(1), nxt.group(1)))
    return found


def _drop_fragments(threads: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove single words that are already part of a longer thread.

    "Service Cloud" makes "Service" and "Cloud" noise rather than findings, and
    a list where the same product appears three ways reads as a bug in the
    tool rather than as a theme in the career.
    """
    by_term = {t["term"]: t for t in threads}
    drop = set()
    for term, thread in by_term.items():
        if " " not in term:
            continue
        for word in term.split():
            single = by_term.get(word)
            # Only when the word never appears apart from the pair. "Service"
            # occurs exactly where "Service Cloud" does, so it is a fragment.
            # "Salesforce" spans three roles while "Salesforce ITSM" spans one,
            # so it is a subject in its own right and the pair is the accident.
            if single and single["roles"] <= thread["roles"]:
                drop.add(word)
            elif single:
                drop.add(term)
    return [t for t in threads if t["term"] not in drop]


def arc(profile: Dict[str, Any], today: str = "") -> Dict[str, Any]:
    """The shape of the whole record: trajectory, tenure, continuity, threads."""
    roles = sorted(
        (r for r in profile.get("roles") or [] if not r.get("archived")),
        key=lambda r: r.get("started_on", ""))
    if not roles:
        return {"roles": [], "short": [], "gaps": [], "threads": [], "span": None}

    now = today or "{:04d}-{:02d}".format(*__import__("datetime").date.today().timetuple()[:2])

    tenures, short = [], []
    for role in roles:
        length = months_between(role.get("started_on", ""), role.get("ended_on") or now)
        # A role that has not started yet is a real state — an accepted offer —
        # and it was rendering as "-40 mo" of tenure. Zero is the honest
        # reading: no time served. It also keeps it out of the density check,
        # which needs a year before a rate means anything.
        if length is not None and length < 0:
            length = 0
        where = "{} — {}".format(
            role.get("company", ""), role.get("presented_as") or role.get("title", ""))
        tenures.append({"role_id": role["id"], "where": where, "months": length,
                        "current": not role.get("ended_on")})
        # A current role being short is not a question anybody asks, so it is
        # counted and not flagged. "You have only been there eight months" is
        # an observation about the calendar.
        if length is not None and length < SHORT_TENURE_MONTHS and role.get("ended_on"):
            short.append({"role_id": role["id"], "where": where, "months": length})

    gaps = []
    for earlier, later in zip(roles, roles[1:]):
        if not earlier.get("ended_on"):
            continue
        between = months_between(earlier["ended_on"], later.get("started_on", ""))
        if between is None:
            continue
        if between >= EXPLAINABLE_GAP_MONTHS:
            gaps.append({"after": earlier.get("company"), "before": later.get("company"),
                         "months": between, "kind": "gap"})
        elif between < 0:
            gaps.append({"after": earlier.get("company"), "before": later.get("company"),
                         "months": -between, "kind": "overlap"})

    # Threads: subject matter that recurs across roles. A company's own name is
    # excluded — three roles at one company would otherwise make the employer
    # the strongest theme in the career, which is true and useless.
    companies = {w for r in roles for w in (r.get("company") or "").split()}
    seen: Dict[str, Dict[str, Any]] = {}
    for role in roles:
        text = " ".join(
            [a.get("body", "") for a in role.get("achievements") or [] if not a.get("archived")])
        listed = {t.strip() for t in (role.get("technologies") or "").split(",") if t.strip()}
        for term in _terms(text) | listed:
            if term in companies:
                continue
            entry = seen.setdefault(term, {"term": term, "roles": [], "years": []})
            if role["id"] not in entry["roles"]:
                entry["roles"].append(role["id"])
                entry["years"].append((role.get("started_on") or "")[:4])

    threads = sorted(
        ({"term": e["term"], "roles": len(e["roles"]),
          "from": min(e["years"]), "to": max(e["years"])}
         for e in seen.values() if len(e["roles"]) >= 2),
        key=lambda t: (-t["roles"], t["from"]))
    threads = _drop_fragments(threads)

    return {
        "roles": tenures,
        "short": short,
        "gaps": gaps,
        "threads": threads[:12],
        "span": {"from": roles[0].get("started_on", "")[:4],
                 "to": (roles[-1].get("ended_on") or now)[:4]},
    }


def _is_thin(role: Dict[str, Any], live: List[Dict[str, Any]]) -> bool:
    """Under-documented for the time served, or empty."""
    if len(live) < THIN_ROLE:
        return True
    months = months_between(role.get("started_on", ""), role.get("ended_on") or _this_month())
    if not months or months < DENSITY_NEEDS_MONTHS:
        return False
    return (len(live) / (months / 12.0)) < THIN_PER_YEAR


def summarize(profile: Dict[str, Any]) -> Dict[str, Any]:
    """A short reading of the record, for the top of the coach screen.

    Counts rather than a grade. "Four of your twenty-five bullets have no
    outcome" is actionable; "your résumé scores 72" is not.
    """
    roles = [r for r in profile.get("roles") or [] if not r.get("archived")]
    live = [a for r in roles for a in r.get("achievements") or [] if not a.get("archived")]
    return {
        "roles": len(roles),
        "bullets": len(live),
        "with_outcome": sum(1 for a in live if has_outcome(a["body"])),
        "without_outcome": sum(1 for a in live if not has_outcome(a["body"])),
        "unverified": achievement_count_unverified(live),
        "untagged": sum(1 for a in live if not a.get("targets")),
        "thin_roles": sum(
            1 for r in roles
            if _is_thin(r, [a for a in r.get("achievements") or [] if not a.get("archived")])),
    }


def next_questions(profile: Dict[str, Any], asked: Optional[Iterable[Dict[str, Any]]] = None,
                   limit: int = 5, notes: Optional[Iterable[Dict[str, Any]]] = None,
                   today: str = "") -> List[Gap]:
    """The gaps worth raising now, skipping anything already open or dismissed.

    Capped, because a coach that opens with thirty questions gets closed. The
    list regenerates as the record changes, so answering one surfaces the next.
    """
    # A facet question is identified by its facet, not by an achievement — two
    # different dimensions missing from one role are two different questions,
    # and keying them the same way would let the first suppress the second.
    seen = {
        (q.get("gap"), q.get("role_id"), q.get("achievement_id"), q.get("target_key"))
        for q in asked or []
        if q.get("status") in ("open", "dismissed")
    }
    fresh = []
    for gap in find(profile, notes, today=today):
        key = (gap["gap_key"], gap.get("role_id"),
               gap.get("achievement_id"), gap.get("target_key"))
        if key not in seen:
            fresh.append(gap)

    # The two kinds of gap answer different questions — "make what is there
    # better" and "add what is not there at all" — and severity alone lets the
    # first starve the second. Measured on the real record: 26 structural gaps
    # against a cap of five, so the coverage questions would never once have
    # been asked, and those are the ones that find what was never written down.
    #
    # So a couple of slots are reserved rather than competed for.
    structural = [g for g in fresh if g["code"] != "facet"]
    facets = [g for g in fresh if g["code"] == "facet"]
    # Not reserved at all when the batch is too small to hold both: at
    # `limit=1` a reservation of two leaves zero slots for everything else, and
    # a rule that inverts itself at the edges is worse than no rule. Below the
    # threshold this is plain severity order.
    reserved = 0 if limit <= FACET_SLOTS else min(FACET_SLOTS, len(facets))

    out = structural[: limit - reserved] + facets[:reserved]
    out.sort(key=lambda g: -g["severity"])
    return out[:limit]


# ── The periodic review ──────────────────────────────────────────────────────
#
# Everything else here is pull: it is true the moment you open the screen and
# invisible the rest of the time. A career record does not decay because the
# analysis is wrong, it decays because things happen and nobody writes them
# down — and the moment to record a keynote is the week you gave it, not the
# evening you decide to look for a job.
#
# So once a month it says what is worth ten minutes. Deliberately three things
# and not thirty: a digest that lists everything is one nobody opens twice.

REVIEW_ITEMS = 3

# How many questions stand open at once. A pool, not a batch: the screen tops
# it back up to this rather than adding this many on every visit.
OPEN_QUESTIONS = 5

# A dated figure this old is being asserted on trust. Matches the six months
# the editor already warns at, so the two cannot disagree.
STALE_MONTHS = 6


def review(profile: Dict[str, Any], notes: Optional[Iterable[Dict[str, Any]]] = None,
           today: str = "", asked: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """What is worth ten minutes, and why now.

    Returns the same gaps the screen shows — including honoring what has
    already been asked or set aside — plus the things only visible over time:
    a figure going stale, notes captured and never shaped.
    """
    notes = list(notes or [])
    reading = summarize(profile)
    now = today or _this_month()

    stale = []
    for role in profile.get("roles") or []:
        if role.get("archived"):
            continue
        for achievement in role.get("achievements") or []:
            as_of = (achievement.get("as_of") or "")[:7]
            if not as_of:
                continue
            age = months_between(as_of, now)
            if age is not None and age >= STALE_MONTHS:
                stale.append({"achievement_id": achievement["id"], "months": age,
                              "body": achievement["body"][:90],
                              "company": role.get("company", "")})

    unshaped = [n for n in notes if not (n.get("promoted_to") or "")]

    return {
        "reading": reading,
        # `asked` matters more here than anywhere. The screen honors a
        # dismissal and the digest did not, so the monthly notification would
        # push a question you had explicitly declined — into the one channel
        # you cannot skim past. That is how a person mutes a notification, and
        # then does not see the backup failure behind it.
        "top": next_questions(profile, asked=asked, notes=notes, limit=REVIEW_ITEMS,
                              today=now),
        "stale": stale,
        "unshaped": len(unshaped),
        "shape": arc(profile, today=now),
    }


def review_message(digest: Dict[str, Any]) -> str:
    """The digest as something worth reading on a phone.

    Written as sentences rather than counts. "11 remit-only" means nothing on a
    lock screen; "eleven of your claims say what you were responsible for
    rather than what changed" is a thing you either act on or dismiss, and
    either is a better outcome than squinting at it.
    """
    reading = digest["reading"]
    lines = []

    if digest["unshaped"]:
        lines.append("{} note{} captured and not yet shaped into anything.".format(
            digest["unshaped"], "" if digest["unshaped"] == 1 else "s"))
    if reading["without_outcome"]:
        lines.append("{} of {} claims say what you were responsible for rather "
                     "than what changed.".format(
                         reading["without_outcome"], reading["bullets"]))
    if digest["stale"]:
        oldest = max(digest["stale"], key=lambda s: s["months"])
        lines.append("A figure from {} is {} months old and still being asserted.".format(
            oldest["company"] or "your record", oldest["months"]))

    for gap in digest["top"]:
        lines.append("· " + gap["question"])

    return "\n\n".join(lines) if lines else (
        "Nothing outstanding. The record answers everything it can ask itself.")
