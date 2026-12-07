#!/usr/bin/env python3
"""Tests whether Discoveries could read real article text instead of just
headlines — and if so, where the best version of that text actually lives.

Why this exists: Google News RSS's own <link> is a client-side JS redirect
that a plain HTTP client can never resolve (confirmed again while writing
this — a follow_redirects=True GET just lands back on news.google.com), and
its <description> is only the headline restated. Neither gives more detail
than the title already has. But the *publisher's own* RSS feed is a
different story — no Google redirect involved, since it's their own domain
— and for at least one real source (Eater NY) that feed's own <content>
field turned out to contain the full article body, complete with individual
restaurant names, opening dates, and neighborhoods a headline never carries.

This script surfaces real, per-publisher article URLs the same way
Discoveries does (a live Google News query, for the domains this app
actually cares about), then tests each publisher's own site directly:
whether it's reachable at all, whether it exposes an RSS/Atom feed, and how
much real text is in that feed versus needing a second fetch of the article
page itself.

Run this from wherever the real pipeline runs (the actual server, not a dev
sandbox) — bot-detection is commonly IP-reputation-based, so a "blocked"
result from a cloud sandbox doesn't necessarily hold from a home connection,
and a "reachable" one here doesn't guarantee it holds elsewhere either.

Usage:
    python3 scripts/check_article_sources.py
"""

import re
import sys
from xml.etree import ElementTree

sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])

import httpx  # noqa: E402

from app.config import settings  # noqa: E402
from app.services.news_search import fetch_google_news_rss  # noqa: E402

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_TIMEOUT = 15.0

_FEED_PATHS = ["/feed/", "/rss/index.xml", "/rss.xml", "/feed", "/rss/", "/atom.xml"]

_ATOM_NS = "http://www.w3.org/2005/Atom"


def _get(url: str) -> httpx.Response:
    return httpx.get(url, timeout=_TIMEOUT, follow_redirects=True, headers={"User-Agent": _USER_AGENT})


def _plain_text(html_fragment: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", html_fragment, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _discover_domains() -> dict:
    """Real (source_name -> source_url) pairs, from a live query — the exact
    set of publishers Discoveries' Google News search actually surfaces
    today, not a guessed list."""
    domains = {}
    for query in (
        settings.discovery_query_greenpoint,
        settings.discovery_query_brooklyn,
        settings.discovery_query_manhattan,
    ):
        try:
            for article in fetch_google_news_rss(query, limit=settings.discovery_articles_per_tier):
                if article.source_url and article.source not in domains:
                    domains[article.source] = article.source_url
        except Exception as exc:
            print("  (query {!r} failed: {})".format(query, exc))
    return domains


def _try_feed(domain: str) -> dict:
    """First working feed URL for a domain, with a read on how much real
    text it carries per entry — an RSS <description>/<content:encoded>, an
    Atom <summary>/<content>, or nothing usable at all."""
    for path in _FEED_PATHS:
        url = domain.rstrip("/") + path
        try:
            r = _get(url)
        except Exception:
            continue
        if r.status_code != 200:
            continue
        try:
            root = ElementTree.fromstring(r.text)
        except ElementTree.ParseError:
            continue

        items = root.findall("./channel/item")
        fmt = "rss"
        if not items:
            items = root.findall("{{{}}}entry".format(_ATOM_NS))
            fmt = "atom"
        if not items:
            continue

        first = items[0]
        if fmt == "rss":
            link = first.findtext("link")
            body = (
                first.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
                or first.findtext("description")
                or ""
            )
        else:
            link_el = first.find("{{{}}}link".format(_ATOM_NS))
            link = link_el.get("href") if link_el is not None else None
            body = (
                first.findtext("{{{}}}content".format(_ATOM_NS))
                or first.findtext("{{{}}}summary".format(_ATOM_NS))
                or ""
            )

        return {
            "feed_url": url,
            "format": fmt,
            "item_count": len(items),
            "sample_link": link,
            "sample_text_chars": len(_plain_text(body)),
        }
    return {}


def main() -> int:
    print("Finding the publishers Discoveries' searches actually surface...\n")
    domains = _discover_domains()
    if not domains:
        print("No sources found — check network access before going further.")
        return 1

    print("{} distinct sources found. Testing each one directly:\n".format(len(domains)))

    reachable = 0
    with_feed = 0
    with_real_content = 0

    for name, domain in sorted(domains.items()):
        print("=== {} ({}) ===".format(name, domain))
        try:
            home = _get(domain)
            print("  homepage: {} ({} bytes)".format(home.status_code, len(home.content)))
            if home.status_code == 200:
                reachable += 1
        except Exception as exc:
            print("  homepage: unreachable — {}".format(exc))
            print()
            continue

        feed = _try_feed(domain)
        if not feed:
            print("  feed: none found at the common paths")
        else:
            with_feed += 1
            verdict = (
                "rich — likely enough to extract real names/dates without another fetch"
                if feed["sample_text_chars"] > 800
                else "thin — a teaser only, would need the article link fetched separately"
            )
            if feed["sample_text_chars"] > 300:
                with_real_content += 1
            print(
                "  feed: {} ({}, {} items) — sample entry has {} chars of text: {}".format(
                    feed["feed_url"], feed["format"], feed["item_count"],
                    feed["sample_text_chars"], verdict,
                )
            )
            print("    sample article link: {}".format(feed["sample_link"]))
        print()

    print("--- Summary ---")
    print("{}/{} publisher sites reachable at all".format(reachable, len(domains)))
    print("{}/{} exposed a working feed at a standard path".format(with_feed, len(domains)))
    print("{}/{} of those feeds carry real body text, not just a headline-length teaser".format(
        with_real_content, len(domains)
    ))
    print()
    print("A publisher reachable with a rich feed can be read directly, bypassing Google")
    print("News' headline-only limit entirely for that source. One reachable but with only")
    print("a thin feed still gives a real, direct article link (no Google redirect problem)")
    print("worth fetching on its own. One unreachable stays headline-only, same as today.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
