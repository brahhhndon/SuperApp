"""The app's sync API (phase 2.3; docs/ARCHITECTURE.md §2, API).

In `server/`, not `core/`: `core` is framework-free and its CI job installs
no FastAPI (the routes failed to import there on 2026-10-22).

| Endpoint | |
| --- | --- |
| `GET /api/sync?since=<seq>` | Rows changed after `seq`, tombstones included; `next` to ask from |
| `POST /api/mutations` | `{idem_key, page_id, patch, base_seq}`: in the mirror now, to Notion after the Undo window |
| `POST /api/undo/{id}` | Cancel before the push; queue the inverse after it |
| `GET /api/events` | Server-sent events: `change` with the newest seq; a heartbeat comment every 20 s |
| `GET /api/conflicts`, `POST /api/conflicts/{id}` | Needs-you: both values; keep `ours` or `theirs` |
| `GET /api/mirror` | Each mirrored source's rows, last sweep and poll, any error |

All behind the gate like any `/api/` path. The `Date` header on `/api/sync`
is the server's clock, which 2.4's `useNow()` corrects the phone's by.
"""

from __future__ import annotations

import asyncio
from collections import deque
import json
from typing import Any, AsyncIterator, Awaitable, Callable, Deque, Dict

from anyio import to_thread
from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from core import access, mirror, outbox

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


def _fail(exc: outbox.MutationError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("/sync")
def sync(since: int = Query(0, ge=0), limit: int = Query(mirror.MAX_SINCE, ge=1, le=mirror.MAX_SINCE)) -> dict:
    # The partner reads what core/mirror_partner.py names (deny by default: her
    # sources, her properties, no private trip, a surprise as "Busy"); the owner
    # reads every source.
    return mirror.since(since, limit, partner=access.is_partner())


@router.post("/mutations")
def mutations(body: Dict[str, Any] = Body(...)) -> dict:
    try:
        return outbox.mutate(body.get("idem_key"), body.get("page_id") or "", body.get("patch"),
                             body.get("base_seq") or 0)
    except outbox.MutationError as exc:
        raise _fail(exc)


@router.post("/undo/{entry_id}")
def undo(entry_id: str) -> dict:
    try:
        return outbox.undo(entry_id)
    except outbox.MutationError as exc:
        raise _fail(exc)


@router.get("/conflicts")
def conflicts() -> dict:
    return {"conflicts": outbox.open_conflicts()}


@router.post("/conflicts/{conflict_id}")
def resolve(conflict_id: str, body: Dict[str, Any] = Body(...)) -> dict:
    try:
        return outbox.resolve(conflict_id, body.get("keep"))
    except outbox.MutationError as exc:
        raise _fail(exc)


@router.get("/mirror")
def mirror_status() -> dict:
    # Owner only (core/access.py never names it for the partner).
    from core import mirror_jobs
    return {**mirror_jobs.state(), "sources": mirror.status()}


def _latest(partner: bool = False) -> int:
    return mirror.latest(partner)


async def events(disconnected: Callable[[], Awaitable[bool]], poll: float = POLL_SECONDS,
                 heartbeat: float = HEARTBEAT_SECONDS, partner: bool = False) -> AsyncIterator[str]:
    """`change` whenever the newest change number moves; a comment line at
    least every `heartbeat` seconds so no proxy closes the connection as idle.
    Ends when the client goes. For the partner, the newest change to what she
    may see (mirror.latest), so the stream says nothing of the owner's other
    edits; decided once, while the request is in hand."""
    last = await to_thread.run_sync(_latest, partner)
    last_hid = _HANDOFF_SEQ
    yield "event: hello\ndata: {}\n\n".format(json.dumps({"seq": last}))
    quiet = 0.0
    while not await disconnected():
        await asyncio.sleep(poll)
        quiet += poll
        if not partner and _HANDOFF_SEQ > last_hid:
            unseen = [h for h in list(_HANDOFFS) if h["hid"] > last_hid]
            if unseen:
                last_hid = unseen[-1]["hid"]
                quiet = 0.0
                for item in unseen:
                    yield "event: handoff\ndata: {}\n\n".format(json.dumps(item))
        latest = await to_thread.run_sync(_latest, partner)
        if latest != last:
            last = latest
            quiet = 0.0
            yield "event: change\ndata: {}\n\n".format(json.dumps({"seq": latest}))
        elif quiet >= heartbeat:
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
