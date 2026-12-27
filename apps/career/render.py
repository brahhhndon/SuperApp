"""A verified document, as HTML and as a PDF.

**WeasyPrint is imported inside the function that needs it, never at module
scope.** It binds to cairo, pango and gdk-pixbuf, which are in the container
image and are not on a Mac with three Python 3.9 virtualenvs. A module-level
import would make the whole career section unimportable locally, and the test
suite imports it constantly — so the failure would not be "PDFs are
unavailable", it would be "career does not exist".

`available()` is how a caller asks without triggering that: it answers once,
cheaply, and the route uses it to offer HTML rather than a 500.

The HTML is the source of truth for both outputs. A separate PDF template would
be two things to keep in step, and the one that drifts is always the one nobody
looks at.
"""

from __future__ import annotations

import html
import logging
import re
from typing import Any, Dict, List, Optional

from apps.career.verify import printed_order

log = logging.getLogger("career.render")

_weasyprint = None
_checked = False


def available() -> bool:
    """Whether a PDF can be produced in this process.

    Cached because the answer cannot change without a restart, and because the
    import is slow enough that asking per request would be noticeable.
    """
    global _weasyprint, _checked
    if not _checked:
        _checked = True
        try:
            import weasyprint            # noqa: PLC0415 - deliberately deferred

            _weasyprint = weasyprint
        except Exception as exc:         # noqa: BLE001 - an absent library is a state, not a fault
            log.info("PDF rendering unavailable (%s) — HTML still works", exc)
            _weasyprint = None
    return _weasyprint is not None


def reset() -> None:
    """Forget the cached answer. For tests."""
    global _weasyprint, _checked
    _weasyprint = None
    _checked = False


def _e(value: Any) -> str:
    """Escape for HTML.

    Everything rendered here came out of `career.db`, which is edited through
    this app's own forms — so this is not defending against an attacker. It is
    defending against an ampersand in a company name silently eating the rest
    of a line.
    """
    return html.escape(str(value or ""), quote=True)


def _month(value: str) -> str:
    """"2026-01" -> "Jan 2026".

    Not via `datetime.strptime`: this runs in a container set to New York, and
    parsing a partial ISO date has bitten this repo twice — once in `Today.jsx`
    and once in the career editor — by resolving to UTC midnight and landing in
    the previous month.
    """
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
             "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    parts = (value or "").split("-")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return value or ""
    index = int(parts[1]) - 1
    if not 0 <= index < 12:
        return value
    return "{} {}".format(names[index], parts[0])


# ── Layout ───────────────────────────────────────────────────────────────────
#
# Split into a base and three skins, rather than three stylesheets.
#
# The base holds the things that are not taste: the page size, the widow and
# orphan rules, the fact that a role must not be split across a page break and
# a heading must not end one. Those are the difference between a résumé and a
# résumé with a job title stranded at the foot of page one, and a new layout
# that forgets them would look fine on screen and wrong on paper — which is the
# only place it matters.
#
# A skin may change type, spacing, weight, rules and density. It may not change
# the HTML, because there is one document structure and a second one would be a
# second thing to keep correct. That is a real limit: a two-column layout is not
# reachable this way, and would need the generator to know about columns.

BASE = """
@page { size: Letter; margin: 0.55in 0.6in; }
* { box-sizing: border-box; }
body { margin: 0; }
h1 { margin: 0 0 2pt; }
.contact { margin: 0 0 10pt; }
.summary { margin: 0 0 2pt; }
.role { margin: 0 0 7pt; }
.role-line { display: flex; justify-content: space-between; align-items: baseline; gap: 10pt; }
.role-dates { white-space: nowrap; font-variant-numeric: tabular-nums; }
.role-company { margin: 0 0 3pt; }
ul { margin: 0; padding-left: 13pt; }
li { margin: 0 0 2.5pt; }
.talks li, .education li { margin: 0 0 2pt; }
/* Keep a role's heading with at least its first bullet. A title stranded at
   the foot of page one is the classic résumé-PDF failure. Here rather than in
   a skin, so a new layout cannot omit it. */
.role, li { page-break-inside: avoid; }
h2 { page-break-after: avoid; }
"""

CLASSIC = """
body {
  font-family: "Source Serif Pro", Georgia, "Times New Roman", serif;
  font-size: 10.2pt; line-height: 1.38; color: #14161a;
}
h1 { font-size: 20pt; letter-spacing: -0.2pt; font-weight: 700; }
.headline {
  font-family: "Helvetica Neue", Arial, sans-serif;
  font-size: 8pt; letter-spacing: 1.1pt; text-transform: uppercase;
  color: #5b6470; margin: 0 0 4pt;
}
.contact { font-size: 8.8pt; color: #444a54; }
.rule { border: 0; border-top: 1.2pt solid #14161a; margin: 0 0 10pt; }
h2 {
  font-family: "Helvetica Neue", Arial, sans-serif;
  font-size: 8.2pt; letter-spacing: 1.3pt; text-transform: uppercase;
  color: #14161a; margin: 12pt 0 5pt; padding-bottom: 2pt;
  border-bottom: 0.5pt solid #c8ccd4;
}
.summary { text-align: justify; }
.role-title { font-weight: 700; }
.role-dates {
  font-family: "Helvetica Neue", Arial, sans-serif;
  font-size: 8.5pt; color: #5b6470;
}
.role-company { font-size: 9.4pt; color: #444a54; }
.venue { color: #5b6470; }
"""

