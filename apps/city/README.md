# NYC Today

> **Part of SuperApp now.** It runs inside the one app (`server/main.py`), with its screens in `web/src/sections/city/`.
> The parts below on running and deploying it on its own are kept as history: use the
> [setup](../../docs/guide/setup.md) and [development](../../docs/guide/development.md) guides instead. How events are found,
> placed, merged and ranked is still as described.

Finds what's actually happening in a New York neighborhood on a given day, by
reading ten public event sources directly, which need no API key (Ticketmaster's is
optional). It also reads The Skint and neighborhood blogs, which are prose, so those two
need a model key.

A typical Saturday returns ~110 events, about 78% of them with a working link
and half with a photo.

## Filtering by place

Brooklyn is divided into 19 neighborhoods covering all 40 of its zip codes.
Zips deliberately overlap where reality does — 11206 is both Williamsburg and
Bushwick — so an event is matched against every neighborhood that claims its
zip rather than being filed under one arbitrarily.

Neighborhoods are **multi-select**, and picking one means everywhere inside it.
The zip pills underneath show the union across your selection, for narrowing
further. Selecting no neighborhood searches the whole borough.

Each event is placed server-side from, in order of confidence: its zip field, a
zip found in its address text, a neighborhood name in its address or venue, or —
for city permit rows that carry only a street segment — its community board.
That places about three quarters of results; the rest are genuinely unplaceable
("TBA", park programming with no address) and are excluded once a location
filter is active, because "in Williamsburg" has to actually mean it.

Counts are reported as shown-of-found, because sources are searched
borough-wide and a neighborhood filter can cut 191 results to 11. When a
location filter is on, the number of events hidden for having no usable address
is stated rather than left as an unexplained gap.

Cards show their date whenever the result set spans more than one day. Without
that, a weekend search made two nights of the same artist look like a duplicate.

## Merging duplicate listings

Three acts on one bill arrive from Do NYC as three separate events at the same
venue and start time, which reads as duplicates. Events sharing a venue, date,
start time and category collapse into one card, with the other acts listed as a
line-up. The same grouping catches a single show described differently by two
sources — "Metric @ Brooklyn Paramount" and "ALL THE FEELINGS TOUR with METRIC,
BROKEN SOCIAL SCENE" — where the fuller title wins and the terse one is dropped
rather than listed. Subreddit pseudo-venues, undated entries and implausibly
large groups are left alone.

Songkick supplies a full performer list while naming only the headliner in the
title, so the remaining acts are surfaced as a line-up too — "Sara Landry" gains
"with Boys Noize" instead of leaving it buried in the description.

---

## Boroughs

**Brooklyn is the only borough switched on today.** The other four have their
neighborhoods and only need `ENABLED_BOROUGHS`; until then the picker
shows them as *soon* and the API rejects them explicitly rather than quietly
returning something else.

Everything borough-specific — zip codes, park-ID prefixes, open-data names,
Eventbrite slugs, Dice URL tokens, Meetup localities, subreddits — lives in the
`BOROUGHS` table in `city.py`. Switching one on means setting
`ENABLED_BOROUGHS`.

```bash
ENABLED_BOROUGHS=brooklyn,queens
```

---

## Sources

| Source | Access | Notes |
|---|---|---|
| Luma | Public JSON feed | Biggest single source. Tech, creative and wellness events. |
| NYC Events | NYC Open Data (SODA) | Permitted street events — block parties, parades, farmers markets. |
| NYC Parks | Official programming RSS | Free public park programming, distinct from the permits table. |
| Do NYC | schema.org microdata | Date-addressed listing pages. |
| Dice.fm | Sitemap + per-event JSON-LD | See the note below. |
| Eventbrite | Embedded page state | Paginated — reading one page of ~49 was the largest coverage gap in the app. |
| Resident Advisor | Public GraphQL | Nightlife; NY metro filtered to the enabled boroughs. |
| Songkick | Paginated listing + JSON-LD | Its date filters don't work; pagination does. |
| Meetup | JSON-LD with date range | Low yield — its borough search returns mostly other boroughs. |
| Ticketmaster | Optional free API key | Barclays Center and other major venues. |
| The Skint | Page read by a model | Daily roundup. Needs a model key. |
| Neighborhood blogs | Pages read by a model | The registry in `city.py`. Needs a model key. |

