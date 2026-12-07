"""Reads one URL a person handed us, and says what is there.

**This fetches, it does not crawl.** One page, on an explicit request, because
somebody pasted a link to something they were in — the same thing a link
preview or a read-later app does. It follows no links, keeps no queue and
revisits nothing, which is why it is not subject to the reasoning that retired
city's Meetup scraper: robots.txt governs automated traversal of a site, and
there is no traversal here.

Two shapes, and the difference matters because one of them cannot give you what
you want:

  * **A page with an article on it** — trafilatura pulls the text, the title,
    the publisher and usually the date. That is enough to both file the piece
    and mine it for facts.
  * **YouTube** — the oEmbed endpoint gives a title and a channel and nothing
    else. **There is no transcript**, and there is no honest way to get one
    without the Data API and a key. So a video comes back with metadata and an
    empty body, and the caller is told plainly that the interesting half is
    missing rather than being handed an empty extraction that looks like a
    failure of the model.

That second case is the one worth designing for rather than around: most of a
person's recorded interviews are video, and the useful content is in the
speaking. Pasting the transcript is the answer, and the UI says so.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

log = logging.getLogger("career.sources")

TIMEOUT = 25.0

# Truthful rather than a browser string. A single fetch on a person's behalf has
# no reason to claim to be Chrome, and a site that would refuse this is a site
# whose refusal should be visible.
USER_AGENT = "super-app/1.0 (personal career record; one page per request)"

_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be",
                  "www.youtu.be", "music.youtube.com"}

# Below this, an "article" is almost certainly a page's chrome rather than its
# content. Roughly two hundred words — genuinely short for a piece of writing,
# and the cost of being wrong is asymmetric: a false positive means pasting the
# text yourself, a false negative means a model inventing achievements out of a
# navigation menu.
MIN_ARTICLE_CHARS = 1200

# A content hub extracts as a stack of other people's headlines. The real one
# that prompted this returned eight of them and nothing else.
_LISTING = re.compile(
    r"\b(\d+ results? found|read more|featured|view all|load more|"
    r"related (?:content|resources)|you may also)\b", re.I)

# Subdomains a marketing site puts in front of its own name. Kept short on
# purpose: guessing wrong turns a real venue into a truncated one.
_SUBDOMAINS = frozenset(
    "www explore go info learn content hub resources events on24 pages "
    "insights news media blog".split())

# What a piece is, when the title says so. Checked before anything else because
# a title that begins "Executive Keynote by" is not guessing.
_KINDS = [
    ("keynote", re.compile(r"\bkeynote\b", re.I)),
    ("panel", re.compile(r"\bpanel\b", re.I)),
    ("workshop", re.compile(r"\b(workshop|masterclass)\b", re.I)),
    ("podcast", re.compile(r"\bpodcast\b", re.I)),
    ("interview", re.compile(r"\b(interview|q&a|in conversation|fireside)\b", re.I)),
]


class SourceError(RuntimeError):
    """The page could not be read."""


class InvalidUrl(SourceError):
    """Not a URL this will fetch. Separate from SourceError because the two
    are different people's fault: a malformed link is the caller's, and a dead
    host is the internet's. A route that answers 502 to both says "something
    out there failed" about a request that never left the building."""


# The fetch runs inside the LAN and the Docker network, and loopback is trusted
# as the owner. A pasted link (or a redirect from one) must never reach any of
# them: every hop is resolved and refused unless every address is public.
MAX_REDIRECTS = 5
MAX_BYTES = 2 * 1024 * 1024
_TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
# A test hands in an httpx.MockTransport here.
_transport: Optional[httpx.BaseTransport] = None


