# Self-hosting SuperApp

This guide gets your own copy running: what you need, what goes in `.env`, how to put it on the internet safely, and how to keep it backed up and up to date.

Every key below is referenced **by name only**. The values belong in your own `.env`, which git ignores. Never commit it, paste it into an issue, or share it in a screenshot. `.env.example` in the repo root is the template, and its comments go into more detail than this guide.

## What you need

- **A machine that runs Docker** with Docker Compose. A small home server or NAS is plenty: it is one Python process and a few SQLite files, plus a second small container with the model for search by meaning (up to 1.5 GB of memory; the first build downloads about 334 MB). The author runs it on an Unraid server; any Linux host works.
- **Git**, to clone and update the repo.
- **Optional, for use away from home:** a way to reach it securely, such as a [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) with [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/policies/access/) in front, or [Tailscale](https://tailscale.com). HTTPS is needed for installing it as an app, push notifications and Face ID in Money.
- **Optional accounts**, only for the features you want: Notion, Google Cloud (Calendar), Anthropic, Plaid, Finnhub and others, listed below.

With none of the optional pieces, it still runs: sample recipes and restaurants, NYC Today's keyless event sources, and every screen.

## Install

```bash
git clone https://github.com/brahhhndon/SuperApp.git && cd SuperApp && cp .env.example .env
```

Open `.env` and set at least `PUID`, `PGID` and `TZ` (see below). For a quick local-only test on `127.0.0.1:8090` before setting up `TRUSTED_NETWORKS` or Cloudflare Access, add `ACCESS_ALLOW_OPEN=1` to `.env` (and remove it before exposing the port), then:

```bash
docker compose up -d --build
```

Check it's alive at `http://localhost:8090/healthz` on the same machine. It answers with a short summary of each section (how many recipes, restaurants and so on), and the app itself is at `http://localhost:8090`. The template publishes the port on the host's loopback address only (`BIND_ADDR=127.0.0.1`); see below before changing that.

All data lives in `./data` next to `docker-compose.yml`, bind-mounted into the container and ignored by git.

## The `.env` file, key by key

Most keys are optional, and a blank key turns its feature off quietly rather than causing errors. The startup log says which optional pieces are on.

### Container and network

| Key | What it's for |
| --- | --- |
| `BIND_ADDR` | Which host address the port is published on. `127.0.0.1` when the tunnel runs on the same host (nothing on your LAN can reach the app directly); `0.0.0.0` when the tunnel runs in its own container or you want LAN access |
| `HOST_PORT` | The host port (default 8090). The container always listens on 8080 inside |
| `PUID`, `PGID` | The user and group the container writes files as. Use the owner of the folder you cloned into (`id -u`, `id -g` on Linux). The defaults suit Unraid |
| `TZ` | Your time zone, for example `Europe/London`. Schedules and "today" follow it |

### Access and sign-in

The app has one gate in front of every route (see [overview.md](overview.md#security-and-access)). There are two ways through it: a signed Cloudflare Access login, or coming from a network you trust.

| Key | What it's for |
| --- | --- |
| `TRUSTED_NETWORKS` | Comma-separated address ranges that get in without a login: your LAN and your Tailscale range, for example. **Set this first**: it is your way back in if the Cloudflare settings are wrong. Never include a Docker bridge range (traffic from a tunnel container arrives from one) |
| `ALLOWED_HOSTS` | Any other name you open the app by (a tunnel hostname, `tower.local`), comma-separated. An IP address, `localhost`, a `*.ts.net` name and the host in `OAUTH_REDIRECT_URI` always work; any other name gets "misdirected" (421) until it's listed |
| `ACCESS_ALLOW_OPEN` | Set to `1` only for local-only testing on `127.0.0.1` without `TRUSTED_NETWORKS` or Cloudflare Access configured (`docker-compose.yml` fails closed otherwise). Remove before exposing the app |
| `ACCESS_SHADOW_MODE` | Off by default, and new installs fail closed. Turn it on (with `ACCESS_ALLOW_OPEN=1`, or the container refuses to start) only to watch what the gate would refuse without refusing it: `/api/access-shadow` lists it. Anyone who can reach the port gets in while it's on, so turn it off again once the list is empty |
| `CF_ACCESS_PARTNER_EMAILS` | Google addresses of people who get the partner's limited access (Today, Date Night, Recipe Box, NYC Today, Trip, Money; never Career or schedules). Blank means nobody. Never also list them in `CF_ACCESS_ALLOWED_EMAILS` |
| `ACCESS_OWNER_NAME` | Optional name shown for the owner to the partner |
| `ACCESS_PARTNER_NAME` | Optional name shown for the partner to the owner (Date Night votes) |
| `ATTRIBUTION_NOTION_USERS` | Maps Notion user ids to a person, `id=me,id=partner` (`id:partner` also works). Required when a partner address is set: the app refuses to start without the partner's id |
| `ATTRIBUTION_NOTION_BOTS` / `NOTION_BOT_USER_ID` | Notion integration user ids whose edits count as the app's own, not a person's |
| `CF_TEAM_DOMAIN` | Your Cloudflare Zero Trust team domain |
| `CF_ACCESS_AUD` | The audience tag of the Access application in front of the app (on the application's Overview page in the Zero Trust dashboard) |
| `CF_ACCESS_ALLOWED_EMAILS` | The email addresses allowed in through the tunnel |
| `CF_ACCESS_SERVICE_TOKENS` | Optional. Client ids of Access service tokens allowed to read the Home Screen widget endpoint (and nothing else) |
| `TRUST_LOOPBACK` | Leave it on (the default) in Docker; it lets the diagnostic scripts talk to the app from inside the container |
| `TRUST_CF_ACCESS_HEADER`, `COOKIE_SECURE` | Security-sensitive switches that default to off. Leave them off unless you know why you need them |

If you only use the app at home or over Tailscale, you can leave the Cloudflare keys blank and rely on `TRUSTED_NETWORKS`.

### AI providers

Every AI feature is optional. Personal data (career, captures, money, private notes) only goes to the paid Claude model; public-data tasks (reading event listings and food news) can use free tiers, with failover between whichever keys you set.

| Key | What it's for, and where to get it |
| --- | --- |
| `ANTHROPIC_API_KEY` | Claude, from the [Anthropic Console](https://console.anthropic.com). Needed for anything personal: quick capture filing, Money's sorting and Ask Money, career tailoring. Paid |
| `GEMINI_API_KEY` | Google's Gemini, from [Google AI Studio](https://aistudio.google.com). Also the trip's menu reader, and search by meaning (public fields only) if you blank `LOCAL_EMBED_URL` |
| `GROQ_API_KEY`, `MISTRAL_API_KEY`, `CEREBRAS_API_KEY` | Further free or low-cost providers for public-data tasks. Each provider's console issues the key |
| `OPENROUTER_API_KEY` | [OpenRouter](https://openrouter.ai), for its free models |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_API_TOKEN` | Cloudflare Workers AI. Both are needed |
| `NVIDIA_API_KEY` | NVIDIA's hosted models (build.nvidia.com). These keys expire after six months |
| `OPENCODE_ZEN_API_KEY`, `OLLAMA_API_KEY` | Two more gateways. Read the notes in `.env.example` about which free tiers train on your prompts |
| `AI_DAILY_DOLLAR_CAP` | The most Claude may spend in a day (default $3; `off` removes the limit). Set a monthly limit in the Anthropic Console as well |
| `LOCAL_EMBED_URL` | Search by meaning on your own server (on by default, through the `embedder` container). Blank uses Gemini instead |
| `LLM_TRAINING_OPTED_OUT` | Providers where you've switched off training on your data, so career features may use them |
| `LLM_REQUEST_CAPS_LIFTED` | Providers whose daily request cap you've raised |
| `CLAUDE_MODEL`, `PERSONAL_MODEL`, `MONEY_AGENT_MODEL`, `VISION_MODEL`, `EMBED_MODEL`, and one `*_MODEL` per provider | Optional model overrides for when a provider retires a model. `scripts/pick-model.sh` tests which models actually answer |

`bash scripts/check-llm-keys.sh` checks which keys work without printing them.

### Notion

Notion is where restaurants, planned nights, recipes, saved events, the career record and a trip are edited. Without it, those sections run on the app's own databases.

| Key | What it's for |
| --- | --- |
| `NOTION_TOKEN` | An **internal integration** secret from [Notion's integrations page](https://www.notion.so/profile/integrations), with Read, Update and Insert content. An integration only sees the pages you connect it to, which is safer than a personal token |
| `NOTION_SUPERAPP_PAGE` | The id or link of your own top-level SuperApp page. **Required**: there is no default. Under it, the app finds child pages and databases by title: Date Night → Restaurants; Recipe Box → Recipes; NYC Today → Saved events; Career → Roles, Achievements, Talks, Education, Exclusions. Connect the integration to this page (••• → Connections) and the children inherit it |
| `TRIP_NOTION_ITINERARY`, `TRIP_NOTION_PLACES` | The trip's Itinerary and Places databases (an id or a link). Optional `TRIP_NOTION_DAYS`, `TRIP_NOTION_MUERTOS`, `TRIP_NOTION_CRAWLS`, `TRIP_NOTION_CRAWL_STOPS` point at extra guide databases if they aren't found by title |
| `MIRROR_SYNC_ENABLED` | The Notion mirror's polling (off unless `true`; [`docs/runbooks/mirror.md`](../runbooks/mirror.md)) |
| `DINING_NOTION_SYNC_ENABLED`, `CAREER_NOTION_SYNC_ENABLED`, `KITCHEN_NOTION_SNAPSHOT_ENABLED` | Two-way sync for Date Night, Career and Recipe Box (recipes, the week and the pantry; "snapshot" is an old name) |
| `CITY_NOTION_SNAPSHOT_ENABLED` | A nightly copy of saved events into Notion, for browsing there |

Optional: Notion can notify the app within a minute of an edit instead of waiting for the five-minute poll. It needs one public path, guarded by a signature check. The steps are in [`docs/runbooks/notion-webhook.md`](../runbooks/notion-webhook.md).

### Google Calendar

Date Night reads your calendar to see which nights are busy, and writes reservation holds and release alarms to it.

| Key | What it's for |
| --- | --- |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | An OAuth client from the [Google Cloud Console](https://console.cloud.google.com/apis/credentials) with the Calendar API enabled. Choose a Web client to connect from the app; `apps/dining/scripts/authorize.py` supports a Desktop client instead |
| `OAUTH_REDIRECT_URI` | Your app's address followed by `/auth/google/callback`, also registered on the OAuth client |

Then press **Connect Google** in Date Night. Publish the OAuth consent screen ("In production") so the token doesn't expire every seven days.

### Gmail and travel

| Key | What it's for |
| --- | --- |
| `MAIL_ENABLED`, `MAIL_LABEL` | Read booking confirmations from one Gmail label (off by default; [`docs/runbooks/gmail.md`](../runbooks/gmail.md)) |
| `GOOGLE_MAPS_API_KEY` | Finds hotels and addresses in Trip, and real transit times. Blank uses OpenStreetMap and a walking estimate |
| `AEROAPI_KEY` | Flight delays, gate changes and cancellations, from FlightAware |

### Money

Full details in [money.md](money.md).

| Key | What it's for |
| --- | --- |
| `PLAID_CLIENT_ID`, `PLAID_SECRET` | From the [Plaid dashboard](https://dashboard.plaid.com) (Developers → Keys) |
| `PLAID_ENV` | `sandbox` for Plaid's test bank and fake data, `production` for your real banks |
| `PLAID_REDIRECT_URI` | Only for connecting a bank from a phone: your app's Money page, `https://<your address>/money` (Money finishes a bank's OAuth sign-in when it comes back there), also listed under allowed redirect URIs in Plaid's dashboard |
| `MONEY_TOKEN_KEY` | Encrypts each bank's access token. Generate it with the one-line command in `.env.example`, and keep a copy somewhere safe outside the server. It is never in a backup; losing it means reconnecting each bank |
| `MONEY_SYNC_ENABLED` | The scheduled bank syncs (on by default) |
| `FINNHUB_API_KEY` | Free key from [Finnhub](https://finnhub.io), for each stock's day change and the S&P 500 comparison |

Coinbase is not set here: you paste a view-only API key into Money's Settings, and it's stored encrypted.

### Date Night

| Key | What it's for |
| --- | --- |
| `APIFY_TOKEN` | Optional. OpenTable blocks requests from servers, so its Check now goes through [Apify](https://apify.com) at a fraction of a cent per check. Blank turns OpenTable checks off |
| `RESY_API_KEY` | Normally blank: the app reads Resy's public web key itself. Set it only if that stops working |
| `DISCOVERY_ENABLED`, `DISCOVERY_HOUR` | The daily search of food news for new restaurant openings |
| `DISCOVERY_RESEARCH_ENABLED`, `DISCOVERY_RESEARCH_INTERVAL_HOURS` | Follow-up research on discoveries (one model call per row). It runs with the daily search; set the hours to also run it on its own timer (0, the default, is off) |
| `DROP_PUSH_ENABLED` | Push notifications before a reservation release |
| `SYNC_INTERVAL_HOURS`, `SYNC_ON_STARTUP` | How often the calendar is re-read |
| `CITY_SEEDS_DINING` | Lets NYC Today pass new food venues it finds to Date Night's discovery list |

### Web search (for discovery)

| Key | What it's for |
| --- | --- |
| `WEB_SEARCH_SEARXNG_URL` | A self-hosted [SearXNG](https://docs.searxng.org) instance, the preferred search backend |
| `BRAVE_SEARCH_API_KEY`, `TAVILY_API_KEY` | Optional paid fallbacks |
| `WEB_SEARCH_HOURLY_LIMIT`, `WEB_SEARCH_SELFHOSTED_HOURLY_LIMIT`, `WEB_SEARCH_RESULTS_PER_QUERY`, `SEARCH_CACHE_TTL_SECONDS` | Caps and caching, so a stuck loop can't spend a free quota |

### NYC Today

No key is required for the main event sources.

| Key | What it's for |
| --- | --- |
| `TICKETMASTER_API_KEY` | One more event source, with a free key |
| `ENABLED_BOROUGHS` | Which boroughs to search (default Brooklyn). More boroughs means more requests per search |
| `DAILY_ROUNDUP_ENABLED`, `DAILY_ROUNDUP_HOUR`, `DAILY_ROUNDUP_NEIGHBORHOOD` | An optional nightly digest of the day's events (off by default) |
| `SAVED_REMINDER_ENABLED` | A reminder on the morning of an event you saved |
| `CITY_SOLVER_URL`, `CITY_SOLVER_TIMEOUT_SECONDS` | Optional. A FlareSolverr-compatible service that retries feeds which block plain requests |
| `MAX_CONCURRENT_SEARCHES`, `SOURCE_TIMEOUT_SECONDS`, `SKINT_*`, `LOCAL_BLOGS_*`, `PARKS_PER_BOROUGH` | Tuning knobs, each explained in `.env.example` |
| `SOURCE_CHECK_ENABLED`, `LINK_CHECK_ENABLED` | Daily health checks of event sources and nightly checks of restaurant booking links |

### Recipe Box, Trip and Career

| Key | What it's for |
| --- | --- |
| `SEED_ON_STARTUP` | Fill empty databases with sample data on first start. Never touches a database that has data |
| `WEEKLY_SHOPPING_LIST`, `WEEKLY_SHOPPING_LIST_HOUR` | A Sunday push listing what the week's meals need (off by default) |
| `TRIP_TIMEZONE` | The time zone the trip is shown in, wherever your phone is |
| `TRIP_DIGEST_ENABLED`, `TRIP_PUSH_ALERTS_ENABLED` | The trip's morning digest and trip-day alerts |
| `CAREER_REVIEW_ENABLED` | A monthly nudge about gaps in the career record |

To start the career record from an existing file, place a JSON export at `data/career-import.json` before the first start; it is imported once into an empty database and then renamed. The keys it may hold are listed in `apps/career/importer.py` (`KEYS`); one it does not know stops the import and is named in the log.

### Notifications and backups

| Key | What it's for |
| --- | --- |
| `NOTIFY_URL`, `NOTIFY_TOKEN` | Where to send a message when a scheduled job starts failing (and recovers), and a few digests. Any endpoint that accepts a POST; [ntfy](https://ntfy.sh) is the easy one. On public ntfy, the topic name is effectively a password |
| `PUSH_CONTACT` | The contact address given to browser push services (defaults to your Access email) |
| `HEALTHCHECKS_PING_BASE` | An outside service to ping, so you hear about it when backups stop |
| `BACKUP_ENABLED`, `BACKUP_KEEP` | Nightly SQLite snapshots into `data/backups`, keeping this many days |

Push notifications to the installed app need no key: the server creates its own key pair on first use. Turn them on from the app on each device.

### Applying a change

After editing `.env`, run `docker compose up -d`. Not `docker compose restart`: restart reuses the container's old environment, so the change looks saved but isn't applied.

`bash scripts/show-env.sh` prints your `.env` with every secret replaced by its length, so you can check or share it safely.

## Putting it on the internet

The app expects to sit behind something that handles HTTPS and identity. The pattern it was built for:

1. **A tunnel instead of an open port.** Cloudflare Tunnel (or a similar service) connects out from your server, so your router has no open ports. Point it at the app: `http://localhost:<HOST_PORT>` if the tunnel runs on the host, or the host's address if the tunnel runs in its own container (then set `BIND_ADDR=0.0.0.0`). The tightest option is putting the tunnel container on the app's Docker network and publishing no port at all; the end of `docker-compose.yml` shows how.
2. **An identity check in front.** A Cloudflare Access application on the app's hostname, allowing only your email. Give it a long session, since each installed copy of the app signs in separately.
3. **The app checks again.** Fill in the `CF_*` keys so the app verifies Access's signed token itself, then remove `ACCESS_ALLOW_OPEN` if you added it.

If you use a different reverse proxy (Caddy, nginx, Traefik), the same ideas apply, with two details:

- **Don't buffer `/api/events`.** It is a server-sent events stream with a heartbeat every 20 seconds.
- **Don't trust forwarded headers for identity.** The gate checks the direct peer address and a signed token, never `X-Forwarded-For` or a plain email header. If your proxy does its own login, you'll need to adapt `core/access.py`.

Prefer not to expose it at all? Use Tailscale, list its range in `TRUSTED_NETWORKS`, and reach the app over your tailnet. Use [Tailscale's HTTPS certificates](https://tailscale.com/kb/1153/enabling-https) if you want the install, push and Face ID features.

## Updating

```bash
cd SuperApp && docker tag super-app:latest super-app:previous && git pull && docker compose up -d --build && bash scripts/verify-deploy.sh
```

`verify-deploy.sh` confirms the running container actually has the new code and settings (it compares by hash, never printing a value). Database migrations run automatically at start and only ever add.

To roll back, check out an older commit and run `docker compose up -d --build` again. That leaves the data in `./data` as it is, including what a newer version's migrations did to it. [Undoing a deploy](../runbooks/restore.md#undoing-a-deploy) has a quicker way back and the copy taken before each migration.

## Backups

- Each section's database is snapshotted nightly into `data/backups`, using SQLite's online backup (safe while the app is running), and kept for `BACKUP_KEEP` days. What the sections share (captures, preferences, schedules) is included, and each morning a check opens the newest copies.
- **An encrypted copy off the server** is optional: set `R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` and `BACKUP_ENCRYPTION_KEY` to send the backups and your `.env`, encrypted, to Cloudflare R2 each night, with a practice restore every Sunday. Keep the encryption key somewhere else too. Restoring is in [`docs/runbooks/restore.md`](../runbooks/restore.md).
- **Back up `data/` and your `.env` separately**, to somewhere off the server. The `.env` holds `MONEY_TOKEN_KEY`, which is deliberately not in the app's own backups.
- Bank transactions can always be re-downloaded from Plaid; what can't be is your categories, rules, private marks, notes and tags, which is what Money's backup protects.

## Checking on it

| Where | What it tells you |
| --- | --- |
| `/healthz` | Alive, and a count per section |
| Needs you (the bell) | Failing jobs, sync conflicts, banks that need reconnecting |
| Schedules screen | Every background job and when it runs, with a way to change the time |
| `/api/mirror` | Each Notion database in the mirror and when it last synced |
| `/api/access-shadow` | What the gate would have refused while in shadow mode |
| `docker compose logs -f` | The server log. Values of secrets are never logged |