**On Dice.fm:** their `/api/` paths are `Disallow` in robots.txt for every
agent, so those are not used. The sitemaps that robots.txt explicitly advertises
are used instead: event URLs are filtered by slug down to the enabled boroughs
on the requested date, and only that handful of public event pages is fetched.

**Retired:** Time Out NY — its remaining structured data is a page descriptor
with no event information, and it only ever produced undated editorial links.

Categories are assigned from schema.org's declared event type where a source
supplies one, and otherwise by scoring keyword matches on word boundaries, with
title matches weighted double. Anything that matches nothing becomes **Other**
rather than being folded into a real category, so a failure to classify stays
visible instead of quietly inflating Arts.

Ranking blends how complete a listing is with how well attended it is. Do NYC,
Luma and Resident Advisor publish attendance; the other seven don't, so raw
counts are useless across sources and each event is ranked against others from
the same source. Sources with no signal sit at a neutral midpoint rather than
zero, or ordering would collapse into "which platform reports RSVPs".

Scrapers rot. Four of these broke between the app being written and being
audited. Every fetcher fails independently and silently, so a break costs
coverage rather than the whole search — which is why **`/api/health/sources`**
exists: it records what each source returned on every search and compares its
recent yield against its own trailing median, so a scraper that quietly dies
stops looking like a quiet Tuesday.

```bash
curl -s localhost:5050/api/health/sources | python3 -m json.tool
```

Only near-term searches count, because Luma's feed thins out past about three
weeks and the Parks RSS runs a fortnight ahead — a September search returns
nothing from either and would report healthy scrapers as dead. Nothing is judged
until a source has a handful of recorded runs, so a fresh deployment reports
"not enough history" rather than raising alarms on its first search.

Reddit is no longer asked: it ended its subreddit feeds in November 2026.

---

## Running locally

```bash
pip install -r requirements.txt && python3 city.py
```

Then open <http://localhost:5050>.

---

## Deploying on Unraid behind Cloudflare Tunnel

### 1. Prerequisites

**Keep everything under `/mnt/`.** Unraid's root filesystem is a RAM disk
rebuilt on every boot, so anything in `/root`, `/tmp` or `/home` is erased when
the server restarts — and Docker will create a bind-mount directory there
without complaint, so it looks fine until the first reboot takes the saved
digests with it. Use `<appdata-path>/nyc-today`.

- **`docker compose`** — not on stock Unraid. Install **Compose Manager** from
  the *Apps* tab (Community Applications); prefer *Compose Manager Plus*, as the
  original is deprecated.
- **`git`** — not on stock Unraid either; it comes from the **NerdTools**
  plugin. Enable the `git` package under *Settings → NerdTools*.

Verify both before continuing:

```bash
docker compose version
git --version
```

### 2. Clone

The repo is private, so git needs a credential. Create a **fine-grained** token
at <https://github.com/settings/personal-access-tokens> scoped to *only* this
repository, with **Contents: Read-only** and no other permission.

```bash
cd <appdata-path>
git clone https://YOUR_TOKEN@github.com/<you>/nyc-today.git
cd nyc-today
```

Putting the token in the remote URL writes it to `.git/config` inside the repo,
which lives on `/mnt/` and therefore survives reboots — so `git pull` keeps
working unattended. The usual `credential.helper store` writes to `/root` and
would be wiped on restart. The trade-off is a plaintext token on the server,
which is why it is scoped read-only to a single repository.

If you would rather keep no credential on the box, copy the project over the
`appdata` SMB share instead and re-copy it whenever you want to update.

### 3. Build and start

From the project directory on the server:

```bash
cp .env.example .env
```

