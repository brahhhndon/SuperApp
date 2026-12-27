"""News sources for the Discoveries pipeline: Google News RSS for breadth,
plus a curated list of publisher feeds fetched directly for real article
text.

Google News RSS needs no signup or API key and returns genuinely on-target
results — real hits from Eater NY, The Infatuation, BKMAG, and Resy's own
editorial for "restaurant opening Greenpoint Brooklyn". But its <link> is a
news.google.com redirect that no server-side client can resolve (confirmed
live, repeatedly, with follow_redirects=True — it just lands back on the
same interstitial), and its <description> is only the headline restated. So
this source stays headline-only by construction, no matter how the pipeline
uses it.

The curated feeds below are different: they're the publisher's own domain,
so `link` is real and fetchable, and several embed the full article body
directly in the feed itself (see fetch_direct_feed's docstring). A prior
version of this docstring claimed Eater NY and Greenpointers were bot-
blocked — that was tested once, from a different network, and doesn't hold
today (verified live via scripts/check_article_sources.py: 25/27 publisher
domains reachable, 15/27 with a working feed). Bot-detection is commonly
IP-reputation-based; a result from one network doesn't generalize to another,
which is exactly why that script exists as a standing, rerunnable check.

This is news search, not a reservation platform — nothing here touches Resy,
OpenTable or Tock. See app/routers/discoveries.py for why that boundary
matters and stays put.
"""

import logging
from typing import List, Optional
from urllib.parse import quote_plus, urlparse
from xml.etree import ElementTree

import httpx
import trafilatura
from pydantic import BaseModel

from app.config import on_a_booking_platform
from core import page, page_text

log = logging.getLogger(__name__)

REQUEST_TIMEOUT = 15.0

# A dedicated, shorter timeout for the direct-source paths (a curated feed,
# or one article page fetched for body text) — a stalled fetch here just
# degrades one item to headline-only, not worth the same patience as the
# primary search fetch.
_DIRECT_FETCH_TIMEOUT = 8.0

# scripts/check_article_sources.py's reachability finding (25/27 publisher
# domains) is tied to this exact UA — swapping it for the honest
# "date-night-tracker" one below could reintroduce the bot-blocking that
# script ruled out. Only fetch_google_news_rss uses the honest UA; Google
# doesn't care, and there's no reason to pretend otherwise there.
_DIRECT_FETCH_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
_ATOM_NS = "http://www.w3.org/2005/Atom"


def _atom_tag(name: str) -> str:
    return "{{{}}}{}".format(_ATOM_NS, name)


class Article(BaseModel):
    title: str
    # A news.google.com redirect URL, not the publisher's own — confirmed by
    # testing, not assumed: it does not resolve via a plain server-side HTTP
    # follow (Google's redirect is client-side JS, which a bare fetch never
    # executes, so httpx just lands back on the same interstitial). That's
    # fine for what this field is actually for — a human clicking "source
    # link" in a real browser tab, where Google's own JS does the redirect
    # correctly. Don't "fix" this by trying to decode Google's URL scheme
    # server-side; it's undocumented and liable to change under you.
    #
    # For a curated-feed article, this is the publisher's own real link —
    # fetchable directly, no redirect problem.
    link: Optional[str] = None
    source: Optional[str] = None
    # The publisher's own domain, e.g. "https://ny.eater.com" — Google gives
    # this straight, no redirect involved. Unlike `link`, this is usable for
    # a direct fetch (of the domain, not this specific article).
    source_url: Optional[str] = None
    published_at: Optional[str] = None
    # Plain text, already stripped of markup — from the feed's own rich
    # content field (RSS <content:encoded>, Atom <content>) when present, or
    # backfilled by fetching the article page (see discoveries.py's
    # _enrich_body_text). None for every Google News article, always — that
    # source never has more than a headline.
    body_text: Optional[str] = None


def _strip_html(fragment: str) -> str:
    """The words of a feed's own <content>/<content:encoded> markup, on one line.
    Not used on raw article pages; that's trafilatura's job in fetch_article_body,
    where real boilerplate (nav, ads, related-posts) needs a real readability
    pass, not a strip."""
    return " ".join(page_text.strip_html(fragment).split())


