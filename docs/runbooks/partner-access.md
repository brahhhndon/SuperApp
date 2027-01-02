# Letting the partner in

The app was one person's. On 2026-11-11 the owner asked to let his partner sign in
to Today, Date Night, Recipe Box, NYC Today, Trip and Money, and not Career. She
signs in with Google through Cloudflare Access, as he does. This is built in four
slices; this page says what each one does and what you must do and not do.

## What is built, slice by slice

| Slice | What | State |
|---|---|---|
| 1. Identity and policy | Who is asking is decided once per request (`owner` or `partner`); a partner is held to a default-deny allow-list (`core/access.py` `PARTNER_RULES`); `/api/me`; her own profile for accents, saved searches and sent layouts (`core/prefs.py`). | built |
| 2. Money | **Built (PR 2).** She sees **all** Money accounts, balances, spending and activity, including every account and connection he added; she can connect her own (owned by `partner`) and disconnect or relink only a connection she made. A private purchase is "A private purchase" and its amount to her. Private, Renamed, Merged, Always-private, Your changes, Heads-up, Face ID, the subscription audit, the Coinbase key and the export are closed to her; so are the owner switch, his cushion and payday, and his goals and Money trips. Since 2026-11-14 she has her own goals, Money trips, cushion and payday, and Ask Money about her own accounts. See "Money for her" below. | built |
| 3. Today and Date Night's nights | **Built (PR 3).** Surprise nights are "Busy" to her and cannot be overwritten, changed or removed by her; Today, the day, the brief, search and Needs-you without Career, his private notes or his Money signals; push per person. See "Today and Date Night for her" below. | built |
| 4. Web | **Built (PR 4).** The sections she can't open leave the dock, sidebar, palette, search and routes (a typed `/career` says "Career isn’t available" and loads nothing); a surprise night draws as "Busy"; Money's labels read from her side; Money Settings hides what is his; **every browser-storage key is namespaced by person**. See "The web for her" below. | built |

**All four slices are built; nothing is turned on until you do the steps below.** With
`CF_ACCESS_PARTNER_EMAILS` blank, nothing changes for anyone.

## What you do (Cloudflare and `.env`)

1. **Zero Trust → Access → Applications → the app's application → Policies.** Add
   her Google address to the Allow policy (the application's identity provider is
   already Google). That lets her through the tunnel and issues her a signed token.
   It grants her nothing in the app by itself.
2. **`.env`:** `CF_ACCESS_PARTNER_EMAILS=her-address@gmail.com`. Never also in
   `CF_ACCESS_ALLOWED_EMAILS`: the app refuses to start if one address is on both.
   Then `docker compose up -d` (not `restart`).
3. **`ACCESS_SHADOW_MODE=false`** first, and it is not optional: **the app refuses to
   start** while `CF_ACCESS_PARTNER_EMAILS` is set and shadow mode is on. Shadow mode
   admits a request with no token (a phone on the home Wi-Fi reaching the published
   port) or with a token that fails to verify (a JWKS fetch error, a rotated AUD) as
   you, so her limits would hold only while her token verified (security review F2).
   Set it to false after `GET /api/access-shadow` has reported `would_refuse: 0`. A
   gate built with her address configured enforces even so, as a second lock.
4. **`TRUSTED_NETWORKS` lists your own tailnet devices only**, each as a /32 (for example
   `100.64.0.10/32,100.64.0.11/32`; `tailscale status` shows them), never a LAN range and
   never a 172.x one. A device that is wiped or reinstalled gets a new address: update the
   list then. One that is not listed signs in through the tunnel hostname.
5. **Never put her devices on the tailnet.** A tailnet request carries no identity and
   is yours, everywhere. She reaches the app through the tunnel hostname only.
6. **`ACCESS_OWNER_NAME`** (optional): what her screen calls you; blank is "Owner".
7. **Check as her**, on her phone through the tunnel hostname: `GET /whoami` should
   say `access-jwt-partner` with her address, and `GET /api/me` `person: partner`; then
   open the app: no Career in the dock, "Mine" for her accounts, Money Settings without
   Private or Renamed, a Busy night if you have a surprise planned. Check that you, on
   your own phone, still see everything you did, with your arrangement as you left it.