**`SECRET_KEY` is no longer needed, and this file used to say otherwise.** It
set Flask's `app.secret_key`, which signs Flask's *session* cookie — and nothing
here ever used a session. The anonymous digest id is written and read verbatim,
so the key never affected whether digests survived a restart. With Flask gone it
is unambiguously dead. Leaving it in an existing `.env` is harmless.

Then create the digest directory with ownership the container can write to.
Unraid shares are `nobody:users` (99:100) and the container runs as that pair,
so a mismatch here means digests fail to save:

```bash
mkdir -p data/digests && chown -R 99:100 data
```

The whole `data` directory is mounted, not just `digests` — the source-health
database lives beside it.

If your host uses different ids, set `PUID`/`PGID` in `.env` to match. Then:

```bash
docker compose up -d --build
docker compose logs -f
```

Look for Gunicorn reporting `Booting worker` with no traceback after it.

If you see `Permission denied: '/.gunicorn'`, the image predates the fix for it.
The container runs as a bare uid with no passwd entry, so `HOME` resolves to `/`
and Gunicorn 26 cannot write its control-server state there. `git pull` and
rebuild — the Dockerfile now supplies a writable `HOME`.

The container binds to `127.0.0.1:5050` by design — it is not reachable from the
LAN, only through the tunnel. See the security note below for why that matters.

### 4. Add a hostname to your existing tunnel

In the Cloudflare Zero Trust dashboard, under **Networks → Tunnels**, edit the
tunnel already serving your other apps and add a public hostname:

| Field | Value |
|---|---|
| Subdomain | `nyc` (or whatever you like) |
| Domain | your domain |
| Service type | `HTTP` |
| URL | `localhost:5050` |

If `cloudflared` runs in its own container rather than on the host, it cannot
reach a loopback-bound app. Set these in `.env` — not in `docker-compose.yml`,
or every future `git pull` will conflict with your edit:

```bash
BIND_ADDR=0.0.0.0
TRUST_CF_ACCESS_HEADER=false
```

and point the tunnel at `http://<unraid-lan-ip>:5050`.

The second line matters. Publishing the port exposes the app to your whole LAN,
and anything that can reach it directly can forge the header Cloudflare Access
uses to say who you are. Turning trust off is not a loss of privacy — people
still get their own digests, keyed to an anonymous per-browser cookie instead of
a login. What you lose is digests following someone between browsers.

**The better option**, if you want to keep Access identity working: put both
containers on one Docker network and publish no port at all.

```bash
docker network create tunnel
docker network connect tunnel <your-cloudflared-container>
```

Then follow the commented block at the bottom of `docker-compose.yml` and point
the tunnel at `http://nyc-today:5050`. Nothing is exposed to the LAN, so
`TRUST_CF_ACCESS_HEADER=true` stays honest.

### 5. Put Access in front of it

Under **Access → Applications**, add a self-hosted application for that hostname
and add a policy — allow specific emails, or your whole domain. Cloudflare
handles the login; the app contains no auth code.

By default Access emails a one-time PIN. To use real SSO instead, add a login
method under **Settings → Authentication** — Google, GitHub, Microsoft/Entra,
Okta, LinkedIn and Facebook are supported natively, and anything speaking OIDC
or SAML works through the generic options. Google needs an OAuth client from
Google Cloud Console; GitHub needs an OAuth App. Then select the provider on the
application's **Authentication** tab; several can be enabled at once, and
leaving one-time PIN on is a useful fallback.

Apple is not a native option. Sign in with Apple can be wired up through
generic OIDC, but it requires a paid Apple Developer account.

Whichever provider you use, no app change is needed — see below.

### 6. Confirm identity is reaching the app

Log in through the public hostname, save a digest, then look at the directory
names:

```bash
ls data/digests/
```

`u_<hash>` means the Access email is coming through and digests are keyed to
real logins. `a_<hash>` means it fell back to an anonymous browser cookie — the
Access policy isn't applied to that hostname, or you reached the app without
going through the tunnel. An empty directory means the write failed, which is
almost always the ownership step above.

---

## Updating

```bash
cd <appdata-path>/nyc-today
git pull
docker compose up -d --build
```

Saved digests live in `data/digests` on the host, not inside the image, so they
survive rebuilds, restarts and `docker compose down`.