# For a twenty-year history that will not fit. Everything is smaller and
# closer, and the rules come off — at this density a horizontal line every
# twelve points is what makes a page look cramped rather than full.
COMPACT = """
@page { margin: 0.45in 0.5in; }
body {
  font-family: "Source Serif Pro", Georgia, "Times New Roman", serif;
  font-size: 9.4pt; line-height: 1.28; color: #1a1c20;
}
h1 { font-size: 16pt; font-weight: 700; letter-spacing: -0.2pt; }
.headline {
  font-family: "Helvetica Neue", Arial, sans-serif;
  font-size: 7.6pt; letter-spacing: 0.9pt; text-transform: uppercase;
  color: #5b6470; margin: 0 0 3pt;
}
.contact { font-size: 8.2pt; color: #4a505a; margin: 0 0 7pt; }
.rule { border: 0; border-top: 0.8pt solid #1a1c20; margin: 0 0 7pt; }
h2 {
  font-family: "Helvetica Neue", Arial, sans-serif;
  font-size: 7.8pt; letter-spacing: 1.2pt; text-transform: uppercase;
  color: #4a505a; margin: 8pt 0 3pt;
}
.role { margin: 0 0 5pt; }
.role-title { font-weight: 700; }
.role-dates { font-size: 8pt; color: #6a7280; }
.role-company { font-size: 9pt; color: #4a505a; margin: 0 0 2pt; }
li { margin: 0 0 1.5pt; }
ul { padding-left: 11pt; }
.venue { color: #6a7280; }
"""

# Sans throughout, no rules, and room to breathe. Reads as current rather than
# as a document; the trade is that it fits less on a page than either of the
# others, which is the point of having three.
MODERN = """
body {
  font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
  font-size: 10pt; line-height: 1.45; color: #1d1f24;
}
h1 { font-size: 23pt; font-weight: 600; letter-spacing: -0.5pt; }
.headline {
  font-size: 10pt; letter-spacing: 0; text-transform: none;
  color: #6a7280; margin: 0 0 6pt; font-weight: 400;
}
.contact { font-size: 8.8pt; color: #6a7280; margin: 0 0 14pt; }
.rule { display: none; }
h2 {
  font-size: 8pt; letter-spacing: 1.6pt; text-transform: uppercase;
  color: #9aa1ac; font-weight: 600; margin: 16pt 0 7pt;
}
.summary { color: #3a3f48; margin: 0 0 4pt; }
.role { margin: 0 0 11pt; }
.role-title { font-weight: 600; font-size: 10.6pt; }
.role-dates { font-size: 8.4pt; color: #9aa1ac; }
.role-company { font-size: 9.6pt; color: #6a7280; margin: 0 0 5pt; }
ul { padding-left: 12pt; }
li { margin: 0 0 4pt; }
.venue { color: #9aa1ac; }
"""

TEMPLATES = {
    "classic": ("Classic", "Serif, ruled headings, justified opening. The default.",
                CLASSIC),
    "compact": ("Compact", "Smaller and tighter, no rules. For a history that will not fit.",
                COMPACT),
    "modern": ("Modern", "Sans throughout, no rules, more air. Fits less on a page.",
               MODERN),
}

DEFAULT_TEMPLATE = "classic"

# Kept as a name so nothing that imported it breaks, and so the default layout
# is still one constant to point at.
STYLES = BASE + CLASSIC


def styles_for(template: str) -> str:
    """The stylesheet for a named layout, falling back rather than raising.

    A document stored under a template that has since been removed still has to
    render — it is a record of something that was sent, and refusing to draw it
    because a stylesheet was renamed would be losing the wrong thing.
    """
    _, _, skin = TEMPLATES.get(template or "", TEMPLATES[DEFAULT_TEMPLATE])
    return BASE + skin


