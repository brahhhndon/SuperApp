#!/usr/bin/env python3
"""Ask a candidate feed whether it is real, rather than assuming it is.

Every hyperlocal source in `sources_registry.py` was admitted by this script
answering yes. That is the point: a plausible-looking feed URL is the easiest
thing in this estate to invent, and an invented one fails exactly like a quiet
news day — `_fetch_feed_blog` catches its own errors, so the source reports
zero events and nothing says why.

    python3 apps/city/scripts/probe_feeds.py                 # the registry
    python3 apps/city/scripts/probe_feeds.py URL [URL ...]   # candidates

What it reports per feed, because each answers a different question:

  status        a 404 is the wrong URL; a 403 is the right URL refusing a bot
  kind          rss / atom / json / html — html means it is a page, not a feed
  items         zero items is a feed that exists and carries nothing
  newest        a feed last posted to in 2019 is dead without being broken
  chars/item    a prose source needs a body; a title-only feed cannot be read
  resolved      where the redirects ended — two feeds can be one feed

The last one is why this reports redirects rather than following them quietly.
Six Queens outlets — astoriapost, licpost, sunnysidepost, jacksonheightspost,
ridgewoodpost, foresthillspost — all redirect to `qns.com/feed/` with a
`utm_source` tag, and serve byte-identical items. They look like six
neighborhood papers and are one publisher's aliases, so registering them would
read one feed six times and spend six model calls on the same words. Nothing
about a per-URL probe says so; only comparing the resolved URLs across the batch
does.
"""

import asyncio
import re
import sys
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

UA = "nyc-today/1.0 (neighborhood events app)"     # no repo URL: it names the owner


def _kind(body: str, content_type: str) -> str:
    head = body[:2000].lower()
    if "<rss" in head or "<rdf" in head:
        return "rss"
    if "<feed" in head and "xmlns" in head:
        return "atom"
    if content_type.startswith("application/json") or head.lstrip().startswith(("{", "[")):
        return "json"
    if "<html" in head:
        return "html"
    return content_type.split(";")[0] or "?"


def _items(body: str) -> list:
    items = re.findall(r"<item\b.*?</item>", body, re.S | re.I)
    if items:
        return items
    return re.findall(r"<entry\b.*?</entry>", body, re.S | re.I)


def _newest(items: list) -> str:
    best = None
    for item in items[:20]:
        for tag in ("pubDate", "updated", "published", "dc:date"):
            m = re.search(r"<%s[^>]*>(.*?)</%s>" % (tag, tag), item, re.S | re.I)
            if not m:
                continue
            raw = re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1)).strip()
            for parse in (parsedate_to_datetime, datetime.fromisoformat):
                try:
                    dt = parse(raw)
                except Exception:
                    continue
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if best is None or dt > best:
                    best = dt
                break
    if best is None:
        return "?"
    days = (datetime.now(timezone.utc) - best).days
    return "%s (%sd)" % (best.date().isoformat(), days)


