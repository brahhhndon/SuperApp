# Date Night Tracker

> **Part of SuperApp now.** It runs inside the one app (`server/main.py`), its screens are in
> `web/src/sections/dining/`, and it shares the app's container, access check, tests and CI. The parts below on running,
> deploying, access and CI on its own describe the standalone app it began as and are kept as history: use the
> [setup](../../docs/guide/setup.md) and [development](../../docs/guide/development.md) guides instead. The booking model
> described here is still the one in use.

Which evenings are free, which NYC restaurants you can still realistically get on
each one, and what a real 6–8 PM check actually found. Self-hosted,
one SQLite file.

This replaces the Claude.ai artifact prototype (`date-night-tracker-v9.jsx`) —
same logic, same look, but with real persistence, a real calendar sync, and a
place to record what live checks turn up.

---

## What it does and does not do with the platforms

**It reads availability when you ask, and nothing else.** Rewritten on
2026-10-21 at the owner's request; until then this section said the app never
contacts Resy, OpenTable or Tock at all.

- **Check now** on a restaurant's night asks the platform what is open for
  that date and party size, through `core/availability.py`, and records the
  answer as a scan (`checked_by = "live"`). For six hours that answer replaces
  the estimated verdict on the card.
- **Read-only.** It never holds, books, pays or cancels. The booking tokens a
  platform returns with each slot are dropped before anything stores them.
- **Anonymous.** No account, no cookies, no sign-in: it sends what the
  platform's own website sends to a visitor who isn't logged in, so nothing it
  does can touch your account.
- **One click, one check.** No job, no queue, no polling. Nothing asks a
  platform unless a person pressed the button.
- **Resy and OpenTable.** Resy is asked directly. OpenTable refuses requests
  from servers (Akamai answers 403, and the server's headless browser gets
  "Access Denied"), so it is asked through one Apify actor run per press
  (`clearpath~opentable-availability-api`, about $0.003 a check, capped at
  $0.02 a run) — only when `APIFY_TOKEN` is set in `.env`. SevenRooms is
  asked directly through its public booking widget; only times it offers
  as bookable count, and a night of request-only times is "not released
  yet", not "nothing". Tock goes through the server's Byparr (Cloudflare
  stands in front of it): Byparr opens the page once, then Tock's own
  calendar is asked with that anonymous session. A booking link to one Tock
  experience (`…/experience/<id>/…`) checks only that experience, and fills
  the restaurant's Open dates from Tock's own list; the answer also says
  when Tock next releases tables.

The **Live scan** queue still works the old way for everything Check now
can't reach: queue nights, work the checklist, log what you saw.

**The queue remembers.** A night you've already checked is skipped rather than
asked for again, with what was found shown next to it; results stand for
`SCAN_MEMORY_DAYS` (7 by default) and then the night comes back around, since
availability moves. `recheck: true` overrides that when you know something has
changed. The checklist carries what's already established — *"(already know:
Borgo — checked 2d ago, found gone)"* — plus the exact JSON to post results
back to, so an assistant session working the list doesn't re-derive either.
`GET /api/scans/summary` is the same memory per restaurant: how many times it's
been checked, across how many nights, and what the last look found.

