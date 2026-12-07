"""SuperApp as an MCP server: read-only, so Claude can answer "what's on this
week" from the app's own data (phase 4.8, docs/specs/ai.md "MCP server").

One endpoint, `POST /api/mcp`, on the Streamable HTTP transport. Under `/api/`
on purpose: the access gate (core/access.py) judges every path there, so the
server is reachable exactly where the app is (the tailnet, or a Cloudflare
Access login) and nowhere else. No sessions, no SSE: every answer is one JSON
object, which both eras of the protocol allow.

Two eras, checked against the specification on 2026-10-27
(modelcontextprotocol.io/specification/2026-07-28):

  modern   2026-07-28: no handshake; every request carries its version and
           client capabilities in `params._meta`, mirrored in the
           MCP-Protocol-Version and Mcp-Method headers (and Mcp-Name for a
           tools/call); a mismatch is 400 HeaderMismatch (-32020), an unknown
           version 400 UnsupportedProtocolVersion (-32022) listing ours, an
           unknown method 404 with -32601; results carry `resultType`.
  legacy   2025-03-26 to 2025-11-25: an `initialize` handshake, then plain
           requests. Answered statelessly: we never mint a session id, so the
           client never sends one back that we would have to remember.

Read-only is structural, not a promise: the tools receive a `Reach` of read
functions and nothing that writes. Each is annotated `readOnlyHint`.

Pure: main.py builds the Reach (it is the only file that may reach every
section) and turns `handle()`'s (status, body) into a response. Tested in
server/tests/test_mcp.py without a server.
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from apps.trip.when import time_column
from core import access as access_core
from core.clock import twelve_hour
from server.home import clock

MODERN = ("2026-07-28",)
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
SUPPORTED = MODERN + LEGACY
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES_KEY = "io.modelcontextprotocol/clientCapabilities"
SERVER_INFO = {"name": "superapp", "title": "SuperApp", "version": "1.0.0"}

INSTRUCTIONS = (
    "A personal SuperApp: its owner's Date Night restaurants and planned "
    "nights, the Recipe Box and the week's meals, saved NYC events, the career "
    "record and the trip itinerary. Read-only. Use `whats_on` for a day or the next few, "
    "`search` to find something by words, then `get_recipe` or `get_place` "
    "for the whole of one thing. Times are written as the app writes them "
    "(\"8:00pm\": 12-hour, always the minutes), in the trip's zone during a "
    "trip and New York's otherwise.")

# JSON-RPC and MCP error codes.
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602
HEADER_MISMATCH, UNSUPPORTED_VERSION = -32020, -32022

# The spec says servers MUST rate-limit tool calls. A person asking Claude
# makes a handful a minute; a loop makes hundreds.
CALLS_PER_MINUTE = 60

DAYS_MAX = 14


@dataclass
class Reach:
    """The only things a tool can do, all reads. Each returns plain JSON."""

    day: Callable[[str], Dict[str, Any]]                  # /api/day/<date>
    search: Callable[[str], Dict[str, Any]]               # POST /api/search (words in the body)
    recipe: Callable[[str], Optional[Dict[str, Any]]]     # by name
    place: Callable[[str], Optional[Dict[str, Any]]]      # by name
    today: Callable[[], date]


# ── The tools ────────────────────────────────────────────────────────────────

_STOP = {"type": "object", "properties": {
    "name": {"type": "string"}, "time": {"type": "string"}, "place": {"type": ["string", "null"]},
    "booking": {"type": "string"}}, "required": ["name"]}

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "whats_on",
        "title": "What's on",
        "description": (
            "Everything planned for a day or a run of days: the trip's stops, the "
            "Date Night reservation, the meal planned at home and saved NYC events. "
            "Defaults to today; `days` up to 14 covers 'this week' or 'next week'."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "from": {"type": "string", "format": "date",
                         "description": "First day, YYYY-MM-DD. Default: today."},
                "days": {"type": "integer", "minimum": 1, "maximum": DAYS_MAX,
                         "description": "How many days from `from`. Default 1."},
            },
            "additionalProperties": False,
        },
        "outputSchema": {
            "type": "object",
            "properties": {"days": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string"},
                    "trip": {"type": ["object", "null"], "properties": {
                        "name": {"type": ["string", "null"]}, "title": {"type": "string"},
                        "stops": {"type": "array", "items": _STOP}}},
                    "dining": {"type": ["object", "null"], "properties": {
                        "name": {"type": "string"}, "time": {"type": ["string", "null"]},
                        "status": {"type": ["string", "null"]}}},
                    "meals": {"type": "array", "items": {"type": "string"}},
                    "events": {"type": "array", "items": {"type": "object", "properties": {
                        "title": {"type": "string"}, "time": {"type": "string"},
                        "venue": {"type": "string"}}, "required": ["title"]}},
                    "unavailable": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["date", "trip", "dining", "meals", "events"],
            }}},
            "required": ["days"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "search",
        "title": "Search SuperApp",
        "description": (
            "Find restaurants, recipes, saved events, career entries and trip places "
            "or stops by words in their names, neighborhoods, cuisines and notes. "
            "Returns titles to pass to get_recipe or get_place."),
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 200}},
            "required": ["query"],
            "additionalProperties": False,
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "hits": {"type": "array", "items": {"type": "object", "properties": {
                    "section": {"type": "string"}, "kind": {"type": "string"},
                    "title": {"type": "string"}, "subtitle": {"type": "string"}},
                    "required": ["section", "title"]}},
                "unavailable": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["query", "hits"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "get_recipe",
        "title": "Get a recipe",
        "description": "One recipe from the Recipe Box in full: times, servings, ingredients, method, notes.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 200,
                                    "description": "The recipe's title, or enough of it to be unique."}},
            "required": ["name"],
            "additionalProperties": False,
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"}, "status": {"type": ["string", "null"]},
                "cuisine": {"type": ["string", "null"]}, "servings": {"type": ["integer", "null"]},
                "prep_minutes": {"type": ["integer", "null"]}, "cook_minutes": {"type": ["integer", "null"]},
                "passive_minutes": {"type": ["integer", "null"]}, "rating": {"type": ["integer", "null"]},
                "ingredients": {"type": "string"}, "instructions": {"type": "string"},
                "notes": {"type": "string"}, "url": {"type": "string"},
            },
            "required": ["title", "ingredients", "instructions"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "get_place",
        "title": "Get a place",
        "description": (
            "One place in full: a Date Night restaurant (neighborhood, cuisine, how "
            "and when tables release, the tip) or a trip place (area, hours, notes)."),
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 200,
                                    "description": "The place's name, or enough of it to be unique."}},
            "required": ["name"],
            "additionalProperties": False,
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"}, "section": {"type": "string", "enum": ["dining", "trip"]},
                "details": {"type": "object", "additionalProperties": {"type": ["string", "number", "boolean", "null"]}},
            },
            "required": ["name", "section", "details"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
]
_BY_NAME = {t["name"]: t for t in TOOLS}


class ToolError(Exception):
    """A tool's own failure, returned to the model as `isError` so it can try
    again differently, rather than as a protocol error."""


def _day(raw: Dict[str, Any]) -> Dict[str, Any]:
    # Times as the app shows them (INSTRUCTIONS promises 12-hour): the trip's
    # Time column is stored as "21:30", and on 2026-10-28 Claude read out
    # "Em's counter 21:30" while the Trip screen said 9:30pm.
    trip = raw.get("trip") or None
    planned = ((raw.get("dining") or {}).get("planned")) or None
    return {
        "date": raw.get("date"),
        "trip": None if not trip or not trip.get("stops") else {
            "name": trip.get("name"), "title": twelve_hour(trip.get("title")) or "",
            "stops": [{"name": twelve_hour(s.get("name")) or "", "time": time_column(s.get("time"), s.get("starts")),
                       "place": s.get("place"), "booking": s.get("booking") or ""}
                      for s in trip["stops"]]},
        "dining": None if not planned or planned.get("status") == "cancelled" else {
            "name": planned.get("name") or "Planned", "time": clock(planned.get("time")) or None,
            "status": planned.get("status")},
        "meals": [m.get("title") or "A meal" for m in ((raw.get("kitchen") or {}).get("meals") or [])],
        "events": [{"title": e.get("title") or "", "time": clock(e.get("time")), "venue": e.get("venue") or ""}
                   for e in ((raw.get("city") or {}).get("saved") or [])],
        "unavailable": sorted((raw.get("errors") or {}).keys()),
    }


def whats_on(reach: Reach, args: Dict[str, Any]) -> Dict[str, Any]:
    start = args.get("from")
    try:
        first = date.fromisoformat(start) if start else reach.today()
    except (TypeError, ValueError):
        raise ToolError("`from` must be a date as YYYY-MM-DD, like {}".format(reach.today().isoformat()))
    days = args.get("days", 1)
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= DAYS_MAX:
        raise ToolError("`days` must be a whole number from 1 to {}".format(DAYS_MAX))
    return {"days": [_day(reach.day((first + timedelta(days=n)).isoformat())) for n in range(days)]}


def search(reach: Reach, args: Dict[str, Any]) -> Dict[str, Any]:
    query = args.get("query")
    if not isinstance(query, str) or not query.strip() or len(query) > 200:
        raise ToolError("`query` must be some words to look for, up to 200 characters")
    raw = reach.search(query.strip())
    hits = [{"section": h.get("section") or section, "kind": h.get("kind") or "",
             "title": h.get("title") or "", "subtitle": h.get("subtitle") or ""}
            for section, found in (raw.get("results") or {}).items() for h in found]
    return {"query": query.strip(), "hits": hits, "unavailable": sorted((raw.get("errors") or {}).keys())}


def _name(args: Dict[str, Any]) -> str:
    name = args.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise ToolError("`name` must be the title to look up, up to 200 characters")
    return name.strip()


def get_recipe(reach: Reach, args: Dict[str, Any]) -> Dict[str, Any]:
    name = _name(args)
    found = reach.recipe(name)
    if not found:
        raise ToolError("No recipe called {!r}. Try `search` to find its exact title.".format(name))
    return found


def get_place(reach: Reach, args: Dict[str, Any]) -> Dict[str, Any]:
    name = _name(args)
    found = reach.place(name)
    if not found:
        raise ToolError("No place called {!r}. Try `search` to find its exact name.".format(name))
    return found


RUN: Dict[str, Callable[[Reach, Dict[str, Any]], Dict[str, Any]]] = {
    "whats_on": whats_on, "search": search, "get_recipe": get_recipe, "get_place": get_place,
}


def pick(rows: List[Dict[str, Any]], name: str, key: str) -> Optional[Dict[str, Any]]:
    """The row a name means: an exact match (case aside), else the only row
    containing it, else the shortest containing it (a dish's own title before
    its variants). None when nothing contains it."""
    needle = name.strip().lower()
    exact = [r for r in rows if (r.get(key) or "").strip().lower() == needle]
    if exact:
        return exact[0]
    near = [r for r in rows if needle in (r.get(key) or "").lower()]
    return min(near, key=lambda r: len(r.get(key) or "")) if near else None


# ── Rate limit ───────────────────────────────────────────────────────────────


class Limiter:
    """Calls in the last minute, process-wide (one worker, one user)."""

    def __init__(self, per_minute: int = CALLS_PER_MINUTE, clock: Callable[[], float] = time.monotonic):
        self.per_minute, self.clock = per_minute, clock
        self.calls: List[float] = []
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            now = self.clock()
            self.calls = [t for t in self.calls if now - t < 60]
            if len(self.calls) >= self.per_minute:
                return False
            self.calls.append(now)
            return True


LIMITER = Limiter()


# ── The transport ────────────────────────────────────────────────────────────


def _error(rid: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    out: Dict[str, Any] = {"jsonrpc": "2.0", "error": err}
    if rid is not None:
        out["id"] = rid
    return out


def _result(rid: Any, result: Dict[str, Any], modern: bool) -> Dict[str, Any]:
    if modern:
        result = {"resultType": "complete", **result,
                  "_meta": {**(result.get("_meta") or {}), "io.modelcontextprotocol/serverInfo": SERVER_INFO}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


_SENTINEL = re.compile(r"^=\?base64\?(.*)\?=$")


def _header_value(raw: Optional[str]) -> Optional[str]:
    """A mirrored header's value, Base64 sentinel decoded (transport spec,
    "Value Encoding")."""
    if raw is None:
        return None
    m = _SENTINEL.match(raw)
    if not m:
        return raw
    try:
        return base64.b64decode(m.group(1), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def origin_ok(origin: Optional[str], host: Optional[str]) -> bool:
    """DNS-rebinding guard (the spec's MUST): a browser page elsewhere may not
    drive this endpoint. Claude's clients send no Origin; the app's own pages
    send their own host.

    The Origin is judged against the server's own names (core.access.host_allowed),
    never against the request's Host alone: under DNS rebinding both are the
    attacker's name, so comparing one with the other passed (review Nov 15, F1)."""
    if not origin:
        return True
    bare = re.sub(r"^https?://", "", origin.strip().lower()).rstrip("/")
    return (bool(host) and bare == host.strip().lower()
            and access_core.host_allowed(origin) and access_core.host_allowed(host))


def call_tool(reach: Reach, params: Dict[str, Any], limiter: Limiter) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[int, str]]]:
    """(result, None) or (None, (code, message)) for a protocol error."""
    name = params.get("name")
    if name not in _BY_NAME:
        return None, (INVALID_PARAMS, "Unknown tool: {}".format(name))
    args = params.get("arguments") or {}
    if not isinstance(args, dict):
        return None, (INVALID_PARAMS, "arguments must be an object")
    if not limiter.allow():
        text = "Too many calls this minute ({} a minute). Wait a minute and ask again.".format(limiter.per_minute)
        return {"content": [{"type": "text", "text": text}], "isError": True}, None
    try:
        structured = RUN[name](reach, args)
    except ToolError as exc:
        return {"content": [{"type": "text", "text": str(exc)}], "isError": True}, None
    except Exception as exc:                       # noqa: BLE001 — a section's failure, said plainly
        return {"content": [{"type": "text", "text": "SuperApp could not read that: {}".format(type(exc).__name__)}],
                "isError": True}, None
    return {"content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
            "structuredContent": structured, "isError": False}, None


