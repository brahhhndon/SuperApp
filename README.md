<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="web/public/icon-192.png">
  <img src="web/public/icon-192-light.png" alt="SuperApp" width="88" height="88">
</picture>

# SuperApp

**Tonight's dinner, this weekend's table, what's on nearby, the trip and how much is safe to spend: one app that tells you before you ask.**<br>
It does the jobs of a restaurant-alert app, a recipe manager, an events newsletter, a trip planner and a budgeting app, and because it's one app, each part knows what the others know.<br>
Self-hosted. Never books, buys or moves money. Anything AI wrote waits for your tap.

[![Tests](https://img.shields.io/github/actions/workflow/status/brahhhndon/SuperApp/ci.yml?branch=main&label=tests&logo=githubactions&logoColor=white)](https://github.com/brahhhndon/SuperApp/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE) ![Installable on iPhone and Mac](https://img.shields.io/badge/installs%20on-iPhone%20%C2%B7%20Mac%20%C2%B7%20any%20browser-5a0fc8?logo=pwa&logoColor=white) ![Docker Compose](https://img.shields.io/badge/runs%20on-Docker%20Compose-2496ed?logo=docker&logoColor=white)

[Why use it](#why-use-it) · [A day with it](#a-day-with-it) · [Tour](#a-tour) · [You stay in charge](#you-stay-in-charge) · [Is it for you?](#is-it-for-you) · [Try it](#try-it) · [Guides](#read-more)

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/hero-dark.jpg">
  <img src="docs/images/readme/hero-light.jpg" alt="SuperApp's Today screen on a desktop browser, with the same screen on an iPhone in front: tonight's dinner, the evening's plan, and a column of live tiles for Money, Trip, Date Night, Recipes, NYC and Career" width="900">
</picture>

<sub>Every screenshot in this README comes from the built-in demo copy, which runs on fictional data.</sub>

</div>

<br>

## Why use it

Planning an ordinary week means checking a calendar, three booking sites, a recipe app, a shopping list, two event newsletters, a trip doc and a bank app, and carrying in your head how they relate. SuperApp holds all of that in one place, so it can do what no single app can:

- **It connects the dots for you.** You're free Friday, a place you starred releases its tables Thursday at 10:00, and you've already spent most of this month's eating-out money. Separate apps each know one of those; SuperApp puts all three in front of you together.
- **It speaks first, then stays quiet.** One sentence in the morning, an alarm before a table drops, a timer when the bread is done. No feeds, no badges for things that can wait.
- **It's instant, even offline.** Every screen opens from a copy on your device. Edits save at once, with Undo, and sync when you're back online.
- **It takes whatever you throw at it.** Paste a recipe link, a restaurant, a sentence or a dictated note; it works out what it is and where it goes, and shows you before saving.
- **It's yours.** It runs on your own server. Your bank data, recipes and plans live there, not on someone else's servers, and nothing is sent to the author.

| Instead of | SuperApp's version | What you get that the separate app can't give you |
| --- | --- | --- |
| Restaurant alerts and a list of hard tables | **Date Night** | Your calendar's free evenings, how many hard-to-get places are still winnable on each, and an alarm before the tables you want are released |
| A recipe app and a shopping list | **Recipe Box** | "What can I make with what I have", a week of meals that shows up on Today, and cook timers that ring with the phone locked |
| Event newsletters and listings sites | **NYC Today** | A dozen-plus sources merged into one list for your neighborhood, and the artists and venues you follow kept in view |
| A budgeting app | **Money** | Safe to spend until payday, purchases you mark private that stay private even from AI and a partner, and a surprise night whose charge doesn't give it away |
| A trip doc and a maps app | **Trip** | What still needs booking and by when, whether each place is open when you'll be there, and a leave-by time for the next stop |
| A brag doc and a résumé editor | **Career** | A résumé tailored from achievements you've confirmed, never from claims a model made up |

## A day with it

> **7:30am.** One line on your phone: tonight's dinner at home, and a restaurant you starred releases Friday's tables at 10:00. Days with nothing fixed send nothing.
>
> **9:45am.** *Be ready:* the release is in 15 minutes. You open the booking site from the alarm and book Friday yourself. Your partner sees the night on their own Today, unless you mark it a surprise; then it just says *Busy*, and the charge in Money won't give it away.
>
> **12:30pm.** You paste a recipe link someone sent you. It lands in the Recipe Box with honest times and how many of its ingredients you already have.
>
> **6:00pm.** Today shows the evening in one place: tonight's recipe with *Start cooking*, the free show you saved for after Friday's dinner, and what's safe to spend until payday.
>
> **7:40pm.** The oven timer goes off on your locked phone, named for what's in the oven, not "Timer 2".

<br>

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/phones-dark.jpg">
  <img src="docs/images/readme/phones-light.jpg" alt="Four iPhone screens with the bottom tab bar: Today, Date Night's month of evenings, Recipe Box's recipe cards, and Money's safe-to-spend card" width="900">
</picture>
<br>
<sub>Built for the phone first: a bottom tab bar in thumb reach, glass chrome, and big touch targets.</sub>
</div>

<br>

## A tour

### Today

One date across every section: the night out or the meal at home, saved events and trip stops, with a one-line summary of the evening on top. It changes with the time of day: a short brief in the morning, a wrap-up in the evening. A week strip moves between days, and **Quick peek** opens any item without leaving the page.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/today-dark.jpg">
  <img src="docs/images/readme/today-light.jpg" alt="Today on a desktop: tonight's recipe with Start cooking, the evening wrap-up, and At a glance tiles for each section" width="820">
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

A full personal-finance hub that only ever reads: safe to spend until payday, spending by category, recurring bills and subscriptions, a 90-day forecast, goals, net worth, investments and a tax-year summary. **Ask Money** answers plain questions about it. A purchase you mark private stays private, even from a partner.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/money-dark.jpg">
  <img src="docs/images/readme/money-light.jpg" alt="Money overview: safe to spend until payday, purchases to look over, this month's spending against a usual month, upcoming bills and net worth by account" width="820">
</picture>

<details>
<summary><b>Trip</b> and <b>Career</b></summary>
<br>

**Trip.** A trip planned in Notion, checked here: what still needs booking and by when, whether each place is open when you plan to be there, the weather, and the next stop with a leave-by time. When a booking's email changes a time or cancels it, the plan follows.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/trip-dark.jpg">
  <img src="docs/images/readme/trip-light.jpg" alt="Trip: one day of a city break, with the forecast, its bookings and the walk between stops" width="820">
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
| **Extras** | Push notifications, an iPhone Home Screen widget (through Scriptable), a weekly money check-in, a read-only MCP server so Claude can answer "what's on this week?", and a screen of real-use performance numbers. |

<br>

## You stay in charge

An app that knows this much has to earn it. SuperApp is built to fail on the side of asking:

| | |
| --- | --- |
| **It never acts for you** | It links out to book and never books. Live availability checks are read-only and anonymous, one per button press. Money only reads: bank access is read-only and a Coinbase key that could trade is refused. |
| **AI shows its work** | Anything a model wrote is labeled, kept apart from your own data, and needs your tap before it counts. Personal data goes only to a paid model, never a free tier, and every call is logged with what it cost. |
| **Private stays private** | A purchase you mark private shows only your own label, everywhere, and is left out of notifications, the widget and anything sent to Claude. Tests plant marker words in every private field and fail if one ever reaches the model. |
| **Two people, one owner** | An optional partner signs in with their own account and gets their own layout. Anything not explicitly opened to them is refused by default, and they never see Career. |

More than 11,000 tests run on every change, plus browser tests on phone and desktop layouts. How each guarantee is enforced is in [docs/guide/overview.md](docs/guide/overview.md) and [the Money privacy model](docs/guide/money.md#the-privacy-model-in-plain-words).

## Is it for you?

> [!NOTE]
> SuperApp was built for one household in New York, not as a product. It fits if you're comfortable running a Docker container on a home server or NAS, and you want one app for a couple's plans, meals and money. Recipe Box, Money, Trip and Career work anywhere; Date Night's mechanics work anywhere but its sample restaurants are New York's; **NYC Today is New York only.** There are no accounts beyond an owner and an optional partner. If that's not you, the demo is still a working example of an offline-first, AI-careful personal app to learn from or fork.

<br>

## Try it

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

## How it's built

```mermaid
flowchart LR
  devices["Phone, Mac, laptop<br/>(installed web app)"]
  gate["Identity check<br/>(Cloudflare Access, or Tailscale)"]
  devices -->|HTTPS| gate

  subgraph box["The app's Docker container"]
    ui["React web app<br/>(static files)"]
    api["FastAPI server<br/>/api/(section)"]
    jobs["Scheduler<br/>(syncs, alarms, backups)"]
    db[("SQLite files<br/>in ./data")]
    api --- db
    jobs --- db
  end

  gate --> ui
  gate --> api

  embed["Embedding model<br/>(its own small container)"]
  api -->|"search by meaning"| embed
  api <-->|"two-way sync"| notion["Notion"]
  api -->|"one-way events"| gcal["Google Calendar"]
  api -->|"read-only"| banks["Plaid, Coinbase, Finnhub"]
  api --> models["Claude and other model APIs"]
  api -->|"public pages, on demand"| web["Event and booking sites"]
```

| Layer | What's there |
| --- | --- |
| **Frontend** | React 19, React Router and Vite. Plain CSS on design tokens, no component kit. Every answer is also kept in the browser's IndexedDB, so a screen can be drawn with no connection. |
| **Backend** | One Python FastAPI process. Shared code in `core/` (access gate, Notion client, AI layer, scheduler, backups, push), each section in `apps/<section>/`, and what reads across sections in `server/`. |
| **Data** | One SQLite file per section. Notion is where shared records are edited, and each section keeps its own copy in step with it, so the app never waits on Notion. Money data never goes to Notion. |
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

## Read more

| Guide | What it covers |
| --- | --- |
| [Overview](docs/guide/overview.md) | How the pieces fit: data flow, Notion sync, offline, AI, security |
| [Sections](docs/guide/sections.md) | A tour of each section and the shared features |
| [Money](docs/guide/money.md) | The finance hub, its data sources, and its privacy model |
| [Self-hosting](docs/guide/setup.md) | Requirements, the `.env` keys that matter by name, Docker, tunnels, backups |
| [Development](docs/guide/development.md) | Running it locally, tests, git hooks, CI |
| [FAQ](docs/guide/faq.md) | Common questions |

> [!NOTE]
> Files such as `CLAUDE.md`, `AGENTS.md`, `.claude/rules/` and the specs in `docs/specs/` are written mainly for the AI coding assistants that work on this code. They're accurate but terse. [docs/README.md](docs/README.md) indexes them; the guides above are the human-friendly versions.

<br>

## Questions and problems

Ideas and bug reports are welcome in [Issues](https://github.com/brahhhndon/SuperApp/issues). Please don't paste anything from your `.env`: `bash scripts/show-env.sh` prints it with every secret replaced by its length. Report a security problem privately through [GitHub's private vulnerability reporting](https://github.com/brahhhndon/SuperApp/security/advisories/new).

## License

[MIT](LICENSE): run it, change it, borrow from it, keep the notice.