Everything the app says about availability without a check ("open — good
odds", "likely tight") is an *estimate* from how fast a place typically sells
and how long ago its window opened. The UI never pretends otherwise: a live
answer is tagged **Live** and says when it was checked.

---

## How it works

| Piece | What it does |
| --- | --- |
| `app/services/booking_window.py` | The model. Direct port of the artifact's `windowFor()` / `verdictFor()`. |
| `app/services/google_calendar.py` | OAuth, reading events into `calendar_blocks`, writing holds. |
| `app/services/prime_speed.py` | Turns logged scans into `prime_speed_tier` proposals. |
| `app/services/ics_export.py` | `.ics` download of planned nights. |
| `app/jobs/calendar_sync_job.py` | Pulls Google Calendar every N hours. The other jobs are in `app/jobs/scheduler.py`. |
| `app/seed/data.py` | The 24 restaurants, the calendar snapshot, the known scan findings. |
| `web/src/sections/dining/` | The screens, in the one web app. |

The month grid, the per-night buckets and the winnable counts are all computed
**server-side**, so the booking-window logic has exactly one implementation. The
frontend does no date maths.

### `speed_tier` vs `prime_speed_tier`

`speed_tier` is how fast a release sells out across the whole night, from
reservation-monitoring services and interviews. `prime_speed_tier` is the same
0–3 scale for **6–8 PM only**, learned from scans you actually ran.

They disagree, and that disagreement is the point. Raoul's and Borgo both rate
"holds a while" for the night as a whole, and both were gone at 6–8 PM every
time they were checked — only lunch and 9:15 PM+ survived. Since this app exists
to plan a 6–8 PM dinner, verdicts and winnable counts use the prime tier when
one exists, and the card says out loud when it's overriding the reputation:

> ◆ Whole-night reputation is "Holds a while", but live 6–8 PM scans came back
> worse ("Gone in seconds"). Judged on the scans.

`NULL` means no evidence yet — not "average". Those restaurants fall back to
`speed_tier` unchanged.

---

## Running it locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
cd frontend && npm install && npm run build && cd .. && rm -rf app/static && cp -r frontend/dist app/static
```

```bash
.venv/bin/uvicorn app.main:app --port 5055
```

Then open <http://127.0.0.1:5055>. An empty database seeds itself on first boot.
API docs are at `/docs`.

For frontend work, run Vite's dev server alongside uvicorn — it proxies `/api`
and `/auth` to port 5055:

```bash
cd frontend && npm run dev
```

Tests:

```bash
.venv/bin/python -m pytest tests/ -q
```

---

## Deploying on Unraid

Same shape as `nyc-today`: clone the repo, set `.env`, `docker compose up -d`,
point a Cloudflare Tunnel hostname at it.

**Keep everything under `/mnt/`.** Unraid's root filesystem is a RAM disk and
does not survive a reboot.

Prerequisites, neither of which ships with stock Unraid:

- **Compose Manager** plugin, for `docker compose`
- **NerdTools** plugin, for `git`

```bash
mkdir -p <appdata-path>/date-night-tracker
cd <appdata-path>/date-night-tracker
git clone https://YOUR_TOKEN@github.com/<you>/date-night.git .
cp .env.example .env
```

Edit `.env` — at minimum confirm `PUID`/`PGID` (99:100 is Unraid's
`nobody:users`) and decide `BIND_ADDR`:

- `127.0.0.1` — only a `cloudflared` running on the host can reach it. Default.
- `0.0.0.0` — reachable from the LAN and Tailscale, and from a `cloudflared`
  running in its own container.

```bash
mkdir -p data && chown -R 99:100 data
docker compose up -d --build
```

The container listens on **5055** internally. The *published* host port is
`HOST_PORT` and only matters for LAN/Tailscale — check it's free first
(`ss -tln | grep :5057`), because a collision fails the whole `up`.

### Reaching it from a cloudflared container

If `cloudflared` runs as its own container — the usual Unraid setup — it
**cannot** reach a port published on `127.0.0.1`. That loopback belongs to the
host; the container has its own. Container-to-container traffic uses the
container's address and its *internal* port, bypassing published ports
entirely.

Put cloudflared on this project's network so it can resolve the app by name:

```bash
docker network ls | grep date-night
```

```bash
docker network connect date-night_default Unraid-Cloudflared-Tunnel
```

Then the tunnel's public hostname points at `http://date-night-tracker:5055`.

Use the **name**, not the container IP. Names resolve on user-defined networks
(which this is) and survive a container being recreated; IPs don't, and the
failure arrives months later looking like nothing you changed.

### Behind a subdomain with Cloudflare Access

Same shape as brooklyn-today and overseerr. **There is no login in this app** —
Access is the authentication, so the policy is what keeps the internet out.

1. In **Zero Trust → Networks → Tunnels**, edit the tunnel already serving your
   other apps and add a public hostname, e.g. `datenight.yourdomain.com`,
   pointing at `http://date-night-tracker:5055` — the container name and its
   internal port, per the section above. (If cloudflared runs on the host
   instead of in a container, use `http://localhost:$HOST_PORT`.)
2. In **Zero Trust → Access → Applications**, add a self-hosted application for
   that hostname with one policy: **Allow**, include **Emails** →
   your address, and nothing else. One-time-PIN or Google as the login method.
3. Set `CF_ACCESS_ALLOWED_EMAILS` in `.env` to the same address.

Step 3 is a second lock. Cloudflare authenticates at the edge and injects
`Cf-Access-Authenticated-User-Email`; the app checks it against the list. It is
**not** the primary control — anything that can reach the container's port
directly could set that header itself. The primary control is the port not
being reachable. Set both; they cover different failures.

### Keeping Tailscale working too

LAN and Tailscale requests carry no Access header, so with only
`CF_ACCESS_ALLOWED_EMAILS` set they'd all be refused. `TRUSTED_NETWORKS` is the
other half:

```
CF_ACCESS_ALLOWED_EMAILS=you@example.com
TRUSTED_NETWORKS=192.168.0.0/16,100.64.0.0/10
```

A request gets in with **an approved Access email** (the public path,
authenticated at the edge) **or from a trusted network** (your own machines).
`100.64.0.0/10` is Tailscale's range; adjust the LAN one to match yours.

**Don't put the Docker subnet (172.x) in `TRUSTED_NETWORKS`.** Tunnel traffic
arrives from cloudflared's container address — trusting it means every request
through the tunnel is admitted on its source IP alone, the email check stops
doing anything, and any other container on that network gets in as well.

Matching is against the direct peer address and never `X-Forwarded-For`, which
is written by whatever is upstream and can claim to be anything.

`/healthz` and `/api/whoami` are exempt: the first so Docker's healthcheck
works, the second so a 403 is diagnosable. **`/api/whoami` is the first thing
to hit when access misbehaves** — it reports the client IP the app actually
sees, the Access email it received, and which rule decided:

```bash
curl -s https://datenight.example.com/api/whoami
```

---

## Connecting Google Calendar

Optional. With the Google settings blank the app is a perfectly good manual
tracker: you edit calendar blocks by hand and export `.ics` files.

In Google Cloud, in one project with the **Google Calendar API** enabled and
your account added as a test user, create **two** OAuth clients:

### 1. Desktop client — the bootstrap path

The container has no browser, so consent happens on your Mac and the resulting
token is copied over. The container only ever *refreshes* that token.

```bash
.venv/bin/python scripts/authorize.py ~/Downloads/client_secret_xxx.json
```

```bash
scp data/token.json <server>:<appdata-path>/date-night-tracker/data/token.json
```

Then restart the container so the sync job picks it up:

```bash
docker compose restart
```

### 2. Web client — for re-consenting later

If the refresh token is ever revoked and you're not at that Mac, `/auth/google/start`
runs the same consent in a browser. It needs, in `.env`:

```
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
OAUTH_REDIRECT_URI=https://datenight.example.com/auth/google/callback
```

`OAUTH_REDIRECT_URI` must match a redirect URI registered on the Web client
**exactly**, including scheme and path.

### Which calendars

**Manage restaurants › Calendars** picks them, from a list Google supplies —
a secondary calendar's id is a sixty-character string nobody should be typing
by hand.

Sync **reads** every selected calendar. It **writes** to exactly one, chosen
with *Write here*: holds and drop alarms have to land somewhere specific, and
that somewhere should be a calendar you actually look at. The write target is
always one of the calendars being read, so a hold can never end up somewhere
the app can't see.

`calendar_blocks` still holds **one row per date** no matter how many calendars
are synced — the cell has room for one label, and the busy-beats-maybe
precedence already decides which. What's new is `origins`, recording which
calendars contributed, so a night can say it came from both of you rather than
silently crediting whichever happened to sort first. The night view shows it:
*"Calendar says: Book club (the two of them)."*

An install that predates this keeps working: with no calendar list saved, the
old single `google_calendar_id` setting is used unchanged.

### What the sync does

Every `SYNC_INTERVAL_HOURS` (default 6) it pulls `SYNC_LOOKAHEAD_DAYS` (default
90) of events and reconciles `calendar_blocks`:

- **Timed events** only matter if they overlap 5–11 PM. A lunch meeting doesn't
  block dinner.
- **All-day events** are read for meaning: travel and houseguests (`trip`,
  `visiting`, `staying`, `boat day`…) become **busy**; arrivals and departures
  (`fly home`, `arrive`, `depart`…) become **maybe**, because half the evening
  usually survives them. Anything unrecognized becomes **maybe** rather than
  writing the night off.
- Events you declined, or marked "free", are ignored.
- Holds this app created are recognized and marked **booked**.

**Sync only ever touches rows it created** (`source='google_sync'`). Blocks you
entered by hand are never modified or deleted, and editing a synced block
converts it to yours so the next sync can't undo the edit.

Writing a hold to your calendar is always an explicit button press. Nothing
writes on a schedule.

---

## Managing restaurants

**Manage restaurants ›** in the header, or `#admin` directly. Every field is
editable, and there's JSON export/import for backup or bulk hand-editing.

The drop fields get a live preview: as you type, the form says *"for a Sat Aug 8
dinner, books open Sun Aug 2 at 9:00 AM"*, computed by the same server-side
logic the tracker runs on. This is there because those four numbers fail
quietly — a 30-day window on a six-day restaurant looks perfectly reasonable in
a form and sets your alarm three weeks early, which is exactly the San Sabino
error the seed data had to correct.

Import previews by default and matches on **name**, so re-importing an export
into a rebuilt database updates rather than duplicates. Invalid rows are
rejected individually, with the field and the reason; the valid ones still
apply. Nothing is deleted unless you pass `delete_missing`.

---

## Drop alarms

The app knows Torrisi's window opens Tuesday at 10:00 AM and that you have
nothing on the Saturday it unlocks. Alarms are the part that tells you.

Star a restaurant on its card (**☆ Alarm me**). After each calendar sync, the
reconciler writes a short event to your Google Calendar at every upcoming drop
time — *"Books open: Torrisi — for Sat Sep 12"* — with a popup reminder 10
minutes before and another at the drop. Google pushes it to your phone, and it
reaches Apple Calendar through the sync you already have. No extra service, no
extra credentials.

Three rules keep it from becoming noise:

- **Starred only.** Every trackable drop would be a dozen alarms a week.
- **Free nights only.** Busy and booked nights are skipped; `maybe` nights are
  not, since those are exactly the ones still worth chasing.
- **One alarm per drop moment.** A monthly release opens a whole month at once
  — Le Bernardin's 7 AM on the 1st unlocks all of September. That's one event
  listing the nights, not thirty.

Reconciliation is a full diff every run, so alarms appear when you star
something and disappear when you unstar it, when the night fills up, or when
the drop has passed. Re-running changes nothing.

**One thing to know before you star widely:** a restaurant that holds tables for
days has a window rolling over *every morning*, so starring Fausto or Chez Ma
Tante means a reminder a day for a table you could have booked at lunchtime. The
panel warns when you've done this. Alarms earn their keep on the places that
vanish in seconds — Torrisi, Carbone, I Sodi, Don Angie, San Sabino, The Corner
Store.

Alarm events are tagged and **excluded from the sync's event classification**.
Without that, the 9 AM alarm for a free Saturday would be read back on the next
sync as a busy morning, and the app would dim the very night it was advertising.

---

## Launch pad

Drop alarms get you to a keyboard within a few minutes of a drop. The launch
pad is the last stretch: getting the actual booking page loaded at the exact
second, not sometime after.

**What it doesn't do, still:** no login, no form-fill, no submit. It opens a
normal page in a normal browser at the right instant and stops there — same
line SPEC §6 draws around scanning, walked one step further. Automating the
reservation itself would mean scripting a login-and-submit flow against
Resy/OpenTable/Tock, which is a different thing entirely: it's against their
terms, it's exactly the pattern their anti-bot detection exists to catch, and
even at the scale of one person booking one table, it's still racing ahead of
every other human tapping "reserve" by hand at the same second. That's a line
worth keeping regardless of who's asking or how good the reason is.

Two ways to use what's left, and they stack:

### The in-app page

**Launch pad ›** in the header, or `#launchpad` directly. Shows a live
countdown to the next starred restaurant's drop; at zero, the tab navigates
itself straight to the booking page. Works on a phone — pull it up on the
lock-screen-adjacent tab a minute before a hard drop and hold your thumb over
the top. Timing is corrected against the server's own clock on every load, so
it's accurate regardless of how wrong the device's clock is.

Only fires while that tab is open and the screen is awake.

### The Mac daemon

`scripts/launchpad_daemon.py` does the same thing unattended — no phone, no
tab-watching. It polls `GET /api/launchpad/next`, sleeps to the precise
second rather than polling constantly, opens the booking page a few seconds
early to warm the tab, then opens it again at the exact drop with a
cache-busting parameter so what's on screen is a fresh load. Runs via
`launchd`; see [launchd/README.md](launchd/README.md) for installing it,
testing it (`--test-notify`, `--dry-run`) before turning it on, and turning
it off.

Only fires while the Mac is on, awake, and you're logged in.

---

## Discoveries

New or recently-opened restaurants, surfaced from news search — Greenpoint
first, then the rest of Brooklyn, then Manhattan. **Never added to the
tracker automatically.** Every one goes through **Discoveries ›** in the
header, where you Approve, Dismiss, or Snooze it.

- **Approve** opens the same add-restaurant form as clicking "+ New
  restaurant" by hand, pre-filled with what the news said (name,
  neighborhood, borough, cuisine, a one-line summary as the tip). Drop
  timing, platform, and speed tier — nothing a press article would know —
  are left for you to fill in, same as adding a restaurant any other way.
  Canceling that form leaves the discovery exactly as it was; it's only
  marked approved once the restaurant is actually saved.
