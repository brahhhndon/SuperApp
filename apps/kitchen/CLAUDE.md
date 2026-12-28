# Recipe Box

Self-hosted recipe box for two cooks, one kitchen. Originally a Claude-artifact prototype (`recipe-box.html`), migrated to a real app per `MIGRATION-PLAN.md` and the plan at build time.

## Stack

- Server: FastAPI + SQLAlchemy, part of the merged app at `server/main.py`. Migrations are numbered `.sql` files in `migrations/`, tracked in `schema_migrations` by bare filename, run automatically on boot. The Express server they came from has been deleted.
- Frontend: the kitchen section of `web/`, built once with the other sections and served by the merged app. The standalone client under `client/` has been deleted; `lib/format.js` survives it, imported through vite's `@kitchen-lib` alias.
- Single container, single SQLite file at `DB_PATH` (bind-mounted on the host for backups).

## Data model

One recipe = one row in `recipes` plus child rows in `recipe_equipment`, `recipe_tools`, `recipe_steps`. Field meanings:

- `prep_time`, `cook_time`, `passive_time` are **distinct**. Passive is unattended (marinating, rising, chilling) and is **excluded** from prep and cook — never fold passive time into either.
- `recipe_steps` is the "working backward from serving" timeline: `t_minus` minutes before the table, a `label`, and a `kind` (`hands-on` | `quick` | `passive`).
- `favorite` and `rating` on `recipes` are **the owner's**, and the ones Notion shows. The partner's own are in `recipe_marks` (person `partner`), kept in the app only and never sent to Notion (migration 007, Nov 14 2026). The API serves each person their own in `rating`/`fav` and the other's in `otherRating`/`otherFav` (`repo.for_viewer`). `cook_log.cooked_by` says who cooked it (the person who logged it); the partner may change or delete only the entries she logged (403 on his, Nov 15 2026).
- **Delete is reversible.** `DELETE /recipes/{id}` moves the whole recipe (row, children, cook log, audits, marks, the planned meals that pointed at it) into `recipe_trash` as JSON for 30 days; `POST /recipes/trash/{id}/restore` puts it back and the sync takes its page back out of Notion's trash. The partner may delete and restore only recipes she added (`entry_attribution`); his go to the trash only by him.
- **Writes are partial.** The web app PATCHes only the fields it changed (`PATCH /recipes/{id}`, with `was` for a field-level 409), and changes the pantry item by item (`PATCH /pantry` with `add`/`remove`). `PUT /pantry` with a stale `If-Match` is a 409.
- **The List** (migration 008): `shopping_items` is the one shopping list both people share. `plan` rows are built from the planned meals (`kitchen/shopping.py` `build`, id `plan-` + a hash of the item, so a rebuild updates in place and keeps checks), `manual` rows are typed in. Taking a line off sets `cleared` (Undo is `POST /shopping/restore`); a cleared planned line stays off until a meal needs a different amount. `shopping_aisles` remembers an aisle moved per item; `shopping_state` is the week built and its fingerprint (`stale`). Building a different week than the list's replaces the list on both phones, so it takes `replace: true` and is a 409 without it (Nov 15 2026: one phone opening the List for next week used to rebuild it under the other one in the shop). Days added to the list's own are the same list carried on: no `replace` is needed, and a check stays unless an added day needs the thing too (Dec 28 2026: This week starts today, `web/src/sections/kitchen/week.js`). The List tab builds only a list never built, or one that overlaps the week it was opened for and stops short of it; another week is offered with a Replace button. A rebuild of the same week keeps a check unless the amount changed; a list replaced for another week starts with every line unchecked and back on (Nov 15 2026). Parsing, unit-aware summing and the aisle map are pure functions in `kitchen/grocery.py`. `/shopping-list` (the Week tab's count, the Today brief, the Sunday push) is the older list, without amounts added up; both read a recipe through `shopping.recipe_lines`, which leaves out a line that is only a label ("Rub:") and splits one that lists several things ("2 tsp cumin, 1 tsp paprika") (Dec 24 2026). Typing something already on the list adds its amount to that line, or makes a second line when the units cannot meet.
- **Recipe covers** (migration 009): `recipes.image_url` stores a public `https://` recipe photo URL (extracted on capture/fetch-photo or manually set), synchronized read-only from Notion `external` page covers when empty.
- `recipe_audits` (child table: `recipe_id`, `provider`, `audited_at`, `ok`, `note`) is the full history of **on-demand AI audits** for a recipe — one row per check, not a single latest-result snapshot, since a recipe can be re-audited by the same or a different provider more than once (see below). Separate from `lib/validate.js`'s deterministic checks, which run on every save and aren't stored.

## Recipe writing rules (enforced by `lib/validate.js`)

Any new or AI-generated recipe should pass `validateRecipe()` before being treated as finished — the checks exist because they've caught real errors:

- State 165°F for poultry, 125–130°F for salmon (unless sous vide, which has its own band checks).
- Name the specific vessel for every cooking step (which pan, bowl, sheet, saucepan) — never a bare "cook it."
- Never assume a pre-cooked grain: if a dish uses rice, farro, quinoa, or couscous, list it as a dry measure and include the step that cooks it.
- Every listed ingredient must appear somewhere in the instructions.
- List dry measures for baking; the leavening check is acid-aware — molasses/buttermilk/brown sugar/yogurt/sour cream/cocoa/vinegar/lemon juice/carrot/banana are legitimate reasons for more baking soda than usual.
- One ingredient per line. A section header like `Sauce:` or `Dough:` must be its own line, followed by one ingredient per line — never crammed onto the header's line as a comma list. `computeCoverage()` (`web/src/sections/kitchen/utils.js`, used by the cards, the week and the detail sheet) and `lib/validate.js`'s ingredient cross-reference filter out header lines: the first two any line that is only a label (`isHeading` in `lib/matcher.js`), `validate.js` by a `/^(dough|filling|syrup|sauce|frosting|for rolling|glaze)\s*:/i` match, where a crammed header line silently drops every ingredient on it from validation (this happened for real — 8 recipes including Chocolate babka, fixed in `apps/kitchen/migrations/002_fix_crammed_ingredient_headers.sql`).

`validateRecipe()` and the ingredient matcher (`lib/matcher.js`) have a documented false-positive history (see `MIGRATION-PLAN.md` §3 and `tests/validate.test.js` / `tests/matcher.test.js`). Changing either without running the existing test suite is how old bugs come back. The matcher compares whole words since Dec 24 2026 (buttermilk is not butter, fish sauce is not soy sauce); its word tables are in `kitchen/matcher.py`, and `pytests/corpus.json` holds the JavaScript copy to the same answers.

## Cooking preferences (used by `/api/generate/*` prompts)

- Chicken and salmon forward; bold, saucy flavors.
- Asian and Mexican/Southwestern regularly; expanding into Mediterranean and Italian.
- Greek yogurt for sour cream, whole wheat pasta, cauliflower rice, less oil and butter.
- Never default to steaming vegetables — roast, sauté, grill, or air fry instead.

## AI providers for "Make Something"

**Everything below used to describe an Express app that no longer exists.** The
prompts, the fallback and the propose-then-apply rules all survived the
migration; the files they lived in did not. `server/providers.js`,
`server/rate-limit.js`, `server/routes/*.js` and `client/src/*` are gone — the
paths here are the ones that exist now.

The provider ladder is **shared**, not kitchen's: `core/llm.py` holds
`FREE_PROVIDERS`, the request helpers and the failover, because dining, city
and career draw on the same free tiers and three separate limiters meant three
apps each believing they had the whole quota. `apps/kitchen/kitchen/providers.py`
is a thin adapter over it. Prompts live in `apps/kitchen/kitchen/prompts.py`
and the routes in `apps/kitchen/kitchen/routers/generate.py`,
`.../routers/ai.py` and `.../routers/recipes.py`.

Nine free providers now rather than four — `core/llm.py`'s `FREE_PROVIDERS` is
the list, and `bash scripts/check-llm-keys.sh` is the way to find out which of
them your keys actually reach, which is not the same question. **Claude**
(`claude-sonnet-5-5`) is still opt-in and still the one that spends money:
`core/budget.py` gives it a tighter hourly limit than the free ones, and it is
never reached by the free fallback. Sonnet 5.5 always thinks, and at its
default effort (`high`) that thinking came out of the 2,500-token answer and
cut the recipe JSON off, so each route sends an effort (`medium` for ideas,
`low` for components and improve: `CLAUDE_EFFORT`, `IMPROVE_EFFORT`) and
`core.llm.call_model` adds `CLAUDE_THINKING_ROOM` on top of the answer budget
(AI model review, Nov 19 2026).

The UI offers a binary choice — **Free** or **Claude** — never a specific free
provider by name. The client sends `provider: "free" | "claude"`; for `"free"`
the server decides which one actually answers and returns it, so the card can
say who did.

**Free-provider fallback.** `call_free_provider` in `core/llm.py` tries the
free providers in a random order and falls back on *any* failure — rate
limited, down, a retired model — so one provider having a bad day does not mean
"Make Something" is down. It only raises when every one has failed, carrying
each reason. Two things it also does now, both learned the hard way: it gives
up after `FAILOVER_DEADLINE` rather than working through nine providers while
Cloudflare has already abandoned the request at 100 seconds, and it widens the
token budget for families that think out loud, because a reasoning trace
mentioning "[red door]" used to be parsed as the answer.

**Cross-check picking.** `next_unused_provider` picks whichever free provider
has not yet weighed in on a specific suggestion or recipe, preferring a
genuinely different model over merely "not yet tried" — Groq and Cerebras serve
the same underlying model, so a Groq→Cerebras check is not a second opinion.
`is_independent_check` answers that question directly. Model families are read
from the configured model id rather than a hand-kept table, so repointing a
provider in `.env` repoints its family too.

`web/src/sections/kitchen/providers.js` is a client-side mirror of the provider
list and labels so the UI can name which provider *will* check something before
the call happens. It has drifted twice and `providers.test.js` now derives the
expected values from `core/llm.py` and fails on any difference. It keeps no
families: since Nov 19 it asks `GET /api/kitchen/generate/providers`, which
sends each rung's family as read from the id it runs (a copied table had NVIDIA
as GLM while it ran Mistral Large 4).