def to_html(
    document: Dict[str, Any],
    profile: Dict[str, Any],
    *,
    headline: str = "",
    talks: Optional[List[Dict[str, Any]]] = None,
    template: str = DEFAULT_TEMPLATE,
) -> str:
    """One page of HTML, from an already-verified document.

    Takes the document rather than building one: rendering is not the place to
    decide what may be said. By the time anything reaches here, `verify.check`
    has passed and every bullet is a database read.
    """
    identity = profile.get("profile") or {}
    contact = " · ".join(
        _e(v) for v in [
            identity.get("location"), identity.get("email"),
            identity.get("phone"), identity.get("linkedin"),
        ] if v
    )

    # Grouping the bullets under their roles, newest first, is what makes it a
    # résumé rather than a list — but the order *within* each role is the order
    # the tailor chose. `printed_order` is shared with the check on what leads.
    by_achievement = {
        achievement["id"]: (role, achievement)
        for role in profile.get("roles") or []
        for achievement in role.get("achievements") or []
    }
    grouped: Dict[int, Dict[str, Any]] = {}
    for bullet in printed_order(document.get("bullets") or [], profile.get("roles") or []):
        found = by_achievement.get(bullet.get("achievement_id"))
        if not found:
            continue
        role, _ = found
        grouped.setdefault(role["id"], {"role": role, "bullets": []})
        grouped[role["id"]]["bullets"].append(bullet.get("text") or "")

    roles = list(grouped.values())

    out = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<title>{} — {}</title>".format(
            _e(identity.get("full_name")), _e(document.get("target") or "résumé")),
        "<style>{}</style></head><body>".format(styles_for(template)),
        "<h1>{}</h1>".format(_e(identity.get("full_name"))),
    ]
    if headline:
        out.append("<p class='headline'>{}</p>".format(_e(headline)))
    if contact:
        out.append("<p class='contact'>{}</p>".format(contact))
    out.append("<hr class='rule'>")

    if document.get("summary"):
        out.append("<p class='summary'>{}</p>".format(_e(document["summary"])))

    if roles:
        out.append("<h2>Experience</h2>")
        for group in roles:
            role = group["role"]
            ended = _month(role.get("ended_on", "")) or "Present"
            out.append("<div class='role'>")
            out.append(
                "<div class='role-line'><span class='role-title'>{}</span>"
                "<span class='role-dates'>{} – {}</span></div>".format(
                    _e(role.get("presented_as") or role.get("title")),
                    _e(_month(role.get("started_on", ""))), _e(ended)))
            out.append("<p class='role-company'>{}{}</p>".format(
                _e(role.get("company")),
                " · {}".format(_e(role.get("location"))) if role.get("location") else ""))
            out.append("<ul>")
            out += ["<li>{}</li>".format(_e(text)) for text in group["bullets"]]
            out.append("</ul></div>")

    if talks:
        out.append("<h2>Speaking &amp; writing</h2><ul class='talks'>")
        for talk in talks:
            venue = " — <span class='venue'>{}</span>".format(_e(talk.get("venue"))) \
                if talk.get("venue") else ""
            out.append("<li>{}{}{}</li>".format(
                _e(talk.get("title")), venue, talk_detail(talk)))
        out.append("</ul>")

    education = profile.get("education") or []
    if education:
        out.append("<h2>Education</h2><ul class='education'>")
        for row in education:
            out.append("<li>{}{}</li>".format(
                _e(row.get("credential")),
                " — <span class='venue'>{}</span>".format(_e(row.get("institution")))
                if row.get("institution") else ""))
        out.append("</ul>")

    out.append("</body></html>")
    return "\n".join(out)


def talk_detail(talk: Dict[str, Any]) -> str:
    """The parenthetical after a talk: when, how often, how far.

    A talk given fifteen times over three years across five regions is one line
    with three facts in it, and dropping any of them loses the thing that makes
    it worth listing. A one-off is just a year — the machinery has to be
    invisible when there is nothing to say.
    """
    start = (talk.get("happened_on") or "").strip()
    end = (talk.get("through") or "").strip()
    times = int(talk.get("times") or 1)
    regions = int(talk.get("regions") or 0)

    when = ""
    if start and end and end != start:
        when = "{}–{}".format(start, end)
    elif start:
        when = start

    counts = []
    if times > 1:
        counts.append("{}\u00d7".format(times))
    if regions > 1:
        counts.append("{} regions".format(regions))

    parts = [p for p in [when, ", ".join(counts)] if p]
    return " ({})".format(_e(", ".join(parts))) if parts else ""


_HEAD = re.compile(r"<head>.*?</head>", re.DOTALL)
_INLINE = re.compile(r"</?span\b[^>]*>")
_TAG = re.compile(r"<[^>]+>")


def printed_text(html_text: str) -> str:
    """The words on the page, a printed line to a line, from `to_html`'s own output.

    Read back from the HTML rather than listed field by field: a list of what
    prints is a second thing to keep in step with the renderer, and the
    never-emit check ran against one that had missed the talks, the job titles
    and the contact line. Text a stored line break splits is rejoined, as a
    browser would.
    """
    body = _INLINE.sub("", _HEAD.sub("", html_text))
    lines = (" ".join(html.unescape(part).split()) for part in _TAG.split(body))
    return "\n".join(line for line in lines if line)


class PdfUnavailable(RuntimeError):
    """WeasyPrint is not installed in this process."""


def to_pdf(html_text: str) -> bytes:
    """Render to PDF. Raises `PdfUnavailable` rather than ImportError, so a
    caller can offer the HTML instead of failing the request."""
    if not available():
        raise PdfUnavailable(
            "WeasyPrint is not installed here — it needs cairo, pango and "
            "gdk-pixbuf, which are in the container image but not in a local "
            "virtualenv. The HTML renders either way."
        )
    return _weasyprint.HTML(string=html_text).write_pdf()
