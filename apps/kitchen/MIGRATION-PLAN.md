# Recipe Box → Claude Code project on Unraid

Migration plan. Written against the current artifact (`recipe-box.html`, 2,723 lines, single file).

> **Assumptions flagged.** I don't have visibility into your `date-night` and `nyc-today` projects, so anything about your existing conventions is a guess marked **[ASSUMED]**. Correct these before starting and the rest of the plan holds.

---

## 1. What actually blocks a lift-and-shift

Three things in the current app only work *inside* Claude. None are cosmetic.

### 1.1 `window.storage` does not exist outside Claude — **blocker**

All persistence runs through the artifact storage API (6 call sites):

```js
await window.storage.get(KEY)
await window.storage.set(KEY, JSON.stringify(state.recipes))
```

This is a Claude-artifacts-only shim. Self-hosted, it's `undefined` and the app boots to an empty box.

**Fix:** introduce a storage interface and swap the implementation.

```js
// lib/storage.js
export const storage = {
  async get(key)        { const r = await fetch(`/api/kv/${key}`); return r.ok ? r.json() : null; },
  async set(key, value) { await fetch(`/api/kv/${key}`, {method:'PUT', body: JSON.stringify(value)}); },
  async del(key)        { await fetch(`/api/kv/${key}`, {method:'DELETE'}); },
};
```

Keep the same `get/set` shape so the call sites don't change — only the module import does.

### 1.2 The Anthropic API call has no key — **blocker**

Two call sites (`generateIdeas`, `generateComponents`) do:

```js
fetch("https://api.anthropic.com/v1/messages", { method:"POST", headers:{"Content-Type":"application/json"}, ... })
```

No `x-api-key`, no `anthropic-version`. That works only because Claude injects auth. Self-hosted this 401s immediately.

**Do not fix this by putting a key in the frontend.** Anyone on your LAN — and anything that exfiltrates the bundle — gets your key. It must be a server-side proxy:

```js
// server/routes/generate.js
app.post('/api/generate', async (req, res) => {
  const r = await fetch('https://api.anthropic.com/v1/messages', {
    method: 'POST',
    headers: {
      'x-api-key': process.env.ANTHROPIC_API_KEY,   // server-side only
      'anthropic-version': '2023-06-01',
      'content-type': 'application/json',
    },
    body: JSON.stringify({
      model: 'claude-sonnet-4-6',
      max_tokens: 1600,
      messages: [{ role: 'user', content: req.body.prompt }],
    }),
  });
  res.status(r.status).json(await r.json());
});
```

Frontend then calls `/api/generate`. Add a simple rate limit — a stray loop against a real key is your money.

### 1.3 Migration cruft must be collapsed — **not a blocker, but do it now**

The load path currently runs **eleven** sequential enrichment passes plus two versioned content rewrites:

```
mergeAdditions ×3 → enrichEstimates → enrichEquipment → enrichTimeSavers
→ enrichRecipeContent → enrichRecipeContentV2 → [contentV3Done] → [contentV4Done]
→ enrichPassive → enrichTimelines → enrichTools
```

This exists only because the artifact couldn't ship a migration — every fix had to reconcile itself against whatever was already in a user's browser. **A real database makes all of it dead code.** Seed once, delete the whole apparatus. Expect to remove ~200 lines of load logic and all the `metaObj.contentVNDone` flags.

---

## 2. Data model

**48% of the script is hardcoded data** (112 KB across 8 `const` blocks: `ESTIMATES`, `EQUIPMENT_TAGS`, `TIME_SAVERS`, `RECIPE_CONTENT`, `RECIPE_CONTENT_V2`, `PASSIVE_TIMES`, `TIMELINES`, `TOOLS`). These are eight parallel lookup tables all keyed by lowercased title — a join waiting to happen.

### 2.1 Flatten to one record

Title-as-key is fragile (rename a recipe, orphan four tables). Move to UUIDs.