**Model IDs go stale — that is expected, not a code bug.** Providers retire
them on their own schedule. `bash scripts/check-llm-keys.sh` tells a 401 (a
key) from a 404 or 410 (a retired model), and names the `*_MODEL` variable to
set; `bash scripts/pick-model.sh <provider>` asks that provider which of its
models your key can actually reach and can hold a JSON array. Both ask the
provider rather than a catalog, which is the only method that has ever given
a right answer here.

**Search criteria.** `ideas_prompt()`/`components_prompt()` accept `focus`
(free text) and `shoppingMode` (`"open"` | `"strict"`). `MakeSomethingTab.jsx`
exposes them as two purpose-scoped blocks: "Search criteria" feeds *Suggest new
meals*, and "Items to use up" — a pantry group built from what is actually on
hand — feeds *Use up single items*, joining the picks into `focus` and never
sending `shoppingMode`, since components are inherently about using what you
have.

**Cross-check is opt-in.** Generating suggestions calls one provider. Each
card has its own "Validate" button that asks the *next* provider on demand,
and verdicts accumulate rather than replacing each other, so a suggestion can
be checked by more than one before you decide to save it. Claude-generated
suggestions cannot be validated this way, enforced server-side.

**Validation and audits propose fixes, never apply them.** A flagged critique
comes back with the full corrected text, not a diff. Nothing writes it
anywhere: a "Validate" fix updates the in-memory suggestion, an "Audit" fix
rides along for review, and it only reaches the database through the ordinary
`PUT /api/kitchen/recipes/{id}` — the same path as any manual edit.

