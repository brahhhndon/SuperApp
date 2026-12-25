"""A small Notion client: enough to read a database, write a row, fill a page.

Written for the trip (`apps/trip/notion.py`, 2026-10-13) and moved here on
2026-10-19 when the other four sections gained Notion databases of their own
under the **SuperApp** page — `core/notion_hub.py` is the part that finds those.
The trip module now re-exports this one, so nothing there changed.

Written against Notion's REST API at version `2026-03-11`, checked against
developers.notion.com rather than from memory — the API moved from databases
to *data sources* in 2025, and a client written from a stale picture would be
querying an endpoint that no longer means what it did.

The token belongs to an **internal integration**, connected to the pages it
needs and no others. A personal access token would also work and would see
every page in the workspace; a token kept in a server's `.env` should see as
little as possible.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Any, Dict, Iterator, List, Optional

import httpx

log = logging.getLogger("core.notion")

API = "https://api.notion.com/v1"
VERSION = "2026-03-11"
TIMEOUT = 20.0
PAGE_SIZE = 100
# Notion rate-limits at about three requests a second per integration, and
# (since 2026) per workspace on top, and answers 429 with a Retry-After.
# RATE is the whole process's pace, shared by every section and thread
# (docs/ARCHITECTURE.md: "one rate-limited queue, about 2.5 requests a
# second"), so five sections syncing at once cannot add up to a 429.
RATE = 2.5
MAX_RETRIES = 3
MAX_WAIT = 10.0                  # one back-off after a 5xx
# Notion caps Retry-After at 60 seconds. A call waits at most this long in
# total before it gives up and says so, so a request from the browser never
# runs into Cloudflare's 100-second cut-off.
RETRY_AFTER_CAP = 60.0
TEXT_LIMIT = 2000                # characters per rich-text piece, Notion's limit
CHILDREN_LIMIT = 100             # blocks per append, Notion's limit


class NotionError(Exception):
    """A failure worth showing as-is: it says what to change."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def token() -> str:
    return (os.environ.get("NOTION_TOKEN") or "").strip()


def normalize_id(value: Optional[str]) -> str:
    """Accept an id the way people paste it.

    `collection://1a2b3c4d-…`, a bare 32-character hex string, or a full Notion
    URL ending in one all name the same thing. The API wants the dashed UUID.
    """
    raw = (value or "").strip()
    found = re.findall(r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}", raw)
    if not found:
        return ""
    hexed = found[-1].replace("-", "").lower()
    return "{}-{}-{}-{}-{}".format(hexed[:8], hexed[8:12], hexed[12:16], hexed[16:20], hexed[20:])


def _explain(status: int, body: Dict[str, Any], what: str) -> str:
    code = body.get("code") or ""
    message = body.get("message") or ""
    if status == 401:
        return ("Notion refused the token ({}). Check NOTION_TOKEN in .env — it is "
                "the integration's 'Internal Integration Secret'.".format(code or status))
    if status == 404 or code == "object_not_found":
        return ("Notion cannot see {}. Open the page that holds it in Notion, then ••• → "
                "Connections, and add the super-app integration.".format(what))
    if status == 403:
        return ("The integration can see {} but lacks a capability for it ({}). "
                "It needs 'Read content', and to make changes 'Update content' and "
                "'Insert content'.".format(what, message or code))
    if status == 400:
        return "Notion rejected the request for {}: {}".format(what, message or code)
    return "Notion answered {} for {}: {}".format(status, what, message or code or "no detail")


class Pacer:
    """One queue for every Notion request this process makes.

    Each request takes the next slot, `1 / rate` seconds after the last; a
    429 holds every slot back by its Retry-After, so the other sections wait
    too instead of each finding the limit for itself. Thread-safe: the slot is
    reserved under the lock and slept outside it.
    """

    def __init__(self, rate: float = RATE, clock=time.monotonic, sleep=time.sleep):
        self.interval = 1.0 / rate
        self._next = 0.0
        self._lock = threading.Lock()
        self._clock = clock
        self._sleep = sleep

    def wait(self) -> float:
        with self._lock:
            now = self._clock()
            slot = max(now, self._next)
            self._next = slot + self.interval
        delay = slot - now
        if delay > 0:
            self._sleep(delay)
        return delay

    def hold(self, seconds: float) -> None:
        with self._lock:
            self._next = max(self._next, self._clock() + seconds)


PACER = Pacer()