def _resolve(host: str, port: int) -> List[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SourceError("could not find that host: {}".format(exc)) from exc
    return [info[4][0] for info in infos]


def _public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    # is_global is False for private, loopback, link-local, unspecified,
    # reserved and the shared 100.64.0.0/10 range the tailnet uses.
    return ip.is_global and not ip.is_multicast


def _check_host(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise InvalidUrl("that does not look like a link — http or https only")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise InvalidUrl("that link has a broken port") from exc
    addresses = _resolve(parsed.hostname, port)
    if not addresses or not all(_public(a) for a in addresses):
        raise InvalidUrl("that link points inside a private network; only public pages are read")


def _peer_is_public(response: httpx.Response) -> bool:
    """The address actually connected to, where the transport says (a DNS
    answer that changed between the check and the connect)."""
    stream = response.extensions.get("network_stream")
    if stream is None:
        return True
    try:
        peer = stream.get_extra_info("server_addr")
    except Exception:                              # noqa: BLE001
        return True
    if not peer:
        return True
    return _public(str(peer[0]))


def fetch_page(url: str) -> str:
    """The page at `url` as text: redirects followed by hand, each hop checked,
    no more than MAX_BYTES read, and only a text or HTML answer."""
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT,
                      follow_redirects=False, transport=_transport) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _check_host(url)
            try:
                with client.stream("GET", url) as response:
                    if not _peer_is_public(response):
                        raise InvalidUrl("that link points inside a private network; only public pages are read")
                    if response.is_redirect and response.headers.get("location"):
                        url = urljoin(url, response.headers["location"])
                        continue
                    response.raise_for_status()
                    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if kind and kind not in _TEXT_TYPES:
                        raise SourceError("that link is a {} file, not a page".format(kind))
                    declared = response.headers.get("content-length", "")
                    if declared.isdigit() and int(declared) > MAX_BYTES:
                        raise SourceError("that page is too large to read (over 2 MB)")
                    chunks: List[bytes] = []
                    size = 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise SourceError("that page is too large to read (over 2 MB)")
                        chunks.append(chunk)
                    body = b"".join(chunks)
                    return body.decode(response.encoding or "utf-8", errors="replace")
            except SourceError:
                raise
            except Exception as exc:               # noqa: BLE001
                raise SourceError("could not fetch that page: {}".format(exc)) from exc
    raise SourceError("that link redirected more than {} times".format(MAX_REDIRECTS))


def is_youtube(url: str) -> bool:
    return (urlparse(url).hostname or "").lower() in _YOUTUBE_HOSTS


def video_id(url: str) -> str:
    """The id, from any of the four shapes YouTube uses.

    `/live/<id>` is the one that catches people out — it is how a stream is
    linked after the fact, and a parser written for `watch?v=` misses it
    entirely.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in ("youtu.be", "www.youtu.be"):
        return parsed.path.strip("/").split("/")[0]
    parts = [p for p in parsed.path.split("/") if p]
    if parts and parts[0] in ("live", "embed", "shorts") and len(parts) > 1:
        return parts[1]
    return (parse_qs(parsed.query).get("v") or [""])[0]


def start_seconds(url: str) -> Optional[int]:
    """`?t=7435s` — where in a two-hour stream the segment actually is.

    Kept because it is the difference between a citation and a scavenger hunt.
    """
    raw = (parse_qs(urlparse(url).query).get("t") or [""])[0]
    match = re.match(r"^(\d+)s?$", raw)
    return int(match.group(1)) if match else None


def kind_from(title: str, venue: str = "", default: str = "article") -> str:
    """What kind of thing this is, when the title says so.

    "Executive Keynote by Alex Rivera, Global Field Architect, Northwind" is a
    keynote, and filing it as an article because it arrived over HTTP would be
    the tool ignoring what it was told.
    """
    haystack = "{} {}".format(title or "", venue or "")
    for kind, pattern in _KINDS:
        if pattern.search(haystack):
            return kind
    return default


def venue_from_host(hostname: str) -> str:
    """A readable name from a hostname, for when the page does not give one.

    trafilatura falls back to the domain, so a content hub comes back as
    "explore.northwind.com" — true, and not a venue anybody would write on a
    résumé. This drops a marketing subdomain and the TLD and capitalizes what
    is left: northwind.
    """
    parts = [p for p in (hostname or "").lower().split(".") if p]
    while parts and parts[0] in _SUBDOMAINS:
        parts = parts[1:]
    # The first part left is the name. Walking in from the *end* to drop the
    # TLD reads as the obvious approach and gets "go.acme.co.uk" wrong — it
    # lands on "co", because a two-part TLD is one part longer than the rule
    # assumed. Coming from the front needs no idea how long a TLD is.
    name = parts[0] if parts else ""
    return name.replace("-", " ").title()


def looks_like_chrome(text: str) -> bool:
    """Whether an extraction is a page's furniture rather than its content.

    The case that prompted this: a PathFactory hub returned 965 characters that
    were eight *other* items' headlines — "Case Study: McDonald's Customer
    Story", "Report: Gartner Magic Quadrant". Handed to the fact extractor,
    that becomes achievements belonging to nobody.

    Nothing downstream can tell the difference, because it is well-formed text
    of about the right size. So it has to be caught here.
    """
    body = (text or "").strip()
    if len(body) < MIN_ARTICLE_CHARS:
        return True
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if len(lines) >= 6 and sum(len(ln) for ln in lines) / len(lines) < 45:
        # Many short lines is a list of headings, whatever its total length.
        return True
    return len(_LISTING.findall(body)) >= 3


def _hms(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return "{}:{:02d}:{:02d}".format(hours, minutes, secs) if hours else "{}:{:02d}".format(minutes, secs)


def _youtube(url: str) -> Dict[str, Any]:
    """Title and channel, via the documented oEmbed endpoint.

    No transcript, and no pretending otherwise. The alternative is the Data API,
    which needs a key and a quota for something a person does a handful of times
    a year.
    """
    try:
        response = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": url, "format": "json"},
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT, follow_redirects=True)
        response.raise_for_status()
        data = response.json()
    except Exception as exc:                       # noqa: BLE001
        raise SourceError("YouTube did not answer for that link: {}".format(exc)) from exc

    at = start_seconds(url)
    return {
        "url": url,
        "title": (data.get("title") or "").strip(),
        "venue": (data.get("author_name") or "").strip(),
        "kind": "interview",
        "happened_on": "",          # oEmbed carries no date
        "text": "",
        "starts_at": _hms(at) if at else "",
        "note": (
            "YouTube gives a title and a channel and no transcript. Paste the "
            "transcript below if you have one — the speaking is where anything "
            "worth recording actually is."
            + (" Your segment starts at {}.".format(_hms(at)) if at else "")
        ),
    }


def _article(url: str) -> Dict[str, Any]:
    html = fetch_page(url)

    try:
        import trafilatura                          # noqa: PLC0415 - heavy, and optional
    except ImportError as exc:                      # pragma: no cover - present in the image
        raise SourceError("trafilatura is not installed here") from exc

    text = trafilatura.extract(html, include_comments=False) or ""
    meta = trafilatura.extract_metadata(html)
    title = (getattr(meta, "title", "") or "").strip()
    # Publishers append their own name to every title. It is already the venue.
    site = (getattr(meta, "sitename", "") or "").strip()
    if site and title.endswith("| " + site):
        title = title[: -(len(site) + 2)].strip()
    if not site or "." in site.replace(" ", ""):
        site = venue_from_host(urlparse(url).hostname or "") or site

    chrome = looks_like_chrome(text)
    date = (getattr(meta, "date", "") or "").strip()
    return {
        "url": url,
        "title": title,
        "venue": site,
        "kind": kind_from(title, site),
        # The schema wants YYYY or YYYY-MM; trafilatura gives YYYY-MM-DD.
        "happened_on": date[:7] if re.match(r"^\d{4}-\d{2}", date) else "",
        # Withheld rather than passed on. Well-formed text of about the right
        # size is indistinguishable from an article to everything downstream,
        # so the only place this can be caught is here.
        "text": "" if chrome else text,
        "starts_at": "",
        "note": "" if (text and not chrome) else (
            "The page fetched, but what came back was the site's own navigation "
            "rather than the piece itself — a video page or a content hub "
            "usually does this. The title and venue above are still worth "
            "filing; paste a transcript below if you have one."
            if chrome and text else
            "The page fetched but no article text came out of it — some sites "
            "render everything client-side. Pasting the text below still works."
        ),
    }


def read(url: str) -> Dict[str, Any]:
    """What is at this URL. Never writes anything."""
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise InvalidUrl("that does not look like a link — http or https only")
    return _youtube(url) if is_youtube(url) else _article(url)
