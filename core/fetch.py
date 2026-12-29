"""One async HTTP layer for outbound scraping and API calls.

The plan listed this module from the start and it was deliberately left unwritten
for two phases: `apps/city` was `requests`-and-threads, `apps/dining` used `httpx`
directly, and a shared layer with no adopter is a layer written against guesses.
city's Phase 3 conversion is the adopter, so here it is.

**Why async at all.** city fans out roughly eighteen blocking calls per search
across ~10 hosts, each in its own thread, and caps concurrent searches at three
because threads are the expensive part. That works while it owns its process. It
stops working in Phase 4, when city and dining share one: a blocking fetch inside
an event loop stalls every other request in the process, so a slow Songkick page
would hang dining's calendar.

**What this is not.** Not a retry layer, not a cache, not a circuit breaker.
city's fetchers already decide individually what a failure means — reddit treats
429 as "skip this subreddit quietly", eventbrite returns "" for a bad page and
carries on with the others — and a retry policy here would silently overrule
them. Failure handling stays at the call site where the meaning lives.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Sequence, TypeVar

import httpx

from core import page

log = logging.getLogger("core.fetch")

T = TypeVar("T")
R = TypeVar("R")

DEFAULT_TIMEOUT = 15.0

# Per-host, not global. The fan-out is wide across hosts and narrow within one:
# eventbrite pages 2..7 go out together and dice reads 40 event pages, and both
# should stay polite to a single origin while everything else proceeds.
DEFAULT_PER_HOST = 6

# Enough connections for the whole fan-out to be genuinely simultaneous. The
# threaded version opened a fresh TCP+TLS connection per call and dropped it;
# these are pooled and reused across a search, and across searches.
DEFAULT_LIMITS = httpx.Limits(max_connections=64, max_keepalive_connections=32)


ResponseTooLarge = page.TooLarge


class AsyncFetcher:
    """A pooled `httpx.AsyncClient` plus a per-host concurrency cap.

    One instance is meant to outlive many searches — the connection pool is most
    of the win, and rebuilding it per request throws that away.
    """

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        per_host: int = DEFAULT_PER_HOST,
        headers: Optional[Dict[str, str]] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        limits: httpx.Limits = DEFAULT_LIMITS,
    ) -> None:
        self._per_host = per_host
        self._timeout = timeout
        self._headers = headers or {}
        self._transport = transport
        self._client = httpx.AsyncClient(
            timeout=timeout,
            limits=limits,
            headers=self._headers,
            transport=transport,
            # **requests follows redirects by default and httpx does not.**
            # This one line is the whole difference between a faithful port and
            # a set of scrapers that quietly parse redirect stubs: several of
            # these sources answer a bare path with a 301 to a canonical URL,
            # and httpx would hand back the 301 itself with an empty body. It
            # raises nothing and parses to zero events, which reads exactly like
            # a quiet day.
            follow_redirects=True,
        )
        # Created lazily and keyed by host: an asyncio.Semaphore belongs to the
        # loop that first awaits it, and this object may be constructed at import
        # time — before any loop exists.
        self._gates: Dict[str, asyncio.Semaphore] = {}
        self._gates_loop: Optional[asyncio.AbstractEventLoop] = None

    def _gate(self, url: str) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._gates_loop is not loop:
            # A different loop than the semaphores were made for — every entry is
            # now unusable. This is the normal case under a WSGI server, which
            # runs one `asyncio.run` per request in its own thread.
            self._gates = {}
            self._gates_loop = loop
        host = httpx.URL(url).host or ""
        gate = self._gates.get(host)
        if gate is None:
            gate = asyncio.Semaphore(self._per_host)
            self._gates[host] = gate
        return gate

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        async with self._gate(url):
            return await self._client.request(method, url, **kwargs)

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("GET", url, **kwargs)

    async def get_capped(self, url: str, *, max_bytes: int, addresses: Sequence[str] = (),
                         cookies: Optional[httpx.Cookies] = None, **kwargs: Any) -> httpx.Response:
        """A GET that stops reading once the body passes `max_bytes`.

        For a URL that came from someone else's page (a feed's `<link>`): a
        plain `get` reads the whole body into memory, however large. Raises
        `ResponseTooLarge` past the cap; the response returned is fully read.

        `addresses`: the ones the host was checked at (`page.addresses_of`), so
        the request goes to one of them and not to a second DNS answer. Each such
        request uses its own connection, and hands a redirect back. `cookies` are
        sent with it and gain what the reply sets, for a caller following one
        site's redirects.
        """
        async with self._gate(url):
            for i, address in enumerate(addresses):
                try:
                    async with httpx.AsyncClient(timeout=self._timeout, headers=self._headers, cookies=cookies,
                                                 transport=self._transport) as own:
                        reply = await self._get_capped(own, url, max_bytes, address, kwargs)
                        if cookies is not None:
                            cookies.update(own.cookies)
                        return reply
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    if i == len(addresses) - 1:
                        raise
            return await self._get_capped(self._client, url, max_bytes, None, kwargs)

    async def _get_capped(self, client: httpx.AsyncClient, url: str, max_bytes: int, address: Optional[str],
                          kwargs: Dict[str, Any]) -> httpx.Response:
        target: Any = url
        headers = {**(kwargs.get("headers") or {}), "Accept-Encoding": page.ACCEPT_ENCODING}
        extensions: Dict[str, str] = {}
        if address is not None:
            target, named, extensions = page.pinned(httpx.URL(url), address)
            headers.update(named)
        sent: Dict[str, Any] = {**kwargs, "headers": headers, "extensions": extensions}
        async with client.stream("GET", target, **sent) as resp:
            body = page.Body(resp.headers.get("content-encoding", ""), max_bytes)
            # As sent, not `aiter_bytes`: that expands a whole chunk before it can be counted.
            async for chunk in resp.stream:                 # ty: ignore[not-iterable] — an async client's stream is
                body.feed(chunk)
            # The bytes are decoded already, so the encoding headers go.
            kept = [(k, v) for k, v in resp.headers.multi_items()
                    if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
            whole = httpx.Response(resp.status_code, headers=kept, content=bytes(body.data), request=resp.request)
            if (whole.charset_encoding or "").lower() in page.NOT_TEXT:
                whole.encoding = "utf-8"
            return whole

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("POST", url, **kwargs)

    async def aclose(self) -> None:
        await self._client.aclose()


async def gather_map(
    fn: Callable[[T], Awaitable[R]],
    items: Iterable[T],
    *,
    label: str = "fetch",
) -> List[Optional[R]]:
    """`ThreadPoolExecutor.map`, as a coroutine — order kept, failures isolated.

    Results line up with `items`, and anything that raised comes back as None
    rather than taking the whole batch down. That is what the pools it replaces
    did: `pool.map` over a function whose body was already wrapped in try/except,
    so one bad page never cost the others.

    Cancellation is deliberately not swallowed. `asyncio.gather` delivers
    CancelledError through the same channel as any other exception, and turning
    it into a None here would make a canceled search look like a batch of empty
    pages and keep running.
    """
    items = list(items)
    if not items:
        return []
    results = await asyncio.gather(*(fn(item) for item in items), return_exceptions=True)
    out: List[Optional[R]] = []
    for item, result in zip(items, results):
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, BaseException):
            log.warning("[%s] %s failed: %s", label, item, result)
            out.append(None)
            continue
        out.append(result)
    return out


async def gather_labeled(
    jobs: Sequence[tuple],
    *,
    on_error: Optional[Callable[[str, BaseException], None]] = None,
    timeout: Optional[float] = None,
) -> Dict[str, Any]:
    """Run `(label, coroutine_factory, args)` jobs together, keyed by label.

    The shape of city's top-level search fan-out. A job that raises is reported
    and omitted, because one source being down is an ordinary Saturday and must
    not empty the whole page.

    `timeout` bounds each job individually, and a job that exceeds it is
    reported through `on_error` like any other failure. Without one the whole
    gather is only as fast as its slowest member — which is fine until one
    member can take minutes, and then it is a timeout for the caller and an
    empty page for whoever asked.
    """
    if not jobs:
        return {}
    coros = [fn(*args) for _, fn, args in jobs]
    if timeout is not None:
        coros = [asyncio.wait_for(c, timeout=timeout) for c in coros]
    settled = await asyncio.gather(*coros, return_exceptions=True)
    out: Dict[str, Any] = {}
    for (label, _, _), result in zip(jobs, settled):
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, BaseException):
            if on_error is not None:
                on_error(label, result)
            else:
                log.warning("[%s] fetch failed: %s", label, result)
            continue
        out[label] = result
    return out
