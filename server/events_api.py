"""The open stream to each device, and "Send to another screen" (docs/ARCHITECTURE.md §2, API).

| Endpoint | |
| --- | --- |
| `GET /api/events` | Server-sent events: `hello` with the server's time, `handoff` to the owner's devices; a heartbeat comment every 20 s |
| `POST /api/handoff` | A page the owner sends to their other devices |

Behind the gate like any `/api/` path. `hello`'s time is what `useNow()`
corrects the phone's clock by.
"""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import json
from typing import Any, AsyncIterator, Awaitable, Callable, Deque, Dict

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import StreamingResponse

from core import access

router = APIRouter(prefix="/api")

HEARTBEAT_SECONDS = 20       # Cloudflare closes an idle connection at 125 s
POLL_SECONDS = 1.0

# In-memory owner-only device handoff queue (Wave A UX): never stored on disk
# or Notion, never emitted to partner SSE streams.
# Single-worker uvicorn process (.claude/rules/server.md) mutates _HANDOFF_SEQ on one event loop.
_HANDOFFS: Deque[Dict[str, Any]] = deque(maxlen=32)
_HANDOFF_SEQ = 0
MAX_HANDOFF_PATH = 512


def _valid_handoff_path(raw: Any) -> str:
    path = str(raw or "").strip()
    if (
        not path
        or not path.startswith("/")
        or path.startswith("//")
        or "\\" in path
        or len(path) > MAX_HANDOFF_PATH
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)
    ):
        raise HTTPException(status_code=400, detail="Handoff path must be a relative app route.")
    return path


def record_handoff(*, client_id: str, path: str, title: str = "", section: str = "",
                   device: str = "") -> Dict[str, Any]:
    global _HANDOFF_SEQ
    _HANDOFF_SEQ += 1
    item = {
        "hid": _HANDOFF_SEQ,
        "client_id": str(client_id or "")[:80],
        "path": path,
        "title": str(title or "")[:120],
        "section": str(section or "")[:32],
        "device": str(device or "")[:32],
    }
    _HANDOFFS.append(item)
    return item


@router.post("/handoff")
def handoff(body: Dict[str, Any] = Body(...)) -> dict:
    if access.is_partner():
        raise HTTPException(status_code=403, detail="Handoff is available to the owner only.")
    path = _valid_handoff_path(body.get("path"))
    item = record_handoff(
        client_id=body.get("client_id") or "",
        path=path,
        title=body.get("title") or "",
        section=body.get("section") or "",
        device=body.get("device") or "",
    )
    return {"ok": True, "hid": item["hid"]}


def _now() -> str:
    """UTC to the millisecond: a countdown to a 9:00:00 drop was up to a second out
    when the milliseconds were always .000."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


async def events(disconnected: Callable[[], Awaitable[bool]], poll: float = POLL_SECONDS,
                 heartbeat: float = HEARTBEAT_SECONDS, partner: bool = False) -> AsyncIterator[str]:
    """`hello`, then each handoff as it is made; a comment line at least every
    `heartbeat` seconds so no proxy closes the connection as idle. Ends when the
    client goes. The partner's stream carries no handoff, decided once, while the
    request is in hand."""
    last_hid = _HANDOFF_SEQ
    yield "event: hello\ndata: {}\n\n".format(json.dumps({"now": _now()}))
    quiet = 0.0
    while not await disconnected():
        await asyncio.sleep(poll)
        quiet += poll
        unseen = [] if partner else [h for h in list(_HANDOFFS) if h["hid"] > last_hid]
        for item in unseen:
            last_hid = item["hid"]
            quiet = 0.0
            yield "event: handoff\ndata: {}\n\n".format(json.dumps(item))
        if quiet >= heartbeat:
            quiet = 0.0
            yield ": heartbeat\n\n"


@router.get("/events")
async def event_stream(request: Request) -> StreamingResponse:
    # no-transform keeps Cloudflare from compressing (and so buffering) it;
    # X-Accel-Buffering is the same request to any nginx in between. GZip
    # here skips text/event-stream on its own.
    partner = access.is_partner()
    return StreamingResponse(events(request.is_disconnected, partner=partner), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
