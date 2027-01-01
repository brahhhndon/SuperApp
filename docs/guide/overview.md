# How SuperApp works

This is the architecture for people: what runs where, how data moves, and why it is shaped this way. The detailed, assistant-oriented version is [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md).

## The big picture

SuperApp is one web app with several sections (Date Night, Recipe Box, NYC Today, Career, Trip, Money, plus Today on top). It started life as three separate apps, each with its own container and port. They were merged into one process for two practical reasons:

1. **One hostname and one sign-in.** An installed web app keeps its own cookies, so every extra hostname is another login on every device.
2. **One budget for AI calls.** The spending limits for model APIs are kept in memory. Three processes meant three budgets, and each one believed it had the whole free tier to itself.

So today the app is one Docker container running one FastAPI process with one worker. (A second, small container holds the model for search by meaning.) The single worker is deliberate: the AI budget and several caches live in that process's memory.

```
Browser or installed app ──HTTPS──▶ identity check ──▶ FastAPI (one process)
                                                         ├─ serves the built React app
                                                         ├─ /api/<section>/...  each section's routes
                                                         ├─ scheduler: syncs, alarms, backups, briefs
                                                         └─ SQLite files under ./data
```

## Repository layout

| Path | What lives there |
| --- | --- |
| `web/` | The frontend. `web/src/shared/` is the frame, design tokens and shared components; `web/src/sections/<id>/` holds one folder per section |
| `server/main.py` | The one FastAPI app. It mounts every section under `/api/<section>` and serves the built frontend |
| `server/*.py` | Features that read across sections: Today, the morning brief, Needs you, quick capture, search by meaning, the weekly check-in, widgets, the MCP server |
| `core/` | Shared Python with no web framework in it: access gate, Notion client and two-way sync, AI layer and budget, scheduler, backups, push notifications, live availability checks |
| `apps/<section>/` | Each section's backend: `dining` (Date Night), `kitchen` (Recipe Box), `city` (NYC Today), `career`, `trip`, `money` |
| `scripts/` | Test runners, deployment checks, and probes that inspect settings without printing them |
| `docs/` | Product, design and architecture docs, screen specs, and these guides |

## Where data lives

**SQLite, one file per section.** Each section keeps its own database under `./data` (bind-mounted into the container and ignored by git). Recipes, restaurants, saved events, the career record, the trip snapshot and money each have their own file, plus a few shared ones: the app's own records (speed, AI costs), push subscriptions, schedules, and the weekly review. Upgrading or rolling back the code never touches them.

**Notion as the place you edit.** Records you might want to edit by hand or see elsewhere (restaurants, planned nights, recipes, saved events, the career record, the trip) live in a Notion workspace. Notion is never on the read path, though: each section keeps those records in its own SQLite file, and the app reads that.

**Money is the exception.** Bank data never goes to Notion. It stays in its own SQLite file on the server, with bank access tokens encrypted. See [money.md](money.md).

## Keeping Notion and the app in step

```mermaid
flowchart TB
  notion["Notion"]
  sync["Each section's sync on the server<br/>rate-limited queue, ~2.5 requests a second"]
  db[("SQLite<br/>one file per section")]
  api["App API<br/>/api/&lt;section&gt;"]
  device["The app on each device<br/>copy kept in IndexedDB"]

  notion <-- "only the fields that changed" --> sync
  sync <--> db
  db <--> api
  api <-- "answers and saves" --> device
```

- **Reading.** The app reads the section's own database. Edits made in Notion come in on that section's next sync, within minutes or at most an hour, or when you press Sync.
- **Writing.** Your edit is saved in the section's database at once, then sent to Notion in the background, only the fields you changed.
- **Conflicts.** The sync remembers what both sides last agreed on, field by field. If both changed the same field, Notion's value is kept, and yours is noted in the Needs you inbox so it isn't lost silently.
- **Rate limits.** Every Notion request in the process goes through one queue that respects Notion's limits and its `Retry-After` replies.

