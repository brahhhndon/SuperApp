"""One public web page, read safely.

Capture, Career, Date Night's news and link check, and NYC Today each read pages
at addresses that somebody else chose: a pasted link, a search result, a feed.
This is the one way all of them do it. For every hop of a request:

  * the address is a web link, its host in the form DNS uses (café.example);
  * every address the host resolves to is public, and the request goes to one of
    those very addresses, so a second DNS answer cannot send it elsewhere;
  * redirects are followed here, by hand, so each hop is checked the same way;
  * the size cap counts bytes as they are expanded;
  * the whole read has a deadline: httpx's timeout is per read, and a page that
    drips would otherwise hold its thread for as long as it liked.

`PageError`'s message is a phrase a person can read ("the page answered 404").
"""

from __future__ import annotations

import time
import zlib
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import httpx

from core import image_url

ACCEPT_ENCODING = "gzip, deflate"
# A host with several addresses is tried at this many before it is unreachable.
MAX_ADDRESSES = 3
REDIRECT_CODES = (301, 302, 303, 307, 308)
# Encodings Python knows that are not text a page is written in, and that take
# time growing with the square of the length to undo.
NOT_TEXT = ("punycode", "idna")


# Stood in for by the tests; None is the network.
_transport: Optional[httpx.BaseTransport] = None


class PageError(Exception):
    """The page could not be read; the message says why."""


class NotPublic(PageError):
    """Not a web link, or one that leads inside the network. The caller's
    mistake, where every other `PageError` is the internet's."""


class TooLarge(PageError):
    """The body went past its limit."""


@dataclass(frozen=True)
class Page:
    url: str                       # where it was, after redirects
    status: int
    headers: httpx.Headers
    body: bytes                    # empty for an error status

    @property
    def text(self) -> str:
        return decoded(self.body, self.headers)

    def ok(self) -> "Page":
        """Itself, or `PageError` when the site answered with an error."""
        if self.status >= 400:
            raise PageError("the page answered {}".format(self.status))
        return self


def decoded(body: bytes, headers: httpx.Headers) -> str:
    charset = httpx.Response(200, headers={"content-type": headers.get("content-type", "")}).charset_encoding
    if charset and charset.lower() not in NOT_TEXT:
        try:
            return body.decode(charset, errors="replace")
        except (LookupError, ValueError):      # a name nobody knows, or "hex"
            pass
    return body.decode("utf-8", errors="replace")


def parse(url: str, base: Optional[httpx.URL] = None) -> httpx.URL:
    """`url` (seen from `base`) with its host as DNS writes it, or `NotPublic`."""
    try:
        parsed = base.join(url) if base is not None else httpx.URL(url)
        if parsed.scheme in ("http", "https") and parsed.raw_host and (parsed.port or 0) < 65536:
            return parsed
    except (httpx.InvalidURL, ValueError, TypeError):
        pass
    raise NotPublic("that is not a web link")


def addresses_of(url: httpx.URL) -> List[str]:
    """The public addresses `url` may be asked at, or a `PageError`."""
    found = image_url.addresses(url.raw_host.decode("ascii"))
    if not found:
        raise PageError("that site could not be found")
    if not all(image_url.is_public(a) for a in found):
        raise NotPublic("that link points inside the network; only public pages are read")
    return list(dict.fromkeys(found))[:MAX_ADDRESSES]


def pinned(url: httpx.URL, address: str) -> Tuple[httpx.URL, Dict[str, str], Dict[str, str]]:
    """(url, headers, extensions) for a request to `address` that still names
    the host: Host for the server, SNI (and so the certificate check) for TLS."""
    host = url.raw_host.decode("ascii")
    headers = {"Host": url.netloc.decode("ascii"), "Accept-Encoding": ACCEPT_ENCODING}
    extensions = {"sni_hostname": host} if url.scheme == "https" else {}
    return url.copy_with(host=address, userinfo=b""), headers, extensions


