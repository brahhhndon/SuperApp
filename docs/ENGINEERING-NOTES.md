# Super App

Three self-hosted apps consolidated into one. **All four phases are written and
the merged app is what runs in production** — one container on Unraid, behind
one Cloudflare Access hostname. The three original containers are gone.

(This paragraph said "none of it is deployed yet" for a while after it was,
which contradicted the sentence two below it. If you are reading this and the
repo disagrees with it, the repo is right.)

The merged app is `server/main.py`: one container, one hostname, port 8080,
three sections under `/api/dining`, `/api/kitchen` and `/api/city` with the
frontend at `/`. Build and run it from the repo root.

**There is no rollback any more.** The per-app Dockerfiles, compose files,
entrypoints and the Express kitchen server were deleted once the merged app had
run in production, along with both retired frontends. Going back means going
back through git history, not `docker compose up` in `apps/<name>`.

What that deletion could not touch is data: every `data/` directory is
gitignored, so `git pull` never removed a database or a backup. The old
standalone directories under `apps/*/data/` are still on the server, orphaned
but intact, if anything needs recovering from them.

The full migration plan was kept outside the repository, as a private page.

## The merged app — read this before deploying it

**The access gate starts in shadow and must stay there for a while.** This
deploy changes the shape of the setup underneath it: one hostname, one
Cloudflare Access application, one AUD tag where there were three. That is
exactly when the configuration is most likely to be wrong, and a wrong AUD looks
identical to a correct one until a real token arrives — at which point it
refuses every tunnel request, from a box you may only reach through the tunnel.
Keep `TRUSTED_NETWORKS` populated throughout; Tailscale is the way back in.

```bash
curl -s localhost:8080/api/access-shadow | jq
```

`would_refuse` is the number to read. Set `ACCESS_SHADOW_MODE=false` only once
it has been zero over several days of ordinary traffic.

**The two databases must be different files, and the app refuses to start if
they are not.** dining and kitchen both read `DB_PATH`, and both define a
`schema_migrations` table with incompatible schemas — dining keys on an integer
`version` with a NOT NULL `applied_at`, kitchen on the filename with a defaulted
one. One variable for both means whichever migrates first wins the
`CREATE TABLE IF NOT EXISTS` and the other fails on its first insert. They read
`DINING_DB_PATH` and `KITCHEN_DB_PATH` now, still falling back to `DB_PATH` so
an existing single-app container needs no environment change.

**Why one process rather than three behind a reverse proxy.** A proxy would give
one hostname just as well and would be less work. What it would not give is the
thing the shared layer was built for: `core/budget.py` keeps its window **in
memory**, so three containers mean three windows and dining and kitchen each
believe they have the whole free tier. That double-spend has been fixed in code
since Phase 1 and is only actually fixed by sharing a process. The same goes for
city's search cache and its 6MB Dice sitemap. It is also why the image runs one
uvicorn worker: a second would keep its own copy of all three.

**`/auth/google/callback` is deliberately not under a section prefix.** It is
registered with Google as an authorized redirect URI. Moving it breaks no test
— it breaks calendar sync in production, silently, the next time anyone
reconnects.

### Connecting Google Calendar, and the five things that block it

Worked through end to end on the real deployment. They surface one at a time,
each only after the previous one clears, so it is worth knowing the whole chain
rather than debugging it as five unrelated problems.

Two were bugs in this repo, both only reachable behind a TLS-terminating proxy
and so invisible to the suite until then:

1. **`(insecure_transport) OAuth 2 MUST utilize https.`** The callback passed
   `str(request.url)` to the token exchange. cloudflared terminates TLS and
   forwards plain http, so the reconstructed URL said `http://`. It is built
   from `OAUTH_REDIRECT_URI` plus the incoming query string now — the value
   registered with Google and assigned to `flow.redirect_uri`, so the truthful
   one. **Not** fixed with uvicorn's `--forwarded-allow-ips`: trusting
   `X-Forwarded-Proto` means trusting `X-Forwarded-For`, and `core/access.py`
   reads the client address for the trusted-network check.
2. **`(invalid_grant) Missing code verifier.`** `authorization_url()` generates
   a PKCE verifier, hashes it into the challenge it sends Google, and leaves it
   on the flow — which `web_authorization_url()` discarded. `state` was carried
   across the round-trip; the verifier, the half that never travels to Google,
   was not.

Three were Google Cloud console state, not code:

3. **`Error 403: access_denied`** — the consent screen is in *Testing*, which
   admits only listed test users. Add yourself, or publish. Testing also
   expires refresh tokens after 7 days, which would break the nightly sync
   weekly, so publishing is the better answer for a single-user deployment.
4. **`redirect_uri_mismatch`** — `OAUTH_REDIRECT_URI` must match the registered
   URI exactly, trailing slash included.
5. **`accessNotConfigured`** — OAuth and the API are separate switches. The
   Calendar API has to be enabled on the project; authorizing the app only lets
   it *ask*. Propagation takes a few minutes.

`TOKEN_PATH` must point at the volume (`/data/dining/token.json`). The default
is relative to the working directory, so a token written there is destroyed by
the next `up --build` — and the symptom, "No Google token yet", is exactly what
a failed authorization looks like.

## The three apps

| Package | Was | Product name | Stack today | Container port |
|---|---|---|---|---|
| `apps/dining` | date-night | Date Night | Python 3.12 · FastAPI · SQLAlchemy · APScheduler · React 18 + Vite 5 | 5055 |
| `apps/kitchen` | meal-prep | Recipe Box | Python 3.12 · FastAPI · SQLAlchemy · React 18 + Vite 5 | 3000 |
| `apps/city` | brooklyn-today | NYC Today | Python 3.12 · FastAPI · uvicorn · httpx (async) | 5050 |

Container ports are what each app listens on **standalone**. Merged, there is
one port — 8080 — and the sections are paths.

**On the naming.** The old repo was `brooklyn-today` on disk but deployed
everything — image, container, compose project — as `nyc-today`. That mismatch
is now resolved deliberately rather than accidentally: `city` is the internal
package name (matching `dining` and `kitchen`), **NYC Today** is the product
name a person sees. The `nyc-today` *container* name disappears in Phase 4 when
all three become one container.

## Decisions already made — do not relitigate these

These were settled at the start of the migration. If a change seems to require
reopening one, say so explicitly rather than quietly working around it.

1. **Everything becomes Python.** Two of three apps already are, and the
   largest and most active (dining, ~10k lines of FastAPI) is one of them.
   `apps/kitchen`'s ~1,300-line Express server is the smallest piece in the
   estate, so it is the one that ports. Not the other way round.
2. **One hostname, paths per section** — `/dining`, `/kitchen`, `/city`.
   One Cloudflare Access policy, one cookie domain, one certificate.
3. **Access identity is required.** There is no anonymous path. See below.
4. **One visual identity, four accents.** Revised 2026-09-07, and **reopened
   in part on 2026-10-04** — see below.
   This started as *three* identities with shared primitives, and that was the
   wrong call once all three sat under one nav: the frame changed typeface and
   ground color every time you moved between sections, which reads as three
   products rather than one.

   The ground-color half of that was deliberately reopened when the palette
   moved to **tonal surfaces**: `--ground`, `--surface` and `--surface-2` are
   now the section's accent mixed into a neutral base, so each section's page
   does carry its own cast again. That is Material's seed-derived model and it
   was an explicit request.

   **What keeps it from being the same mistake: the frame does not move.** The
   shell keeps one typeface, one layout and one *neutral* glass (`--glass-chrome`,
   mixed from `--tint-base` rather than `--surface`), so navigating between
   sections changes the content's cast and nothing about the chrome. The
   original failure was the frame changing, not the content having an identity.
   If the nav ever starts tinting per section, this decision has been lost.
5. **Git history is preserved.** The three repos came in via `git subtree add`
   without `--squash`, so `git blame` reaches the original commits. It reports
   the *original* paths (`app.py`, not `apps/city/app.py`) because ancestor
   commits predate the move — that's expected, not damage. `git log -- <newpath>`
   shows only the merge commit for the same reason; use `git blame` or
   `git log --full-history -- <oldpath>`.

### Single user, and what follows from it

The owner is the only user for the foreseeable future. This is a real
simplification, not a temporary state to design around:

- **city's anonymous per-browser identity goes away.** It currently mints an
  anonymous cookie (`_current_user_key`, `_jwt_subject`, `_attach_uid` in
  `apps/city/app.py`) so digests work without a login. With Access identity
  required there is exactly one user, so digests key to the Access email and
  that machinery is deleted rather than ported.
- **Per-IP rate limiting in city is vestigial.** `RATE_LIMIT_SEARCHES` exists
  to stop several users getting the server IP banned by Reddit/Dice/Meetup.
  With one user it protects nothing that the shared LLM budget and
  `MAX_CONCURRENT_SEARCHES` don't already cover. Keep the outbound concurrency
  cap; drop the per-IP budget.
- **Don't build multi-tenancy.** No per-user columns, no tenant scoping. The
  kitchen schema already got this right on purpose — `favorite` and `rating`
  are shared, "one box for two people."

### Visual identity: one design, three accents

All three sections share a ground family, an ink, a set of status colors and a
display face. **The accent is the only thing that changes** — brass for dining,
terracotta for kitchen, ember for city.

It did not start there. dining was a supper club (Bodoni Moda, brass on
banquette green), kitchen was dark plum with turmeric, city was ember on
near-black. Each was coherent alone and the three together were not: the nav
changed typeface and the page changed ground color every time you moved
between sections. Three good identities under one roof read as three products.

What made the convergence cheap was how much they already agreed on. Both React
apps had independently arrived at Karla for body and Space Mono for data; two
of the three already shared Bricolage Grotesque for display; and the three
"inks" were `#F0EADB`, `#F7F2E9` and `#F0EDE8` — the same warm white written
three times. The real divergence was the ground family and dining's Bodoni.

Two accents were also **too close to be a choice**: dining's brass `#D9A93C`
and kitchen's turmeric `#E3A03C` are a few degrees apart, which reads as a
mistake rather than a decision. kitchen moved to terracotta.

(kitchen's `--paper` is still the *text* color and `--ink` the background,
backwards from every other token name here — which is why the `--k-` namespace
exists.)

Implemented in `web/src/shared/tokens.css`:

- **Shared on `:root`:** type scale, spacing ladder, radii, motion, body and
  data faces. The desktop media query moves the whole ladder at once, so a
  section overriding one step would silently opt out — `tokens.test.js`
  enforces that none do.
- **Per section, under `[data-section]`:** `--accent`, and nothing else. Each
  section still aliases its original names (`--felt`, `--brass`, `--k-surface`)
  so its ported stylesheet keeps working unchanged, but every alias points at a
  shared token.

A component must never hardcode a color. `tokens.test.js` used to check that
every section filled every semantic slot, because a missing one silently
inherited dining's palette. That check is inverted now: a section may define its
accent and **must not** define anything else, because the failure mode has
changed from "one section forgot a color" to "one section quietly drifts back
to its own ground". It also asserts the three accents are actually distinct.

**The chrome stays put.** The nav uses the shared body face, not
`--font-display`. Using the display face made the whole nav change typeface
between sections, so the frame shifted every time the contents did. Section
identity comes through the accent underline and the content.

## The shared layer: `core/`

**Not `platform/`.** The plan called it that; `platform` is a Python stdlib
module and a top-level package by that name shadows it, breaking uvicorn and
httpx, both of which import it.

`core/access.py` is the one access gate, replacing three that disagreed. It
verifies Cloudflare's **signed** token — audience and issuer included — and
never reads the plaintext `Cf-Access-Authenticated-User-Email` header that
dining and city used to trust. A test enforces that structurally via the AST,
so an edit can't quietly reintroduce it.

Two bugs both original ports had, fixed here: the CIDR check is IPv4-only in
kitchen (so every Tailscale IPv6 peer read as untrusted), and neither stripped
the `::ffff:` prefix a dual-stack socket puts on IPv4 peers.

### Shadow mode — read this before turning it off

dining **and city** run the new gate alongside what they had. **The new gate
decides nothing.**