- **Dismiss** is permanent — a dismissed restaurant is never proposed again,
  even if a fresh search turns it up.
- **Snooze** hides it for `DISCOVERY_SNOOZE_DAYS` (60 by default), for when
  "not yet" doesn't mean "never."

**Check now** runs the pipeline on demand. Where it looks:

1. **Google News RSS**, one query per tier (`DISCOVERY_QUERY_GREENPOINT` etc.
   in `.env`) — needs no signup or key, and this is the source that actually
   does the work. Verified before building this: real hits from Eater NY, The
   Infatuation, and local outlets for a plain "restaurant opening Greenpoint
   Brooklyn" search.
2. One of four **free-tier LLM providers** (Groq, Gemini, Cerebras, Mistral —
   same accounts reused from the `meal-prep` project) reads each batch of
   headlines and extracts genuine new-opening candidates, explicitly
   instructed to return nothing rather than invent a match. Providers are
   tried in a shuffled order with automatic failover — one having a bad day
   doesn't take the feature down, and a run only fails outright if every
   provider does.

Discoveries never contact Resy, OpenTable or Tock: sources are news and press
only (see `app/routers/discoveries.py`). The only code that asks a platform
anything is Check now, and only when a person presses it.

A restaurant is one row, however the news words its name
(`app/services/place_match.py`). The same words count as the same place, give or
take accents, spacing, "the" and "and". Looser matches need more than the name:
the same article, or the same neighborhood within 30 days. Two neighborhoods are
always two places, so branches of a chain stay apart, unless the news gives both
exactly the same name: then they share a row. A place mentioned again updates its
"last seen", and one you've dismissed stays dismissed under any wording.