def _body_chars(items: list) -> int:
    """Median characters of prose per item — a title-only feed cannot be read."""
    sizes = []
    for item in items[:10]:
        for tag in ("content:encoded", "content", "description", "summary"):
            m = re.search(r"<%s[^>]*>(.*?)</%s>" % (re.escape(tag), re.escape(tag)),
                          item, re.S | re.I)
            if m:
                sizes.append(len(re.sub(r"<[^>]+>", "", m.group(1))))
                break
    if not sizes:
        return 0
    sizes.sort()
    return sizes[len(sizes) // 2]


def _fill_from_feed(row: dict, body: str, content_type: str = "") -> None:
    """Measure one feed's body into `row`.

    Shared by the ordinary path and the solved one on purpose: a second copy of
    this would drift, and then "it works through the solver" would be measured
    differently from "it works", which is the comparison the flag exists to make.
    """
    row["kind"] = _kind(body, content_type)
    items = _items(body)
    row["items"] = len(items)
    row["newest"] = _newest(items)
    row["chars"] = _body_chars(items)
    # The first few titles, so two feeds serving the same content are visible
    # even when neither redirects to the other.
    titles = []
    for item in items[:3]:
        match = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", item, re.S)
        if match:
            titles.append(match.group(1).strip()[:50])
    row["titles"] = tuple(titles)


async def _through_solver(client, solver: str, url: str) -> str:
    """One URL through a FlareSolverr-compatible solver. Returns the HTML."""
    resp = await client.post(
        solver.rstrip("/") + "/v1",
        json={"cmd": "request.get", "url": url, "maxTimeout": 45000},
        timeout=55,
    )
    resp.raise_for_status()
    body = resp.json()
    html = (body.get("solution") or {}).get("response") or ""
    if body.get("status") != "ok" or not html:
        raise RuntimeError(body.get("message") or "solver returned nothing")
    return html


async def probe(client, url: str, solver: str = "") -> dict:
    row = {"url": url, "status": "-", "kind": "-", "items": 0,
           "newest": "-", "chars": 0, "note": "", "resolved": url, "titles": (),
           "solved": False}
    try:
        resp = await client.get(url, headers={"User-Agent": UA}, timeout=25,
                                follow_redirects=True)
    except Exception as exc:
        row["note"] = "%s: %s" % (type(exc).__name__, str(exc)[:60])
        return row

    # A refusal, and a solver to ask. This is the question the flag exists for:
    # *would* routing this outlet through the solver bring it back? An outlet
    # returns to the registry on the strength of this answering yes, the same
    # way every other source was admitted.
    if solver and resp.status_code in (403, 503):
        try:
            text = await _through_solver(client, solver, url)
        except Exception as exc:
            row["status"] = resp.status_code
            row["note"] = "SOLVER FAILED: %s" % str(exc)[:50]
            return row
        row["status"] = resp.status_code
        row["note"] = "solved (was %d)" % resp.status_code
        row["solved"] = True
        _fill_from_feed(row, text)
        return row

    row["status"] = resp.status_code
    # Strip the tracking parameter so two aliases of one feed compare equal.
    row["resolved"] = re.sub(r"[?&]utm_[^&]*", "", str(resp.url)).rstrip("/")
    if str(resp.url).rstrip("/") != url.rstrip("/"):
        row["note"] = "redirected to " + str(resp.url)[:60]
    if resp.status_code != 200:
        return row
    _fill_from_feed(row, resp.text, resp.headers.get("content-type", ""))
    return row


async def main(urls, solver=""):
    limits = httpx.Limits(max_connections=8)
    async with httpx.AsyncClient(limits=limits) as client:
        rows = await asyncio.gather(*(probe(client, u, solver) for u in urls))

    head = "{:<52} {:>6} {:>5} {:>5} {:>16} {:>7}  {}".format(
        "feed", "status", "kind", "items", "newest", "chars", "note")
    print(head)
    print("-" * len(head))
    usable = 0
    for row in rows:
        # A solved row keeps the refusal as its status — that is the truth about
        # the outlet — so reachability is "200, or solved".
        reachable = row["status"] == 200 or row["solved"]
        ok = reachable and row["kind"] in ("rss", "atom") and row["items"] > 0
        usable += ok
        print("{:<52} {:>6} {:>5} {:>5} {:>16} {:>7}  {}{}".format(
            row["url"][-52:], row["status"], row["kind"], row["items"],
            row["newest"], row["chars"], "" if ok else "SKIP ", row["note"]))
    print("\n%s of %s answered as a live feed with items." % (usable, len(rows)))

    # Two URLs, one feed. See the note at the top of this file.
    groups = {}
    for row in rows:
        if row["status"] != 200:
            continue
        key = row["resolved"] or row["url"]
        groups.setdefault(key, []).append(row["url"])
    shared = {k: v for k, v in groups.items() if len(v) > 1}

    by_titles = {}
    for row in rows:
        if row["titles"]:
            by_titles.setdefault(row["titles"], []).append(row["url"])
    same_content = {k: v for k, v in by_titles.items()
                    if len(v) > 1 and v not in shared.values()}

    if shared or same_content:
        print("\nALIASES — these are not separate sources:")
        for target, aliases in shared.items():
            print("  %s\n    <- %s" % (target, "\n    <- ".join(aliases)))
        for _titles, aliases in same_content.items():
            print("  identical items, no redirect between them:\n    %s"
                  % "\n    ".join(aliases))
        print("  Registering these would read one feed several times and spend a "
              "model call per copy.")


if __name__ == "__main__":
    args = sys.argv[1:]

    # `--solver <url>` asks a second question of any feed that refuses: would it
    # come back through an anti-bot solver? Nothing is written anywhere — this
    # only answers whether re-admitting the outlet is worth doing, which is the
    # same evidence every other source in the registry was admitted on.
    solver = ""
    if "--solver" in args:
        i = args.index("--solver")
        solver = args[i + 1] if len(args) > i + 1 else ""
        del args[i:i + 2]
        if not solver:
            raise SystemExit("--solver needs a URL, e.g. --solver http://<server-ip>:8191")
    if not args:
        sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])
        from sources_registry import feed_urls
        args = feed_urls()
    asyncio.run(main(args, solver))