city is the sharper case: it has no access gate at all — no `before_request`, no
403 anywhere in `app.py` — so *every* disagreement its report shows is a request
that works today and would stop working the moment the gate is enforced. Its
identity now prefers a verified token (a forged header could previously reach
another person's digests), keeping the existing `u_ + sha256(email)[:16]`
derivation so saved digests aren't orphaned. The header-trusting fallbacks and
the anonymous cookie go when enforcement lands, not before — while the gate
refuses nothing, a request without a token still has to resolve to something. It records where the two disagree, because a wrong `CF_ACCESS_AUD`
is indistinguishable from a correct one until a real token arrives, and being
wrong refuses every tunnel request — from a box you may only reach through the
tunnel.

```bash
curl -s localhost:5057/api/access-shadow | jq   # dining
curl -s localhost:5050/api/access-shadow | jq   # city
```

`would_refuse` is the number that matters: each one is a lockout that hasn't
happened yet. Turn `ACCESS_SHADOW_MODE=false` only when it has been zero over
several days of real traffic and `safe_to_enforce` is true. Keep
`TRUSTED_NETWORKS` populated throughout — Tailscale is the way back in.

Requires `CF_TEAM_DOMAIN` and `CF_ACCESS_AUD` (Cloudflare Access dashboard).
Without them the shadow gate reports `access-not-configured` for every tunnel
request and the comparison means nothing.

## `core/llm.py` and `core/budget.py`

One provider layer and one spending budget, replacing two of each. dining's
modules literally opened with *"Structural port of meal-prep/server/providers.js"*
and the same for its rate limiter.

**The budget is the one with teeth.** dining and kitchen listed the *same five
API keys* and each ran its own in-process window, so both believed they had the
whole free tier and the quotas were double-spent invisibly. Now there is one
window, and every call is attributed to the feature that made it —
`rate_limit.usage("groq")` shows the split.

**Behavior change to know about:** dining now tops out at **20** of groq's 30,
not all 30, because `FLOORS` in `core/budget.py` reserves 5 each for kitchen and
city. Before the merge dining took all 30 — and so did kitchen, from the same
quota. Floors are a starvation guard, not an allocation: everything above them
is first-come.

**Claude has a tighter budget than the free four** (10 vs 30), because it spends
real money. kitchen had this; dining's port had flattened it.

**`shared=False` for feature-private keys.** dining's `web:brave` search budget
belongs to dining alone, so the inter-feature floors must not carve it up — that
bug shrank a requested budget of 30 to 10 before a test caught it. Sharing is
stated at the call site, never inferred, so a genuinely shared provider pot
can't quietly lose its floors.

Model IDs go stale as a matter of course. A provider failing *consistently*
(not a 429) usually means its `_MODEL` constant needs updating, not that
anything here broke.

## `core/geo_nyc.py`

city's geocoder, now shared — **110 neighborhoods across all five boroughs,
covering all 179 zips**, overlapping where reality does (11206 really is both
Williamsburg and Bushwick), with a community-board fallback for permit rows
carrying only a street segment.

It held 19 Brooklyn neighborhoods and 40 zips until 2026-09-27, and the other
91 lived in `apps/city`'s own `BOROUGHS` — the same shape, a second copy, and the
reason this section says what it says below. Identical for Brooklyn; present only
in city for the other four. Since `_neighborhoods_of` reads *this* module,
`ZIP_TO_BOROUGH` resolved 179 zips and `ZIP_TO_NEIGHBORHOODS` resolved 40, so a
Manhattan event passed the borough filter and came out with no neighborhood at
all. The picker offered 22 Manhattan neighborhoods and every one showed nothing.
Nothing raised and the suite was green: a filter returning nothing is what a
filter does.

`tests/test_geo_nyc.py` asserted the absence — "not an error waiting to happen, a
list nobody has written yet". It was one. The test that would have caught it is
the one there now: **every zip must resolve to at least one neighborhood.**

**This one flows the other way.** city is the donor; dining is the beneficiary.
dining's discovery pipeline gets a neighborhood as free text from a model and
used to test it with `"greenpoint" in neighborhood.lower()` — one of nineteen
neighborhoods, and happy to match "Greenpointe Bar & Grill" in Michigan. It
resolves on word boundaries now, and a neighborhood alone implies its borough,
so "Bushwick" lands in the Brooklyn tier confidently instead of falling through
to a guess.

city keeps what is genuinely its own in `BOROUGHS`: how each event *source*
names a place — Eventbrite slugs, Dice tokens, Meetup localities, subreddits
(`NEIGHBORHOOD_SUBS`), park-ID prefixes. **Only the geography moved, and it
moved completely**: city states neither `neighborhoods` nor `zips` now, it derives
both, and a test fails on a literal of either inside `BOROUGHS` — that is a second
copy by definition. Another asserts the two modules agree on every borough.

The subreddit map is the useful edge of that line. It lived inside the
neighborhood dicts and did *not* follow them into `core/`: a subreddit is how
reddit names a place, exactly like a Dice token, and `core/` has no business
knowing reddit exists. A test asserts `geo_nyc.py` never mentions it.

## `core/scheduler.py` and `core/backup.py`

**city now has backups. It never did.** Saved digests are the only thing in that
app a person made rather than the app deriving it, and nothing protected them.
`GET /api/backups` lists them; `POST /api/backups` runs one now. It also
snapshots `source_health.db` when that exists, which is cheap and occasionally
useful, but that one rebuilds itself from observation.

Backups run at **04:45** for city and **03:15** for dining, deliberately apart —
after the merge they share a process and there is no reason to spike together.

`core/backup.py` keeps dining's guarantees: SQLite goes through the **online
backup API**, never a file copy (with WAL on, copying under a write lock loses
the `-wal`); every backup is verified as it is written; `resolve()` treats the
filename as hostile because it arrives from a URL. Pruning is **per target** so
a nightly archive can't evict the database snapshots by being more numerous.

`core/scheduler.py` keeps the settings dining chose for a box that sleeps —
`coalesce` (one run on wake, not a burst), `max_instances=1`, an hour of misfire
grace. Failure containment is now a property of *registration*: dining's backup
job wrapped itself by hand, the calendar sync and discovery jobs did not.

### `core/schedules.py` — schedules you can change

There are **four** `Scheduler` instances in this process, one per section, left
over from four containers. So "what is scheduled" and "change when that runs"
cannot be methods on a scheduler; `core/schedules.py` is the registry that
spans them, and `/api/schedules` is the screen.

A schedule used to be a line of code, which was right while changing one meant
a rebuild. An override is stored in its own tiny SQLite file — deliberately not
in any section's database, because a schedule belongs to no section and putting
it in one would make that section's backup responsible for another's settings —
and applied *over* the code default at registration, before `start()`. The code
keeps saying what a sensible default is; the store says what you chose instead.

Four things here were each a bug first:

- **A paused job must not come back running.** `start()` built every job from
  `self.jobs` and never read `enabled`, so a job paused on screen was handed to
  APScheduler with a live fire time on the next boot while `describe()` went on
  reporting it paused. Added paused now, via `next_run_time=None`.
- **Editing a paused job's schedule must not resume it.** `reschedule_job`
  assigns a fire time, and a job with a fire time is not paused.
- **A schedule that would run constantly is refused.** APScheduler does not
  reject an interval with no length, it *clamps* it to one second — and cron
  has its own door to the same place (`{"second": "*"}`). The check builds the
  trigger and asks when it would fire rather than parsing the arguments, because
  the first version did the arithmetic, closed one door and left the other open.
- **"Run now" returns immediately.** It used to run in the request thread, and
  Cloudflare abandons a request at 100 seconds; the result lands on
  `last_result`, which the screen already reads.

`core/tasks.py` is that last one made general — start, report progress, read
state — for any long operation a request kicks off and stops waiting for. The
result outlives the run, because backgrounding work that loses its answer only
moves the problem.

**Every job body signals failure by raising.** `_wrap` catches everything,
which is the whole reason it exists, so a body that swallows its own failure
leaves the scheduler unable to tell a failed run from a clean one. Four of them
did, and reported nightly backups and discovery runs as successful while the
screen showed "last run fine" in green. A body that returns a string is
returning a *success* message, however grim it reads.

### `core/fetch.py`

Written now that it has an adopter — it was deliberately left out for two phases
precisely so it would not be designed against guesses. city's conversion is the
adopter: one pooled `httpx.AsyncClient` with a per-host concurrency cap,
replacing the connection `requests` opened and dropped on every one of ~20 calls
per search.

**It is not a retry layer, a cache, or a circuit breaker.** Each fetcher already
decides what a failure means to it — reddit skips a rate-limited subreddit
quietly, eventbrite returns `""` for a bad page and keeps the others — and a
policy here would silently overrule all of them. Failure handling stays where the
meaning is.

**`follow_redirects=True` is the line that matters.** `requests` follows
redirects by default and `httpx` does not, so a port that misses it hands the
parser a 301's empty body: no exception, no log, zero events, indistinguishable
from a quiet Saturday. `tests/test_fetch.py` pins it.

`gather_map` replaces `pool.map` (order preserved, one failure isolated to its
own slot) and `gather_labelled` replaces the `submit`/`as_completed` fan-out.

### One build context

Everything builds from the repo root, because the image ships `core/`, all four
sections and the built frontend. This section used to say the contexts differed
and that "only kitchen still builds from its own directory, until it adopts the
shared layer in Phase 2" — kitchen adopted it: `kitchen/main.py` imports
`core.access`, `core.backup`, `core.scheduler` and `core.schedules`.

## The scripts, and which one answers which question

`scripts/` has grown past the two or three this file used to name. All of them
exist because a question kept being answered by guessing.

**Before committing.**

```bash
bash scripts/check-all.sh            # every suite, one exit code
bash scripts/check-all.sh --quick    # skips the two JS suites (~20s)
```

Six suites across five virtualenvs and two vitest projects, and it exits
non-zero when any of them fails. It exists because `pytest … | tail -1 && git
commit` reads *tail's* exit status, so a failing suite gets committed while the
line you read says nothing — done twice in one session, the second time
shipping a broken suite.

**Before trusting a green suite.**

```bash
bash scripts/sync-venvs.sh           # five venvs, up to what the image installs
bash scripts/test-in-the-future.sh 400   # what breaks on a date, before that date
```

Every requirement here is a range, so the container resolves to the newest
matching release on every rebuild and a local virtualenv does not. A suite
passing locally can mean "against versions the deployment stopped using" — it
was PyJWT 2.13 here against 2.15 there, in the access gate.

The future-clock harness shifts the process clock and runs everything. Read a
failure before believing it, but the qualification has narrowed: its own first
run produced twenty-two failures that were all the harness.

**When a model or a key stops working.**

```bash
bash scripts/check-llm-keys.sh           # which providers answer, and why not
bash scripts/pick-model.sh nvidia        # which models that key can reach
bash scripts/pick-openrouter-model.sh    # OpenRouter's free pool, right now
bash scripts/list-models.sh <provider>   # the raw catalog
```

A 401 is a key and a 404 or 410 is a retired model, which look identical from
the app. These ask the provider. That distinction matters more than it sounds:
every model ever chosen here from a catalog listing was wrong, and every one
chosen by asking the provider was right — Ollama listed 19 and served 1,
OpenRouter listed 19 and served 3, NVIDIA listed 80 and served 4.

**When a setting needs changing.**

```bash
bash scripts/show-env.sh             # names and lengths, never values
bash scripts/set-env.sh KEY=value    # edit in place, backed up first
bash scripts/sync-env.sh             # what .env is missing against .env.example
bash scripts/refresh-env.sh
```

`show-env.sh` prints what is configured without printing any of it, so its
output is safe to paste into a conversation. Never pass a secret to
`set-env.sh` on the command line — it lands in shell history; pass the name
with an empty value and fill it in with `nano`.

**Against a copy of its own.**

```bash
.venv/bin/python scripts/fuzz-api.py
```

Points every route in the app's own OpenAPI document at hostile input and
reports every 500 — a 4xx is a route doing its job. It sends writes and
deletes, so it loads its own copy of the app over made-up data with the network
blocked, and takes no address. (Until Dec 28 it asked a running app for
`/openapi.json`, which the app stopped serving on Nov 5.)

It found `PATCH /api/dining/restaurants/1` returning 500 from
`IntegrityError: NOT NULL constraint failed` on `{"name": null}`, which the
existing no-route-is-a-500 guards missed because they test the schemas the tests
know about rather than the ones the app publishes. The lesson was in the second
run: a hand-written corpus containing `{"name": null}` found one bug, and nulling
*every field of every published body schema* found that five more fields on three
endpoints had the same fault. The corpus was the limit, not the app.

**After deploying.**

```bash
bash scripts/verify-deploy.sh        # repo vs the running container
bash scripts/check-merged.sh
bash scripts/check-sources.sh        # city's ten sources, one by one
```

`verify-deploy.sh` compares HEAD against origin, the image's build time against
the last commit touching **anything the image ships**, and every `.env` setting against the
container's real environment — by length and hash, so a wrong secret is visible
without being shown.

**Occasional.**

```bash
python3 scripts/make-icons.py        # regenerate the PWA SVG & PNG icons from palette.css
```

The SVG sources (`icon-dark.svg`, `icon-light.svg`, `favicon.svg`) are generated from
`web/src/shared/palette.css` and rasterized to PNG via Playwright (`web/scripts/render-icons.mjs`),
so changing a section's accent updates the icon's prismatic glass edge too. A test rebuilds
the SVGs from `palette.css` and checks that every PNG exists at its expected dimensions.

## What this app takes up on the host

Two notes about the deployment host, in opposite directions, are kept outside
this repository with the owner's private notes (moved out 2026-11-07): what
this app claims (the one port, the one bind mount, when the four schedulers
fire, and why one uvicorn worker is a correctness constraint rather than a
tuning choice), and what else is on the machine (the other containers, the
ports they hold, the overnight jobs and the disk pools).

**Two things in them bear on this app directly:**

* **Another service held host port 8080**, which was this app's compose default —
  so an unset `HOST_PORT` collided rather than falling back harmlessly. The
  default is 8090 now.
* **The host's nightly backup stops the container first**, so there is no
  live-copy hazard — checked 2026-10-12. What it does instead is **fail
  silently**: the plugin's notifications are off, failed runs are never pruned,
  and `<backup-share>` holds a year of them. That tarball is also the *only*
  copy of this app's data that leaves the `cache_data` pool, since
  `data/backups` sits beside the live databases.

## Working in this repo

**There is one Dockerfile and one compose file, both at the repo root.** The
per-app ones were deleted in `ac7bde7`; this file claimed otherwise for a
while, and so did a comment in docker-compose.yml offering a rollback that had
not been possible for months.

```bash
GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build   # the whole app
bash scripts/verify-deploy.sh        # and check it actually arrived
```

Rolling back is `git checkout <sha>` and another `up -d --build`. The data
survives it — every database lives under `./data`, bind-mounted and gitignored
— so an older commit changes the code and nothing else. See the note at the top
of docker-compose.yml about meeting a newer schema on the way back.

Tests:

**There is no single environment.** Three virtualenvs exist, none of them on
`PATH`, and `python` is not a command on this Mac — only `python3`, which is the
system 3.9 with none of these dependencies. Use each venv's interpreter by path:

```bash
./.venv/bin/python -m pytest tests/ -q
```
```bash
cd <repo>/apps/dining && ./.venv/bin/python -m pytest tests/ -q
```
```bash
cd <repo>/apps/city && ./.venv/bin/python -m pytest tests/ -q
```
```bash
cd <repo>/apps/kitchen && ./.venv-py/bin/python -m pytest pytests/ -q
```
```bash
cd <repo>/apps/kitchen && npm test
```
```bash
cd <repo>/web && npm test
```
```bash
cd <repo>/server && ../.venv/bin/python -m pytest tests/ -q
```

The merged suite needs all three sections importable at once, so it uses the
repo-root `.venv` — the only one with every app's dependencies installed.

Note kitchen's is `.venv-py`, not `.venv` — it is the Python one, named to sit
beside the Node toolchain that still builds its client. A `ls apps/*/.venv` will
miss it. Counts as of 2026-09-07: core 291, dining 591, city 436,
kitchen 198 Python + 36 JS parity, web 348, merged 74 — 1,974 in total.

**All three venvs are Python 3.9, and every container is 3.12.** That gap is the
reason the CI matrix runs both: the code has to work on the Mac and in the image.
It also has a consequence worth knowing before accepting a dependency bump — a
release that requires 3.10+ installs in the image and fails on the Mac, which is
exactly why dependabot's `gunicorn>=26.2.0` PR is red. The current
`gunicorn>=23.0,<27` already gives the image 26.2.0 and the Mac 23.0.0; raising
the floor buys nothing and breaks local dev.

dining's `pytest.ini` puts the repo root on `sys.path` (`pythonpath = . ../..`)
so `from core import access` resolves without an install step.

CI (`.github/workflows/ci.yml`) runs everything on every push rather than
filtering by changed path: path filters would hide exactly the cross-app
breakage the monorepo exists to surface. Only docs-only changes are skipped.
Since 2026-10-28 the suites share one job on the image's Python, and
Playwright and Lighthouse (`playwright.yml`) run on pushes to main and on
demand: fourteen jobs a run plus the browser matrix on every pull request push
used 4,200 minutes in October and hit the Actions budget while the repository
was private. The public repository (Dec 7) runs `ci.yml` on every pull request
and push to main; `playwright.yml` stays on demand.

## kitchen's Phase 2 port

All 15 endpoints exist as FastAPI routers over SQLAlchemy models. The Express
server this replaced has been deleted; what survives of it is `lib/`, which the
parity tests still run as the reference implementation, and the numbered `.sql`
migrations, now at `apps/kitchen/migrations/`.

**Python owns the schema now.** `kitchen/migrate.py` runs at startup, using the
same `schema_migrations` table and the same filenames as the JavaScript runner
it replaces — so an existing database skips all four steps and nothing is
re-run. That is the property that made the handover safe. `verify_schema` still
runs after, and can now only fire if migrating somehow failed to produce the
tables.

`SEED_ON_STARTUP` (default true) seeds **60** recipes and the default pantry
into an *empty* database only. Tests turn it off so an empty box stays empty.

**The seed is 60. Production holds 61.** Both numbers are now measured rather
than assumed, from the Phase 4 cutover. The single extra recipe is what makes
the count *look* like a useful did-it-find-my-data signal — and it very nearly
wasn't, because the 61st lived in the `-wal` and a plain `cp` of `recipes.db`
left it behind, silently, producing exactly the 60 a fresh seed produces.

**dining's seed is 24 restaurants, and production also holds 24**, so there the
count carries no signal at all. Confirmed against four of dining's own nightly
snapshots spanning several days.

The lesson for any future data move: **row counts near a seed count prove
nothing in either direction.** Use SQLite's backup API rather than `cp` (it
reads the `-wal`), and check against the app's own nightly snapshots in
`apps/<app>/data/backups/`, which predate whatever you are doing today.