---

## How multiple people share one instance

Searches are stateless. Every request carries its own filters, and API keys live
in the browser's `localStorage` and are never stored server-side, so two people
searching at the same time cannot interfere with each other.

**Saved digests are per-person.** Behind Access, identity comes from the
verified email Cloudflare injects, hashed into a directory name. Not every
provider supplies one — GitHub accounts can keep their address private — so the
stable `sub` claim from the Access token is used as a fallback, which keeps
social logins from silently dropping to a per-browser identity. Without Access
at all, each browser gets an anonymous signed cookie. Either way you only ever
list and read your own digests.

The token's signature is not verified when reading that claim, deliberately: it
names a directory and nothing more, and it is trusted under exactly the same
assumption as the email header beside it — that the request arrived through the
tunnel. Access has already decided whether the person may enter.

**Search results are shared on purpose.** Two people asking for the same
neighborhood and day hit one cached result rather than triggering two rounds of
upstream fetching. That shared cache is the main thing keeping this deployment
from being rate-limited.

### Why one worker and many threads

A single search fans out to roughly 18 threads and 20+ outbound requests. The
result cache and the 6 MB Dice sitemap cache live in process memory, so extra
Gunicorn workers would each keep a separate copy and multiply upstream traffic.
One worker with 16 threads keeps a single shared cache, and the workload is
network-bound anyway. `MAX_CONCURRENT_SEARCHES` caps how many searches run at
once so a burst of users can't get the server's IP blocked by Reddit, Dice or
Meetup.

---

## Configuration

All optional.

| Variable | Default | Purpose |
|---|---|---|
| `TRUST_CF_ACCESS_HEADER` | `false` | Use the Cloudflare Access email as identity. See the security note. |
| `COOKIE_SECURE` | `false` | Send cookies over HTTPS only. `true` behind the tunnel. |
| `ALLOW_CORS` | `true` | `false` when browser and API share an origin. |
| `DIGEST_DIR` | `./digests` | Where digests are written. |
| `ENABLED_BOROUGHS` | `brooklyn` | Comma-separated borough keys to search. |
| `CACHE_TTL_SECONDS` | `900` | Shared result cache lifetime. Keyed on borough and date, so switching neighborhoods costs nothing. |
| `EVENTBRITE_MAX_PAGES` | `5` | Result pages to read per search, 20 events each. Lower it if Eventbrite starts returning 429. |
| `POPULARITY_WEIGHT` | `4.0` | How strongly attendance affects ranking. Higher crowds out sources that publish no counts. |
| `HEALTH_MIN_RUNS` | `5` | Runs recorded before a source can be reported broken rather than unknown. |
| `HEALTH_MAX_DATE_OFFSET_DAYS` | `14` | Only searches this near record health. Several sources cover a limited window by design, so a far-future search is not a fair test of them. |
| `HEALTH_DB` | next to digests | SQLite file holding per-source yield history. |
| `MAX_CONCURRENT_SEARCHES` | `3` | Simultaneous searches allowed. |
| `RATE_LIMIT_SEARCHES` | `20` | Searches per IP per window. |
| `RATE_LIMIT_WINDOW_SECONDS` | `300` | Rate limit window. |
| `PUID` / `PGID` | `99` / `100` | User the container runs as. Must be able to write the digests volume. |

### Security note on `TRUST_CF_ACCESS_HEADER`

`Cf-Access-Authenticated-User-Email` is only meaningful if the request genuinely
came through the tunnel. Anything that can reach the container directly can set
that header by hand and read another person's digests. Only enable it while the
container is bound to loopback (or otherwise unreachable except via
`cloudflared`). It defaults to off.

---

## Optional API keys

Both are entered in the browser and stored only there.

- **OpenRouter** — does not find more events. It ranks the ones already found and
  writes a short read on the day. The model receives only titles, venues, times
  and prices, is instructed not to invent anything, and its output indices are
  validated against the real result set. Any failure falls back to the unranked
  results.
- **Ticketmaster** — free key that adds Barclays Center and other major venues.
