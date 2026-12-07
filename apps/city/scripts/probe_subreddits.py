#!/usr/bin/env python3
"""Ask reddit which of these subreddits exist, rather than assuming.

    python3 apps/city/scripts/probe_subreddits.py            # what BOROUGHS configures
    python3 apps/city/scripts/probe_subreddits.py a b c      # candidates

Every subreddit in `BOROUGHS` was admitted by this answering 200 with a real
feed. A subreddit name is the easiest thing here to get plausibly wrong, and the
cost of being wrong is invisible: `_fetch_reddit` treats an error as a quiet
subreddit, so a 404 reads as "nobody posted about events" forever.

**It is slow on purpose.** Anonymous reddit RSS throttles hard — at roughly nine
requests a minute, ten of fifteen candidates came back 429. The gap below is
wider than the app's own `REDDIT_REQUEST_GAP_SECONDS` because this asks about
subreddits nobody has cached, and a 429 here is indistinguishable from a
subreddit that does not exist, which is exactly the confusion the script exists
to remove. A 429 is reported as unverified, never as absent.
"""

import asyncio
import re
import sys

import httpx

UA = "nyc-today/1.0 (neighborhood events app)"
GAP_SECONDS = 18
RETRY_GAP_SECONDS = 25


async def probe(client, sub: str) -> dict:
    url = ("https://www.reddit.com/r/%s/search.rss"
           "?q=event&restrict_sr=1&sort=new&limit=10" % sub)
    row = {"sub": sub, "status": "-", "items": 0, "newest": "", "verdict": "?"}
    for attempt in (1, 2):
        try:
            resp = await client.get(url, headers={"User-Agent": UA}, timeout=20)
        except Exception as exc:
            row["status"] = "ERR"
            row["newest"] = "%s: %s" % (type(exc).__name__, str(exc)[:40])
            return row
        row["status"] = resp.status_code
        if resp.status_code == 429 and attempt == 1:
            await asyncio.sleep(RETRY_GAP_SECONDS)
            continue
        break

    if row["status"] == 429:
        row["verdict"] = "unverified (rate limited)"
        return row
    if row["status"] == 404:
        row["verdict"] = "ABSENT"
        return row
    if row["status"] != 200:
        row["verdict"] = "unverified"
        return row

    entries = re.findall(r"<entry>(.*?)</entry>", resp.text, re.S)
    row["items"] = len(entries)
    if entries:
        match = re.search(r"<title>(.*?)</title>", entries[0], re.S)
        if match:
            row["newest"] = re.sub(r"<!\[CDATA\[|\]\]>", "", match.group(1)).strip()[:48]
    row["verdict"] = "ok" if entries else "live but no event posts"
    return row


async def main(subs):
    print("probing %d subreddit(s), ~%ds apart to stay under the rate limit\n"
          % (len(subs), GAP_SECONDS))
    head = "%-22s %7s %6s  %-26s %s" % ("subreddit", "status", "items", "verdict", "newest")
    print(head)
    print("-" * len(head))
    rows = []
    async with httpx.AsyncClient(follow_redirects=True) as client:
        for i, sub in enumerate(subs):
            row = await probe(client, sub)
            rows.append(row)
            print("%-22s %7s %6d  %-26s %s" % (
                row["sub"], row["status"], row["items"], row["verdict"], row["newest"]),
                flush=True)
            if i < len(subs) - 1:
                await asyncio.sleep(GAP_SECONDS)

    ok = [r for r in rows if r["verdict"] == "ok"]
    absent = [r for r in rows if r["verdict"] == "ABSENT"]
    unverified = [r for r in rows if r["verdict"].startswith("unverified")]
    print("\n%d ok, %d absent, %d unverified." % (len(ok), len(absent), len(unverified)))
    if unverified:
        print("Unverified is not absent — rerun those alone, with a longer gap.")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])
        import city

        seen, args = set(), []
        for cfg in city.BOROUGHS.values():
            names = list(cfg.get("reddit_subs") or [])
            names += [n["sub"] for n in cfg["neighborhoods"].values() if n.get("sub")]
            for name in names:
                if name.lower() not in seen:
                    seen.add(name.lower())
                    args.append(name)
    asyncio.run(main(args))