## On the device

- **Opens from the local copy.** The last answers are read from IndexedDB before the first paint, then the server's replace them. With no network at all, screens still open and a banner says how old the data is.
- **The service worker caches only the app shell**, never API answers, so the app never shows a stale page in place of a fresh one.
- **Install it.** On an iPhone, add it to the Home Screen to get push notifications and the app badge. On a Mac, Safari's Add to Dock makes it its own app.

## Scheduled work

The server does all background work; the phone runs none. Examples:

| Job | When |
| --- | --- |
| Notion sync | Every few minutes to every hour, by section |
| Morning brief | Early morning, pushed at the time you set |
| Reservation release alarms | 15 and 2 minutes before a release |
| Bank and card syncs | Several times a day (see [money.md](money.md)) |
| Restaurant discovery | Each morning, a search for new openings |
| Backups | Nightly, one section at a time |

You can see and change most schedules on the Schedules screen. Each job is wrapped so one failure is logged and shows in Needs you without stopping the others.

## The AI layer

All model calls go through one module (`core/llm.py`) with one shared budget (`core/budget.py`).

- **Two kinds of task.** A fast model files and classifies (for example, what kind of thing you just pasted). A stronger model writes (summaries, the brief).
- **Data decides the provider.** Public-data tasks, such as reading an event listing, may use free tiers from several providers, with automatic failover between them. Anything personal (your career, your notes, your money, what you capture) only goes to a paid Claude model. Providers whose free tiers may train on your prompts are excluded from career data entirely.
- **AI proposes, you confirm.** Anything a model had to interpret is saved as a draft or shown as a preview that needs a tap. Deterministic data, such as the structured booking details in a confirmation page, can be saved directly.
- **Typed output.** AI answers render through a fixed set of the app's own components, visibly marked as AI, never as raw HTML.
- **Logged.** Every call is logged with its model, tokens, timing and outcome. The AI log screen shows them.
- **A read-only door for Claude.** `POST /api/mcp` is an MCP server with four read-only tools (what's on, search, get a recipe, get a place), so Claude Desktop or Claude Code can answer questions from your data. Setup notes: [`docs/runbooks/mcp.md`](../runbooks/mcp.md).

## Security and access

- **One gate in front of everything** (`core/access.py`). Requests that come through a Cloudflare Tunnel must carry a signed Cloudflare Access token for an allowed email; the server checks the signature, not a plain header. Requests from networks you list as trusted (your LAN or Tailscale) get in without it. Docker bridge networks are never trusted.
- **Fails closed.** The container won't start with the gate unconfigured or in shadow mode unless `ACCESS_ALLOW_OPEN=1` says that's deliberate. Shadow mode, where the gate logs what it would refuse without refusing it, is there for checking a change; `TRUSTED_NETWORKS` is your way back in if a Cloudflare setting is wrong.
- **No public door.** Only the health check and "who am I" answer without the gate, and no outside service calls in: the app asks Notion and the banks for what changed.
- **Secrets stay in `.env`.** Scripts in `scripts/` report settings by name and length only, and never print a value.
- **Extra locks where they matter.** Money's private purchases sit behind Face ID (a passkey) on top of the gate, and the Home Screen widget only gets a reduced answer with no money or career data.

## Design and quality

- **One frame, many sections.** The top bar, dock and sidebar look the same everywhere; only content takes a section's accent color. Every color, size, space and duration comes from a design token.
- **Accessible by default.** Semantic HTML, labels on icon buttons, focus that returns where it came from, status never shown by color alone, and reduced-motion variants for every animation.
- **Measured, not promised.** Performance budgets (bundle sizes, Lighthouse scores, layout shift) and accessibility checks (axe, touch target sizes, contrast) are enforced by tests and CI. See [development.md](development.md) and [`docs/QUALITY.md`](../QUALITY.md).