## How the gate decides

- `owner`: a trusted network (a tailnet device you listed), loopback inside the container, no
  configuration at all, or a verified token naming an address in
  `CF_ACCESS_ALLOWED_EMAILS`. Unchanged from before.
- `partner`: **only** a verified Cloudflare Access token naming an address in
  `CF_ACCESS_PARTNER_EMAILS`. The plain email header is never read; nothing about
  her request can make her the owner; an unverifiable token is nobody.
- An address on both lists is refused at the door (`email-ambiguous`) and stops the
  app starting.
- A partner is refused (403, `person-not-allowed`) at every route not named in
  `PARTNER_RULES`, in shadow mode too. A route added later is refused to her until
  someone adds it. `server/tests/test_partner_access.py` pins the exact list she may
  call (`PARTNER_OPEN`); a new route under Recipe Box, NYC Today, Trip or the
  timers fails that test until it is decided.
- Paths with `..`, `//`, backslashes or unusual characters are refused to her before
  the rules are read. The path judged is the one the router matches on
  (`scope["path"]`), never the URL object's `.path`: that one cuts a path at an encoded
  `?` or `#`, and the gate once judged an open route while the router ran a denied
  handler (security review F1; `TestF1TheSweepOverEncodedCharacters` tries every
  refused route with `%3F` and `%23` in each parameter).