def handle(body: bytes, headers: Mapping[str, str], reach: Reach,
           limiter: Limiter = LIMITER) -> Tuple[int, Optional[Dict[str, Any]]]:
    """One POST to /api/mcp: (HTTP status, JSON body or None for 202)."""
    head = {k.lower(): v for k, v in headers.items()}
    if not origin_ok(head.get("origin"), head.get("host")):
        return 403, _error(None, INVALID_REQUEST, "Origin not allowed")
    try:
        msg = json.loads(body or b"")
    except (ValueError, UnicodeDecodeError):
        return 400, _error(None, PARSE_ERROR, "Body is not JSON")
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return 400, _error(None, INVALID_REQUEST, "Expected one JSON-RPC 2.0 request or notification")

    method, rid = msg["method"], msg.get("id")
    params = msg.get("params") or {}
    if not isinstance(params, dict):
        return 400, _error(rid, INVALID_PARAMS, "params must be an object")
    if "id" not in msg:                           # a notification: accepted, never answered
        return 202, None
    if rid is None or isinstance(rid, bool) or not isinstance(rid, (str, int)):
        return 400, _error(None, INVALID_REQUEST, "id must be a string or an integer")

    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    header_version = head.get("mcp-protocol-version")

    # ── legacy: a handshake, or a request without per-request metadata ──────
    if method == "initialize" or VERSION_KEY not in meta:
        version = header_version or "2025-03-26"   # the spec's MAY for pre-header clients
        if method == "initialize":
            asked = params.get("protocolVersion")
            chosen = asked if asked in LEGACY else LEGACY[0]
            return 200, _result(rid, {
                "protocolVersion": chosen,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": INSTRUCTIONS,
            }, modern=False)
        if version not in LEGACY:
            return 400, _error(rid, UNSUPPORTED_VERSION, "Unsupported protocol version",
                               {"supported": list(SUPPORTED), "requested": version})
        return _dispatch(rid, method, params, reach, limiter, modern=False)

    # ── modern: every request stands alone ──────────────────────────────────
    version = meta.get(VERSION_KEY)
    if header_version is None:
        return 400, _error(rid, HEADER_MISMATCH, "Missing MCP-Protocol-Version header")
    if header_version != version:
        return 400, _error(rid, HEADER_MISMATCH, "MCP-Protocol-Version header {!r} does not match the body's {!r}".format(header_version, version))
    if head.get("mcp-method") != method:
        return 400, _error(rid, HEADER_MISMATCH, "Mcp-Method header does not match the body's method")
    if method == "tools/call" and _header_value(head.get("mcp-name")) != params.get("name"):
        return 400, _error(rid, HEADER_MISMATCH, "Mcp-Name header does not match the tool named in the body")
    if version not in MODERN:
        return 400, _error(rid, UNSUPPORTED_VERSION, "Unsupported protocol version",
                           {"supported": list(SUPPORTED), "requested": version})
    if not isinstance(meta.get(CAPABILITIES_KEY), dict):
        return 400, _error(rid, INVALID_PARAMS, "_meta is missing {}".format(CAPABILITIES_KEY))
    return _dispatch(rid, method, params, reach, limiter, modern=True)


def _dispatch(rid: Any, method: str, params: Dict[str, Any], reach: Reach, limiter: Limiter,
              modern: bool) -> Tuple[int, Dict[str, Any]]:
    if method == "server/discover" and modern:
        return 200, _result(rid, {
            "supportedVersions": list(SUPPORTED),
            "capabilities": {"tools": {"listChanged": False}},
            "instructions": INSTRUCTIONS,
        }, modern=True)
    if method == "ping":
        return 200, _result(rid, {}, modern)
    if method == "tools/list":
        return 200, _result(rid, {"tools": TOOLS}, modern)
    if method == "tools/call":
        result, error = call_tool(reach, params, limiter)
        if error:
            # 200, not 400: a client tells a modern server from a legacy one by
            # the codes it gets with a 400, and -32602 is not one of them.
            return 200, _error(rid, error[0], error[1])
        return 200, _result(rid, result, modern)
    # Modern: 404 with -32601 (transport spec). Legacy: an ordinary JSON-RPC error.
    return (404 if modern else 200), _error(rid, METHOD_NOT_FOUND, "Method not found: {}".format(method))
