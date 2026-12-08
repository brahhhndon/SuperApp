<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="web/public/icon-192.png">
  <img src="web/public/icon-192-light.png" alt="SuperApp" width="88" height="88">
</picture>

# SuperApp

**One calm, fast app for a household's plans, places, recipes, events, trips and money.**<br>
Self-hosted, installable on phone and desktop, and built to tell you what matters before you ask.

![React 19](https://img.shields.io/badge/React-19-149eca?style=flat-square&logo=react&logoColor=white) ![Python 3.15](https://img.shields.io/badge/Python-3.15-3776ab?style=flat-square&logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-server-009688?style=flat-square&logo=fastapi&logoColor=white) ![SQLite](https://img.shields.io/badge/SQLite-per%20section-0f80cc?style=flat-square&logo=sqlite&logoColor=white) ![PWA](https://img.shields.io/badge/PWA-offline%20first-5a0fc8?style=flat-square&logo=pwa&logoColor=white) ![Docker](https://img.shields.io/badge/Docker-one%20container-2496ed?style=flat-square&logo=docker&logoColor=white)

[Tour](#a-tour) · [Everywhere in the app](#everywhere-in-the-app) · [How it's built](#how-its-built) · [Quick start](#quick-start) · [Guides](#read-more)

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/hero-dark.jpg">
  <img src="docs/images/readme/hero-light.jpg" alt="SuperApp's Today screen on a desktop browser, with the same screen on an iPhone in front: tonight's dinner, the evening's plan, and a column of live tiles for Money, Trip, Date Night, Recipes, NYC and Career" width="900">
</picture>

<sub>Every screenshot in this README comes from the built-in demo copy, which runs on fictional data.</sub>

</div>

<br>

## What it is

SuperApp is a personal "everything app" for one home. It replaces a drawer of single-purpose apps with one place that knows tonight's dinner, which restaurants you can still book this weekend, what's on in the neighborhood, what's left to book for the trip, and how much is safe to spend until payday.

- **It speaks first.** A morning brief, an alarm before a restaurant releases its tables, a quiet evening wrap-up. Nothing else interrupts.
- **It opens instantly.** Every screen loads from a copy on the device, works offline, and syncs when the network comes back.
- **It takes anything.** Throw it a link, a sentence or a dictated note, and it works out what it is and where it goes, with a preview before anything is saved.
- **AI shows its work.** Anything a model wrote is labeled, kept apart from your own data, and needs your tap before it counts.

It's opinionated on purpose: one owner, plus an optional partner with a narrower view, on one server you run yourself. You're welcome to run your own copy, read the code, or borrow ideas.

<br>

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/phones-dark.jpg">
  <img src="docs/images/readme/phones-light.jpg" alt="Four iPhone screens: Today, Date Night's month of evenings, Recipe Box's recipe cards, and Money's safe-to-spend card" width="900">
</picture>
<br>
<sub>Built for the phone first: a bottom tab bar in thumb reach, glass chrome, and big touch targets.</sub>
</div>

<br>

## A tour

### Today

One date across every section: the night out or the meal at home, saved events and trip stops, with a one-line summary of the evening on top. A week strip moves between days, and **Quick peek** opens any item without leaving the page.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/today-dark.jpg">
  <img src="docs/images/readme/today-light.jpg" alt="Today on a desktop: tonight's recipe with Start cooking, the evening's timeline, and At a glance tiles for each section" width="820">
</picture>

### Date Night

Which evenings you're both free, which restaurants you can still realistically book on each, and an alarm before tables are released. It checks live availability when you press a button, and it **never books for you**: you always finish the booking yourself.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/dining-dark.jpg">
  <img src="docs/images/readme/dining-light.jpg" alt="Date Night: a month calendar showing planned nights, busy nights and how many hard-to-get tables are still winnable each evening" width="820">
</picture>

### Recipe Box

Recipes with honest prep, cook and hands-off times, "what can I make with what I have", a week of meals, and a shopping list. Cook mode keeps the screen awake, and its named timers still go off when the phone is locked.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/kitchen-dark.jpg">
  <img src="docs/images/readme/kitchen-light.jpg" alt="Recipe Box: search, category chips and recipe cards showing times, ratings and how many ingredients are on hand" width="820">
</picture>

### NYC Today

What's actually happening in your corner of New York today, gathered from a dozen-plus public event sources and local blogs, with duplicates merged into one row. Filter by what, where and when, or switch to a list-and-map split.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/city-dark.jpg">
  <img src="docs/images/readme/city-light.jpg" alt="NYC Today: filters for type, neighborhood and time of day above event cards with place, time and price" width="820">
</picture>

### Money

A full personal-finance hub that only ever reads: safe to spend until payday, spending by category, recurring bills and subscriptions, a 90-day forecast, net worth and investments. A purchase you mark private stays private, even from a partner.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/money-dark.jpg">
  <img src="docs/images/readme/money-light.jpg" alt="Money overview: safe to spend until payday, purchases to look over, this month's spending against a usual month, upcoming bills and net worth by account" width="820">
</picture>

<details>
<summary><b>Trip</b> and <b>Career</b></summary>
<br>

**Trip.** A trip planned in Notion, checked here: what still needs booking and by when, whether each place is open when you plan to be there, the weather, and the next stop with a leave-by time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/trip-dark.jpg">
  <img src="docs/images/readme/trip-light.jpg" alt="Trip: a day-by-day plan for a city break with the forecast and the first stop" width="820">
</picture>

**Career.** One record of what you actually did. It helps tailor a résumé to a job by choosing from your confirmed achievements, and it never invents a claim.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/career-dark.jpg">
  <img src="docs/images/readme/career-light.jpg" alt="Career: a summary of roles and achievements, and a grid showing which parts of each role have nothing recorded yet" width="820">
</picture>

</details>

The full tour is in [docs/guide/sections.md](docs/guide/sections.md), and Money has its own guide: [docs/guide/money.md](docs/guide/money.md).

<br>

## Everywhere in the app

| | |
| --- | --- |
| **Search and Add** | <kbd>⌘</kbd> <kbd>K</kbd> (or Search on a phone) finds anything and jumps anywhere. Add takes a link, a sentence or a dictated note and shows a preview before saving. |
| **Needs you** | One bell for everything that wants attention: a table release in 15 minutes, a sync conflict, a card payment due, a purchase to look over. |
| **Live pill** | A running cook timer or the next countdown, such as a table release, stays in the top bar on every page. |
| **Works offline** | Every screen opens from the copy on the device. Your edits save at once, with Undo, and sync when you're back online. |
| **Two people, one owner** | An optional partner signs in with their own account and gets their own layout. They never see Career, and a surprise night out shows to them only as "Busy". |
| **Extras** | Push notifications, an iPhone Home Screen widget (through Scriptable), a weekly review, a read-only MCP server so Claude can answer "what's on this week?", and a screen of real-use performance numbers. |

<br>

## How it's built

```mermaid
flowchart LR
  devices["Phone, Mac, laptop<br/>(installed web app)"]
  gate["Identity check<br/>(Cloudflare Access, or Tailscale)"]
  devices -->|HTTPS| gate

  subgraph box["One Docker container"]
    ui["React web app<br/>(static files)"]
    api["FastAPI server<br/>/api/(section)"]
    jobs["Scheduler<br/>(syncs, alarms, backups)"]
    db[("SQLite files<br/>in ./data")]
    api --- db
    jobs --- db
  end

  gate --> ui
  gate --> api

  api <-->|"mirror + edits"| notion["Notion"]
  api -->|"one-way events"| gcal["Google Calendar"]
  api -->|"read-only"| banks["Plaid, Coinbase, Finnhub"]
  api --> models["Claude and other model APIs"]
  api -->|"public pages, on demand"| web["Event and booking sites"]
```

| Layer | What's there |
| --- | --- |
| **Frontend** | React 19, React Router and Vite. Plain CSS on design tokens, no component kit. TanStack Query keeps every answer in the browser's IndexedDB, so screens open from the device first. |
| **Backend** | One Python FastAPI process. Shared code in `core/` (access gate, Notion client, AI layer, scheduler, backups, push), each section in `apps/<section>/`, and what reads across sections in `server/`. |
| **Data** | One SQLite file per section. Notion is where shared records are edited, and the server keeps a mirror so the app never waits on it. Money data never goes to Notion. |
| **Deploy** | One Dockerfile and one `docker-compose.yml`, behind a tunnel or reverse proxy with an identity check, or on your home network only. |

<details>
<summary>Where things live in the repo</summary>

```text
SuperApp/
├── web/            React app, demo copy (web/demo) and Playwright tests (web/e2e)
├── server/         FastAPI entry point and the cross-section glue
├── core/           Shared server code: access, Notion, AI, scheduler, backups, push
├── apps/           One folder per section: career, city, dining, kitchen, money, trip
├── embedder/       Local embedding model, so search by meaning keeps personal text on the server
├── scripts/        Checks, deploy verification and maintenance scripts
├── docs/guide/     Guides for people
└── docs/           Specs, design and architecture notes (mostly for AI assistants)
```

</details>

More in [docs/guide/overview.md](docs/guide/overview.md).

<br>

## Quick start

### See it in two minutes

No server, no keys, fictional data. You need Node 22.22 or newer (CI uses Node 26).

```bash
git clone https://github.com/brahhhndon/SuperApp.git && cd SuperApp/web && npm ci && npm run demo
```

Open **http://localhost:5174**. This is the real interface answering from recorded demo data.

### Run your own copy

You need Docker.

```bash
git clone https://github.com/brahhhndon/SuperApp.git && cd SuperApp && cp .env.example .env && printf '\nACCESS_ALLOW_OPEN=1\n' >> .env && docker compose up -d --build
```

Open **http://localhost:8090** on that machine. On Linux, first set `PUID` and `PGID` in `.env` to your own user's (`id -u`, `id -g`); the defaults (99 and 100) suit Unraid. With the template's defaults it starts with sample recipes and restaurants, every integration stays quiet until you give it a key, and the port listens on the host's loopback address only.

> [!IMPORTANT]
> `ACCESS_ALLOW_OPEN=1` is only for trying the app locally on `127.0.0.1:8090`. Remove it and read [docs/guide/setup.md](docs/guide/setup.md) before exposing the app to your network or the internet — it covers the access settings (`TRUSTED_NETWORKS`, Cloudflare Access) and what each key in `.env` is for.

<br>

## Read more

| Guide | What it covers |
| --- | --- |
| [Overview](docs/guide/overview.md) | How the pieces fit: data flow, Notion sync, offline, AI, security |
| [Sections](docs/guide/sections.md) | A tour of each section and the shared features |
| [Money](docs/guide/money.md) | The finance hub, its data sources, and its privacy model |
| [Self-hosting](docs/guide/setup.md) | Requirements, every `.env` key by name, Docker, tunnels, backups |
| [Development](docs/guide/development.md) | Running it locally, tests, git hooks, CI |
| [FAQ](docs/guide/faq.md) | Common questions |

> [!NOTE]
> Files such as `CLAUDE.md`, `AGENTS.md`, `.claude/rules/` and the specs in `docs/specs/` are written mainly for the AI coding assistants that work on this code. They're accurate but terse. [docs/README.md](docs/README.md) indexes them; the guides above are the human-friendly versions.

<br>

## License

[MIT](LICENSE): run it, change it, borrow from it, keep the notice.
