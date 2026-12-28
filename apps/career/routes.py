"""HTTP surface for the career section.

No `/api` prefix here. Each app applies its own when it runs standalone and
exposes `api_router` for `server/main.py` to mount under `/api/career` instead —
the same arrangement city uses.

**Every write funnels through `_writing`.** Three exception types mean three
different status codes, and getting that wrong is how a validation message
becomes a 500 that says nothing:

  * `repo.NotFound`         -> 404. The row is not there.
  * `ValueError`            -> 400. The request is wrong in a way we detected.
  * `sqlite3.IntegrityError`-> 400. The request is wrong in a way the *schema*
                               detected — an impossible month, an unknown
                               confidence level. Its message names the CHECK
                               that refused, which is more useful to a client
                               than anything this layer could invent, so it is
                               passed through rather than replaced.

That last one is deliberate: validation lives in the schema, once, and these
routes are careful not to re-implement it where the two could drift.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response

from core import budget as corebudget

from apps.career import coach, diff, files, render, repo, sources, tailor, verify, writer


def _within_budget(provider: str) -> bool:
    """Career's share of the one shared window.

    Passed at every model call rather than defaulted inside `tailor` and
    `writer`, so a caller that wants an unmetered call — a test, a script —
    still can, and forgetting it is visible here rather than buried.

    Career ran unmetered until this line: its calls did not count against the
    pot that dining, kitchen and city draw on, and no floor reserved anything
    for it. That is the double-spend `core/budget.py` exists to prevent,
    reintroduced by a feature added after it was written.
    """
    return corebudget.within_budget(provider, feature="career")

api_router = APIRouter()


@contextmanager
def _writing():
    try:
        yield
    except repo.NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except repo.MarkedSent as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except sqlite3.IntegrityError as exc:
        # "CHECK constraint failed: roles" is not beautiful, but it is true and
        # it names the rule. A generic "invalid input" would not.
        raise HTTPException(status_code=400, detail="the database refused it: {}".format(exc))


# ── read ─────────────────────────────────────────────────────────────────────


@api_router.get("/profile")
def get_profile() -> Dict[str, Any]:
    """Everything the editor renders, in one round trip.

    One request rather than six because the editor needs all of it before it
    can draw anything, and the whole payload is a few dozen rows.
    """
    return repo.profile()


@api_router.get("/stats")
def get_stats() -> Dict[str, int]:
    return repo.stats()


# ── identity and summaries ───────────────────────────────────────────────────


@api_router.put("/profile")
def put_profile(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return repo.save_profile(payload)


@api_router.put("/summaries")
def put_summary(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """`target_key` absent or null means the untargeted default.

    Distinguishing "not sent" from "sent as null" would need a sentinel, and
    there is no third meaning to express — so both mean the default.
    """
    target_key: Optional[str] = payload.get("target_key") or None
    with _writing():
        return repo.set_summary(target_key, payload.get("body") or "")


# ── roles ────────────────────────────────────────────────────────────────────


@api_router.post("/roles", status_code=201)
def post_role(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return {"id": repo.add_role(payload)}


@api_router.put("/roles/{role_id}")
def put_role(role_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return repo.edit_role(role_id, payload)


@api_router.delete("/roles/{role_id}")
def delete_role(role_id: int) -> Dict[str, bool]:
    with _writing():
        repo.drop_role(role_id)
    return {"deleted": True}


# ── achievements ─────────────────────────────────────────────────────────────


@api_router.post("/roles/{role_id}/achievements", status_code=201)
def post_achievement(role_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """The parent is a path segment, not a body field. An achievement without a
    role is not a thing this schema can hold, so it cannot be forgotten."""
    with _writing():
        return {"id": repo.add_achievement(role_id, payload)}


@api_router.put("/achievements/{achievement_id}")
def put_achievement(achievement_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return repo.edit_achievement(achievement_id, payload)


@api_router.delete("/achievements/{achievement_id}")
def delete_achievement(achievement_id: int) -> Dict[str, bool]:
    with _writing():
        repo.drop_achievement(achievement_id)
    return {"deleted": True}


@api_router.put("/achievements/{achievement_id}/targets")
def put_targets(achievement_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, int]:
    """Replace the whole set. The editor sends what it is showing, and a merge
    would make un-ticking a target impossible without a second verb."""
    targets = payload.get("targets")
    if not isinstance(targets, dict):
        raise HTTPException(status_code=400, detail="targets must be an object of key -> weight")
    with _writing():
        return repo.set_targets(achievement_id, targets)


# ── Ordering ─────────────────────────────────────────────────────────────────
#
# The whole list rather than "move this one up". A move is a new order, the
# editor already knows what that order is, and sending an instruction instead
# of a result means the server has to reconstruct a list the client is looking
# at — which goes wrong the moment the two disagree.


def _ids_from(payload: Dict[str, Any]) -> list:
    ids = payload.get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise HTTPException(status_code=400, detail="ids must be a list of numbers")
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=400, detail="the same row appears twice")
    return ids


@api_router.put("/roles/{role_id}/achievements/order")
def put_achievement_order(role_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, int]:
    with _writing():
        return {"reordered": repo.reorder_achievements(role_id, _ids_from(payload))}


@api_router.put("/talks/order")
def put_talk_order(payload: Dict[str, Any] = Body(default={})) -> Dict[str, int]:
    with _writing():
        return {"reordered": repo.reorder_talks(_ids_from(payload))}


# ── talks, education, exclusions ─────────────────────────────────────────────
#
# Same three verbs against three tables. Written out rather than generated from
# a table of (path, adder, editor, dropper): a loop would save thirty lines and
# cost the ability to read the route list and know what exists.


@api_router.post("/talks", status_code=201)
def post_talk(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return {"id": repo.add_talk(payload)}


@api_router.put("/talks/{talk_id}")
def put_talk(talk_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return repo.edit_talk(talk_id, payload)


@api_router.get("/talks/{talk_id}/transcript")
def get_talk_transcript(talk_id: int) -> Dict[str, Any]:
    """The text of one talk, fetched when somebody opens it.

    Not part of `/profile` on purpose. That payload is re-read after every edit
    anywhere in the app, and an hour of speaking is tens of thousands of
    characters — see `repo._talks_without_bodies`. The list carries
    `transcript_chars`; this carries the words.
    """
    with _writing():          # for the 404 on an id that is not there
        return {"id": talk_id, "transcript": repo.talk_transcript(talk_id)}


@api_router.delete("/talks/{talk_id}")
def delete_talk(talk_id: int) -> Dict[str, bool]:
    with _writing():
        repo.drop_talk(talk_id)
    return {"deleted": True}


@api_router.post("/education", status_code=201)
def post_education(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return {"id": repo.add_education(payload)}


@api_router.put("/education/{education_id}")
def put_education(education_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return repo.edit_education(education_id, payload)


@api_router.delete("/education/{education_id}")
def delete_education(education_id: int) -> Dict[str, bool]:
    with _writing():
        repo.drop_education(education_id)
    return {"deleted": True}


@api_router.post("/exclusions", status_code=201)
def post_exclusion(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """The never-emit list. Matched against rendered output as a literal,
    case-insensitive substring, after generation — so a phrase here is a rule,
    not a hint to a model."""
    with _writing():
        return {"id": repo.add_exclusion(payload)}


@api_router.put("/exclusions/{exclusion_id}")
def put_exclusion(exclusion_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return repo.edit_exclusion(exclusion_id, payload)


@api_router.delete("/exclusions/{exclusion_id}")
def delete_exclusion(exclusion_id: int) -> Dict[str, bool]:
    with _writing():
        repo.drop_exclusion(exclusion_id)
    return {"deleted": True}


# ── tailoring ────────────────────────────────────────────────────────────────
#
# Every route in this file is a plain `def`, not `async def`, and that matters
# most here. The model call (`corellm.call_personal`, Claude only: career is
# personal data) is synchronous and can take many seconds. Awaited directly
# inside a coroutine it would block the event loop for the whole app — which
# is exactly how NYC Today started returning 524s. A sync def is run in a
# threadpool by FastAPI, so the loop stays free.


def _checked(document: Dict[str, Any], profile: Dict[str, Any], *,
             allow_internal: bool, headline: str = "") -> list:
    """`verify.check` with everything it needs from the record. One call for
    the tailor and the save, so the two cannot come to different verdicts."""
    drawn = _drawn({"content": document, "role_title": headline}, profile)
    return verify.check(
        document,
        [a for r in profile["roles"] for a in r["achievements"]],
        profile.get("exclusions") or [],
        allow_internal=allow_internal,
        record=verify.record_facts(profile),
        years=verify.years_in_roles(profile),
        roles=profile["roles"],
        printed=render.printed_text(drawn),
    )


@api_router.post("/tailor")
def post_tailor(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Choose achievements for a job, assemble a document, and check it.

    Returns the document *and* its problems rather than refusing outright. A
    document that fails verification is the most informative thing this app
    can show — it names which claim drifted and how — and hiding it behind an
    error would leave the only useful detail in a log.
    """
    job_text = (payload.get("job_text") or "").strip()
    if len(job_text) < 40:
        raise HTTPException(
            status_code=400,
            detail="paste the job posting — there is nothing to tailor to yet")

    target_key = payload.get("target_key") or None
    allow_internal = bool(payload.get("allow_internal"))
    try:
        limit = max(1, min(int(payload.get("limit") or tailor.DEFAULT_BULLETS), 30))
    except (TypeError, ValueError):
        # A 400, not the 500 a bare int() raised (review 2026-11-20, #6).
        raise HTTPException(status_code=400, detail="limit must be a whole number of bullets")

    profile = repo.profile()
    if not profile.get("roles"):
        raise HTTPException(status_code=400, detail="there is no history to tailor")

    rows = tailor.candidates(profile, allow_internal=allow_internal)
    try:
        chosen = tailor.select(job_text, rows, target_key, limit,
                               within_budget=_within_budget)
    except tailor.NothingToTailor as exc:
        # Caught before the parent: nothing is wrong out there, there is
        # nothing in here. 503 would tell you to retry a thing retrying cannot
        # fix.
        raise HTTPException(status_code=400, detail=str(exc))
    except tailor.TailorError as exc:
        # 503, not 500: nothing is wrong with the request, a provider did not
        # answer. The distinction is what tells you whether to retry.
        raise HTTPException(status_code=503, detail=str(exc))

    document = tailor.assemble(profile, chosen["ids"], target_key)
    problems = _checked(document, profile, allow_internal=allow_internal)
    return {
        "document": document,
        "problems": problems,
        "provider": chosen["provider"],
        "dropped": chosen["dropped"],
        "considered": len(rows),
        "cut": chosen["cut"],
    }