```sql
CREATE TABLE recipes (
  id            TEXT PRIMARY KEY,
  title         TEXT NOT NULL,
  category      TEXT NOT NULL,        -- Dinner | Component | Baking | ...
  status        TEXT NOT NULL,        -- Idea | Want to try | In rotation | Retired
  cuisine       TEXT,
  protein       TEXT,
  prep_time     INTEGER,              -- minutes
  cook_time     INTEGER,
  passive_time  INTEGER DEFAULT 0,
  passive_why   TEXT,
  servings      INTEGER,
  difficulty    TEXT,
  rating        INTEGER DEFAULT 0,
  favorite      INTEGER DEFAULT 0,
  url           TEXT,
  notes         TEXT,
  swaps         TEXT,
  time_saver    TEXT,
  ingredients   TEXT,                 -- newline-delimited
  instructions  TEXT,                 -- newline-delimited, numbered
  created_at    TEXT DEFAULT (datetime('now')),
  updated_at    TEXT DEFAULT (datetime('now'))
);

CREATE TABLE recipe_equipment (recipe_id TEXT, item TEXT);   -- Grill, Air Fryer, ...
CREATE TABLE recipe_tools     (recipe_id TEXT, item TEXT, sort INTEGER);
CREATE TABLE recipe_steps     (recipe_id TEXT, t_minus INTEGER, label TEXT, kind TEXT);  -- timeline rail

CREATE TABLE pantry (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, item TEXT NOT NULL   -- kind: veg | protein | pantry
);

CREATE TABLE cook_log (
  id TEXT PRIMARY KEY, recipe_id TEXT, cooked_on TEXT,
  actual_prep INTEGER, actual_cook INTEGER, notes TEXT, rating INTEGER
);
```

`cook_log` is new — it's the feedback loop we keep saying the time estimates need. Cheap to add now, awkward to bolt on later.

### 2.2 Export the existing 60

One-time script. Run it against the current HTML **before** touching anything:

```bash
node scripts/extract-seed.js recipe-box.html > seed/recipes.json
```

It should eval the eight const blocks, join them on lowercased title, emit UUID'd records. Verify `60 recipes, 0 missing joins` before proceeding.

### 2.3 Storage choice

**SQLite via `better-sqlite3`**, file on an Unraid appdata mount. Reasons: one file to back up, synchronous API (no pool), trivially fast at this scale (60 rows). Postgres is overkill for a two-person recipe box. **[ASSUMED — if date-night/nyc-today already run a shared Postgres, use it instead and skip this paragraph.]**

---

## 3. Preserve the validator — it is the crown jewel

`validateRecipe()` plus its reference tables (`REF`, `PASSIVE_TIMES`, band checks, `QUALIFIER`/`FORM`/`DERIVED`/`ALWAYS` regexes) is the most valuable and most-debugged code here. It has caught real errors repeatedly and it has a known false-positive history.

**Move it to `lib/validate.js` as pure, dependency-free functions, and write tests before refactoring anything.** The regression suite already exists in spirit — the negative controls I've been running:

| Control | Must produce |
|---|---|
| poultry recipe with no 165°F | error |
| 2h marinate, `passiveTime: 0` | error |
| salmon baked at 250°F | warning |
| ingredient absent from steps | warning |
| equipment tagged but unused | warning |
| shrimp 8 min per side | warning |
| 1 lb chicken ÷ 8 servings | warning |
| sous vide salmon at 175°F | warning |
| ginger molasses (2 tsp soda, acidic) | **no** warning |
| carrot cake (2 tsp soda, acidic) | **no** warning |
| "simmer 25-30 minutes" | **no** wait error |
| "or up to 24 hours" chill | **no** wait error |

The last four are the important ones — they're false positives I already fixed, and a refactor is exactly how they come back. Port these to Vitest as `lib/validate.test.js` **first**, then refactor freely.

Same applies to the ingredient matcher (`coverLine`, `partMatches`, `headNoun`, `isPrepFragment`). Its regression cases:

- `"2 cups chicken broth"` must **not** match on-hand `chicken thighs`
- `"1 can crushed tomatoes"` must **not** match fresh `tomatoes`
- `"chipotle peppers in adobo"` must **not** match `peppers`
- `"lemon juice"` **must** match `lemon`
- `"3 ears sweet corn, husked"` **must** match `sweet corn`
- `"Tzatziki: yogurt, lemon juice, cucumber, garlic"` — parts satisfied across pantry *and* produce
- `water` / `ice` must never appear in a shopping list

---

## 4. Proposed structure

**[ASSUMED — mirror whatever date-night/nyc-today already do.]**