def retry_after(response: httpx.Response) -> float:
    """How long Notion asked us to wait: the header, or `additional_data.retry_after`
    in the body (2026), capped at RETRY_AFTER_CAP. One second if it said nothing."""
    value = response.headers.get("Retry-After")
    if not value:
        try:
            value = ((response.json() or {}).get("additional_data") or {}).get("retry_after")
        except ValueError:
            value = None
    try:
        return max(0.0, min(float(value), RETRY_AFTER_CAP))
    except (TypeError, ValueError):
        return 1.0


def _kind(method: str, path: str) -> str:
    """What a request does, for deciding whether a 5xx may be retried.

    read    nothing changes: GET, and the POSTs that only query or search
    update  PATCH of a page's, a database's or a data source's own fields: absolute
            values (properties to have, a trash flag), safe to send twice
    write   everything else (create a page or a database, append blocks, delete a
            block): sent twice it can make two of something
    """
    if method == "GET" or (method == "POST" and (path.endswith("/query") or path == "/search")):
        return "read"
    if method == "PATCH" and re.match(r"^/(pages|databases|data_sources)/[^/]+$", path):
        return "update"
    return "write"


class Client:
    def __init__(self, secret: Optional[str] = None, http: Optional[httpx.Client] = None,
                 pacer: Optional[Pacer] = None):
        self.secret = secret if secret is not None else token()
        if not self.secret:
            raise NotionError("NOTION_TOKEN is not set.")
        self._http = http or httpx.Client(timeout=TIMEOUT)
        # Paced when it talks to the real API. A client handed its own
        # transport is a test's, and pacing it would only slow the suite.
        self._pacer = pacer or (PACER if http is None else None)
        self.requests = 0

    def _call(self, method: str, path: str, what: str, json: Optional[dict] = None) -> Dict[str, Any]:
        headers = {
            "Authorization": "Bearer {}".format(self.secret),
            "Notion-Version": VERSION,
            "Content-Type": "application/json",
        }
        kind = _kind(method, path)
        waited = 0.0
        for attempt in range(MAX_RETRIES + 1):
            if self._pacer:
                self._pacer.wait()
            self.requests += 1
            try:
                response = self._http.request(method, API + path, headers=headers, json=json)
            except httpx.HTTPError as exc:
                raise NotionError("Could not reach Notion: {}".format(exc)) from exc
            # 429 (rate limited) and 529 (overloaded) both mean "not done, come
            # back later", so even a create may be sent again after the wait.
            if response.status_code in (429, 529) and attempt < MAX_RETRIES:
                wait = retry_after(response)
                if waited + wait > RETRY_AFTER_CAP:
                    break
                waited += wait
                log.info("notion: rate limited, waiting %.1fs", wait)
                if self._pacer:
                    self._pacer.hold(wait)          # everyone waits, not just this call
                else:
                    time.sleep(wait)
                continue
            if response.status_code >= 500 and attempt < MAX_RETRIES and kind != "write":
                if kind == "update":
                    # The write may have landed before the error. Re-read the
                    # page first: a page that is gone or in the trash is not
                    # written again; otherwise the same absolute values are.
                    try:
                        page = self._call("GET", path, what)
                    except NotionError:
                        page = None
                    # Still in the trash after asking to have it out: not done yet, so ask again.
                    # Giving up here read as "gone", and a second page was made (review 2026-12-24).
                    if page and json and json.get("in_trash") is False:
                        time.sleep(min(2 ** attempt, MAX_WAIT))
                        continue
                    # A trash that was asked for and has landed is the answer, not an error: the
                    # write got through and only its reply was lost (2026-11-11 review, L5).
                    if page and json and json.get("in_trash") is True and (page.get("in_trash") or page.get("archived")):
                        return page
                    if not page or page.get("in_trash") or page.get("archived"):
                        raise NotionError("Notion failed while saving {} ({}), and it could not be "
                                          "read back.".format(what, response.status_code),
                                          response.status_code)
                time.sleep(min(2 ** attempt, MAX_WAIT))
                continue
            if response.status_code >= 500 and response.status_code != 529 and kind == "write":
                # Not retried: a create sent twice is two rows. The next sync
                # finds what landed and what did not.
                raise NotionError("Notion failed while writing {} ({}); it may or may not have "
                                  "been saved. The next sync will check.".format(what, response.status_code),
                                  response.status_code)
            try:
                body = response.json()
            except ValueError:
                body = {}
            if response.status_code >= 400:
                raise NotionError(_explain(response.status_code, body, what), response.status_code)
            return body
        raise NotionError("Notion kept rate-limiting {}; try again in a minute.".format(what), 429)

    # ── Reading ──────────────────────────────────────────────────────────────

    def data_source(self, data_source_id: str) -> Dict[str, Any]:
        return self._call("GET", "/data_sources/{}".format(data_source_id),
                          "the database {}".format(data_source_id))

    def database(self, database_id: str) -> Dict[str, Any]:
        """The database object: its title and the `data_sources` it holds
        (developers.notion.com/reference/database). A `child_database` block
        names the database; rows are queried through a data source."""
        return self._call("GET", "/databases/{}".format(database_id),
                          "the database {}".format(database_id))

    def search_data_sources(self, query: str) -> List[Dict[str, Any]]:
        """Data sources whose title contains `query`, among those shared with
        the integration. `filter.value` is "data_source" from 2025-09-03 on
        (developers.notion.com/reference/post-search). One page is plenty: a
        title is searched for, not listed."""
        body = {"query": query, "filter": {"property": "object", "value": "data_source"}, "page_size": 25}
        out = self._call("POST", "/search", "a search for {!r}".format(query), json=body)
        return [r for r in out.get("results") or [] if r.get("object") == "data_source"]

    def page(self, page_id: str) -> Dict[str, Any]:
        return self._call("GET", "/pages/{}".format(page_id), "the page {}".format(page_id))

    def query(self, data_source_id: str, filter: Optional[Dict[str, Any]] = None,
              archived: bool = False) -> Iterator[Dict[str, Any]]:
        """Every live row, oldest first, following the cursor to the end, or an error: an
        answer with no list in it, or one that says there is more without saying
        where, is not an empty or a finished database (a sync reads a missing row
        as deleted). `filter` is Notion's own shape
        (developers.notion.com/reference/filter-data-source-entries).

        Oldest first because Notion promises no order without a sort, and of two
        rows with one App id (its Duplicate copies it) the first is the original.
        `archived` also brings the rows put in Notion's archive, which it leaves
        out by default: a two-way sync asks for them, since a row that is only
        archived is not a deleted one (`is_archived` on the page says which)."""
        cursor: Optional[str] = None
        while True:
            body: Dict[str, Any] = {"page_size": PAGE_SIZE,
                                    "sorts": [{"timestamp": "created_time", "direction": "ascending"}]}
            if archived:
                body["archive_status"] = "all"
            if filter:
                body["filter"] = filter
            if cursor:
                body["start_cursor"] = cursor
            out = self._call("POST", "/data_sources/{}/query".format(data_source_id),
                             "the database {}".format(data_source_id), json=body)
            if not isinstance(out.get("results"), list) or (out.get("has_more") and not out.get("next_cursor")):
                raise NotionError("Notion's answer for the database {} was incomplete, so it was not used.".format(
                    data_source_id), 502)
            for row in out["results"]:
                if row.get("object") == "page" and not row.get("in_trash"):
                    yield row
            if not out.get("has_more"):
                return
            cursor = out["next_cursor"]

    def block_children(self, block_id: str) -> List[Dict[str, Any]]:
        """Every first-level child block of a page or block, following the
        cursor (developers.notion.com/reference/get-block-children). Nested
        children are a further request each: `has_children` says which."""
        out: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        while True:
            path = "/blocks/{}/children?page_size=100".format(block_id)
            if cursor:
                path += "&start_cursor=" + cursor
            body = self._call("GET", path, "the page {}".format(block_id))
            out.extend(body.get("results") or [])
            if not body.get("has_more") or not body.get("next_cursor"):
                return out
            cursor = body["next_cursor"]

    # ── Writing ──────────────────────────────────────────────────────────────

    def user(self, user_id: str) -> Dict[str, Any]:
        """One Notion user (`GET /users/{id}`, read-only): `type` says whether it is a `person` or a `bot`. A
        page names who made and last edited it by id alone, so this is how an id nobody listed is told apart
        (core.attribution): the owner's Notion integration is allowed to read it."""
        return self._call("GET", "/users/{}".format(user_id), "the Notion user {}".format(user_id))

    def me(self) -> Dict[str, Any]:
        """The integration's own bot user (`GET /users/me`), read-only: its id is
        how a write the app made is told from a person's edit (core.attribution)."""
        return self._call("GET", "/users/me", "the integration's user")

    def update_page(self, page_id: str, properties: Optional[Dict[str, Any]] = None,
                    in_trash: Optional[bool] = None) -> Dict[str, Any]:
        """PATCH a page. Properties left out keep their values (Notion's rule)."""
        body: Dict[str, Any] = {}
        if properties:
            body["properties"] = properties
        if in_trash is not None:
            body["in_trash"] = in_trash
        return self._call("PATCH", "/pages/{}".format(page_id), "the page {}".format(page_id), json=body)

    def create_page(self, data_source_id: str, properties: Dict[str, Any],
                    children: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """A new row in a data source — the 2025+ parent shape, `data_source_id`.
        Up to 100 body blocks ride along; `append_children` takes the rest."""
        body: Dict[str, Any] = {
            "parent": {"type": "data_source_id", "data_source_id": data_source_id},
            "properties": properties,
        }
        if children:
            body["children"] = children[:CHILDREN_LIMIT]
        page = self._call("POST", "/pages", "the database {}".format(data_source_id), json=body)
        if children and len(children) > CHILDREN_LIMIT and page.get("id"):
            self.append_children(page["id"], children[CHILDREN_LIMIT:])
        return page

    def create_database(self, parent_page_id: str, title: str, properties: Dict[str, Any]) -> Dict[str, Any]:
        """A database on a page, with its properties, and its first data source
        (developers.notion.com/reference/database-create, `Notion-Version` 2026-03-11).
        Answers the database object: `id`, and `data_sources[0].id` to write rows to and relate
        to. Never sent twice (`_kind`: a create is a write): a caller that cannot tell whether
        one landed looks for it on the page first (`child_databases`)."""
        body = {"parent": {"type": "page_id", "page_id": parent_page_id}, "title": rich(title),
                "initial_data_source": {"properties": properties}}
        return self._call("POST", "/databases", "the database {!r}".format(title), json=body)

    def update_data_source(self, data_source_id: str, properties: Dict[str, Any]) -> Dict[str, Any]:
        """Give a data source properties it does not have (PATCH /data_sources/{id}). Properties
        already there keep their definition if sent as they are; sending a name that exists with
        a different type changes the type, so callers add only what is absent."""
        return self._call("PATCH", "/data_sources/{}".format(data_source_id),
                          "the database {}".format(data_source_id), json={"properties": properties})

    def trash_database(self, database_id: str) -> Dict[str, Any]:
        """Move a database to Notion's trash (restorable there for thirty days)."""
        return self._call("PATCH", "/databases/{}".format(database_id),
                          "the database {}".format(database_id), json={"in_trash": True})

    def child_databases(self, page_id: str) -> Dict[str, Dict[str, Any]]:
        """The databases that are children of a page: {title (casefolded): {database_id,
        data_source_id}}. One request for the children and one per database for its data source."""
        out: Dict[str, Dict[str, Any]] = {}
        for block in self.block_children(page_id):
            if block.get("type") != "child_database":
                continue
            title = ((block.get("child_database") or {}).get("title") or "").strip().casefold()
            if not title or title in out:
                continue
            sources = self.database(block["id"]).get("data_sources") or []
            out[title] = {"database_id": block["id"], "data_source_id": normalize_id(sources[0].get("id")) if sources else ""}
        return out

    def append_children(self, block_id: str, children: List[Dict[str, Any]]) -> None:
        """Add blocks to the end of a page or block, a hundred at a time
        (developers.notion.com/reference/patch-block-children)."""
        for start in range(0, len(children), CHILDREN_LIMIT):
            self._call("PATCH", "/blocks/{}/children".format(block_id), "the page {}".format(block_id),
                       json={"children": children[start:start + CHILDREN_LIMIT]})

    def delete_block(self, block_id: str) -> None:
        self._call("DELETE", "/blocks/{}".format(block_id), "the block {}".format(block_id))

    def replace_children(self, block_id: str, children: List[Dict[str, Any]]) -> int:
        """A page body written afresh: the new blocks appended, then every old
        one deleted. One request per old block — Notion has no bulk delete —
        so callers write a body only when it changed. Returns the deletions.

        Appended first: deleting first left the page empty when the append then
        failed (a validation error, a rate limit outlasting the retries). Now a
        failure leaves the old body, at worst with the new one after it (review
        Nov 15, core F13)."""
        old = self.block_children(block_id)
        if children:
            self.append_children(block_id, children)
        for block in old:
            if block.get("id"):
                self.delete_block(block["id"])
        return len(old)

    def close(self) -> None:
        self._http.close()


# ── Property values → plain Python ───────────────────────────────────────────

def _text(parts: Optional[List[Dict[str, Any]]]) -> str:
    return "".join(p.get("plain_text") or "" for p in (parts or [])).strip()


def value(prop: Optional[Dict[str, Any]]) -> Any:
    """One property value, flattened. Unknown types come back as None.

    Shapes from developers.notion.com/reference/page-property-values.
    """
    if not prop:
        return None
    kind = prop.get("type")
    raw = prop.get(kind) if kind else None
    if kind in ("title", "rich_text"):
        return _text(raw)
    if kind in ("select", "status"):
        return raw.get("name") if raw else None
    if kind == "multi_select":
        return [o.get("name") for o in (raw or []) if o.get("name")]
    if kind == "date":
        # time_zone is kept: a date written without an offset is in that zone.
        return {"start": raw.get("start"), "end": raw.get("end"),
                "time_zone": raw.get("time_zone")} if raw else None
    if kind in ("checkbox", "number", "url", "email", "phone_number"):
        return raw
    if kind == "relation":
        return [r.get("id") for r in (raw or []) if r.get("id")]
    if kind == "files":
        out = []
        for f in raw or []:
            source = f.get(f.get("type") or "") or {}
            out.append({"name": f.get("name"), "url": source.get("url")})
        return out
    if kind == "place":
        return raw
    if kind == "formula":
        return (raw or {}).get((raw or {}).get("type") or "")
    if kind == "unique_id":
        return raw
    return None


def flatten(page: Dict[str, Any]) -> Dict[str, Any]:
    """A page as `{"id", "url", "edited", "archived", "props": {name: value}}`."""
    props = page.get("properties") or {}
    return {
        "id": page.get("id"),
        "url": page.get("url"),
        "edited": page.get("last_edited_time"),
        "archived": bool(page.get("is_archived")),
        "props": {name: value(prop) for name, prop in props.items()},
    }


def title_of(page: Dict[str, Any]) -> str:
    for prop in (page.get("properties") or {}).values():
        if prop.get("type") == "title":
            return _text(prop.get("title"))
    return ""


# ── Plain Python → property values and blocks ────────────────────────────────

def rich(value: Optional[str]) -> List[Dict[str, Any]]:
    """Rich text in pieces Notion accepts: 2,000 characters each."""
    value = value or ""
    return [{"type": "text", "text": {"content": value[i:i + TEXT_LIMIT]}}
            for i in range(0, len(value), TEXT_LIMIT)]


def p_title(value: Optional[str]) -> Dict[str, Any]:
    return {"title": rich((value or "").strip() or "Untitled")}


def p_text(value: Optional[str]) -> Dict[str, Any]:
    return {"rich_text": rich(value)}


def p_select(name: Optional[str]) -> Dict[str, Any]:
    name = (name or "").strip()
    return {"select": {"name": name} if name else None}


def p_multi(names: Optional[List[str]]) -> Dict[str, Any]:
    return {"multi_select": [{"name": n} for n in (names or []) if n]}


def p_number(value: Any) -> Dict[str, Any]:
    if value in (None, ""):
        return {"number": None}
    try:
        return {"number": float(value) if not isinstance(value, bool) else int(value)}
    except (TypeError, ValueError):
        return {"number": None}


def p_checkbox(value: Any) -> Dict[str, Any]:
    return {"checkbox": bool(value)}


def p_url(value: Optional[str]) -> Dict[str, Any]:
    value = (value or "").strip()
    return {"url": value if value else None}


def p_date(start: Optional[str], end: Optional[str] = None) -> Dict[str, Any]:
    """A date property. `start` is an ISO date or datetime (with offset or
    `Z`); empty clears it."""
    if not start:
        return {"date": None}
    out: Dict[str, Any] = {"start": start}
    if end:
        out["end"] = end
    return {"date": out}


def p_place(lat: float, lon: float, name: Optional[str] = None, address: Optional[str] = None) -> Dict[str, Any]:
    """A map pin (the `place` property type): the same shape `value()` reads back."""
    pin: Dict[str, Any] = {"lat": float(lat), "lon": float(lon)}
    if name:
        pin["name"] = name
    if address:
        pin["address"] = address
    return {"place": pin}


def p_relation(page_ids: Optional[List[str]]) -> Dict[str, Any]:
    return {"relation": [{"id": i} for i in (page_ids or []) if i]}


def b_heading(text: str, level: int = 2) -> Dict[str, Any]:
    kind = "heading_{}".format(min(max(level, 1), 3))
    return {"object": "block", "type": kind, kind: {"rich_text": rich(text)}}


def b_paragraph(text: str) -> Dict[str, Any]:
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": rich(text)}}


def b_bullet(text: str) -> Dict[str, Any]:
    return {"object": "block", "type": "bulleted_list_item", "bulleted_list_item": {"rich_text": rich(text)}}


def b_numbered(text: str) -> Dict[str, Any]:
    return {"object": "block", "type": "numbered_list_item", "numbered_list_item": {"rich_text": rich(text)}}


def b_callout(text: str, emoji: str = "💡") -> Dict[str, Any]:
    return {"object": "block", "type": "callout",
            "callout": {"rich_text": rich(text), "icon": {"type": "emoji", "emoji": emoji}}}