A name has to be in the article it came from. Many headlines never name the
restaurant, and a model asked for one makes it up. Descriptions ("a new
Greenpoint restaurant") are skipped too, and so is anything not meant to last:
one-day events, dinners, takeovers, pop-ups and residencies. When the source
doesn't say, the place is kept. The line under **Check now** counts what was
left out.

`scripts/join_discoveries.py` cleans up rows made before these rules. `--plan`
only writes the list of changes, `--apply` makes exactly those and saves a way
back, and `--undo` takes it.

At least one provider key needs to be set for extraction to produce
anything; with all four blank, "Check now" still runs but every tier reports
"not configured" rather than silently finding nothing. It also
runs by itself each morning: `DISCOVERY_ENABLED` turns that off and
`DISCOVERY_HOUR` moves it.

---

## Operations

### Schema changes

The app migrates itself on startup. `create_all()` only creates *missing
tables* — it will not add a column to a table that already exists, so column
changes go through `app/migrations.py`.

```bash
docker compose exec date-night python scripts/migrate.py --status
```

To add one: append a `Migration` to `MIGRATIONS` with the next version number
and a function that uses the idempotent `add_column` helper. Never renumber and
never edit a step that has already run somewhere — write a new one. A fresh
database is *stamped* rather than migrated, since `create_all` already built the
current schema.

### Backups

A nightly job (03:15 by default) snapshots the database into `./data/backups`
using SQLite's online backup API — not a file copy, which with WAL enabled can
produce a file that's missing recent writes. Each snapshot is integrity-checked
as it's written, and the oldest are pruned beyond `BACKUP_KEEP`.

The restaurant list is seeded from code and the calendar re-syncs from Google.
**The scan history is the part that cannot be regenerated**, which is what this
is really protecting.

Take one by hand, or pull one off the box:

```bash
curl -X POST http://localhost:5057/api/backups
```

```bash
curl -O http://localhost:5057/api/backups/tracker-20260801-031500.db/download
```

To restore, stop the app first — copying over a database with live connections
is how you get a corrupt one — and clear the WAL sidecar files, or SQLite will
replay them over your restored data:

```bash
docker compose down
cd data && rm -f tracker.db-wal tracker.db-shm && cp backups/tracker-20260801-031500.db tracker.db
docker compose up -d
```

### CI

GitHub Actions runs on every push: pytest on 3.9 and 3.12 (the dev machine and
the container respectively), the Vite build, and `docker build` followed by
booting the image and hitting `/healthz`. That last job matters — there's no
Docker on the machine this is developed on, so CI is the only thing that
catches a broken Dockerfile before a deploy does.

Dependabot opens grouped weekly PRs for pip and npm, monthly for actions and
the base image.

---

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `BIND_ADDR` | `127.0.0.1` | Interface the port is published on |
| `HOST_PORT` | `5057` | Published host port, for LAN/Tailscale only. The container is always 5055 internally |
| `PUID` / `PGID` | `99` / `100` | User the container runs as; must own `./data` |
| `TZ` / `APP_TIMEZONE` | `America/New_York` | Every drop time and prime window is New York wall clock |
| `DB_PATH` | `/data/tracker.db` | SQLite file |
| `TOKEN_PATH` | `/data/token.json` | Google token |
| `GOOGLE_CLIENT_ID` / `_SECRET` | empty | Web OAuth client, for the in-app consent route |
| `GOOGLE_CALENDAR_ID` | `primary` | Which calendar to read and write |
| `OAUTH_REDIRECT_URI` | empty | Must match the Web client's registered URI |
| `SYNC_INTERVAL_HOURS` | `6` | Sync cadence |
| `SYNC_LOOKAHEAD_DAYS` | `90` | How far ahead to pull |
| `SYNC_ON_STARTUP` | `false` | Also sync on boot |
| `SEED_ON_STARTUP` | `true` | Seed an empty database; no-op once it has rows |
| `CF_ACCESS_ALLOWED_EMAILS` | empty | Emails allowed through, per the Access header. Blank disables all access control |
| `TRUSTED_NETWORKS` | empty | CIDRs allowed in without an Access email — your LAN and Tailscale |
| `SCAN_MEMORY_DAYS` | `7` | How long a logged check stands before the queue asks again |
| `ALARMS_ENABLED` | `true` | Write drop alarms to the calendar |
| `ALARM_HORIZON_DAYS` | `21` | How far ahead in drop time to schedule |
| `ALARM_REMINDER_MINUTES` | `10` | Popup reminder lead time |
| `BACKUP_ENABLED` | `true` | Nightly SQLite snapshot |
| `BACKUP_HOUR` | `3` | Hour it runs, local time (at :15) |
| `BACKUP_KEEP` | `14` | How many to retain |
| `BACKUP_DIR` | next to the DB | Where snapshots are written |
| `DISCOVERY_ENABLED` | `true` | The morning search; "Check now" works regardless |
| `DISCOVERY_HOUR` | `7` | Hour it runs (at :30) |
| `DISCOVERY_SNOOZE_DAYS` | `60` | How long a snoozed discovery stays hidden |
| `DISCOVERY_QUERY_GREENPOINT` / `_BROOKLYN` / `_MANHATTAN` | see `.env.example` | The Google News search per tier |
| `GROQ_API_KEY` / `GEMINI_API_KEY` / `CEREBRAS_API_KEY` / `MISTRAL_API_KEY` | empty | Free-tier extraction providers — at least one needed for "Check now" to find anything |
| `ANTHROPIC_API_KEY` | empty | Optional; not one of the four free providers, never tried automatically |

---

## API

| Method | Path | |
| --- | --- | --- |
| `GET` | `/api/restaurants` | list; `POST`, `PATCH /{id}`, `DELETE /{id}` for CRUD |
| `GET` | `/api/calendar/months?start=2026-08&count=4` | month grids with winnable counts |
| `GET` | `/api/calendar/blocks?start=&end=` | busy/booked/maybe days |
| `POST` | `/api/calendar/blocks` | upsert by date (one row per day) |
| `GET` | `/api/calendar/available` | calendars the account can see, for the picker |
| `POST` | `/api/calendar/sync` | pull Google now |
| `GET` | `/api/calendar/sync/status` | auth + scheduler + last run |
| `GET` | `/api/nights/{date}` | one night: buckets, verdicts, clashes, block, plan, scans |
| `GET` | `/api/planned-nights` | plans; `POST` to plan, `DELETE /by-date/{date}` to unplan |
| `POST` | `/api/planned-nights/{id}/hold` | write a real Google Calendar event |
| `GET` | `/api/planned-nights/export.ics` | download |
| `POST` | `/api/scans/queue` | build the manual checklist |
| `POST` | `/api/scans` | log what a human found |
| `GET` | `/api/scans/summary` | what's been investigated, per restaurant |
| `GET` | `/api/prime-speed` | preview what the scans would change |
| `POST` | `/api/prime-speed/recompute?apply=true` | apply it |
| `GET` | `/api/restaurants/export` | the whole list as JSON; `POST /import` to load it back |
| `POST` | `/api/restaurants/window-preview` | what a set of drop fields actually means |
| `GET` | `/api/alarms` | scheduled and would-be alarms; `POST /sync` to reconcile |
| `GET` | `/api/launchpad/next` | the single soonest starred, bookable drop, for a poll-then-sleep client |
| `GET` | `/api/launchpad/upcoming` | the next several, for a page that lists what's coming |
| `GET` | `/api/discoveries` | active queue; `?include_all=true` for dismissed/approved/snoozed too |
| `POST` | `/api/discoveries/run` | run the pipeline now |
| `GET` | `/api/discoveries/status` | enabled, last run, counts by tier |
| `POST` | `/api/discoveries/{id}/dismiss` \| `/snooze` \| `/approve` | permanent / hide for a while / record which restaurant it became |
| `GET` | `/api/backups` | snapshots, schedule, last run; `POST` to take one now |
| `GET` | `/api/backups/{name}/download` | pull a snapshot off the box |
| `GET` | `/api/settings` | party size, prime window, calendar id |

---

## Seed data, and how far to trust it

Restaurant data comes from the v9 artifact's `RESTAURANTS` array, including
every corrected drop time already established there (San Sabino 6 days not 30,
The Corner Store's new public 14-day drop, Raoul's at 8 AM, Don Angie 6 days,
Rezdôra 29 days).

Three things worth knowing:

1. **Torrisi's flag came back from v5.** v9 dropped the note that trackers
   disagree on its drop time (most say 10 AM, one says 9 AM) while still listing
   the 10 AM time the note was hedging. Nothing suggested the conflict was
   resolved, so the warning is restored.

2. **The seeded scans are reconstructed, not re-run.** The findings record which
   dates were scanned (Aug 7, 10 and 11, 2026, party of 2, 6–8 PM) and each
   restaurant's overall result, but not the per-date result for every
   restaurant. Where the finding says "every date checked", all three dates are
   recorded; where it says "both times checked", the two dates named elsewhere
   (8/7 and 8/11) are used. Le Chêne is the one case given day by day. Every
   seeded scan row says this in its `detail` text and is tagged
   `checked_by='seed'`.

3. **Two scans is not evidence.** The recompute needs at least 3 before it will
   move a tier, so the seeded 2-sample findings stay pinned where SPEC §7 put
   them until real checks accumulate. The panel shows every sample size and
   confidence, and nothing changes until you press Apply.

The calendar snapshot (26 days, Aug–Oct 2026) is seeded as `source='manual'`,
so a later Google sync will never clobber it.

---

## Notes on the port

- **Verdicts use the prime tier when one exists**, where the artifact only knew
  the whole-night number. The whole-night verdict is still computable —
  `verdict_for(restaurant, window, speed=restaurant.speed_tier)` — and the tests
  assert both.
- **The window bar's scale was fixed.** The artifact passed the drop date as
  both the endpoint and the marker, so the bar always rendered full. It now
  scales against the number of days until dinner.
- **Routers beyond SPEC §4:** `settings.py` and `auth.py` were added, and the
  night-detail endpoint lives in `calendar.py` under `/api/nights`.
- The Google Fonts `@import` in `styles.css` is the only external request the
  frontend makes. Without internet it falls back to Didot/Georgia, the system
  sans, and Menlo, which keeps the look close.