def _xml_root(xml_text: str):
    """Parse, tolerating leading whitespace before the declaration.

    Real feeds ship it: Brooklyn Bridge Parents' search feed opens with five
    blank lines from a stray template newline, which a strict parser rejects
    outright with "XML or text declaration not at start of entity"."""
    try:
        return ElementTree.fromstring(xml_text.lstrip())
    except ElementTree.ParseError as exc:
        raise ValueError("Response was not valid XML: {}".format(exc))


def _parse_rss(xml_text: str) -> List[Article]:
    """Parses RSS 2.0 <channel><item> entries — Google News' own shape, and
    also what most WordPress-based publisher feeds use for the curated
    direct-source path (fetch_direct_feed)."""
    root = _xml_root(xml_text)

    articles: List[Article] = []
    for item in root.iterfind("./channel/item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        source_el = item.find("source")
        encoded = item.findtext("{{{}}}encoded".format(_CONTENT_NS))
        articles.append(
            Article(
                title=title,
                link=(item.findtext("link") or "").strip() or None,
                source=(source_el.text or "").strip() if source_el is not None and source_el.text else None,
                source_url=(source_el.get("url") or "").strip() or None if source_el is not None else None,
                published_at=(item.findtext("pubDate") or "").strip() or None,
                body_text=_strip_html(encoded) if encoded else None,
            )
        )
    return articles


def _parse_atom(xml_text: str) -> List[Article]:
    """Parses Atom 1.0 <feed><entry> entries — Eater NY's own feed format.
    published_at here is ISO 8601 (<published> or <updated>), unlike RSS's
    RFC822 <pubDate> — see discoveries.py's _parse_published_at, which tries
    both formats for exactly this reason."""
    root = _xml_root(xml_text)

    articles: List[Article] = []
    for entry in root.iterfind(_atom_tag("entry")):
        title = (entry.findtext(_atom_tag("title")) or "").strip()
        if not title:
            continue

        link = None
        link_els = entry.findall(_atom_tag("link"))
        for link_el in link_els:
            if link_el.get("rel") in (None, "alternate"):
                link = link_el.get("href")
                break
        if link is None and link_els:
            link = link_els[0].get("href")

        published_at = (
            entry.findtext(_atom_tag("published")) or entry.findtext(_atom_tag("updated")) or ""
        ).strip() or None

        raw_body = entry.findtext(_atom_tag("content")) or entry.findtext(_atom_tag("summary"))

        articles.append(
            Article(
                title=title,
                link=link,
                published_at=published_at,
                body_text=_strip_html(raw_body) if raw_body else None,
            )
        )
    return articles


def fetch_google_news_rss(query: str, limit: int = 15) -> List[Article]:
    """One tier's worth of results for one query. Raises on a genuine fetch
    failure (network, non-200, bad XML) — callers decide how to handle a
    single tier failing without aborting the whole run."""
    url = "https://news.google.com/rss/search?q={}&hl=en-US&gl=US&ceid=US:en".format(
        quote_plus(query)
    )
    response = httpx.get(
        url,
        timeout=REQUEST_TIMEOUT,
        headers={"User-Agent": "Mozilla/5.0 (compatible; date-night-tracker/1.0)"},
    )
    response.raise_for_status()
    articles = _parse_rss(response.text)
    return articles[:limit]


class OnAPlatform(ValueError):
    """The address is a booking platform's, which nothing here asks."""


def _refuse_platforms(url: str) -> None:
    if on_a_booking_platform(url):
        raise OnAPlatform("not fetched: {} is on a booking platform".format(url))


def fetch_direct_feed(url: str, limit: int = 15) -> List[Article]:
    """One curated publisher's own feed, RSS or Atom — sniffed by root tag
    after one fetch, dispatched to _parse_rss/_parse_atom accordingly.
    Raises the same way fetch_google_news_rss does (network, non-200, bad
    XML, unrecognized root) so the caller can isolate one feed's failure
    from the rest of the curated list.

    These feeds carry no per-item <source> (unlike Google's aggregator
    feed), so source/source_url are backfilled here from the feed's own
    channel/feed title and the feed URL's own domain.
    """
    # Each hop is refused on its own: every caller of this runs on a schedule,
    # and a publisher feed that moves onto a booking platform's blog must not
    # take the request there with it.
    _refuse_platforms(url)
    got = page.read(url, max_bytes=_MAX_FEED_BYTES, timeout=_DIRECT_FETCH_TIMEOUT, redirects=_MAX_REDIRECTS,
                    headers={"User-Agent": _DIRECT_FETCH_UA}, on_redirect=_refuse_platforms).ok()
    url, text = got.url, got.text

    root = _xml_root(text)

    if root.tag == "rss":
        articles = _parse_rss(text)
        feed_title = (root.findtext("./channel/title") or "").strip() or None
    elif root.tag == _atom_tag("feed"):
        articles = _parse_atom(text)
        feed_title = (root.findtext(_atom_tag("title")) or "").strip() or None
    else:
        raise ValueError("Unrecognized feed format (root tag {!r})".format(root.tag))

    parsed = urlparse(url)
    domain = "{}://{}".format(parsed.scheme, parsed.netloc)
    for article in articles:
        if article.source is None:
            article.source = feed_title
        if article.source_url is None:
            article.source_url = domain

    return articles[:limit]


def search_publisher_feed(domain: str, query: str, limit: int = 5) -> List[Article]:
    """Ask one publisher's own site search, as a feed.

    WordPress exposes any search as RSS (`/?s=<q>&feed=rss2`), and those
    results carry real article links plus <content:encoded> bodies — both of
    which Google News structurally cannot give us, since its links are
    unresolvable redirects and it never ships article text. That makes this
    the only route to an actual opening date for a restaurant whose coverage
    has already scrolled out of the publisher's main feed.

    Raises like the other fetchers; callers isolate one publisher's failure.
    Non-WordPress publishers simply fail here (404, or HTML where XML was
    expected) and are skipped — Eater, Time Out and Gothamist all do."""
    url = "{}/?s={}&feed=rss2".format(domain.rstrip("/"), quote_plus(query))
    articles = fetch_direct_feed(url, limit=limit)
    # fetch_direct_feed backfills source from the channel title, which for a
    # search feed is "You searched for <query> - <Publisher>". Use the
    # publisher's own domain instead; the query isn't provenance.
    publisher = urlparse(domain).netloc
    for article in articles:
        article.source = publisher
    return articles


_MAX_REDIRECTS = 5


# An article page comes from a search hit or a feed's link, so its size and
# its pace are a stranger's. City caps its own fetches at 2 MB
# too; a real article is far smaller, and a whole feed can be larger. The
# deadline covers the whole fetch, redirects included: httpx's timeout is per
# read, so a page that drips a byte every few seconds would otherwise hold
# the scheduled discovery thread for as long as it liked. It is checked
# between reads, so it can run over by at most one read timeout.
_MAX_ARTICLE_BYTES = 2_000_000
_MAX_FEED_BYTES = 8_000_000
_ARTICLE_DEADLINE_SECONDS = 30.0


def fetch_article_body(url: str) -> Optional[str]:
    """Best-effort only — unlike the two fetchers above, this never raises.
    Any failure (network error, non-200, trafilatura finding nothing usable,
    a link or a redirect to a private address, a page over the size cap or
    the deadline) returns None, so one dead article page degrades that item
    to headline-only rather than failing the whole batch it's part of.

    A booking platform's page (Resy, OpenTable, Tock, SevenRooms, their blogs
    included) is never fetched, nor is a redirect to one. Every caller runs
    on a schedule or reads the open web on the owner's behalf, and the
    owner's rule is that nothing scheduled asks a platform; Check now reaches
    them through core.availability, never through here."""
    try:
        _refuse_platforms(url)
        got = page.read(url, max_bytes=_MAX_ARTICLE_BYTES, timeout=_DIRECT_FETCH_TIMEOUT,
                        seconds=_ARTICLE_DEADLINE_SECONDS, redirects=_MAX_REDIRECTS,
                        headers={"User-Agent": _DIRECT_FETCH_UA}, on_redirect=_refuse_platforms).ok()
        return trafilatura.extract(got.text, include_comments=False) or None
    except (page.PageError, OnAPlatform) as exc:
        log.warning("article body not read: %s: %s", url, exc)
        return None
    except Exception:
        log.warning("article body fetch/extract failed for %s", url, exc_info=True)
        return None