- `/healthz` is exempt from the gate so a probe can reach it, so it gives its counts
  (roles, restaurants, transactions) only to a caller inside the host or on a trusted
  network (the container's own check, the deploy check); anyone else gets `{"ok": true}`.

## Money for her

**The gate** (`core/access.py`) lists the Money routes she may call, one by one, and a deny list that wins
over it: `audit`, `changes`, `coinbase`, `face-id`, `heads-up`, `labels`, `name-rules`,
`private-shops`, `shop-merges`, `shop-names`, the export, and one purchase's `name`, `private`,
`shop-private` and `unlocked`. A Money route added later is refused to her until it is named
(`server/tests/test_partner_access.py` fails on it).

**Her own, since 2026-11-14.** These were closed to her at first, and the gate now lists them:

- **Goals and Money trips:** she makes, changes and removes her own. Each person's list is their own, so none of
  these routes reaches one of his (`goals.mine`, `insights.visible`).
- **Safe to spend's cushion and payday:** `PATCH /settings` takes those two from her and writes her own
  (`db.PARTNER_OWN`). A body naming any other setting is refused and changes nothing.
- **Ask Money:** answered from her own accounts, never a private purchase or one of his, and joint accounts only if
  he lets it in Settings (`agent.py`).

**The routes** (`apps/money/routes.py`, `privacy.py`, `tags.py`, `views.py`) hold what a path rule cannot see:

- A private purchase is `privacy.FALLBACK` and its amount to her, with its date and account; its shop,
  label, note, tags, place, name, `private_until`, `private_source` and **category** are gone (a row carries
  `category_hidden` so her screen reads "Private", not "Not sorted"), and her search never reads the label or
  finds it by its category's name (a guess would confirm it). Its **amount stays in every total, chart and
  balance**, exactly as for him; only the lists differ: a category filter, a category's purchases and its
  shops leave private purchases out for her (so they are shorter than the category's total, and the screen
  says "Private purchases count in the total but are not listed." when the server omitted any), and a
  category's "N private" count and a private rule's category are hidden.
- No edit of hers reaches a private purchase (category, note, tags, split, repeats, a rule from it, a
  selection that includes it). A selection of hers silently leaves private ones out; `private` and `rename`
  are refused in a batch; she can undo only the kinds of change she can make.
- A tag only private purchases carry is not in her list and not in Activity's tag totals, and is a 404 to her. One on
  ordinary purchases too is hers to rename or remove on those, answered as if it were on no other; the private ones keep
  it (`tags._rename_hers`, 2026-12-24: the refusal said which tags they had). A private rule's label and count are closed to her, **whatever the
  `face_id` setting says** (Face ID is a lock on his phone, never an identity check).
- An account: she changes **Paid from** only (not owner, hidden, role). When its balance was read and its bank last
  synced come to her only for accounts read through her own sign-ins (`freshness.dated`); its balance always does.
- Connections: `logins.owner` (migration 030) says who linked a bank. A bank she links is `partner`'s, so
  its accounts are hers (`store.upsert_accounts`); she may disconnect or relink only hers, never replace
  his by linking the same sign-in. `POST /sync` is open to her only as a pull to refresh (below).

**Pull to refresh** (she can, with no refusal): Money sends `POST /api/money/sync`, Trip `POST /api/trip/sync`,
NYC Today a search with `refresh`, Recipe Box only reads. Those are open to her and nothing beyond them (not a
sync's schedule, not one bank's sync, not Connect for his connections). A pull of hers runs **as the app**
(`access.as_the_app`), never changes whose anything is, and within a minute of another pull (his too:
`core/cooldown.py`) does no new work and answers as a sync that found nothing new, so her screen shows no
error. His pulls are never held.

**Schedules are his alone**: every `/api/schedules` route, on every method, and anything that sets a job's
timing or turns one on or off, is refused to her (tested route by route); her profile lives in `prefs.db`,
which the scheduler never reads, and a test shows her saves leave `schedules.db` untouched.

Today, the brief and Needs-you read Money for her too (PR 3, below).

**Responses that need viewer-relative labels in PR 4** ("My accounts" means his on her screen, "Partner's"
means hers): `/overview` accounts' `owner`, `/who-paid` and `/who-saved` owners, `/with-partner`, `/net-worth` `by_owner`, the `· Jordan's` suffix on Activity's account line
(`views.owner_words`), `/status` `partner_name`, and Settings › Accounts' owner switch.

## Today and Date Night for her

**The gate** opens, route by route: `/api/home`, `/api/day/{date}`, `/api/week-strip`, `/api/brief`, `/api/attention`, `POST /api/search`,
`/api/events` (the server's time; his sent pages never reach her), her own push routes, Today's own `/api/today/*` (her triage, feedback log, mode chip
and evening wrap-up, kept per person in `today.db`; a surprise makes no card), and for Date Night the planned nights (read, plan, change, remove:
see below), the first screen, the calendar's months and blocks, a night's detail, the alarms, drop checks,
discoveries, scans and launch pad (reads), and the star on a restaurant. **Closed to her:** making a calendar
hold, or taking one off a night that stays (**his** Google Calendar), a restaurant's creation, removal and import, Measure all, Check our nights (the owner, 2027-01-02: "only for me"), scans and
live checks, a discovery's decision, calendar blocks, `calendar/available` and `calendar/sync`, settings, backups,
Google's own, prime-speed, sending a page to another screen (`/api/handoff`), the weekly review,
capture, schedules and every job's timing, MCP, widgets. Pull-to-refresh is a set of reads (Today: `/api/home`; Date
Night: months, plans, the open night, alarms), all open to her, so a pull never ends in a refusal. Date Night's "Sync
calendar" button pulls **his** Google Calendar and stays his.

**A table she booked** (the owner, Dec 28, 2026): she records one already made, with We have a table, or Got it? and
Change time (`POST /planned-nights/{id}/confirm`, the one route opened for it). It books nothing. If that night already
has an event on **his** calendar, her time moves its start and end, and her Undo moves it back; the app writes it
(`access.as_the_app()`), only to that night's own event, and never makes one. If Google can't be reached she reads only
that the event didn't move. A surprise is refused like any other change to it. Removing a night removes its event too,
whoever does it: the app takes it off. A night she plans over a surprise that was called off starts with no event; one
still on his calendar is left there.

**A surprise night** (`apps/dining/app/viewer.py`): to her it is `Busy`, `locked: true`, with no restaurant, name, notes,
time or calendar event, on every route that can carry a night (`/planned-nights`, one night, the first screen, the
calendar's months, a night's detail, `/api/day`, `/api/week-strip`, `/api/home`, `/api/brief`). She cannot plan onto its evening (**409**
"That evening is already taken.", naming nothing, and it changes nothing), change it or remove it (**403**), start a
surprise or make one (**403**: a surprise is planned from his side), or remove a calendar hold by itself (**403**). The owner's
own POST on a date still replaces the plan there, as it always did (the 409 is the partner's: it was not made his, since
the screen replaces a plan on purpose). Scans of a surprise's evening are left out of her scans list, the summaries and
the night's detail, because a check of one restaurant on that evening says which it is. A surprise that was moved,
deleted or turned back into an ordinary night after being canceled leaves a row in `ended_surprises`, and the scans made
up to then stay hidden (`viewer.hidden_scans`); a check made later is anyone's. A charge that lands after a surprise
is called off is still private, for as long as one from a surprise that is on (`server/nights.py`). A calendar block has no title
and no calendar names for her (a day on **his** calendar): she sees that the day is taken.

**The star** is shared (CLAUDE.md): she may star a restaurant and change nothing else on it; **Closed** and everything the
app measures stay his (`PATCH` with any other field is a 403).

**Today without Career or his notes:** her Home has no Career tile and does not read Career; its weekly-review nudge is
his; Needs-you for her is the trip's deadlines and a table's release only (`attention.PARTNER_SOURCES`, a list a new source
is not on until someone adds it), with a list and a 30-second cache of her own; search covers her sections only, without
Career, **by words** (the meaning index is built from everyone's saved events, and Career's words must never reach it);
NYC Today's saved events are per verified email and Today, the day and search now read each person's own (his are
everyone's but the partner's, as with one user; hers are hers). The owner's `/now` note, voice notes and captures,
the weekly review, schedules and the AI log have no route open to her.

**Push is per person** (`core/push.py`): each subscription has a `person` (`owner` or `partner`; every phone kept before
is the owner's). The owner's phones are sent everything, as before. Hers get `PARTNER_KINDS` only (a cook timer, the trip,
a table's release), never the morning brief or a Needs-you group, **never a message with no kind** (a failing job, a test:
his alone), and never the icon's count of his Needs-you items. She reads and changes only her own phones' preferences,
removes only her own, cannot take over an address that is his, and her alert screen is her phones without the owner's
contact. A cook timer (`kind: timer`) reaches both phones, since the kitchen is shared.

**Who did it** (`core/attribution.py`): `current_person()` answers `partner` or `me` from `core.access`. A write-back that
runs on a thread of its own must read the person before the thread starts and wrap its body in
`attribution.as_person(person)`: the contextvar is copied into FastAPI's thread pool for a route, not into a thread a route
starts. For her that matters in the Notion write-backs after a planned night (`planned_nights_sync.after_change`) and a
star (`notion_sync.after_change`).

## Her profile: what follows her and what stays on a device

Today's model, mirrored for her: **a profile on the server follows her across her
devices; browser storage stays on one device**, and she can "Send to my other
devices" to copy a device's arrangement to the others.

- **Server (follows her):** section colors (accents), saved searches, and layouts
  sent to her other devices. Kept in `prefs.db`, one row per person and key
  (`me` or `partner`). What she saves is hers and never touches his; she cannot read
  his. Existing rows became `me`, value for value, when the table was migrated.
- **Browser storage (one device):** everything in the checklist below. Today these
  keys are shared by every person who uses that browser.

## The web for her (slice 4)

**Nothing waits for the server to know who is looking** (`web/src/shared/viewer.js`). Many
modules read storage as they are imported, so the viewer is known the moment the module
is: the person this device last had (`super-app:person`, with the sections that person
had), or the owner when it has had none. `main.jsx` then draws **nothing until the
server's answer is in** (`GET /api/me`, which `index.html` asks for as the page loads, so
it is usually back before the scripts are), so a guess is never shown. A different person
from the one assumed reloads the page, so every module starts again under the new keys.
With no answer in time (offline) the device's last stands and a later answer settles it.
`viewer.js` imports React and nothing else (a test pins it). A top-level `await` there
would be tidier and is not used: it made the bundler pull every module that imports the
viewer out of the entry file (ten more files and a runtime file of their own in front of
the first paint), and a first version that imported `idb-keyval` there deadlocked the
start after a sign-in change in the real browser.

- **Sections:** `SECTIONS` (`shared/sections.js`) is the viewer's sections, so Career is
  absent from her dock, sidebar, palette, search, shortcuts and routes. `CLOSED_SECTIONS`
  draws "isn’t available" at the address and never fetches the section's code.
- **Her frame:** no Add (capture is his), no Schedules, no weekly review, no speed page, no
  widgets page, no Home Add. Those pages say "Not available" at their address.
- **Money's words, from her side** (`sections/money/lib.js`, one place): the server's owner
  values never change (`me` is his, `partner` hers). On her screen `partner` reads "Mine"
  and `me` reads "Robin’s" (the name is `ACCESS_OWNER_NAME`, from `/api/me`), hers first,
  in Who paid, Who saved, account labels, the Whose filter, net worth by owner, the
  partner's tile ("With Robin", what he sent her, "Your half"). `partnerName()` is the
  other person, whoever is looking.
- **Money Settings for her:** Accounts (without the owner switch, the role and Shown
  controls, the partner's name, the joint switch), Connections (hers only, with Connect;
  no Coinbase), Shop rules (without auto-accept), Categories, Targets, Tags, and Safe to spend (her own
  cushion and payday). Hidden: Your changes, Something private coming, Renamed, Merged, Private purchases,
  Always-private shops, and "Find a setting" does not offer them.
- **Date Night:** a surprise (`locked: true`, "Busy") is a date and a word: no controls, and
  its night opens as "That evening is already taken." She plans, records a table, stars and removes; no
  hold, surprise, live check, new restaurant, edit, import, Measure all, Check our nights or
  calendar editing, and no .ics download.

### Browser storage is namespaced by person (the checklist, done)

Her keys are the same keys under a `partner:` prefix, in the same storage; **his are not
renamed**, so everything he has arranged, folded or hidden is untouched. The first-paint
script in `index.html` reads the remembered person (`super-app:person`) and prefixes the
same way. A different person from the one a device last had is a **sign-in change**: the
departing person's IndexedDB copies of the server's answers (`superapp-data`,
`superapp-copies`) are deleted, and the page reloads under the new namespace. On a device
that has had nobody (his, the first time after this ships) the owner is assumed: his
answer changes nothing and is remembered; hers reloads once into her keys.

Every key in the old checklist now goes through `viewerStorage()`; the two IndexedDB keys
through `viewerKey()`. A test fails if any file reads `localStorage` or an `idb-keyval`
key any other way. `super-app:person` and `super-app:me` (the device's last answer, for
offline) are the only unprefixed keys of the viewer itself. `sessionStorage`'s
`super-app:reloaded-for-update` is a per-tab guard with no person in it, and `public/sw.js`
caches the app's own files only, never `/api/*`.

## The security review (2026-11-11) and what it changed

An independent review of the partner's access (findings F1-F12) found the gate sound and
the gaps in what open routes say. Fixed, each with a test that fails without it
(`server/tests/test_partner_security_review.py`):

- **F1** the gate and the router read an encoded `?`/`#` differently (above).
- **F2** shadow mode with her address set: refused at start; a gate built that way enforces.
- **F3** `/healthz` counts (above).
- **F5** a shop with one private purchase among ordinary ones opened as a 404 on her side
  only for such shops, which named the shop; its sheet now opens from its ordinary
  purchases (no streams, no private count in the rule's coverage). A shop kept private as
  a whole (the private list, a private rule) is still a 404 identical to an unknown shop.
- **F6** her `/settings` is `partner_name` and `split_shared`; her Safe to spend is the same
  sum with no cushion and no yearly set-aside (hiding only the figures would let her
  subtract "safe" back out), and its payday is a date and how it was found, never the
  paycheck's name or amount. (Since 2026-11-14 her `/settings` also has her own cushion and
  payday, and her Safe to spend is worked out from her own accounts with them: "Money for her" above.)
- **F7** her `/status` lists her own connections only, with no last-sync message or Plaid
  problem text.
- **F8** a restaurant's `nights` list uses `viewer.block_label`: his calendar titles are his.
- **F9, F10** a live table check on a surprise's evening no longer marks that restaurant on
  her night view, and the mirror feed she received (removed Dec 2026) carried no `Last live check`, `Link
  status` or `Flag note` for restaurants.
- **F11** his NYC Today saved events were not in her mirror feed (hers come from
  `/api/city/saved`, per person).
- **F12** her calendar sync status is `authorized`, `scheduler_running` and the last-synced
  time: no job list, next run, Google authorization text or last-run message.

F4 (a private purchase's category through `private_omitted` and category totals) was the
Money fix's: for her a private purchase is in no category's number, list, share or count.

## The second review (2026-11-11) and what it changed

A second pass (Sonnet 5.5) over the fixes found 0 blockers, 1 high, 2 medium. Fixed, each with a
test that fails without it:

- **H1** a shop with ONE private purchase among ordinary ones is an ordinary shop to her
  (`privacy.shops_named_apart`: the owner's `private_keys`, her `kept_private_keys`). Spending's
  shops, a category's shops and purchases, the tag route, the shop picker, her rules list and
  rule guard, and the batch bar's "open shop" all use it. Her tag and her rule edits never reach
  his private purchase (`private = 0`), and her rule preview does not list one. Streams go one
  by one since 2026-12-24 (`privacy.StreamsApart`): her subscription at such a shop keeps its name,
  and one with a private charge in its own figures is left out. Omitting the whole shop took her own
  subscription off her list, which said where the purchase was. Ask Money refuses her no name.
  A shop kept private as a whole (the private list, a private rule) is still unnamed and a 404.
  Tests: `apps/money/tests/test_partner_shop_oracle.py`, `test_partner_streams_and_corrections.py`.
- **M2** the month review's Date Nights line counts only ordinary purchases for her
  (`test_partner_date_nights.py`).
- Her `flag=unsorted` Activity filter leaves a private purchase out (it would say "no category").
- Her `/api/trip/trips` carries no Notion page link, no raw setup error and no settings warning
  (`apps/trip/tests/test_trip_partner_list.py`).
- Undo for a Trip stop removed or marked booked is open to her for her own change only, not his, for 10 minutes (`apps/trip/tests/test_undo.py`).
- `CF_ACCESS_PARTNER_EMAILS` set without Cloudflare Access configured (team domain, audience,
  owner emails) refuses to start: the gate would be off and every request the owner's
  (`tests/test_access_partner_config.py`).
- `scripts/verify-deploy.sh` has an Access section: ENFORCING or SHADOW, and the number of
  partner addresses (a count, never an address); it FAILS when partner addresses are set while
  shadow mode is on (`server/tests/test_verify_access_state.py`).
- The differential test has no wildcard allowances left and a strict swap test: a private
  purchase moved between categories of the same kind changes nothing she can read.

**Policy left to the owner, not changed here:** a trip has no hidden-from-her state. A Travel
Plans row, an idea too, is in her trips list, search and plan within 30 minutes. Trips are hers by
the policy; a per-trip "hide from her" checkbox would be the change if a surprise trip is ever
wanted.

## Tests

```bash
cd <repo> && .venv/bin/python -m pytest server/tests/test_partner_security_review.py server/tests/test_partner_access.py tests/test_access.py tests/test_prefs.py tests/test_push.py apps/dining/tests/test_viewer.py -q
```