**"Suggest an improvement" is the same flow, cook-initiated.** It takes free
text ("more garlic, longer marinade") and asks for a rewrite around it — "make
this change" rather than "find what is wrong". Applying one appends
`{date}: {request}` to `swaps`, so "what changed between those two cooks" has
an answer later. No rating goes in the note (Nov 15 2026): `swaps` is shared and
goes to Notion, while ratings are each person's own, so it used to write
whoever pressed Apply's stars into both. Audit fixes skip the note, because the audit's own
note is already permanent history in `recipe_audits`.

**Auditing saved recipes.** `POST /api/kitchen/recipes/{id}/audit` runs the
critique for one recipe and appends a row to `recipe_audits` — full history,
not a latest-result snapshot. Each call asks exactly one provider, by default
whichever has not audited this recipe yet, so repeated clicks build a
multi-provider picture. The batch script that used to sweep the whole box
(`scripts/audit-recipes.js`) went with the Express app and has no replacement.
All of this sits on top of `lib/validate.js`'s deterministic checks, which run
on every save and are not stored, and is distinct from the "Audit all" button,
which only surfaces those local checks and makes no API calls.

## Equipment on hand

Outdoor grill, full-size oven, stovetop, air fryer, sous vide, Instant Pot, slow cooker, stand mixer, cast iron.

## Access control

One gate for the whole merged app, in `core/access.py` and the middleware in
`server/main.py` — not kitchen's own any more. A request is allowed if it comes
from a trusted CIDR (LAN/Tailscale) **or** carries a verified Cloudflare Access
JWT for an allowed email, never Access alone, since LAN traffic carries no
Access header. `/healthz` and `/whoami` are exempt by design; `/whoami` exists
specifically to make a 403 debuggable.

## Backups

Nightly snapshots go through SQLite's online backup API (`core/backup.py`),
never a raw file copy — the live file is WAL-mode and a plain copy mid-write can
silently miss recent rows. Each snapshot is integrity-checked before it is kept,
and the name is held for the whole write, because three separate doors can start
one.

## The JavaScript that is still live

`lib/` is not leftovers. `validate.js`, `matcher.js` and `format.js` are
imported by the *frontend* through vite's `@kitchen-lib` alias, and the
Dockerfile copies the directory into the image. `apps/kitchen/tests/` holds 36
vitest cases covering them, and `apps/kitchen/pytests/test_parity.py` checks the
Python ports agree with the JavaScript originals rather than merely with
themselves.

`client/` is dead: build output and `node_modules` from the deleted standalone
app, untracked and shipped nowhere.