class Body:
    """A reply's bytes, expanded no further than `max_bytes`.

    Past the limit `feed` raises `TooLarge`, or with `truncate` keeps what fits
    and answers True: enough has been read."""

    def __init__(self, content_encoding: str, max_bytes: int, truncate: bool = False) -> None:
        named = [e.strip() for e in (content_encoding or "").lower().split(",")]
        named = [e for e in named if e and e != "identity"]
        if len(named) > 1 or (named and named[0] not in ("gzip", "x-gzip", "deflate")):
            raise PageError("the page is compressed in a way this app does not read")
        self.data = bytearray()
        self._max, self._truncate = max_bytes, truncate
        self._deflate = named == ["deflate"]
        self._inflate = zlib.decompressobj(zlib.MAX_WBITS | (0 if self._deflate else 16)) if named else None

    def feed(self, chunk: bytes) -> bool:
        while chunk and len(self.data) <= self._max:
            room = self._max + 1 - len(self.data)
            if self._inflate is None:
                self.data += chunk[:room]
                break
            try:
                self.data += self._inflate.decompress(chunk, room)
            except zlib.error as exc:
                if not self._deflate or self.data:
                    raise PageError("the page's compression is broken") from exc
                # "deflate" is written both with and without its wrapper.
                self._deflate, self._inflate = False, zlib.decompressobj(-zlib.MAX_WBITS)
                continue
            chunk = self._inflate.unconsumed_tail
        if len(self.data) <= self._max:
            return False
        if not self._truncate:
            raise TooLarge("the page is too large to read (over {:g} MB)".format(round(self._max / 1_000_000, 1)))
        del self.data[self._max:]
        return True


def _get(client: httpx.Client, url: httpx.URL, headers: Dict[str, str]):
    """The open reply, from the first of the host's addresses that answers."""
    addresses = addresses_of(url)
    for i, address in enumerate(addresses):
        target, named, extensions = pinned(url, address)
        request = client.build_request("GET", target, headers={**headers, **named}, extensions=extensions)
        try:
            return client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if i == len(addresses) - 1:
                raise
    raise PageError("that site could not be found")      # pragma: no cover - addresses is never empty


def read(url: str, *, max_bytes: int, timeout: float, seconds: float = 30.0, redirects: int = 5,
         headers: Optional[Dict[str, str]] = None, truncate: bool = False, kinds: Sequence[str] = (),
         on_redirect: Optional[Callable[[str], None]] = None) -> Page:
    """The page at `url`, or a `PageError`.

    `truncate`: keep the first `max_bytes` of a longer page instead of refusing
    it. No `max_bytes`: only the status is wanted. `kinds`: the content types read, when only some are. `on_redirect` is
    called with each address a redirect names, before it is asked, and may raise
    to stop there. An error status is an answer, with no body (`Page.ok`)."""
    deadline = time.monotonic() + seconds
    host = b""
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, transport=_transport) as client:
            for _ in range(redirects + 1):
                parsed = parse(url)
                if parsed.raw_host != host:
                    # Requests go to addresses, and two sites can share one.
                    client.cookies.clear()
                    host = parsed.raw_host
                if time.monotonic() > deadline:
                    raise PageError("the page took too long to answer")
                response = _get(client, parsed, headers or {})
                try:
                    location = response.headers.get("location")
                    if response.status_code in REDIRECT_CODES and location:
                        url = str(parse(location, parsed))
                        if on_redirect is not None:
                            on_redirect(url)
                        continue
                    return Page(url, response.status_code, response.headers,
                                _body(response, max_bytes, truncate, kinds, deadline))
                finally:
                    response.close()
        raise PageError("the link redirected too many times")
    except httpx.HTTPError as exc:
        raise PageError("the page could not be read: {}".format(type(exc).__name__)) from exc


def _body(response: httpx.Response, max_bytes: int, truncate: bool, kinds: Sequence[str], deadline: float) -> bytes:
    if response.status_code >= 400 or not max_bytes:
        return b""
    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if kinds and kind and kind not in kinds:
        raise PageError("that link is a {} file, not a page".format(kind))
    body = Body(response.headers.get("content-encoding", ""), max_bytes, truncate)
    # The bytes as sent: httpx's own readers expand a whole chunk before anyone can count it.
    for chunk in response.stream:                          # ty: ignore[not-iterable] — a sync client's stream is
        if time.monotonic() > deadline:
            raise PageError("the page took too long to answer")
        if body.feed(chunk):
            break
    return bytes(body.data)