```
recipe-box/
├── CLAUDE.md                    # project conventions for Claude Code
├── docker-compose.yml
├── Dockerfile
├── .env.example                 # ANTHROPIC_API_KEY=, PORT=, DB_PATH=
├── package.json
├── seed/
│   └── recipes.json             # the extracted 60
├── scripts/
│   ├── extract-seed.js          # one-time, from the artifact
│   └── migrate.js               # schema init + seed load
├── server/
│   ├── index.js
│   └── routes/
│       ├── recipes.js           # CRUD
│       ├── pantry.js
│       ├── generate.js          # Anthropic proxy — key lives here only
│       └── cooklog.js
├── lib/
│   ├── validate.js              # ported as-is, then tested
│   ├── matcher.js               # coverLine / partMatches / headNoun
│   └── db.js
├── public/                      # or src/ if you're using a framework
│   ├── index.html
│   ├── app.js
│   └── styles.css
└── tests/
    ├── validate.test.js
    └── matcher.test.js
```

### CLAUDE.md should encode

- The recipe schema and what each time field means (**prep / cook / passive are distinct — passive is unattended and excluded from the other two**)
- Recipe writing rules the validator enforces: 165°F poultry, 125–130°F salmon, name the vessel in every step, never assume a pre-cooked grain, list dry measures
- Cooking preferences: chicken and salmon forward; bold saucy flavors; Asian and Mexican/Southwestern, expanding into Mediterranean and Italian; Greek yogurt for sour cream; whole wheat pasta; cauliflower rice; less oil and butter; **never default to steaming vegetables** — roast, sauté, grill, or air fry
- Equipment on hand: outdoor grill, full-size oven, stovetop, air fryer, sous vide, Instant Pot, slow cooker, stand mixer, cast iron
- "Every new or AI-generated recipe must pass `validateRecipe` before it can be saved"

---

## 5. Deployment

**[ASSUMED — match your existing compose patterns, reverse proxy, and network.]**

```yaml
# docker-compose.yml
services:
  recipe-box:
    build: .
    container_name: recipe-box
    restart: unless-stopped
    ports:
      - "3080:3000"
    volumes:
      - <appdata-path>/recipe-box:/data
    environment:
      - DB_PATH=/data/recipes.db
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}
      - NODE_ENV=production
```

Notes:
- `better-sqlite3` compiles native — use `node:22-bookworm-slim` and install `python3 make g++` in a build stage, or you'll fight it.
- Bind-mount to appdata so the Unraid CA Backup plugin picks the DB up.
- Keep the API key in Unraid's env or a `.env` that is **gitignored**, never in the compose file if the repo is pushed anywhere.
- Add `GET /api/health` returning DB row count — makes container health checks meaningful.

---

## 6. Sequence

Ordered so nothing is ever half-broken.

| # | Step | Done when |
|---|---|---|
| 1 | Scaffold repo, `CLAUDE.md`, Docker skeleton | `docker compose up` serves a placeholder |
| 2 | Write `extract-seed.js`, run against the artifact | `seed/recipes.json` has 60 recipes, 0 missing joins |
| 3 | Schema + `migrate.js` | fresh DB loads all 60, spot-check 3 by hand |
| 4 | Port `validate.js` **and its tests** | all 12 controls pass, including the 4 must-not-fire |
| 5 | Port `matcher.js` **and its tests** | all 7 matcher controls pass |
| 6 | REST routes for recipes + pantry | curl CRUD works end to end |
| 7 | Frontend: split the 2,700-line file, swap `window.storage` for `lib/storage.js` | UI parity with the artifact |
| 8 | `/api/generate` proxy + rate limit | Make Something tab works with a real key |
| 9 | Rip out all `enrich*` / `contentVNDone` migration code | load path is a single DB read |
| 10 | Add `cook_log` UI | can record actual times against an estimate |
| 11 | Deploy, verify backup covers `<appdata-path>/recipe-box` | restore from backup into a clean container works |

Steps 4 and 5 are the ones not to rush. Everything else is plumbing; those two are logic that took real iteration to get right.

---

## 7. Worth deciding before you start

1. **Auth?** If this is LAN-only behind your existing reverse proxy, skip it. If it's exposed, even basic auth beats nothing — and the `/api/generate` endpoint spends real money.
2. **Multi-user?** Everything above assumes one shared box for you and your wife. Per-user ratings would mean a `users` table and a rethink of `favorite`/`rating`. Probably not worth it.
3. **Framework or vanilla?** The current app is vanilla JS with no build step, which is genuinely nice for a self-hosted tool. Porting to React buys component structure but adds a build. **[ASSUMED you'd match date-night/nyc-today — tell me which and I'll firm this up.]**
4. **Keep the `steps` timeline as a table or JSON column?** A table is cleaner; a JSON column is less code. At 60 recipes either is fine.