## What each section gained on 2026-09-07

Sixteen improvements across the three apps, plus the first screen that belongs
to none of them. The details are in the commit messages; what is worth carrying
forward is the shape of each decision.

**One date is the spine.** `GET /api/day/{date}` asks all three sections and is
wired in `server/main.py`, for the same reason the city → dining seeding is:
neither app may import the other, and that file is the only place holding all
three. Each section is asked independently and a failure in one is reported as
*that section's* failure — a broken recipe box must not make a night look free.
`/today` reads it, and reads the reservation and a saved event together, which
is the one thing no section could say on its own.

**kitchen plans forward now.** `planned_meals` is a date plus either a recipe or
free text, and the free-text half is not a fallback: half of planning a week is
"something with the chicken" before a recipe is picked. The shopping list needed
almost no new logic — the pantry already knew what was on hand and `matcher.py`
already decided whether a line was covered. Quantities are deliberately not
summed: "2 cups flour, plus more for dusting" cannot be summed honestly, and a
list that gets a number subtly wrong is worse than one that does not try.

**city keeps things.** `saved_events.db` sits beside the digests and is backed up
with them, because both are things a person made. Identity is title + date +
venue — the same triple `_merge_same_bill` uses — and the key is stamped by the
server on search results *and* saved rows, because a second implementation of
that hash in JavaScript would fail by silently never matching.

**Failure has a channel.** `core/notify.py`, wired once at the scheduler's job
wrapper so it covers all three sections, plus a daily check of city's source
health. Transitions only, recovery included. It deliberately does not carry drop
alarms: those already reach the phone as calendar events with popup reminders,
and a second alert for one thing trains you to ignore both.

### Guards added, and what each one caught

Every one of these has already failed against real code, most of it mine:

* **arguments accepted and ignored** (`test_wiring.py`) — `search_events_free`
  took seven filters and applied none.
* **no route is a 500** (`test_merged.py`), GET and write — three unhandled
  exceptions, all the same shape: a value that *parsed* and was never
  range-checked.