@api_router.post("/tailor/cited")
def post_tailor_cited(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """The cited pass over a tailoring (tailor.cite): the chosen achievements
    said for this posting, each line with the sentence of the record it cites.
    Writes nothing; a saved document is still the record's own bullets."""
    job_text = (payload.get("job_text") or "").strip()
    if len(job_text) < 40:
        raise HTTPException(status_code=400, detail="paste the job posting — there is nothing to tailor to yet")
    raw = payload.get("ids") if isinstance(payload.get("ids"), list) else []
    ids = [i for i in raw if isinstance(i, int) and not isinstance(i, bool)][:30]
    rows = tailor.candidates(repo.profile(), allow_internal=bool(payload.get("allow_internal")))
    try:
        return tailor.cite(job_text, rows, ids, within_budget=_within_budget)
    except tailor.NothingToTailor as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except tailor.TailorError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


# ── documents ────────────────────────────────────────────────────────────────


@api_router.get("/documents")
def get_documents() -> Dict[str, Any]:
    return {"documents": repo.list_documents()}


@api_router.post("/documents", status_code=201)
def post_document(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Store a document as it was verified.

    Re-checked here rather than trusting the `problems` a client sends back:
    the client is this app's own editor today, but "verified" is the claim
    this whole section exists to make, and a claim worth making is worth not
    taking on trust from a request body.
    """
    document = payload.get("document")
    if not isinstance(document, dict) or not document.get("bullets"):
        raise HTTPException(status_code=400, detail="no document to save")

    profile = repo.profile()
    # The title is printed under the name, so it is checked as it will be stored.
    problems = _checked(document, profile, allow_internal=bool(payload.get("allow_internal")),
                        headline=(payload.get("role_title") or "")[:200])
    with _writing():
        document_id = repo.save_document(document, payload, problems)
    return {"id": document_id, "verified": not problems, "problems": problems}


@api_router.get("/documents/{document_id}")
def get_document(document_id: int) -> Dict[str, Any]:
    with _writing():
        return repo.read_document(document_id)


@api_router.put("/documents/{document_id}")
def put_document(document_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Correct what a stored document is filed under, or record that it went out.

    `DOCUMENT_FIELDS` is three columns wide — company, role title, `sent_at` —
    and deliberately does not include `content`, `problems` or `verified`. A
    stored document is what was verified and rendered at the time; editing its
    text after the fact would make the audit trail agree with whatever you last
    thought, which is the opposite of an audit trail. Generate a new one.
    """
    with _writing():
        return repo.edit_document(document_id, payload)


@api_router.delete("/documents/{document_id}")
def delete_document(document_id: int) -> Dict[str, bool]:
    """409 for one marked sent, whatever the screen asking still showed."""
    with _writing():
        repo.drop_document(document_id)
    return {"deleted": True}


# `/{document_id}/html` rather than `/{document_id}.html`: a typed path
# parameter swallows the whole segment, so the suffix form hands "1.pdf" to
# an int and answers 422 — a validation error about a document id, for a
# request whose id was fine.
def _drawn(stored: Dict[str, Any], profile: Dict[str, Any]) -> str:
    """A stored document as HTML, with everything the renderer takes.

    Both callers went through `render.to_html(content, profile)` and nothing
    else, so two of its parameters were dead: `talks` — the entire speaking
    section — and `headline`. The Talks tab has been collecting rows, and the
    order of that tab was described as reaching paper. It did not: no résumé
    this app has ever produced had a speaking section on it, because no caller
    ever passed one.

    The renderer's own test passed `talks=` directly, which is why the suite
    was green about it. A test that exercises a path no caller takes proves
    the function works and nothing about the app.
    """
    return render.to_html(
        stored["content"],
        profile,
        # The title you are pitching for, under your name. Already captured
        # when the document was generated.
        headline=stored.get("role_title") or "",
        talks=[t for t in (profile.get("talks") or []) if not t.get("archived")],
        template=stored.get("template") or render.DEFAULT_TEMPLATE,
    )


@api_router.get("/documents/{document_id}/html", response_class=HTMLResponse)
def get_document_html(document_id: int) -> HTMLResponse:
    with _writing():
        stored = repo.read_document(document_id)
    return HTMLResponse(_drawn(stored, repo.profile()))


@api_router.get("/documents/{document_id}/pdf")
def get_document_pdf(document_id: int) -> Response:
    """The same HTML, printed. 503 when the library is absent, so the message
    is about PDFs rather than about a C library nobody asked after."""
    with _writing():
        stored = repo.read_document(document_id)
    profile = repo.profile()
    html_text = _drawn(stored, profile)
    try:
        pdf = render.to_pdf(html_text)
    except render.PdfUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    name = "{}-{}.pdf".format(
        (profile.get("profile") or {}).get("full_name") or "resume",
        stored.get("company") or stored["id"])
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": _inline_filename(name)})


def _inline_filename(name: str) -> str:
    """`Content-Disposition` for a name the owner typed. Header values go out
    as Latin-1, so "McDonald’s" or "Acme — EMEA" was a 500 after the PDF had
    rendered, and a `"` cut the name short (review, Nov 15 2026): an ASCII
    fallback, and the real name as RFC 5987 UTF-8."""
    import re
    import unicodedata
    from urllib.parse import quote

    clean = re.sub(r'[\x00-\x1f\x7f"\\/]', "", name).strip()
    clean = re.sub(r"\s+", "-", clean) or "resume.pdf"
    ascii_name = unicodedata.normalize("NFKD", clean).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "-", ascii_name).strip("-") or "resume.pdf"
    return "inline; filename=\"{}\"; filename*=UTF-8''{}".format(ascii_name, quote(clean, safe=""))


@api_router.get("/achievements/{achievement_id}/documents")
def get_documents_citing(achievement_id: int) -> Dict[str, Any]:
    """Which already-generated documents asserted this claim.

    The question worth being able to answer: you correct a figure, and want to
    know which of the résumés you have already sent said the old number.
    """
    return {"documents": repo.documents_citing(achievement_id)}


@api_router.get("/templates")
def get_templates() -> Dict[str, Any]:
    """The layouts a document can be drawn in."""
    return {
        "default": render.DEFAULT_TEMPLATE,
        "templates": [
            {"key": key, "label": label, "blurb": blurb}
            for key, (label, blurb, _) in sorted(render.TEMPLATES.items())
        ],
    }


@api_router.get("/preview", response_class=HTMLResponse)
def get_preview(template: str = "", target: str = "") -> HTMLResponse:
    """Your whole record, drawn in one layout. Nothing is generated or stored.

    Judging a layout does not need the tailor, and going through it to see a
    design costs a model call and gives you six bullets — which is the one
    length at which every layout looks fine. This uses *everything*, so a
    layout is judged at the length that actually breaks it.

    It is deliberately not a résumé you would send: no selection has happened
    and nothing has been verified. It is a proof sheet.
    """
    profile = repo.profile()
    live = [
        a for role in profile["roles"] if not role.get("archived")
        for a in role.get("achievements") or []
        if not a.get("archived") and a.get("sensitivity") != "internal"
    ]
    summaries = {s.get("target_key") or "": s.get("body", "")
                 for s in profile.get("summaries") or []}
    document = {
        "kind": "resume",
        "target": target or None,
        "summary": summaries.get(target) or summaries.get("") or "",
        "bullets": [{"achievement_id": a["id"], "text": a["body"]} for a in live],
    }
    identity = profile.get("profile") or {}
    return HTMLResponse(render.to_html(
        document, profile,
        headline=identity.get("headline") or "",
        talks=[t for t in (profile.get("talks") or []) if not t.get("archived")],
        template=template or render.DEFAULT_TEMPLATE,
    ))


@api_router.get("/pdf-available")
def get_pdf_available() -> Dict[str, bool]:
    """So the editor can offer HTML instead of a download button that 503s."""
    return {"available": render.available()}


# ── the coach ────────────────────────────────────────────────────────────────


@api_router.get("/coach")
def get_coach() -> Dict[str, Any]:
    """A reading of the record, and the questions it raises.

    The gaps are recomputed on every call rather than cached: the record is the
    only state, and a question list that can disagree with it is a question list
    that eventually asks about something you fixed last week.
    """
    profile = repo.profile()
    asked = repo.list_questions()
    # Notes count as recorded. Something captured but not yet shaped into a
    # bullet still covers its dimension, and asking about it again would be the
    # coach failing to read its own inbox.
    notes = repo.list_notes(include_promoted=True)

    # Reconcile before topping up. A question is a persisted view of a gap and
    # the gap is the truth: fix a bullet and the question about it is answered
    # by the record, delete the bullet and it is about nothing. Neither used to
    # close anything, so the pool filled with questions about things already
    # dealt with — and each one held a slot that a live question could not.
    live = coach.find(profile, notes)
    repo.resolve_stale_questions(
        (g["gap_key"], g.get("role_id"), g.get("achievement_id"), g.get("target_key"))
        for g in live)

    # Top the pool up to the target rather than adding a batch each visit.
    # Adding is what turned five questions into twenty-five in five page
    # loads, and a backlog is not what "three things worth ten minutes" means.
    room = max(0, coach.OPEN_QUESTIONS - repo.open_question_count())
    fresh = coach.next_questions(profile, asked=asked, notes=notes, limit=room) if room else []
    digest = coach.review(profile, notes, asked=asked)
    return {
        "reading": digest["reading"],
        # Only visible over time, and the reason the monthly nudge exists: a
        # figure nobody has reconfirmed, and something captured and never
        # turned into anything. Neither is a gap in the record — both are the
        # record quietly going out of date.
        "stale": digest["stale"],
        "unshaped": digest["unshaped"],
        # The shape of the whole record — trajectory, tenure, continuity,
        # threads. Nothing else on this screen can see it, because everything
        # else reads one role at a time.
        "arc": digest["shape"],
        "coverage": [
            {
                "role_id": role["id"],
                "company": role["company"],
                "title": role.get("presented_as") or role.get("title"),
                "facets": coach.coverage(role, notes),
            }
            for role in profile.get("roles") or [] if not role.get("archived")
        ],
        "facets": [{"key": k, "label": l} for k, l, _p, _q in coach.FACETS],
        "questions": repo.record_questions(fresh, limit=coach.OPEN_QUESTIONS),
        "notes": repo.list_notes(),
    }


@api_router.post("/coach/questions/{question_id}/answer", status_code=201)
def post_answer(question_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Your answer, in your words, kept as a note.

    It becomes a note rather than an achievement because an answer is usually
    a paragraph and a bullet is a sentence. Shaping it is the next step and a
    separate decision.
    """
    body = (payload.get("body") or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="there is nothing in the answer")
    role_id = payload.get("role_id")
    with _writing():
        note_id = repo.add_note({
            "body": body,
            "role_id": role_id,
            "question_id": question_id,
        })
        repo.close_question(question_id, "answered")

    # What a person who was listening would ask next, derived from what the
    # answer does not contain. Returned with the save rather than waiting for
    # the next load: the moment to ask "how long did that take" is while the
    # answer is still in mind, not on a screen you come back to on Thursday.
    role = next((r for r in repo.profile()["roles"] if r["id"] == role_id), None)
    return {"note_id": note_id, "follow_ups": coach.follow_ups(body, role)}


@api_router.post("/coach/questions/{question_id}/dismiss")
def post_dismiss(question_id: int) -> Dict[str, Any]:
    with _writing():
        return repo.close_question(question_id, "dismissed")


# ── notes ────────────────────────────────────────────────────────────────────


@api_router.get("/notes")
def get_notes() -> Dict[str, Any]:
    return {"notes": repo.list_notes()}


@api_router.post("/notes", status_code=201)
def post_note(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _writing():
        return {"id": repo.add_note(payload)}


@api_router.delete("/notes/{note_id}")
def delete_note(note_id: int) -> Dict[str, bool]:
    with _writing():
        repo.drop_note(note_id)
    return {"deleted": True}


@api_router.post("/notes/{note_id}/propose")
def post_propose(note_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Candidate rewrites. Writes nothing.

    The only route in this section where a model produces prose that can reach
    the record — and it cannot reach it from here. Accepting is a separate call
    made by a person, and it stores the string that was shown.
    """
    notes = {n["id"]: n for n in repo.list_notes(include_promoted=True)}
    note = notes.get(note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="note {} does not exist".format(note_id))

    role_id = payload.get("role_id") or note.get("role_id")
    role = next((r for r in repo.profile()["roles"] if r["id"] == role_id), None)
    try:
        return writer.propose(note["body"], role, within_budget=_within_budget)
    except writer.WriterError as exc:
        # 503 rather than 500: nothing is wrong with the request.
        raise HTTPException(status_code=503, detail=str(exc))


@api_router.post("/notes/{note_id}/promote", status_code=201)
def post_promote(note_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Accept a sentence into the record, exactly as written.

    `body` is whatever the editor was showing — a candidate, or a candidate the
    user then edited, or their own words. Which of those it was is recorded as
    `origin`, not inferred.
    """
    body = (payload.get("body") or "").strip()
    role_id = payload.get("role_id")
    if not body:
        raise HTTPException(status_code=400, detail="there is nothing to accept")
    if not role_id:
        raise HTTPException(status_code=400, detail="which role does it belong to?")
    # A list or a word for role_id was int()'s TypeError or ValueError, a 500 (review Nov 20).
    try:
        role_id = int(role_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="role_id must be a number") from None

    origin = payload.get("origin") or "accepted"
    if origin not in ("typed", "answered", "accepted"):
        raise HTTPException(status_code=400, detail="unknown origin {!r}".format(origin))

    with _writing():
        achievement_id = repo.promote_note(note_id, role_id, body, origin, payload)
    return {"id": achievement_id}


@api_router.post("/sources/extract")
def post_extract(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Read a document and offer the facts in it. Writes nothing.

    The point of this route is the material a résumé never gets built from: a
    performance review, a recommendation, an interview transcript, a
    conference abstract. The details that make a record deep are usually in
    something somebody else already wrote about you, because you do not think
    of them as achievements.

    Each fact is accepted one at a time, through the same path as anything
    else, and carries the phrase it came from so it can be checked.
    """
    source = (payload.get("body") or "").strip()
    if len(source) < 120:
        raise HTTPException(
            status_code=400,
            detail="paste the whole thing — there is not enough here to read")

    roles = [r for r in repo.profile()["roles"] if not r.get("archived")]
    try:
        return writer.extract(source, roles, within_budget=_within_budget)
    except writer.WriterError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@api_router.post("/sources/extract-file")
async def post_extract_file(upload: UploadFile = File(...)) -> Dict[str, Any]:
    """`/sources/extract` for a PDF, sent to Claude as the PDF itself (a
    document block) beside its text layer. Writes nothing, keeps nothing.

    The same limits as `/files/read` (files.MAX_BYTES, read one byte past it
    and no further) and the same checks as a paste: they run on the text
    layer, so a scan with none is refused here rather than read unchecked.
    """
    try:
        data = await upload.read(files.MAX_BYTES + 1)
    finally:
        await upload.close()

    def run() -> Dict[str, Any]:
        if not data.startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="only a PDF is read this way — paste the text instead")
        try:
            read = files.read("document.pdf", data)
        except files.FileError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        text = read["text"]
        if len(text.strip()) < 120:
            raise HTTPException(status_code=400, detail=(
                "almost no text came out of that PDF, so nothing it says could be checked — "
                "if it is a scan, paste the text"))
        roles = [r for r in repo.profile()["roles"] if not r.get("archived")]
        try:
            # Past the page cap, the text layer alone: the checks run on it either way.
            whole = data if (read["pages"] or 0) <= files.MAX_PDF_PAGES else None
            found = writer.extract(text, roles, within_budget=_within_budget, pdf=whole)
            # What the file reader left out matters as much as what the model was not sent.
            return {**found, "cut": " ".join(filter(None, [read["note"], found["cut"]]))}
        except writer.WriterError as exc:
            raise HTTPException(status_code=503, detail=str(exc))

    return await run_in_threadpool(run)


@api_router.post("/sources/keep", status_code=201)
def post_keep(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Keep an extracted fact as a note, so it goes through the ordinary path.

    Deliberately not straight into `achievements`: a fact pulled out of a
    document by a model is exactly as provisional as one you typed, and the
    accept step is the same accept step.
    """
    body = (payload.get("body") or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="there is nothing to keep")
    with _writing():
        return {"id": repo.add_note({"body": body, "role_id": payload.get("role_id")}, words_from="document")}


@api_router.post("/sources/read")
def post_read(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """What is at a URL you were in. Fetches one page; writes nothing.

    Deliberately separate from `/sources/extract`. Reading a page costs a
    request; mining it for facts costs a model call, and doing both in one
    breath spends the second before anyone has looked at the first. The editor
    shows what came back and asks.
    """
    try:
        found = sources.read(payload.get("url") or "")
    except sources.InvalidUrl as exc:
        # 400 before 502: the subclass has to be caught first, and a link that
        # is not a link never reached anything to have failed.
        raise HTTPException(status_code=400, detail=str(exc))
    except sources.SourceError as exc:
        # 502: the request was fine and something out there was not.
        raise HTTPException(status_code=502, detail=str(exc))

    # Whether this is already filed, so the editor can say "you have this" and
    # not offer to add it twice.
    existing = [
        t for t in repo.profile().get("talks") or []
        if t.get("url") and t["url"].split("?")[0] == found["url"].split("?")[0]
    ]
    found["already_recorded"] = bool(existing)
    return found


@api_router.post("/coach/follow-up", status_code=201)
def post_follow_up(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Answer a follow-up. Another note, and possibly another question.

    Follow-ups are not rows in `questions`: they belong to one answer rather
    than to the record, and persisting them would mean carrying a queue of
    questions about a paragraph somebody has stopped thinking about.
    """
    body = (payload.get("body") or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="there is nothing in the answer")
    role_id = payload.get("role_id")
    with _writing():
        note_id = repo.add_note({"body": body, "role_id": role_id})

    role = next((r for r in repo.profile()["roles"] if r["id"] == role_id), None)
    return {"note_id": note_id, "follow_ups": coach.follow_ups(body, role)}


@api_router.get("/review")
def get_review() -> Dict[str, Any]:
    """The monthly digest, on demand.

    The same thing the scheduled job sends, readable without waiting for the
    first of the month — and the only way to know what it will say before it
    says it.
    """
    digest = coach.review(
        repo.profile(), repo.list_notes(include_promoted=True),
        asked=repo.list_questions())
    return {**digest, "message": coach.review_message(digest)}


# ── comparing an old document against the record ─────────────────────────────
#
# Literal paths before parameterised ones in this block, for the reason the
# route-table test in test_routes.py exists: `/compare/claims/{id}` declared
# after `/compare/{import_id}` is never reached.


@api_router.post("/compare", status_code=201)
def post_compare(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Compare a pasted document against everything in the record.

    Deterministic, and no model — see `diff` for why. The output is a stored
    review, not a change: nothing here writes to `achievements` until a row is
    accepted one at a time.
    """
    body = (payload.get("body") or "").strip()
    if len(body) < 120:
        raise HTTPException(
            status_code=400, detail="paste the whole document — there is not enough here")

    profile = repo.profile()
    rows = diff.compare(body, [a for r in profile["roles"] for a in r["achievements"]])
    if not rows:
        raise HTTPException(
            status_code=400,
            detail="nothing in that reads as a claim — headings, dates and contact "
                   "lines are skipped, and everything here was one of those")

    with _writing():
        import_id = repo.save_comparison(payload.get("label") or "", body, rows)
    return repo.read_import(import_id)


@api_router.get("/compare")
def get_comparisons() -> Dict[str, Any]:
    return {"imports": repo.list_imports()}


@api_router.post("/compare/claims/{claim_id}/accept", status_code=201)
def post_accept_comparison(claim_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Take one comparison into the record, as the text you approved.

    `role_id` adds it as a new claim; `replace_id` overwrites the claim it
    matched, which is what resolving a conflicting figure means.
    """
    with _writing():
        return repo.accept_comparison(
            claim_id,
            payload.get("body") or "",
            role_id=payload.get("role_id"),
            replace_id=payload.get("replace_id"),
        )


@api_router.put("/compare/claims/{claim_id}")
def put_comparison_status(claim_id: int, payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Set one comparison aside, or put it back.

    Dismissing is reversible on purpose. Working through a hundred and twenty
    rows, the mistake you will make is dismissing something you meant to keep,
    and a review queue you cannot walk backwards through is one you stop
    trusting.
    """
    status = payload.get("status") or "pending"
    if status == "accepted":
        # Accepting writes a claim, and that path takes text and a destination.
        raise HTTPException(
            status_code=400, detail="accept through /compare/claims/{id}/accept")
    with _writing():
        return repo.set_claim_status(claim_id, status)


@api_router.post("/compare/{import_id}/rerun", status_code=201)
def post_rerun(import_id: int) -> Dict[str, Any]:
    """Compare the same document against the record as it is now.

    A new run rather than a rewrite of the old one: what you already accepted
    or set aside is a decision, and re-running must not quietly undo it. Two
    runs of the 2019 résumé three months apart is a useful thing to be able to
    look at.
    """
    with _writing():
        stored = repo.read_import(import_id)
    profile = repo.profile()
    rows = diff.compare(
        stored["body"], [a for r in profile["roles"] for a in r["achievements"]])
    with _writing():
        new_id = repo.save_comparison(stored["label"], stored["body"], rows)
    return repo.read_import(new_id)


@api_router.get("/compare/{import_id}")
def get_comparison(import_id: int, status: str = "") -> Dict[str, Any]:
    with _writing():
        return repo.read_import(import_id, status=status)


@api_router.delete("/compare/{import_id}")
def delete_comparison(import_id: int) -> Dict[str, bool]:
    with _writing():
        repo.drop_import(import_id)
    return {"deleted": True}


# ── reading a file somebody hands us ─────────────────────────────────────────


@api_router.post("/files/read")
async def post_file_read(upload: UploadFile = File(...)) -> Dict[str, Any]:
    """The text of an uploaded file. Writes nothing, keeps nothing.

    One route for every caller rather than an upload on each screen: the
    comparison and the transcript box want exactly the same thing, and the
    result of both is text in a box a person then edits. The accept step
    afterwards is unchanged, which is the whole reason this can be a file at
    all — nothing an extractor produces reaches the record without being read
    first.

    `async` unlike every other route in this file, because `UploadFile.read`
    is a coroutine. Safe here where it would not be elsewhere: this awaits I/O
    rather than blocking on a synchronous provider call, so it yields the loop
    instead of holding it.
    """
    # At most one byte past the limit, so a wrong 2 GB file is refused without
    # being read into memory; and the parse (pypdf, python-docx: seconds on a
    # big PDF) runs in a worker thread, not on the loop every section shares
    # (review, Nov 15 2026).
    try:
        data = await upload.read(files.MAX_BYTES + 1)
    finally:
        await upload.close()

    try:
        return await run_in_threadpool(files.read, upload.filename or "", data)
    except files.FileError as exc:
        # 400, not 500: an unreadable file is a thing about the file, and the
        # message says what to do about it.
        raise HTTPException(status_code=400, detail=str(exc))