* **a date is checked for range, not shape** (city's `test_gates.py`) —
  `_SAFE_DATE` accepts `2026-13-45` and caused three separate faults in one day.
  Use `_valid_date`.
* **every class has a rule** and **every URL carries its prefix** (`web/src/shared/`)
  — an unstyled panel and a download link that 404'd.
* **one design, three accents** (`tokens.test.js`) — inverted from its original
  form; see the visual identity section.
* **everything the app imports is in the image** (`test_merged.py`) — city is
  copied by explicit filename, so a fourth module would silently not ship.
* **migrations against a database with rows in it** — both new ones, built by
  winding the migration back off a current schema so the fixture cannot drift.

## Changes that look applied and are not

Three separate times in one session, a change was reported as live when it had
never reached the machine running it. Each looked like the change not *working*
rather than not *arriving*, which sends you to debug the wrong thing.

**A commit is not pushed.** The server pulled three times and ran identical
code; the diagnosis went downstream twice before anyone checked `git status
-sb`. Push before saying "pull" — and if output repeats *byte for byte*, that
is the first thing to rule out, not the last. Identical output usually means
identical code.

**A variable not in `docker-compose.yml` reaches nothing.** The environment
block is explicit rather than an `env_file`, so a line added to `.env` and not
listed there is silently dropped. `server/tests/test_merged.py` now derives
both sides and fails on the difference.

**`docker compose restart` does not re-read `.env`.** Compose resolves it when
it *creates* a container; restart stops and starts the existing one, replaying
the environment it was born with. Use `up -d`, which notices the config changed
and recreates. `restart` is still correct for a file on a volume — the
distinction is env versus volume, not restart versus up.

**The browser keeps the old shell.** `index.html` carries no content hash — it
is the file that *names* the hashed bundle — and it was served with an ETag and
no `Cache-Control`, so a browser was free to invent a freshness lifetime and go
on serving yesterday's page pointing at yesterday's bundle. Fixed 2026-09-07:
the shell revalidates, `/assets` is immutable for a year. Worth knowing because
the symptom is identical to the other three — a change that looks not to work
rather than not to have arrived — and because a hard reload was the only cure.

### The check that closes this class

`bash scripts/verify-deploy.sh`, after every pull. It compares the repo against
the *running container* rather than against itself, which is where all five of
these lived:

* HEAD against origin, and the image's build time against the last commit
  touching Python — a pull that changes code needs a rebuild, and `up -d` alone
  will happily keep running the old image.
* **Every setting in `.env` against the container's actual environment.** Absent
  means compose never forwarded it; different means the container predates the
  edit and needs `up -d`. No value is ever printed — comparison is by length and
  hash, so a wrong secret is visible without being shown.
* `/healthz` from inside the container, so the host port is never guessed.

Two tests guard the same class from the repo side. `TestEverySettingIsADecision`
requires every variable first-party code reads to be either forwarded by compose
or listed with a reason for not being — adding `os.environ.get("NEW_THING")`
fails until someone decides which. `TestEnvExampleIsTheContract` requires every
documented variable to be forwarded.

**Fix the class, not the instance.** The first version of that guard checked
only `*_MODEL`, because the bug that prompted it was about model ids. A day
later `ENABLED_BOROUGHS` went through the same hole. A guard shaped like the bug
you just found will miss the next one.


## city's twelfth source reads prose

Ten of city's fetchers parse structured data. `_fetch_skint` does not — it hands
a listings blog to an LLM and normalizes what comes back, which is why the
hyperlocal layer was missing before it: the best neighborhood listings are
written as sentences, and a parser expecting an events array cannot see them.

Measured on the recorded feed: the twice-weekly roundups run 8,000–13,500
characters with 35–61 price-or-free mentions each. Five of ten items are
sponsored one-offs, dropped by title before spending a token.

Three things keep it honest:

* **Post selection is arithmetic, not a model call.** The roundup states its own
  window in its title ("TUES-THURS, 9/1-3"), so one search extracts from one
  post rather than eleven. The year is never printed, so it comes from the
  publication date with a rollover guard — a post titled "12/30-1/2" ends in the
  following year.
* **A null date is allowed, and dropped.** The prompt says never to guess a date
  the post does not support, and `_norm_skint_event` discards events without
  one. A model that always produces a date is one that sometimes invents it.
* **It reports as unconfigured, not as zero.** With no LLM provider it skips
  before the request. Writing a zero would make `source_health` treat "not
  configured" as a source that broke, and a run of zeros becomes its baseline.

`EXPECTED` in `tests/test_sources.py` deliberately has no entry for it: its
yield comes from a model reading English, so the same bytes legitimately produce
a different count each run. `NON_DETERMINISTIC` carries the exemption, and a
test asserts the manifest never gains an `events` key for it — otherwise the
exemption becomes a place to hide a number nobody measured.

## The hyperlocal layer: `apps/city/sources_registry.py`

The skint above is one citywide roundup. That was enough while Brooklyn was the
only borough switched on, because the other ten fetchers are citywide feeds
narrowed to Brooklyn by zip and the narrowing did the hyperlocal work. It stops
being enough the moment a second borough is enabled: a Manhattan search runs the
same citywide fetchers and finds the big rooms and none of the neighborhood.

`sources_registry.py` is 26 outlets scoped to borough and neighborhood,
Brooklyn and Manhattan first, plus 22 recorded in `KNOWN_ABSENT` with the reason.
`_fetch_local_blogs` in `city.py` reads the best few per search, so it is the
only source in the fan-out whose *identity* changes with the query.

**Nothing in it was written from memory, and that is the rule.** Every URL
answered `python3 apps/city/scripts/probe_feeds.py`, which reports status, feed
kind, item count, newest post and median body size. An invented feed URL fails
exactly like a quiet news day — the reader catches its own errors, so a 404
reports zero events, `source_health` records a zero, and a run of zeros becomes
the baseline it compares against. Nothing would ever say the URL was never real.

Four things here were each a measurement, not a judgment:

- **A feed can be alive and dead at once.** Bklyner returns 200 with fifteen
  well-formed items whose newest is 460 days old. Four outlets failed that way.
  "It returns 200" is not "it works".
- **Two feeds can be one feed.** Six Queens outlets — astoriapost, licpost,
  sunnysidepost, jacksonheightspost, ridgewoodpost, foresthillspost — each answer
  200 with a live feed, all 302 to `qns.com/feed/` with a `utm_source` tag, and
  serve byte-identical items. Registering them would read one feed six times and
  spend a model call per copy. A per-URL probe cannot see it; `probe_feeds.py`
  compares resolved URLs and item titles across a batch, and the registry has a
  hostname test as well as a URL one.
- **A vendor can stop scoping by borough without telling you.** Eventbrite's five
  borough slugs are one page: four are a hard 301 to `ny--new-york` and all five
  serve the same forty event ids. `_fetch_eventbrite` read
  `_active_boroughs()[0]` and the redirect quietly corrected it, so it worked by
  accident while reading like a bug. `park_prefix` and `open_data` were checked
  the same way and are both correct.
- **Seven feeds publish teasers, not articles** — Brooklyn Eagle 231 characters,
  Greenpointers 526. They read from the article page instead
  (`reads_from == "page"`): one extra request, no extra model call. Discarding
  them for being short would have left Greenpoint with no local source, so the
  measurement was checked item by item first.
- **`<article>` is not the article.** On Greenpointers it is a 5.5KB card holding
  508 characters on a page carrying 4,033, and it cleared the length gate — so
  trusting it read as a successful extraction of an eventless post. It is used
  only when it holds 40% of the page's text. Matching a content `<div>` by class
  cannot work at all: `entry-content` nests divs and a non-greedy `(.*?)</div>`
  stops at the first inner tag.
- **A blog's newest post is usually news.** Selecting by date spent two of a
  Greenpoint search's three calls on a 19,000-character artist profile and a
  story about 311 policy. Post selection is arithmetic and never a model call —
  deciding whether to spend a call must not itself cost one — and the signal is
  **density, not counts**: a 28,000-character profile carrying 3 times and 8
  prices outscored an 818-character roundup until it was per-thousand. Calibrated
  against 29 real posts: the skint runs 4.9–6.9 mentions per thousand characters,
  genuine listings 2.0–3.7, articles almost all below 1.5.

**Ordering is a budget decision, not an editorial one.** Each prose source costs
a model call per post from the pot dining and kitchen share, so `select()`
returns a small capped priority-ordered slice: the registry is comprehensive, one
search is not. Two rankings were wrong before this one — by body length, which
put Brooklyn Magazine ahead of Bushwick Daily on a *Bushwick* search; then by
tier, which put it ahead of Hey Ridge on a *Bay Ridge* search, because a daily
borough paper earns tier 1 and a one-neighborhood blog does not. **Specificity
comes first now**: tier judges an outlet within its own scope and was never meant
to rank across scopes. The citywide cap is separate from the per-borough one,
because charging citywide outlets to a borough's allowance made enabling a second
borough cost 9 calls a search instead of 6.

It merges after the skint and before the ticketing APIs. Between two copies of
one event `_dedupe_events` keeps the fuller one, and the first when they tie;
but a listing always beats a model's reading of prose (`_keep_rank`), because the
prose copy's link is a roundup and the listing's is the tickets.

**What the model may say about a link and a price** (2026-12-24). It reads the
post with "[link 3]" after each linked phrase and answers with the number, so it
can only name a link the post has. "Free" is free only when no amount is stated
and it is not free for some people or part of the night (`_stated_price`).

**A date written without its year** (2026-12-30). A model asked for YYYY-MM-DD
gave "Arriving Jan 5", in an email of Dec 30, the year of the email. So
`core/new_year.py` checks what a model read against the day the words were
written: the mail reader's dates, a captured event's, and the ones from the skint
and the local blogs. The year moves by one at most, and never when the words give
it. Trip's deadlines and the skint's titles have rules of their own.

**An opening date is not always still to come**, so Discoveries has rules of its own
(`apps/dining/app/services/opening_year.py`, 2026-12-30). A model read "opens January
8", in an article of December, as the January just gone, and called the place open. But
"opened in January" in December is a true date. So a date most of a year from its
article moves only when the article says so ("opens", "will debut" against "opened",
"since"), read next to the date and near the place's name, and otherwise by the
model's own status. A date with its year written never moves. The status follows the date, and
both are settled before anything decides what to hide.

**Pages are read in one pass** by `core/page_text.py`, on a thread. The
patterns it replaced took time that grew with the square of the page: 200 KB of
unclosed `<nav>` held every section's requests for over twelve seconds.
`test_page_text.py` times hostile input; add any new pattern to it. Capture and
the mail reader take a page's title, meta tags and JSON-LD from the same module
(`page_text.head`), and Date Night's news strips feed markup with it.

**Pages somebody else chose are fetched in one place**, `core/page.py`: capture,
Career, Date Night's news and link check, and NYC Today's posts (through
`AsyncFetcher.get_capped`, which shares its checks and its capped decoder). Every
hop is checked, the request goes to the address that was checked, the limit
counts bytes as they are unpacked, and the whole read has a deadline. Each
article request uses its own connection; other requests share the pool. A new
feature that opens a link uses `page.read`, never `httpx` itself.

**One event or two.** Listings at one street address and start time are one
card. With a venue name and no address, one source's own listings merge only if
they are music (a bill) or share a word of their title, so a cinema's screenings
stay apart. Words half the city's rooms share ("Brooklyn", "Hall") never make two
venues one (`_COMMON_VENUE_WORDS`).

**An empty harvest does not replace a good one.** The last answer stays, with
its age, for as long as a stale answer may be served. Identical searches at the
same moment share one harvest.

**A followed artist's show on a date that has just come into the window is
news**, worded "Coming up" rather than "announced", when the artist was followed
before that date was in reach. Venues stay quiet: most have a show every night.

One thing no structured fetcher can do: **a Bushwick Daily post is about
Bushwick whether or not its text says so**, so the outlet's own scope becomes the
`_nb_hint`. Every other source needs an address or a zip, and a blog listing
carries neither — which is how the skint's events used to end up invisible to
every neighborhood filter.

`GET /api/city/sources` answers which outlets a search of a given neighborhood
would actually read, and why — the tier, whether the outlet names that
neighborhood, whether it reads from the feed or the page, when it was probed —
plus the whole registry, the caps, and the absences with their reasons. The
selection was otherwise invisible: `select()` decides which few of 32 outlets
get a model call, and nothing on screen said which, so "why did Bay Ridge find
nothing" had no readable answer.

Adding one is a data edit: probe it, then add it with the numbers the probe
printed. `tests/test_sources_registry.py` checks the shape and, most usefully,
that every neighborhood key is one `city.BOROUGHS` actually defines — a typo
there does not raise, it makes `covers()` never match, so the source sits in the
registry, counts in every summary, and is selected by nothing.

`apps/city/sources_registry.py` is **copied into the image by explicit
filename** like the other three city modules. See the Dockerfile note.

## Providers churn, and "free" is not a claim about behavior

`bash scripts/check-llm-keys.sh` asks every configured provider to answer, and
`bash scripts/pick-openrouter-model.sh` asks OpenRouter's free models which of
them actually will. Both exist because guessing failed repeatedly.

Model ids are settings (`GROQ_MODEL`, `OPENROUTER_MODEL`, ...), so a retirement
is a `.env` line and `up -d`, not an edit and a rebuild.

Of nineteen OpenRouter models listed free on 2026-09-03: one retired, two gated
to "agentic" accounts, one returned a 200 with no `choices`, one sat on a
saturated upstream pool. **Three answered.** A catalog says what is free; only
asking says what will reply.

`ProviderError` carries `status` because `_error_message` relays the vendor's
own sentence and drops the code — OpenRouter's 404 read "This model is
unavailable for free" with no digits in it at all. Classify on the number.

Two failures were the probe's own fault and both looked exactly like a dead
provider: 64 `max_tokens` starved GPT-OSS's reasoning before it emitted
anything, and a free-model list sorted by name and cut at twelve hid the model
the run was using. **A diagnostic that is wrong is worse than no diagnostic**,
because it is believed.


**The three child tables are Core tables, not ORM classes.** They genuinely have
no primary key. An earlier attempt declared a `rowid` column, which would have
made `create_all` build a schema in tests that production does not have —
passing tests proving nothing.

**Provider calls go through the module, never a bound name.** `from core.llm
import call_model` copies the function into the importing namespace, and a test
patching `core.llm.call_model` then misses it. That is not hypothetical: it made
the suite issue a real request to api.anthropic.com. `pytests/conftest.py` now
blocks `httpx.HTTPTransport` (real sockets only — `ASGITransport` is what
TestClient uses and is left alone), so a missed patch fails loudly and names the
URL it tried to reach.

**Nothing AI-generated is ever written automatically.** An audit's proposed fix
and an improvement's rewrite both come back as `pendingFix` for review, and
reach the database only through the ordinary `PUT` — the same path as a manual
edit. `recipe_audits` is history; a fix is a one-shot proposal.

## kitchen runs on Python

The cutover is done. Its image is `python:3.12-slim` running
`uvicorn kitchen.main:app`; Node appears only in the build stage, where Vite
compiles the React client. `better-sqlite3`'s native build toolchain is gone
with it — Python's `sqlite3` is in the standard library.

Three things that had to move with the server, not just the routes:

- **Migrations and seeding**, above.
- **The nightly backup**, from `node-cron` to `core/scheduler.py` +
  `core/backup.py`. Still 03:00; dining is 03:15 and city 04:45, so the three do
  not spike together once they share a process.
- **The compose healthcheck**, which called `wget`. The Python image has neither
  wget nor curl, and a compose healthcheck overrides the Dockerfile's — leaving
  it would have reported the container unhealthy forever while it served
  requests perfectly well.

`/healthz` still answers `{ok, recipes}`. The count is not decoration: it is the
difference between "the process is up" and "the process can read its database".

## Two facts from outside Notion (2026-10-18)

`apps/trip/outside.py`: the forecast for the apartment (Open-Meteo, free for
non-commercial use under CC-BY 4.0 — the day header credits it) and the
day's MXN→USD rate (Frankfurter, no key). Both kept in the snapshot's
`settings` table — the forecast three hours, the rate a day — so a phone
opening the plan ten times costs the service one request; a failed read
keeps the last copy, marked stale, and a day with no forecast is a day.
`push.db` joins the trip's nightly backup: a lost VAPID pair orphans every
phone, and the host's tarball was the only other copy.

- **The morning digest is a brief on trip days**: "Day 6: Coyoacán + Em's
  counter", the warning, the first stop, tonight's table with its number,
  the weather, then whatever is due. Before the trip the old rule holds —
  silence unless there is news. Oct 23 is Day 1, which one old test learned.
- **Every MX$ amount in a note reads its dollars** ("MX$5,500 (≈US$298) pp")
  through `Linked`, from the rate in `FxContext`; without a rate the text is
  untouched. A rate outside 1–100 cents is refused as a wrong feed.

## The same care in every section (2026-10-18)

- **`core/notify.send` reaches the phone.** Every message any section sends
  — dining's drop alarms, kitchen's shopping list, career's and city's
  backups, the scheduler's failures — goes to ntfy *and* to every phone with
  alerts on, with nothing changed at the call site beyond a `url` for where a
  tap opens. `configured()` is true with a phone alone. `push.any_phones()`
  answers without creating the store, because `configured()` is asked on
  every send from every section and a suite with no PUSH_DB_PATH must not
  grow a push.db in the repo.
- **App links are shared** (`web/src/shared/links.js`): the iPhone rules the
  trip learned now open OpenTable and Resy from Date Night's reserve link.
  The trip's lib imports and re-exports them; a bare `export … from` made no
  local binding and `mapsOpenIn()` threw.
- **NYC Today says the morning of** (`city_saved_today`, 08:00,
  `SAVED_REMINDER_ENABLED`): a saved event was a star tapped weeks ago and
  nothing spoke on the day.
- **Recipe Box cooks** (`CookMode.jsx`): one step at a time in large type,
  a timer wherever a step names one ("simmer 20 minutes"), the screen kept
  on through the Wake Lock API and retaken when the app comes back to the
  front. Reading only; it writes nothing.
- **Dependencies, checked 2026-10-18** and audited properly on 2026-10-19 —
  see "Dependency audit" under the dependency policy below.

## Alerts to the phone: Web Push (2026-10-18)

The installed app on an iPhone (Home Screen, iOS 16.4+) can receive a push
while closed — the direct line the trip's digest and deadlines lacked.

- **`core/push.py`**, its own small SQLite (`PUSH_DB_PATH`) like the schedules
  store and for the same reason: a phone's subscription belongs to no
  section. The VAPID pair is made once and kept — a new pair orphans every
  subscription. `send(…, once=key)` says a thing one time; the alerts job
  runs every five minutes and must not say "Em in an hour" three times. A
  404/410 from the push service means the phone unsubscribed: dropped on the
  spot. The contact the services require is `PUSH_CONTACT`, else the first
  Access email. It never raises.
- **pywebpush 2.x needs Python 3.10**; the Mac's venvs are 3.9. The range
  `>=1.14,<3` gives 1.14 locally and 2.x in the image; the synchronous
  `webpush()` is the same call in both, and the VAPID header is signed here
  with py-vapid so the version split never touches the auth.
- **Release pushes** (`apps/dining/app/services/drop_alarms.py`
  `push_due_alarms`, 2026-11-06): `release-t15` at T−15 (`pushed_at`) and
  `release-t2` at T−2 (`pushed_t2_at`), once each, from `drop_alarm_push`,
  which ticks every minute pinned to :00 by its `start_date` (a drop is on a
  minute, so T−2 lands to the second; a five-minute tick missed a two-minute
  window more often than it hit). Inside T−2 only the last call goes. Each
  push has its own tag (`notify.send(tag=…)`): a shared tag made two drops in
  a minute one notification. The early push was T−10 under the T−15 name
  until then; `pushed_at` kept its meaning so nothing was sent twice. If the
  job's schedule was ever edited on the Schedules screen, that override still
  wins and should be reset there.
- **The alerts job** (`apps/trip/alerts.py`, `TRIP_PUSH_ALERTS_ENABLED`):
  on trip days, a booked or exactly-timed stop an hour and 15 minutes out
  with what the door asks for; a task deadline an hour before its time, or
  at ten for one with none. The due window is the job's own interval, so a
  slipped run still fires and an early one does not fire twice. The digest
  pushes too; one channel going out is a sent digest.
- **The service worker** shows the payload and a tap opens the app at its
  URL, in the window already open if there is one. Web Push on iOS only
  exists for an installed app, so `support()` on the phone side says "Add
  to Home Screen" rather than repeating Safari's silence. `POST /api/push/
  test` is how to know the chain works before the morning it has to.

## The frame on a phone, and the first tab (2026-10-18)

- **The sections live in a bottom bar on a phone** (`.shell-dock`, ≤600px):
  icon and a short name each, under the thumb. Six names in the top strip
  clipped to "Caree" and "ight" and scrolled, which is a section you cannot
  see and no hint it exists. The top bar keeps Search, density, theme and
  Schedules; a laptop keeps everything where it was. It is the same neutral
  glass as the top bar, declared in the same `@supports` block — the
  translucency guard allows the shell exactly one pair.
- **`--shell-dock-h` is published on the root** (0 where the bar is not
  shown). Every section's bottom-anchored thing — Recipe Box's action bar,
  dining's detail sheet and toast, city's toast, the trip's notice — adds it
  to its `bottom`. Without that the Recipe Box bar covered the dock outright.
- **Today knows the trip.** `/api/day/{date}` returns the trip's stops for
  that date (from `plan.build`, a read of the snapshot), and the Today screen
  puts a travel day first with its headline, warning and booking tags. The
  first tab had said "Nothing planned" on days the itinerary had seven stops.
- The Today header wraps: on a phone the date input and the "today" button
  ran 414px into 375.

- **The global search knows the trip**: places by name, area or a friend's
  words ("the one Blake called a gem"), and stops by name. The snapshot's JSON
  is scanned directly; `plan.build` is more than a search needs.
- **Date Night's month is a list on a phone** (`.dn-agenda`, ≤600px): the
  nights to come, each saying what the cell said — a count, a block's label,
  a booked name. Both are in the document and CSS shows one, so the dining
  tests that read the grid ask `.dn-grid` by name.

## Where focus goes (2026-12-24)

Safari does not focus a button that is tapped or clicked: it focuses the nearest focusable box, `<main tabindex="-1">`. Base UI took that for what opened a sheet and, on close, focused the box's first control. In the Recipe Box, scrolled, that was Search, which reads as an open keyboard, so the bottom bar was gone. So the app hands focus back itself:

- `web/src/shared/opener.js` remembers the control last pressed or focused, from app start. `useHandBack(open)` returns a ref for what opens; set `finalFocus={false}` beside it on a Base UI popup. An opener that is gone gives way to what opened it, then to `<main>`, never to a text field on a touch screen.
- `Sheet` keeps Tab inside, through a toast's Undo, and no longer closes when focus leaves it.
- A view over the whole screen (Cook mode, the driver's cards) uses `useFullScreenDialog`.
- Another page opens at its top with focus on its heading (`routeArrival.js`); Back is the browser's.

`e2e/focus.spec.js` checks this in WebKit. A test in Chromium or jsdom that clicks a button does not: both focus it (`safariPress` in `opener.test.jsx` imitates Safari).

## When something private stops looking private (2026-12-24)

- **A shop Plaid corrects.** A purchase's shop can change after it was sorted. `sync_transactions` keeps each changed purchase's old shop key, and `sorting.hide_corrected` hides those now at a shop kept private, whatever sorted them, before Claude is asked. A heads-up is never used up by one.
- **Shown again stays shown.** `transactions.shown_again` (Money migration 046) is set by Make it ordinary and by a "show it again" date, since `private = 0` alone cannot say so. A date does not show a purchase whose shop is kept private.
- **Face ID.** A rule preview from a private purchase takes it. A "names containing" preview leaves private purchases out without it. A shop's name leaves the screen when the unlock ends or the app is put away (`useRelock`). Removing the last device ends every unlock.
- **A private trip.** Its calendar events change with the switch. The digest and alert jobs name no private trip in their outcome, which reaches ntfy. A trip the server says is not there loses its copy on the phone.

What the partner sees is in `docs/runbooks/partner-access.md`.

## One bank account, however many times it is connected (2026-12-24)

`apps/money/relink.py`, Money migration 045.

- **Connected again.** Plaid gives a new sign-in new ids, so the history used to arrive twice. Ours never change: the old login row takes the new sign-in, and Plaid's ids map to ours (`plaid_accounts`, `plaid_transactions`) in `relink.Ids`. Anything new that reads Plaid must go through it.
- **Only what is certain is joined.** An account on Plaid's lasting id, or on number, type and name; a purchase on account, day, amount and name. A bank that may be the old one is asked about before it is connected. A purchase that may be one already here is held, counts nowhere, and is asked about in Settings.
- **Never live and unrecorded.** A sign-in is written to `plaid_ending` as soon as Plaid hands it over, and removed in the transaction that stores the bank. Whatever is left there is ended at Plaid by the next sync. A token that won't open can only be ended by its owner, at my.plaid.com.
- **Linked by both people.** The second account is a copy: `accounts.duplicate_of`, its purchases `removed = 1, copy = 1`. Accounts from before 045 are only suggested.
- `python -m apps.money.relink` counts what looks doubled or misfiled and changes nothing; `--refunds` files old refunds to checking as refunds, which changes past months.

## `web/` — the merged frontend

One Vite app on the current stack — React 19, Vite 8, Vitest 4, React Router 7
— with real routes rather than dining's hash routing or kitchen's `useState`
tabs. **Four** sections under one shell at `/dining`, `/kitchen`, `/city` and
`/career`, plus three screens that belong to no section and could not: `/today`,
`/schedules` and `/search`, each of which reads across all four.

```bash
cd web && npm run dev     # port 5173, proxies /api/<section> to each backend
cd web && npm test        # 480 tests
```

**Every section renders for real.** Each lives under
`web/src/sections/<name>/`, lazily loaded so a section's code and stylesheet
only arrive when its route does — city 25KB, kitchen 63KB, dining 71KB, career
72KB, each its own chunk, none in the shell's bundle. The shell itself is
280KB, which is where React and the router live.

**It installs.** There is a manifest, generated icons and a service worker
(`web/public/`), so the app can be added to a home screen and opens without
browser chrome. The worker is network-first everywhere except content-hashed
assets: it buys offline reads and deliberately gives up the usual speed win,
because `index.html` names the hashed bundle and a worker that pins it is the
"deploy did not arrive" bug with a cache in front of it.

city is the one that was rewritten rather than relocated: it had no component
tree, only 2,733 lines of hand-written HTML with a 1,200-line inline script. See
below.

Each section keeps its own `api.js`, which prefixes every request with
`/api/<section>` at the single place the fetch happens. That is the whole
difference from the standalone apps, which called `/api/...` directly.

`@kitchen-lib` (in `web/vite.config.js`) points at `apps/kitchen/lib` — the
*same* `validate.js` and `matcher.js` the Python parity suite compares against.
One copy, deliberately: a second would drift, and the parity tests would keep
passing while the browser and the server disagreed.

### Section CSS is scoped to a wrapper class, not `[data-section]`

`web/scripts/scope-section-css.mjs` rewrites every selector in a section's
stylesheet to sit under `.section-<name>`, and `App.jsx` wraps each lazy section
in a div carrying that class. Regenerate with:

```bash
# Historical: the kitchen styles were scoped from the standalone client's
# stylesheet, which has since been deleted. The scoped output lives at
# web/src/sections/kitchen/styles.css and is edited directly now.
cd <repo>/web && node scripts/scope-section-css.mjs <source.css> kitchen src/sections/kitchen/styles.css
```

**The wrapper class is the point, and `[data-section]` is the trap.** They look
equivalent — the palette already lives on `[data-section]` — but that attribute
sits on `<html>`, so scoping *rules* there means `[data-section="kitchen"] input`
matches every input in the document, the shell's nav included. kitchen styles
bare `input`, `select` and `textarea`; dining prefixes almost everything with
`.dn-` and kitchen prefixes nothing (`.wrap`, `.card`, `.tab`, `.masthead`), and
`.on`/`.open` collide outright between the two. The first attempt used the
attribute and a browser probe caught it: an input outside the section picked up
kitchen's plum. Four tests in `tokens.test.js` now pin all of it.

`*`, `html`, `body` and `@import` are dropped when scoping — `shared/tokens.css`
owns the document-level reset, background and fonts, and re-importing the same
Google Fonts URL is a wasted request. `@keyframes` offsets are left alone; they
are not selectors, and scoping them animates nothing.

### city's UI, rewritten

The port that Phase 3 was waiting for. What that page kept in module-level
`let`s and read back out of the DOM is one state object in `App.jsx`; what it
computed inline is in `lib.js`, where it is tested for the first time.

**The logic was ported before the components, and checked both ways.**
`lib.test.js`, `filters.test.js` and `sentence.test.js` say what the behavior
*is* — quirks recorded rather than tidied, the same rule the Python
characterization suite follows. `lib.parity.test.js` then runs the ported
functions against the originals, lifted out of `index.html` by name and
evaluated, over a shared corpus: 337 comparisons, no differences.
**That file deletes itself with index.html** — it only proves the two agree,
which stops meaning anything once there is only one.

Three quirks are pinned rather than fixed, and are worth knowing before touching
the filters:

- **Unknown is indoors.** `indoorOnly` keeps events with no `indoor_outdoor`;
  `outdoorOnly` drops them. Most sources publish nothing, so the alternative was
  an outdoors filter that returned almost everything.
- **An unknown price is both free and paid.** `freeOnly` lists `"unknown"` as
  free, and `paidOnly` only excludes `""`, so it survives both. It errs toward
  showing rather than hiding, which is the right direction for a listing.
- **Undated events sort last**, via explicit branches in `cmpWhen`. An empty
  `_event_date` string sorts before every real one, which put reddit threads
  above the morning events until it was fixed once already.

Two things did not come across at the time, both deliberate and both flagged
in the code. One of them has since come back:

- **The light/dark toggle.** This came back on 2026-10-03, once all four
  sections had a light palette — which was the stated condition. The toggle is
  in the shell beside Search and Schedules and has **three** states, not two:
  an explicit light, an explicit dark, and following the system, which is the
  default and stamps nothing. See `web/src/shared/theme.js`.

  Giving the sections a light palette turned out to be mostly a *de-hardcoding*
  job: 87 color literals across city and kitchen, almost all of them stale —
  city's accent tints were still `rgba(232,97,42,...)`, the ember the palette
  retired, and kitchen's validator banners tinted the turmeric and the sage it
  replaced two accents ago. The retired ground `#12121A` had three live copies
  of its own: the `theme-color` meta, the manifest, and the icon generator.
  `tokens.test.js` now fails on a color literal in any section stylesheet, and
  on either of those two files disagreeing with `--ground`.
- **The OpenRouter API-key panel.** It kept a key in `localStorage` and posted
  it with every search. `core/llm.py` owns provider credentials for all three
  sections now, so a key typed into the browser is both redundant and the one
  place in the app that handled a secret.

city's palette in `tokens.css` is its real one now — ember on near-black —
replacing the blue placeholder invented so the shell had something coherent to
render. The ember is `#F2772E` in dark and `#B4480E` in light; this paragraph
named `#E8612A` for a while after that stopped being true, which is the same
thing the stylesheets were doing.

**One hand-written block sits at the top of `sections/city/styles.css`, before
the ported rules.** Controls that were `<span onclick>` are real buttons now, so
a keyboard reaches them; a button brings chrome a span does not, and rules
written for spans set none of it back. Putting the reset *first* means each
ported rule wins by ordinary cascade order — the first attempt put it last and
silently flattened the source and sort chips. The visibility overrides below it
do need `!important`, because the original toggled `style.display` from
`setView()` and left several panels at `display: none`.

The dev proxy in `web/vite.config.js` is the only place in the frontend that
knows there are three backends. It collapses to one target in Phase 4.

### Display settings and boards (2026-10-21)

**Display** in the top bar (`DisplayMenu.jsx`) replaces the density button
and holds three per-device choices, each the prefs.js shape (default stored
as absence, stamped on `<html>`, stamped again before first paint by
`index.html`): **text size** (`data-text-size` small/large re-points the
`--fs-*` ladder — written out for the phone ladder and again inside the
820px query, because that query re-points every step), **spacing** (the
existing density), and **page width** (`data-width='wide'` lets
`--shell-max` run to a gutter of the window at 1100px and up). Text size
moves only type, density only space; neither reaches into the other.

**Boards** (`shared/Board.jsx`): at 1100px and up, Date Night hands its
pieces to a twelve-column board the reader arranges (Today had one for a
day and lost it: the design kit's Today spec gives it time-of-day modes
instead of a free-form board) — drag a
panel by its bar (or ←/→ for a keyboard; moves are relative to the next
*visible* panel), size it ⅓/½/⅔/full, hide and restore, Reset. Kept per
device in `super-app:board:<id>`; a panel added in code later joins at the
end. A panel that renders nothing is hidden (`:has(> .board-cell-body:empty)`)
except while arranging. **Below 1100px nothing changed**: each screen builds
its pieces once and renders its old layout from them, which is what the
phone tests (jsdom has no matchMedia, so `useWideScreen` is false) and the
trip on the ground rely on. Date Night's column cap gives way to the frame
in board mode (`.section-dining:has(.dn-root.is-board)`), since the
reader sizes the calendar; its night detail is a sticky panel. Today shows
no board on an empty day.

## Checking a deployment

```bash
bash <app-dir>/scripts/verify-deploy.sh
```

Read-only. Compares the repo against the *running container*: HEAD against
origin, the image's build time against the last commit touching **anything the image ships**, and
every `.env` setting against the container's real environment. `check-deploy.sh`
covered the three separate containers and went with them.

Its most useful check is the access one, and it reads the values **from inside
each container** rather than from the `.env` file — the only way to prove a
setting actually reached the process. A shadow report means nothing until
`access_configured` is true: before that every tunnel request records
`access-not-configured` and `would_refuse` sits at zero for the wrong reason,
which looks exactly like success.

It also flags dining and city sharing an AUD tag. That is correct only if both
hostnames sit behind one Cloudflare Access application; otherwise it is the same
tag pasted twice, and one of the two will reject every token it is shown.

## Dependency policy

**Majors are capped on purpose, and raised only after they are tried.** That
convention was learned the hard way: an uncapped rebuild months later pulled
Gunicorn 26, whose control-server changes broke startup under a bare uid.

The caps are not a reason anything is stale. **Every Python dependency CI
installs is the current latest** — the caps sit above it, not below. Verified
from the install logs, not assumed. That includes gunicorn 26.2.0, the version
that caused the original incident: the `HOME=/home/app` fix in city's
Dockerfile handles it, and the `image · city` job builds fresh and boots
green every run.

One exception: **`openai<3`** in `apps/city`, latest 3.7.0. Deliberate. It is
used only by city's optional OpenRouter enrichment path, which the Phase 3
rewrite replaces with `core/llm.py`. Bumping a major on code scheduled for
deletion is risk with no payoff.

**`requests` is gone from the estate.** city was its last user; everything
outbound goes through `core/fetch.py` now. httpx is declared once, in the
repo-root `requirements.txt` that `core/` owns.

`apps/kitchen`'s Express-side packages and the server source under `server/`
are **gone**. What remains of that tree is `lib/` — `validate.js`, `matcher.js`
and `format.js` — kept because the vitest suite and the Python parity tests both
run it as the reference implementation, and because `web/` imports `format.js`
through the `@kitchen-lib` alias in `vite.config.js`.

The migrations moved to `apps/kitchen/migrations/` in the same commit. They are
keyed by bare filename in `schema_migrations`, so relocating them changed
nothing already recorded — `pytests/test_migrations.py` asserts exactly that,
along with the case that made the move worth guarding: `pending()` returns `[]`
for a missing directory, so losing them is silent on an existing database and
only surfaces on one fresh enough to need migrating.

The two per-app frontends stay on React 18 for the same reason: they are being
absorbed into `web/`, which is on 19.

### Dependency audit (2026-10-19)

Done the way [the policy above] says and the Mac cannot: **the Mac
virtualenvs are Python 3.9 and the image is 3.12**, so `pip list --outdated`
there describes a set that never ships (FastAPI is capped at 0.115-era by 3.9;
the image gets 0.146). The audit resolved all five requirements files for
3.12/linux with `uv pip compile`, checked that set against OSV, and ran the
core suites on a `uv`-managed 3.12 interpreter. What it found:

- **Two packages carried advisories, both behind deliberate caps:** pypdf 5.9
  (97 advisories; the fixes start at 6.0, which only dropped Python 3.8 and
  old aliases — `PdfReader(...).pages[].extract_text()` is unchanged) and
  WeasyPrint 63.1 (8, including 70.0's untrusted-image fix). Raised to
  `pypdf>=6,<7` and `weasyprint==70.0`. pypdf was tried on 3.12 locally;
  WeasyPrint cannot be (no cairo on the Mac, no Docker), so the CI image job
  now **renders a PDF inside the built image and reads it back with pypdf**.
  That step is the proof, and it is the first time anything exercised
  WeasyPrint outside production.
- **CI on `main` had been red for eight pushes and nobody looked.** Three
  separate causes, none visible on a Mac: (1) FastAPI 0.146 stopped
  flattening `include_router` into `app.routes` — an included router is one
  `_IncludedRouter` with `original_router` and `include_context.prefix` — so
  the three route guards in `server/tests/test_merged.py` saw 15 routes; they
  walk `_flat_routes()` now. (2) The image job boots with a bare `docker run`,
  which had no `SCHEDULES_DB_PATH`, so `core/schedules.py` made `data/` under
  `/app` as uid 99 and died; the Dockerfile now defaults every `/data` path
  compose sets, `SCHEDULES_DB_PATH` and `PUSH_DB_PATH` included. (3) The DST
  tests' fixtures are New York wall-clock times and CI runs in UTC; the file
  pins `TZ` itself. The lesson is the one from "Validate the instrument": a
  green local run on the wrong interpreter and the wrong zone is not a check.
- **JavaScript:** `npm audit fix` cleared one transitive advisory in `web/`
  (`source-map-js`, lockfile only); both vitest suites moved to 5 (web 807,
  kitchen 36, all passing); kitchen's lib had eight dev-only advisories all
  from vitest 2 and has none now.
- **Base image:** `python:3.12-slim` had moved from bookworm to trixie on
  2026-10-09 (the apt names in the Dockerfile exist in both; a rebuild without
  `--pull` keeps whichever base is cached). The same night every Python suite
  passed on 3.13 locally (`uv venv -p 3.13`), so the image is
  `python:3.13-slim` and CI's matrix is 3.9 + 3.13; the image job's PDF step
  is what proves WeasyPrint there. The web build stage is `node:26` (vite 8
  and vitest 5 both accept it; the image job and the web jobs on Node 26 are
  the proof), and the five GitHub Actions majors Dependabot asked for are
  applied. Python 3.14 was tried the same night (`uv venv -p 3.14`; all four
  suites pass on 3.14.8) and deliberately not taken: one major per night,
  and 3.13 is a year from its own successor. It is one Dockerfile line and
  a CI run when wanted; Dependabot #18 is the reminder.
- **Local 3.12 exists:** `bash scripts/check-all.sh --image-python` runs the
  four Python suites on `.venv-image`, one virtualenv holding every
  requirements file the way the image installs them (the header of the script
  says how to make it with `uv`). All four pass there. Run it before touching
  a requirements file or anything FastAPI-shaped; the 3.9 run alone proved
  nothing about CI for a week.

## trip — a trip planned in Notion, checked here

`apps/trip`, added 2026-10-13, ten days before the Mexico City trip it was
built for. A package under `apps.` like career, mounted at `/api/trip`.

**Notion is where the trip is stored; the app is where it is used.** It began
read-only — decided before any code, because a second place to plan in is a
second place for the plan to be wrong. **Reopened on 2026-10-18 at the owner's
request** ("the app should be the best portal for data; Notion can be the
backend"): the app now makes a few narrow writes (`edits.py`) — mark booked,
edit a stop's time and notes, add a place to a day, mark a place Been or Skip.
What keeps it from being the second-copy mistake: every edit goes to Notion
first and the snapshot is refreshed from **Notion's reply**, so the app never
holds a version Notion does not; and only columns already read are written.
A stop can be removed from the app only if the app added it (to Notion's
trash). The integration needs Read, Update and Insert content — nothing else. The section reads the
trip's **Itinerary** and **Places** databases, keeps a snapshot in
`/data/trip/trip.db`, and answers the two questions Notion cannot: *what has to
be booked, and by when* (`booking.py`), and *is each place open when the
itinerary says you will be there* (`hours.py`). Every row links back to its
Notion page, which is where changes are made.

**The token is an internal integration, not a personal access token.** An
integration sees only the pages it is connected to; a personal token sees the
whole workspace. Read-only ("Read content") is all it needs. The client targets
API version `2026-03-11`, checked against developers.notion.com on the day it
was written — Notion moved from databases to *data sources* in 2025.

Things that look wrong until you know why:

- **Two kinds of booking window, pointing opposite ways.** "Fills 4–6 weeks
  out" is a *lead time* — book at least that early. "30-day window" is a
  *release* — nothing opens until then. Reading Contramar's release window as a
  lead time calls it late on the day it opened. A lead time is read at its
  upper bound, because the question is "am I too late?".
- **`hours.py` may say "unknown", and often does.** The Hours column is free
  text written during research. An "open" read off a sentence it could not
  parse would be believed on the day, so anything unparsed, appointment-only,
  or self-described as conflicting is reported as such. Parentheticals are
  asides (`(Thu 'Noche Azul' 17:15-21:00)`) and are never read as the schedule.
- **A named part of the day must overlap the hours by an hour to count.**
  "Dinner" is 19:30–22:00; Contramar closes at 20:00. Plain overlap called that
  open.
- **The tests use the trip's real sentences**, copied from Notion on
  2026-10-13 — every distinct value of the Time column and the Hours and How to
  book text of every bookable place. That is how "Late afternoon" was found to
  be read as ten at night, and "7–11pm" as seven in the morning.
- **Backed up nightly at 04:30**, since the research tables arrived — the
  snapshot comes back from a sync, findings cost model calls.

**Research** (`research.py`) re-checks opening hours online and finds the
Día de Muertos events inside the trip's dates. Both run in a background thread
— minutes of searches, fetches and model calls, not something to hold a request
open for — and the screen polls. Search is dining's ladder, imported rather
than duplicated, so it shares the cache and the hourly limits.

- **A finding stands only on words that are in its source.** The model gets
  numbered sources, is told to use nothing else, and must quote the words it
  relied on; a quote not found in the source it named is discarded as
  `unsupported`. A model asked for a restaurant's hours produces plausible
  hours whether or not any source has them. Breaking this check fails five
  tests.
- **No hours-looking text in any source, no model call.** Asking anyway is
  paying for an invitation to invent.
- **An event's source must say 2026.** The program repeats yearly with the
  same names and places; "31 de octubre" is in every year's article.
- **Matching an event to a stop uses the names' combined words.** Measured
  against the shorter name, "Desfile de Alebrijes" was the planned "Gran
  Desfile de Día de Muertos" and an unrelated parade was reported as yours.
- **Findings are proposals.** Shown beside Notion's note with the quote and a
  link; nothing is written back. A source that has a place shut on a planned
  day joins "Hours to check" as `research`, after the problems Notion's own
  note reveals, because those are certain and this is one source's word.

Sync is a button and a staleness rule (older than 30 minutes is resynced on
opening the section) — plus one sync each morning at 08:30 for the **digest**
(`digest.py`), which sends through `NOTIFY_URL` only on a morning when a
booking window opens, a book-by date is today or tomorrow, or a stop crossed
its window *yesterday*. Something merely still late is never a message: a
daily "Pujol is late" is how the channel gets ignored on the day it matters.
`GET /api/trip/digest?today=…` previews it without sending. A failed sync is recorded in
`syncs` and the last good copy stays on screen with a banner saying so.

### On the ground (2026-10-15)

Once bookings landed the section changed job, from "what to book" to "where
am I going next". During the trip — the phone's date inside the trip's — the
screen opens on **Now / Next** (the stop, its confirmation, tappable contacts,
directions), then **Don't forget**, then **Around me**, then the days; the
planning lists drop below. Before the trip the order is the planning one.

- **The phone's clock, not the server's.** `/plan?today=` and `/nearby` (`date`
  and `minute` in its body, a POST: a position goes in the body) take the
  phone's local date and minute. In Mexico City at 11pm the
  server in New York is already on tomorrow. `starts`/`ends` on each stop are
  minutes from midnight so the client can say "now" without a second parser.
- **A stop still "To book" with text in Confirmation is `pending`** —
  requested, awaiting a reply — not "past window".
- **Days are in clock order** (`plan.chronological`). Order stopped matching
  the clock as bookings landed; an untimed stop ("After") inherits the time of
  the one before it in Order.
- **Deadlines are pulled out of notes** (`reminders.py`) only when stated as a
  date ("by Mon Oct 26"). Conditional terms ("cancel 24h ahead if…") are not
  tasks. The morning digest says them the day before and on the day.
- **Around me** (`nearby.py`) searches the trip's own Places, never a map:
  open-now only where hours were recorded (~1 in 8; the rest say unknown),
  Skip excluded, a shut place sinks whatever its rating, and a Must gets a few
  minutes' walking credit. Coordinates rounded to ~1km are flagged ≈, and
  directions go to the Google place id or the name rather than the point.
- **Contacts in notes are tappable** (`linkify` in `lib.js`): only numbers
  written with a leading `+`, because bare digit runs here are order numbers
  and prices; "WhatsApp +52…" opens WhatsApp.
- **The last good plan is kept on the phone** (localStorage). The service
  worker caches by exact URL and the plan's URL carries the day, so tomorrow
  morning's request would find nothing offline. Shown with a banner saying so.
- **The section reads at `--fs-md`**, one step above the app's body size: the
  phone ladder is dense by choice, and this is the screen read in the street.

### Times, refresh and the calendar (2026-10-16)

- **Notion stores timed dates in UTC** (`2026-10-27T20:45:00.000Z` for a 14:45
  lunch). `when.py` converts every Notion date to `TRIP_TIMEZONE` (Mexico City)
  before taking the day or the minute. Reading the string directly put every
  evening stop on the next day, and the first test of it passed because it was
  written with the offset expected rather than the one Notion sends. The phone
  computes "now" on the trip's clock too (`zonedNow`), so the JFK departure
  counts down correctly while still in New York.
- **Refresh** always reads Notion, however recent the last sync; the 30-minute
  rule is only for the automatic sync on opening. Each sync records what it
  changed against the snapshot it replaced (`syncs.changes`, by Notion's own
  `last_edited_time`) and the screen says so.
- **Phone and watch alerts** (`calendar_sync.py`): booked or exactly-timed
  stops and every dated deadline become Google Calendar events through dining's
  already-authorized client, reconciled after every successful sync. Only
  events recorded in `calendar_events` are ever patched or deleted, and they
  carry `superAppTrip`, never dining's tag — dining reads its own tag back.
  Deadlines are `transparent` so Date Night does not count them as busy
  nights. Alerts: flight 180/60, booking 60/15, timed 15, deadline 0 and 14h.
  Off by default; turning it off removes exactly what it added. One run at a
  time (a lock); each event keeps the calendar it was written to, so a new
  write calendar moves them; a trashed trip's come off, and its flights are no
  longer followed (2026-12-24).
- **One Google account, three connections** (2026-12-24). Calendar, Gmail and
  the partner's calendar share one Google project. Google adds earlier grants to
  a new token when `include_granted_scopes` is on, and revoking any token ends
  every grant that account gave the project. So all three consents have it off,
  Gmail's Disconnect revokes only when no Calendar is connected, and a refused
  partner consent is dropped, never revoked. A new sign-in is noticed by
  `google_calendar.connection_id()` (a hash of the refresh token): the alarm and
  trip ledgers then check every event once, and write again those not there.

### Browsing, booking links and iPhone apps (2026-10-18)

- **Booked**, **Map & places** (Leaflet 1.9.4 + OpenStreetMap tiles, a List
  view of all places with search), folding sections remembered per phone, and
  a pinned jump strip. Pins are SVG circles styled from tokens; dark mode
  inverts the tiles through `--map-tiles`.
- **Friends first.** `nearby.endorsement` ranks a place by how many of the
  three friends' lists it is on (`From`, plus anyone who left a note), with
  the lead (the first name in `TRIP_FRIENDS`) breaking ties. Map colors, the list's order
  and the near-me credit all use it.
- **Booking links come only from the data** (`bookingLinks` in `lib.js`): the
  Link column, URLs in "How to book" and notes (bare `opentable.com.mx/r/…`
  included), WhatsApp numbers, Instagram handles. A platform named without a
  link is a Google search, dashed and labeled "Find on …".
- **On an iPhone, a link an app claims opens in the same tab** (`linkProps`),
  so iOS hands it to the app; a new tab loads the website, which then asks
  permission — the prompt seen on the phone. Which links apps claim was read
  from the association files Apple's CDN serves to phones on 2026-10-18:
  Google Maps (`/maps`), OpenTable (`/r/`), Resy venues, Instagram, WhatsApp
  do; **Ticketmaster Mexico event pages do not**, and **Tock's file does not
  parse**, so those open the browser regardless.

### The guide and the explorer (2026-10-18)

The HTML explorer the owner built outside this app (one page, data baked in)
came in as five tabs — **Plan · Explore · Book · Muertos · More** — with one
place sheet that opens from anywhere a place shows.

- **Notion holds the guide** (since Oct 18). Trip days (Headline, Warning,
  Día de Muertos day), Día de Muertos events (Status, Can't miss), Crawls and
  Crawl stops are four more databases on the trip's page. `sync.find_guide`
  finds each by title among the data sources the integration can see and
  keeps it only if its parent page is the Itinerary's — another trip's
  "Crawls" is never read. `TRIP_NOTION_DAYS` and friends override the search.
  One that cannot be read costs itself, not the sync, keeps its last good
  rows, and is named on More with how to share it. The brief `guide.json`
  that preceded them is gone.
- **The snapshot's CHECK listed two sources.** The first sync with the guide
  would have failed on insert; migration 004 rebuilds `pages`, and a test runs
  it against a database with rows. `plan._load` also indexed by a fixed dict
  and would have raised on the new sources.
- **Worked out, not written**: "also good near" each day and "worth booking
  if a night opens up" follow the rules on Notion's "App guide: data model &
  features" page (the spec), plus two of the app's own — nothing shut that
  weekday, and nothing repeated from an earlier day (home is in every day).
  An early start tomorrow is derived only on a day with no Warning of its own.
- **A cancel-by is a term; a reconfirmation is a task.** Every booking has a
  Cancel by, and it matters only if plans change, so it is listed on Book and
  in the calendar silently (`task: False`) and never pushed by the digest or
  the Plan tab. One the notes also state as an instruction ("Cancel whichever
  isn't used by Sat Oct 31") is a task. A Reconfirm by rings until Reservation
  status says Reconfirmed — one tap on the deadline or the stop sets it, and
  "Mark booked" now sets Reservation status with Booking, since the former
  decides the app's view where set.
- **Where the guide databases are is remembered** (`settings.guide_sources`),
  so a refresh costs no searches; a remembered one that answers 403/404 is
  looked for again once, in case it was moved or rebuilt.
- **"Open 24 hours" parses as midnight to midnight.** Read as unknown, Los
  Cocuyos — the one place open at 3am — was reported as maybe shut.
- **Reservations, field by field.** Reservation status decides booking state
  where set (Waitlist is pending, Walk-in needs nothing, Cancelled leaves the
  list); Booking stays the fallback. Cancel by and Reconfirm by become
  deadlines at their own minute on the trip's clock — Notion stores them in
  UTC like every date — in the Book tab, the digest and the calendar. A note
  saying the same thing that day is not repeated.
- **Ranking lives in `rating.py`**, shared by plan, near-me, map and explorer.
- **The ♥ is Notion's Status "Want to go"**, not browser storage, so it is the
  same on both phones. Filters, tab and day are per-phone conveniences.
- **The map isolates Leaflet's stacking** (`isolation: isolate`): its panes sit
  at z-index 400+, and without it they drew over the place sheet.
- **A map is only usable with names and a way through.** The HTML explorer's
  was bubbles with no labels and no links. Here a pin opens the place sheet,
  places worth reading carry their names from zoom 15 in, Home is marked, and
  the pins in view are listed beside the map (below it on a phone).
- **Crawls walk in Google Maps** with waypoints — at most nine, and
  `waypoint_place_ids` only when every waypoint has one (Google's own rules).

### Getting there, the night, the page (2026-10-18)

- **Write-ups are read on tap, not on sync** (`body.py`): 950 pages of
  blocks is a thousand more requests a refresh, for prose mostly never
  opened. Kept in `bodies` until Notion's `last_edited_time` for the page
  moves on (the sync keeps the current one). Rendered to a small Markdown and
  drawn as elements, never HTML — the words come from a page anyone with the
  link could edit. Blocks the renderer does not know are counted and the
  count shown, so the screen never pretends the page is whole.
- **Tickets are fetched when wanted.** Notion signs file URLs for about an
  hour, so the plan carries only the count; `GET /stops/{id}/tickets` asks
  the page again for links that work now.
- **Directions are walk / transit / drive / Uber.** The Uber link is the
  universal one its docs give (`m.uber.com/looking?drop[0]=<json>`); it needs
  a pin, so a place with no coordinates has no Uber button.
- **Leave-by** is start − walk − 5, from a position asked for on tap. The
  Now card shows it only before the next stop, never during one.
- **The last places list is kept on the phone** for the Metro, with open-now
  dropped on the way back: it was true at a minute that has passed.
- **Tonight** is what a wide screen can do that a phone cannot: the evening's
  booking beside the day, and bars open near it at its end — asked of
  `/nearby` at the booking's end minute on its night, so the hours parser
  does the work the client cannot. Below the day on a phone.

### Responses are compressed (2026-10-18)

`GZipMiddleware` in `server/main.py`, for every section, floor 1KB. Measured
before it existed: the trip's `/places` went to the phone as 820KB and `/plan`
as 290KB, on every open and after every edit; with it, 106KB and 52KB. Nothing
in the process streams, so whole-response compression loses nothing. A test
asserts a large JSON answer is encoded and a tiny one is not.

## Notion as the backend for every section (2026-10-19)

The owner asked for Notion databases "either as a snapshot or as the read
database, wherever appropriate", under a parent **SuperApp** page organized
like the app. The page exists (Personal Home → SuperApp, id in
`core/notion_hub.py`), with one child page per section and these databases:

| Section | Database | Direction | Code |
|---|---|---|---|
| Date Night | Restaurants | **source** | `apps/dining/app/services/notion_sync.py` |
| Recipe Box | Recipes | snapshot | `apps/kitchen/kitchen/notion_snapshot.py` |
| NYC Today | Saved events | snapshot | `apps/city/notion_snapshot.py` |
| Career | Roles, Achievements (→ Roles), Talks, Education, Exclusions | **source** | `apps/career/notion_sync.py` |
| Trip | on the trip's own page | source | `apps/trip/sync.py` (unchanged) |

**Source** is the trip's rule applied again: Notion holds the record, an edit
made in the app goes to Notion *as it is made* (dining: hooks in the
restaurants router; career: `repo.after_write`, one hook under every insert,
update and delete), and an hourly job brings back what was typed in Notion.
Notion wins on a person's fields; the app wins on its own (dining's link
check and prime-speed columns, which it writes to Notion for the record).
**Snapshot** is the other way: the app is the record and writes a copy for
browsing; edits in Notion are overwritten and the database descriptions say so.

The shared pieces: the client moved to `core/notion.py` (`apps/trip/notion.py`
re-exports it, so the trip did not change) and gained `database`,
`create_page(children=)`, `append_children`, `replace_children`, the property
builders (`p_title`, `p_select`, …) and block builders (`b_heading`, …).
`core/notion_hub.py` **finds a database by title under the SuperApp page** —
the page's children → the section's child page → the child database → its
data source — and remembers the id in `notion-sources.json` beside
`schedules.db`; a remembered id that answers 403/404 is forgotten and found
again, once. Only the page id is configured (`NOTION_SUPERAPP_PAGE`, required:
unset, the hub stands down as without a token); no database ids go in `.env`. `notion_hub.upsert` is the one write pattern: rows
matched on an **App id** column (the app's key), created, updated or left
alone, with `orphans` returned for the caller to decide about.

Rules learned writing it:

- **The first run is the export.** A Notion database with no rows gets every
  local row; there is no separate seed script to keep in step. Run it from the
  Schedules screen ("Run now" on `restaurants_notion_sync`,
  `career_notion_sync`, `kitchen_notion_snapshot`, `city_notion_snapshot`) or
  wait for the hour / the night.
- **Idempotence is by content, not by time.** Recipes carry their own
  `updated_at` as Notion's `Updated` and are rewritten only when it differs
  (plus the cook log's two columns, which change without it); saved events
  never change once saved; sources compare field by field. An unchanged box
  costs one query and no writes, and a body — one request per old block — is
  rewritten only when its recipe changed.
- **A Notion row without an App id, or with one the app does not know, is a
  new row** and is created locally with the id written back; it is said on the
  SuperApp page.
- **A restaurant deleted in the app stays deleted** (2026-12-24;
  `apps/dining/app/services/removals.py`). The delete writes down, in its own
  transaction, its App id (`deleted_restaurants`) and the events its alarms
  have on his and her calendars (`pending_event_deletes`). The Notion pass
  trashes that page once, if it still carries the name. The events come off at
  each person's next alarm sync and are tried again until they go. Only a
  delete in the app writes a record, so a lost or empty database is never read
  as deletions; a page restored in Notion after that comes back as a new row;
  a recorded id is never given to another restaurant. A planned night's hold
  that Google would not remove waits in the same table, and the calendar sync
  never reads it back as a booked evening.
- **Career: nothing is lost on a guess** (2026-12-24; `apps/career/notion_sync.py`).
  All five databases are read before anything is written, and `Client.query`
  refuses an answer with no list or no way on, so a read that fails half way
  changes nothing. A role deleted in Notion goes last, after its achievements
  followed the role their pages name now, and only when none is left under it;
  otherwise the run says so and both stay. (Roles were read first, so merging
  two of them deleted every achievement that had been moved, on both sides.) A
  row is gone only when it had a page, the list lacks it and asking for its App
  id finds none; when every row, or most, is missing nothing is deleted. A page
  this app trashed is trashed once (`notion_tombstones.trashed_at`): seen again,
  a person restored it, and it comes back under its old id. A duplicated row
  is a record of its own; the oldest page is the original. An achievement's
  Role is never sent over one its page has. Switched off, edits wait in the
  queue. Achievement ids are never reused (migration 013).
- **Date Night and Recipe Box: the same guards** (2026-12-25; shared parts in
  `core/two_way.py`). A page made with Notion's Duplicate carries the first
  one's App id, so queries come oldest first and the oldest page is the original
  (`originals`). A restaurant deleted in Notion stays in the app and Needs-you
  says so, as a recipe does; it used to be exported again within the hour. One
  lost here comes back under its own id. Each night, meal and recipe is read
  again right before it is merged and committed before the next Notion call, so
  an edit made during a pass is kept and nothing waits on Notion for the write
  lock. A restaurant edit's write takes its turn with the pass and sends the row
  as it is then. Most of a table going missing in Notion is put back, unless the
  same pass brings at least half as many new rows: that is a new week, not a
  lost one (`replan`). A night's id is never used twice (`top_id`). A page in
  Notion's archive is put away, not deleted: neither side changes. Notion's
  archive is asked for by `archive_status` (API 2026-03-11).
- **A pull must not echo.** career's sync sets a thread-local that turns
  `after_change` off while it writes what it just read; without it every
  pulled row would go straight back to Notion.
- **The schema is the judge.** career's CHECKs (a month of 13, an end before
  a start) refuse a bad Notion value; the sync reports it in the run's result
  and raises `SyncIncomplete` so the Schedules screen shows it, and leaves the
  local row as it was. Guessing a date would have been the hallucination the
  whole section exists to prevent.
- **Write-backs run on a thread** so a star tap does not wait on Notion; a
  failure is logged with what will happen next (the hourly sync takes Notion's
  version). Tests set `inline = True`.
- **Without `NOTION_TOKEN` every job returns a sentence and does not fail**,
  and the hooks do nothing. Every job has its own switch
  (`DINING_NOTION_SYNC_ENABLED`, `CAREER_…`, `KITCHEN_NOTION_SNAPSHOT_ENABLED`,
  `CITY_…`), forwarded by compose and documented in `.env.example`.
- The SuperApp page must be **shared with the integration** (••• →
  Connections); the child pages and databases inherit it. The hub's 404
  message says so.

Not in Notion, deliberately: talk transcripts (sixty thousand characters each),
career's targets, tags, notes, import queue and documents (the tailoring
machinery), dining's scans, plans and discoveries, kitchen's pantry and
planner, city's digests. Notion holds the *record*; the app holds its work.

## Live checks: Check now (2026-10-21)

The owner changed Date Night's oldest rule on 2026-10-21: the app may now ask a
reservation platform what is open, **only when a person presses Check now,
read-only, and anonymously**. It never books, never signs in, never sends his
account or cookies, and nothing asks on a schedule. The rule is written in
`apps/dining/README.md` and at the top of `core/availability.py`; the
scheduler's docstring still forbids a scheduled job that contacts a platform.

- **`core/availability.py`** is the one reader. `check(url, day, party)`
  returns the open times; `supported(url)` says whether a link can be
  checked; `why_not(url)` says why not in a sentence. Booking tokens that come
  back with each slot are dropped before anything else sees them.
- **Resy** is read directly: `3/venue?url_slug&location` gives the venue id
  (remembered in memory), `4/find?lat=0&long=0&day&party_size&venue_id` gives
  the slots. Both were read from resy.com's own web bundle and tried by hand
  first. Two things that were a failure first: without `Origin` and `Referer`
  `4/find` answers **500 with an empty body**; and the API key is the public
  one in resy.com's script (set as `RESY_API_KEY`; unset, the first check
  reads the script, and a 401/403 makes it re-read the script once).
- **OpenTable refuses servers** (Akamai: 403 to plain requests, "Access
  Denied" to Byparr's headless browser too), so it goes through **Apify**:
  one synchronous run of `clearpath~opentable-availability-api` per press
  (`run-sync-get-dataset-items`, `timeout=75`, `maxTotalChargeUsd=0.02`;
  about $0.003 a check), only when `APIFY_TOKEN` is set. Its answer's
  `status` is `available` / `sold_out` / `invalid_request` (→ `LinkUnknown`)
  / `check_failed`; slots are `startTime` "YYYY-MM-DDTHH:MM" in the
  restaurant's own clock. **It does not resolve opentable.com.mx URLs**
  ("Could not resolve restaurant URL"), so `opentable_page()` rewrites every
  link to www.opentable.com — `/r/slug`, `/slug`, or `restaurant/profile/<rid>`
  from `rid=`/`restref=` — and search, metro and listing pages are not
  checkable. A known `restaurantId` is kept as the venue id and used next time.
  Day one: Contramar, Tue Oct 27 for 2 — `sold_out`.
- **Tock** gets past Cloudflare through Byparr, but its page arrives with the
  availability state uninitialized — the times load afterwards from a binary
  API. Not checkable yet. Resident Advisor refuses everything. CoverManager,
  Meitre, Dice, Fever and Eventbrite pages load plainly.
- **Date Night:** `POST /api/scans/live {restaurant_id, date, party_size}`
  records a scan with `checked_by = "live"`, window 18:00–20:00, result
  `open` (two or more prime times) / `partial` (one, or only off-peak) /
  `gone` (none). For six hours (`LIVE_FRESH_HOURS` in `routers/calendar.py`)
  that scan replaces the night's estimated verdict, tagged **Live** on the
  card. A link the platform doesn't know is a 422 with the reason; the
  platform down is a 502 and records nothing.
- **What a live answer showed on day one:** Le Bernardin, Mon Nov 2 for 2 —
  one lunch slot, 13:45. The Corner Store's Resy link answered 404, which is
  what its "Link verified: no" flag had been saying.
- **What reaches Notion** (Restaurants, both written by the app, never read
  back): **Last live check**, the latest answer as a sentence ("Mon Nov 2 for
  2: 13:45 · checked Oct 21, 4:10 pm"), and **Platform venue id** (Resy's
  venue number, also kept on the restaurant so the next check skips the
  lookup). **Link status** gains "(live check)" verdicts: the platform saying
  a page doesn't exist marks the link dead, and the nightly link check no
  longer overwrites a live verdict with a page shell answering 200 — booking
  sites serve their app shell for any slug, so the nightly check alone
  called The Corner Store's dead link "ok". History stays in `scans`, not
  Notion: one row per check would grow forever and say nothing the 6-8 PM
  ratings don't.
- **The trip:** a place whose Booking link can be asked shows **Check a
  night** in its sheet (`live_check` on the place view): the trip's remaining
  nights, a party size, Check now. `POST /api/trip/places/{id}/live {date,
  party}` asks, then writes the answer to the place's **Last check** in Notion
  Places (rich text, latest answer only). If Notion can't be written the
  answer still comes back, with `saved_to_notion: false`. A past night or a
  bad party is a 400 before anything is asked; a link that can't be checked
  is a 422 with `why_not`'s sentence; the platform down is a 502.

- **An empty answer is three answers** (2026-10-21, after Pujol). Pujol's
  OpenTable page says "Not available on OpenTable" and the first version
  wrote "nothing on OpenTable" — a listing that isn't bookable read as a
  sold-out night. `Result` now has `listed` and `note`, and `state` is
  `open` / `none` / `unlisted`; only a listed result with no slots is
  "nothing". OpenTable (the actor's documented statuses): `available`,
  `sold_out` (listed, none; its `statusMessage` is kept as `note`),
  `not_yet_bookable` (unlisted: date not released), `invalid_request`
  whose message says "does not take online reservations" (unlisted) or a
  party limit (`CannotCheck`) or a bad link (`LinkUnknown`), `check_failed`
  and **any status the code doesn't know** (`CheckFailed` — never a quiet
  "nothing"). A `sold_out` whose message reads like "not available on
  OpenTable" is unlisted too. Resy: a closed night comes back as the venue
  with zero slots (Le Bernardin, Sun Oct 25, asked for real), so an empty
  `venues` list is unlisted. Resy's `4/find` also answers 500/empty without
  a browser User-Agent, not just without Origin/Referer. Unlisted answers
  are written as "Not on OpenTable — <why>" (trip Last check, Date Night
  Last live check), Date Night records **no scan** for them (a "gone"
  night would say tables were taken that were never offered), and Link
  status becomes "unbookable (live check)", which the nightly check leaves
  alone like any live verdict. Since 2026-12-24 that is only for a refusal
  about the **listing**: one about the date (`Result.date_only`: not released
  yet, closed that night, by request) leaves the link "ok (live check)",
  because "unbookable" turns the place's coming drops to Check rule on the
  board. An empty answer before the saved release, or on a night it is closed,
  records no scan either.

- **SevenRooms** (2026-10-21, after Rezdôra moved there) is read from the
  public widget every SevenRooms booking page uses:
  `GET sevenrooms.com/api-yoa/availability/widget/range?venue=<id>&time_slot=18:00&halo_size_interval=48&party_size&start_date=MM-DD-YYYY&num_days=1&channel=SEVENROOMS_WIDGET`,
  no account, no key. Times are `book` (a table) or `request` (a request
  the venue answers later); only `book` counts, and a night of only
  `request` times is unlisted ("not released yet, or request-only"). An
  unknown venue is a 400 ("no venue provided"), so `LinkUnknown`. Tried for
  real: on Oct 21 Rezdôra had `book` times through Nov 20 and only
  `request` from Nov 21 — Days out 30. The venue id is the slug in
  `sevenrooms.com/explore/<id>/…` or `/reservations/<id>`; fp.sevenrooms.com
  (VIP access) is not checkable.
- **A new booking link starts clean.** `models._link_changed` (an attribute
  listener on `Restaurant.booking_url`, so the Notion pull, an edit and an
  import all go through it) clears the venue id, Last live check, Link
  status and Link checked when the link really changes: Rezdôra kept its
  Resy venue number after moving to SevenRooms, and a "(live check)"
  verdict would have stopped the nightly check from ever looking at the new
  link. OpenTable no longer turns a stored venue number into a profile URL
  for the same reason. The unlisted line is now the reason sentence itself
  ("Not on OpenTable: …", "SevenRooms only takes requests for that night…"),
  so a date not released yet never reads "Not on <platform>".

- **Closed** (Restaurants, 2026-10-21; migration 11, Notion checkbox
  "Closed", a person's field like Starred). A restaurant closed for good is
  kept — its scans and notes are history — and left out of the month and
  night views (`calendar.py`), the scan queue, Check now (`live_check` is
  False and `/scans/live` answers 422), drop alarms, the alarm count, the
  nightly link check and prime-speed gaps. Admin still lists it, marked
  "closed". Ilis (closed May 28 2026) was the first. The owner declined a
  DoorDash platform option: Date Night is for places to go out to.
- **Open dates** (Restaurants, migration 12, Notion text "Open dates"):
  for a place no weekday rule describes — Blue Hill at Stone Barns opens on
  dates that change each month. YYYY-MM-DD, separated by commas or spaces;
  anything else is skipped, not guessed. `booking_window.window_for`: in a
  month with any date listed, only listed dates are open whatever the
  weekday; a month with none falls back to Open days, so a month not yet
  published never reads as closed. Dates copied from Tock end at its last
  released night, so a night after that falls back too (2026-12-24). Blue Hill's own site lists no dates (it
  points to Tock, which the app can't read), so the dates are typed in.

- **Tock** (2026-10-21) is two steps, both anonymous. (1) The server's Byparr
  (`CITY_SOLVER_URL`, POST `/v1` `request.get`) opens
  `exploretock.com/<slug>` (~13 s) and returns the page and the visitor
  session Cloudflare gave it (only `exploretock` cookies are kept). The page's
  `window.$REDUX_STATE` is a JavaScript object — `undefined` and inline
  functions are nulled before JSON — and gives `app.activeAuth.businessId`
  and `app.config.release` (the drop schedule: Blue Hill releases Nov 15,
  9:00 AM EST through Dec 31, then Dec 15 for January). (2) POST
  `/api/consumer/calendar/full/v2` with that session, header
  `x-tock-scope: {"site":"EXPLORETOCK","businessId":…}` and body
  `{"request":{"date","partySize"}}` answers 200 JSON: `ticketType` (the
  experiences), `ticketTypeCalendarDetails` (each one's open dates) and
  `ticketGroupByBusinessDay[day].ticketGroupByDate[day].ticketGroup[]` with
  `time`, `availableTickets`, `min/maxPurchaseSize` and the experience in
  `ticketTypePrice`. A time is a table when the party fits min–max and
  `availableTickets >= party`. The session is reused for 20 minutes, the
  page's facts for 6 hours; a 401/403 gets one fresh session. A link to one
  experience (`…/experience/624918/…`) narrows the check to it, and only
  then does Date Night copy that experience's dates into **Open dates**.
  A night with no groups is "closed then" inside the published dates and
  "not released yet" (with the release that covers it) past them. Date Night
  adds "next Tock release …" to the answer and Last live check. Validated
  against the raw seat counts for real: Blue Hill's Dining Room had no
  tables for 2 through November; Nov 6 had a 4 PM table for 4–6.
- `scripts/probe-opentable.py` prints what Apify's OpenTable answer actually
  holds for one restaurant and night (never the token), for when a "nothing"
  looks like a listing OpenTable won't book. **Pujol, settled with it (Oct
  21):** `sold_out`, "No tables are available for this date and party size",
  with `restaurantId` 1545187, party 1–14 and `bookingWindowDays` 121 — a
  live, bookable listing that is full, so "nothing open" was right. The
  "Not available on OpenTable" a research pass saw is the page's wording for
  a fully booked date, not a dead listing. A listing OpenTable can't
  identify comes back without `restaurant`, party limits or a booking window
  (the actor's documentation); that, not the page's wording, is the sign.

## Places: what the research pass checked (2026-10-21)

A Cowork research pass added six columns to the trip's **Places** and filled
them for the 82 places linked from stops. The app reads them and **never
writes them** (its only Places write stays "Last check"):

| Notion | Place view | Shown |
|---|---|---|
| Payment (select) | `payment` | chip; "Cash only" in warning tone; a checked sight with none is "Free" |
| Walk-in (select) | `walk_in` | chip; drives "Worth booking" (below) |
| Order this (text) | `order_this` | under the name in the sheet, and in each stop |
| Holiday hours (text) | `holiday_hours` | on Oct 31, Nov 1, Nov 2 in each stop and the Now card; empty says "Día de Muertos hours unconfirmed" |
| Verified (date) | `verified` | folded "Checked <date>" in the sheet |
| Verify notes (text) | `verify_notes` | inside it, links made tappable |

"Unknown" arrives as `None` (`plan._known`), so the screens treat it as
empty. Holiday hours are free text and are never handed to `hours.parse`.
**Worth booking** (`guide.worth_booking`) now trusts Walk-in where it is
set: "Walk-in only" is out, "Book ahead" and "Either" are in and "Book
ahead" sorts first; empty or Unknown falls back to the old reading of
Reserve / Booking link / How to book. **Explore** gained "Cash only" and
"No reservations" (Walk-in only) filters. **Plan checks** (`checks.py`, on
More under "Hours to check") lists, read-only, a stop whose Booking is "No
booking needed" while its Reservation status is "Sold out" or "Requested",
and two stops on one day with clock times (from the Date) that overlap,
counting only stops that are not optional or are booked. Closed-at-that-time
was already "Hours to check".

**Addendum, same evening:** the six columns cover 269 places (every ⭐
Standout plus every place on a stop); empty means not checked. Walk-in is
mostly Unknown and is hidden then; it never lowers a place. **Needs a look**
(Explore) matches Verify notes that say a place closed for good, moved, is a
possible duplicate, or "Not available on OpenTable" — a word match, so
"Closed: Sun" in a quoted schedule is deliberately not one. An OpenTable
answer of `sold_out` with **no restaurant behind it** (no `restaurant`,
party limits or `bookingWindowDays`) is written "Not on OpenTable"; one with
all three is a full night, as Pujol's was. CoverManager, Meitre and Tock
links keep a named link-out button; Tock alone is also checkable.

## What is left

One of the two long-standing hazards here is resolved (the threading model,
below); the other is the rewrite itself.

**`apps/city` still needs a full rewrite, and it is now unblocked.**
It has 500 tests now, and **the Phase 3 entry requirement is met.** Both halves
exist: characterization tests for everything that happens *after* the fetch —
scoring, sorting, dedupe, the two merge passes, categorization, dates — and
recorded HTTP fixtures for all ten scrapers, so the ~2,000 lines of parsing are
finally pinned.

The fixtures are 41 recorded responses (3.5MB gzipped) from one fixed date,
2026-09-12, replayed from disk with no network. `scripts/record_fixtures.py`
captures them; `tests/replay.py` installs the replayer. Four details there were
each a bug first:

- **Keying is `sha1(url + "\x00" + request_body)`**, not the URL. luma, songkick
  and donyc all POST repeatedly to one endpoint — keyed on URL alone, 10 luma
  requests collapsed into 1.
- **Resident Advisor uses `requests.post`**, so the recorder has to patch both
  verbs. Patching only `get` recorded nothing and RA replayed as zero events.
- **Response headers are load-bearing.** reddit rejects anything whose
  content-type is not XML — that is how it distinguishes a feed reader from a
  login wall — so dropping headers made it replay as a quiet day rather than a
  failure.
- **Headers are recorded through an allow-list** (`content-type`,
  `content-encoding`, `content-language`), so Set-Cookie and auth never reach the
  repository. A test asserts that.

Every test asserts `misses == []`. Several fetchers wrap their request in a bare
`except: return []`, so a missing fixture is swallowed and reads as "no events
today" — indistinguishable from success.

The characterization tests record what the code *does*, not what it should do.
Two known quirks are written down as-is and flagged in place: `_classify_time`
files 1 PM under "Morning" (the cutoff is 14:00), and `_title_key` leaves the
digits of "21+" behind, so "Metric 21+" and "Metric" don't dedupe. A third is
recorded in the fixtures: `app.CATEGORIES` holds display labels that nothing
reads — events are tagged from a completely disjoint vocabulary. Preserve all
three through the port so it is provably faithful, then change them deliberately.

**`apps/city` is ASGI, and that hazard is closed.** It fanned out ~18 threads
per search behind Flask and Gunicorn, which would have stalled dining's event
loop the moment the two shared a process. Now: every fetcher is a coroutine, the
three thread pools are `asyncio.gather`, the app is FastAPI on uvicorn, and
`search_events_free` is awaited directly rather than driven by `asyncio.run`.
`requests`, `flask`, `flask-cors` and `gunicorn` are all gone from the app and
its requirements. The in-process caches stay valid; it's still one process, which
is why they exist.

Three things that conversion turned up, each worth knowing:

- **`MAX_CONCURRENT_SEARCHES` had to become an `asyncio.Semaphore`.** A
  `threading.BoundedSemaphore` acquired inside a coroutine blocks the *event
  loop* while it waits, so the fourth concurrent search would have frozen every
  other request in the process — reintroducing, in one line, exactly the fault
  the conversion existed to remove. Built lazily per running loop, because on
  Python 3.9 a semaphore binds to a loop at construction and this module is
  imported long before one exists.
- **The two `openai` calls are `asyncio.to_thread`'d.** They use the synchronous
  client, and a blocking HTTP call in a coroutine has the same effect. Both paths
  are scheduled for deletion in favor of `core/llm.py`; until then they get a
  thread.
- **`SECRET_KEY` was already dead and is now gone.** It set Flask's
  `app.secret_key`, which signs Flask's *session* cookie — and nothing here ever
  used a session. The anonymous digest id is written and read verbatim, so the
  key never affected whether digests survived a restart, despite the README, the
  compose file and `.env.example` all having claimed it did. Compose no longer
  requires it; an existing `.env` can keep the line.

Two things the conversion surfaced, both worth keeping in mind:

- **`content-encoding` in a fixture describes the wire, not the file.** The
  recorder saved the *decoded* body next to a `content-encoding: gzip` header.
  `requests` never re-applied it; httpx does, and tried to gunzip plain HTML.
  Eight sources went to zero events and nothing raised, because each fetcher
  wraps its request in `except: return []`. `replay._response` drops the header.
- **Sources merge in `jobs` order now, not completion order.** `_dedupe_events`
  keeps the first of a duplicate pair, so under threads *which* copy survived
  depended on which site answered first — two identical searches could credit
  the same event to different sources. Deterministic now.

## Per-app conventions

`apps/kitchen/CLAUDE.md` is substantial and still authoritative for recipe
rules, the validator's false-positive history, and provider behavior. Read it
before touching anything under `apps/kitchen`. It has one detail worth knowing
repo-wide: **model IDs go stale as a matter of course** — providers retire them
on their own schedule, and a consistently failing provider usually means a
`_MODEL` constant needs updating, not that something here broke.

## Who added and who last edited an entry (2026-11-11)

The owner: "label [the existing entries] and in the future label any new entry as coming from me or [the partner] ... not visible in the app yet, but ... we should get the data", and the same for Last Edited By. Date Night's restaurants and planned nights and the Recipe Box's recipes, week plan (planned meals) and pantry. `core/attribution.py` has the rules and its docstring the reasoning; the short version:

- **Where.** Two tables beside the entries, `entry_attribution` (who added it, how, when; who last changed it, how, when; its Notion page) and `entry_edits` (the newest 50 changes of an entry), in each section's own database: dining's `tracker.db` (migration 18) and kitchen's `recipes.db` (`006_entry_attribution.sql`), so the section's nightly backup covers them. "The partner added this from the app" is a fact Notion does not have. Keyed by the entry's own id, which sync never rewrites.
- **Vocabulary.** person `me` | `partner` (Money's owner words); via `app` | `notion` | `import` | `backfill`.
- **Made in the app:** the person is `attribution.current_person()` (routers: restaurant create / import / update, night create / update / confirm, recipe create / update). **Made in Notion:** read from the page's `created_by`, `created_time`, `last_edited_by`, `last_edited_time` as sync reads it (`attribution.observe`; read only, nothing is written to Notion; `Client.me()` learns the integration's own user once, `GET /users/me`). The integration's own writes are not a person's edit: the app records its own edits when they are made, and its automated writes (link check, scans) are nobody's.
- **Existing entries** are `me` / `backfill`, with Notion's created and edited times filled in the first time sync reads their page. An entry first seen after `started_at` (set when the tables were made) is read from Notion's `created_by`.
- **Read it:** `GET /api/dining/added-by` (`kind`, `id`, `history`) and `GET /api/kitchen/added-by`; owner only (403 for the partner). No screen uses it and no existing payload carries it.

**Wiring the partner's login.** `current_person()` returns `me` until a second person can sign in. When identity lands (the access decision's `person`, read from the verified email), replace its body with that lookup (`owner` → `me`, `partner` → `partner`); nothing else changes. A write-back that runs on a thread of its own must read the person before the thread starts and wrap its body in `attribution.as_person(person)` (the Notion write-backs in `apps/dining/app/services/notion_sync.py` do not need it today: they attribute nothing, since the router already did). Map Notion users with `ATTRIBUTION_NOTION_USERS="<notion user id>=me,<id>=partner"` in `.env` (ids, not secrets, kept out of the repo; `:` works as well as `=`). **The rule:** the integration's own user is the app writing, so the person is the request's; a mapped user is theirs; an unmapped human is the `partner` **only once the owner is mapped** (some entry maps to `me`), because two people use this and otherwise his own edits would read as hers; until then an unmapped human stays `me` and one warning is logged. Other automated writers in the workspace (Notion's assistant and connectors) are named in `ATTRIBUTION_NOTION_BOTS` (a page says only a user id): what they make or change is the owner's tools, `me` via `import` (an edit by one is a line of history), and they are never the partner. Checked against the live Notion data (2026-11-11, read only): of 179 restaurants, 63 recipes and 34 pantry items every author is the owner or the integration (155 restaurants created and 78 last edited by the owner, the rest the integration), so without the mapping the partner rule would have read 155 restaurants as added by her and 78 as last edited by her.

**The week plan and the pantry** (kinds `meal` and `pantry`). A planned meal has an id that lasts, so it is attributed like a recipe (the migration backfills the existing ones; `POST /api/planned` is its creation; it has no edit route, so a change comes from Notion). The pantry is a set of items that are their own names, not rows (a save deletes and re-inserts them), so it is keyed by the name Notion keys it by (`kitchen.notion_sync._pkey`), attributed once at start-up in Python (`attribution_backfill`), an item put on the list by a save is the requester's, and an item taken off the list, in the app or in Notion, is forgotten, so putting it back is a new addition by whoever does. Read at `GET /api/kitchen/added-by?kind=meal|pantry`.

**Not covered, on purpose.** Date Night's other tables (scans, alarms, discoveries).

## The trips list (2026-11-11)

Trips are Notion's. The ✈️ Travel Plans database has a row per trip (a name and a date range); a trip with a plan is a row whose page holds an Itinerary and a Places database. The section keeps one row per trip in `trips` (never deleted), found and kept in step by `apps/trip/discovery.py`, listed and chosen from by `apps/trip/trips.py`.

**Finding them** (`discovery.watch`, the `trip_watch` job every 30 minutes and once shortly after start-up, `TRIP_WATCH_ENABLED`). One query of Travel Plans (`TRIP_NOTION_TRIPS`, blank by default: the database Mexico City's page is in, found once and kept in `settings.trips_source`). For a row it has not seen, that Notion says was edited, or that has no databases yet: its page's children, and each database's data source (`databases_of`: titles `Itinerary` and `Places`; every database title is kept in `modules`). A row that is no longer there is marked `gone_at`, not deleted, and comes back if the row does; an **empty answer is not believed** (a lost permission reads as no rows and would mark every trip gone). One trip's failure is logged and counted, never stops the others; the job body raises when Travel Plans cannot be read or a trip failed, so the run is red on /schedules. A quiet look costs the one query plus a page read for each trip still without databases.

**Which is current** (`trips.listing`): the pinned trip if it is still in Notion and has a plan, else one in progress (the latest start), else the next to start, else none. A trip that has ended is never current by itself, which is how Mexico City leaves the main view; an idea (dates, no plan) is listed and never current; a gone trip stays in the history and cannot be pinned. The pin is `trips.pinned_at` (one row). **Which are kept in step** (`trips.window`): the current one, a pinned one, one in progress, and any starting within 90 days; read by the existing per-trip `sync.run` when never read, edited since, or older than 6 hours. A trip that has ended is history: read once and left.

**A route is for one trip.** `?trip=<id>` on any `/api/trip` route (`routes._for_a_trip`, a dependency of the whole router) puts the id in `scope`'s request context, and every function that already says `scope.resolve(None)` answers for it; an unknown trip is a 404; a scheduled job has no request and is Mexico City's as before; a thread a request starts does not carry it (`research.start` resolves in the request). `GET /plan` alone is the current trip's plan, or `{no_trip: true, synced: false}` when none is current. `GET /trips`, `POST /trips/{id}/pin`, `DELETE /trips/pin`, `POST /trips/refresh` (the last three are the owner's: not in her allow-list).

**The screen** (`Trips.jsx`, the shell's entry): the current trip is `App.jsx` as it was; none current is "No trip planned" with Coming up and a folded Past trips (the newest three, Show all). Opening any trip is `?trip=`; Make this the current trip pins it, with Undo. The screen says which trip it shows once (`api.setActiveTrip`, in a layout effect, the trip's screen drawn only after) and every request to the trip section carries it; an offline copy of a plan or the places is kept under the trip's own key (Mexico City keeps `trip.plan.v1`). A trip with no plan is an idea: its dates and a way into Notion.

**Not here yet.** Creating a trip, and the template its databases come from (the next PR); Today, the digest, the alerts, search and the Money trips list still ask for Mexico City's trip until they are made to follow the current one (see the next section).

## Who follows the current trip (2026-11-11)

Everything that used to ask for "the trip" (which was Mexico City) now asks for the **current** one, or the trips that need something done, and is quiet when there are none. Mexico City, while it is the current trip, is answered exactly as before: `server/tests/test_trip_consumers_golden.py` holds what Today, Home, the brief, the review's facts, Needs-you, search, the MCP, meaning, Money's trip source and the two jobs said on 2026-10-28, recorded on the code before the change.

* `trips.current_plan(day)`: the current trip's plan, or `{synced: False, no_trip: True}`, which every reader of a plan already treats as no trip. Used by Today (`/api/day`), Home, the brief and the review's facts. A date inside a past trip still opens that trip (the current trip is judged on the day asked about).
* `trips.active(lead_days, today)`: trips in progress or beginning within `lead_days`, each on its own clock (its time zone), planned and still in Notion. The morning digest (`run_digest_job`, 45 days of run-up) and the alerts (`run_alerts_job`, in progress) loop over it, each trip through `run_digest_for` / `run_alerts_for` (the bodies that were the jobs), so a past trip is never synced again, a second trip has its own morning, and with two on the same day each message names its trip (one alone is not named: byte-identical). `trips.each` runs each and returns the failures so the job body can raise afterwards without catching (the scheduler judges a run by whether its body raises). `once` keys carry Notion page ids, which no two trips share. Needs-you's deadlines read every trip within the sync's 90 days.
* `trips.order(conn, today)`: every trip with a plan: current first, then what is coming, then past (newest first). Search ranks by it, so the limit cuts the past before the present, and a hit names its trip once more than one trip has pages; the MCP's `get_place` answers from the current and coming trips before a past one; meaning labels each hit with its own trip's city.
* Money is told every trip with dates, past ones too (`money_trips.known_trips`; `insights.remember_trip` takes a source that answers one trip or a list), so a trip's cost outlives it.
* Home's trip tile keeps its place (it is always there, 2026-10-26) and with no trip says "No trip planned". The capture filer is told the current trip and its dates, or "a trip they are planning".
* **Not changed on purpose:** a trip route with no `?trip=` is still Mexico City's, and only `/plan` alone is the current trip's (the trips-list decision, held by `test_a_route_is_for_the_trip_named_and_only_for_that_request`); the web passes the trip it shows. The calendar projection was already per trip (its events carry `trip_id`). The web still carries its own peso and home pin (the plan payload would change).
