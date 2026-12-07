# Turning on the Notion mirror

The mirror (`core/mirror.py`, `core/mirror_jobs.py`) keeps a copy of every Notion database the app reads in `/data/mirror.db`: a poll every 5 minutes, a full read nightly at 3:40am, and webhook hints if you set those up later. Every device catches up from it through `/api/sync` and `/api/events`. It only reads Notion. It writes there only through `/api/mutations`, and no screen calls that yet (see "What it does not do").

It is **off unless `.env` says `MIRROR_SYNC_ENABLED=true`**. Compose's default is `false`.

## What the partner receives, and why that is safe

Her `/api/sync` and `/api/events` are decided in `core/mirror_partner.py`, and the default at every level is no (security review, 2026-11-14):

- **Sources:** Date Night's restaurants, Recipe Box's recipes, and the trip's databases. Never Career's, never your saved events, never a source with no label, and never a source added later until it is named there.
- **Properties:** only the ones listed for each source. These match what her own routes already give her, minus your star, your rating and favorite, the live check that names an evening, the link checker, Measure's dates and the audits. A property in Notion that the app never wrote (a relation to the nights, a rollup, a "Notes" column) is not sent.
- **Rows:** a private trip's databases, a hidden trip's, and a trip the Trip section doesn't know are never sent. If Planned nights is ever mirrored, a surprise goes to her as "Busy" with its date and status only, exactly as `viewer.night()` does. A night the app doesn't know is not sent at all.
- **Timing:** a row reaches her only when what she may see of it changes. A live check on the evening of a surprise touches only properties she never receives, so it doesn't re-deliver that restaurant to her, and her event stream doesn't move.
- **Her phone's copy:** each answer carries a `scope`. When her sources or the rules change (a trip made private, a deploy that changes the lists), her device drops its copy and reads again.

`server/tests/test_mirror_partner_sweep.py` checks all of this in the merged app with a real surprise night and a real private trip, and `tests/test_mirror_partner.py` checks each rule. Both run in `scripts/check-all.sh`. **Before adding a source to `core/mirror_sources.py`, or a property to a list in `core/mirror_partner.py`, re-run that review.**

## Turn it on

1. Deploy this version, and check that `bash scripts/verify-deploy.sh` prints `notion mirror  off: MIRROR_SYNC_ENABLED is not true`.
2. Switch it on in `.env` and recreate the container (`up -d`, not `restart`):

   ```bash
   cd <app-dir> && (grep -q '^MIRROR_SYNC_ENABLED=' .env && sed -i 's/^MIRROR_SYNC_ENABLED=.*/MIRROR_SYNC_ENABLED=true/' .env || echo 'MIRROR_SYNC_ENABLED=true' >> .env) && docker compose up -d && bash scripts/verify-deploy.sh
   ```

   Right after the restart, the mirror line says `warn ... nothing read yet`. The first poll runs within 5 minutes and reads every source whole.
3. Five minutes later, run the check again:

   ```bash
   cd <app-dir> && bash scripts/verify-deploy.sh
   ```

   Expect `ok  notion mirror  N sources, M rows, newest read K min ago`. N is about 14 (8 under the SuperApp page, plus the trip's 6). M is roughly 876 restaurants, plus recipes, roles and the trip's rows.
4. Check what she would receive, by name only (no values are printed):

   ```bash
   cd <app-dir> && docker exec -u 99:100 super-app python -c "from core import mirror, mirror_partner; import collections; rows = mirror.since(0, partner=True)['rows']; labels = {s['data_source']: s['label'] for s in mirror.status()}; n = collections.Counter(r['data_source'] for r in rows if not r['deleted']); props = collections.defaultdict(set); [props[r['data_source']].update(r['props'] or {}) for r in rows]; [print(labels.get(ds, ds), '|', n[ds], 'rows |', ', '.join(sorted(props[ds]))) for ds in n]"
   ```

   Every line should be `dining / Restaurants`, `kitchen / Recipes`, `trip / …`, or `trip: <a shared trip> / …`, and no line should list `Starred`, `Rating`, `Favorite`, `Last live check`, `Link status` or `Flag note`. Anything else is a finding: turn the mirror off and say so.

## What to watch

- **`/schedules`** has a "Notion mirror:" line above the jobs, with sources, rows, when it last read Notion, and how many sources can't be read. The four jobs (`mirror_poll`, `mirror_hints`, `mirror_outbox`, `mirror_sweep`) are listed under "mirror", with each one's last run.
- **`GET /api/mirror`** (yours only) shows each source's rows, last sweep and poll, and error.
- **Needs-you** shows "<source> cannot be read from Notion" for a source that fails. Usually it isn't shared with the integration, or it was renamed.
- **Logs:** `docker logs super-app 2>&1 | grep -i mirror`. A line `mirror poll: 2 of 14 sources failed: …` names which sources.
- **`verify-deploy.sh`** fails if the newest read is 20 or more minutes old while the mirror is on.
- **Notion's rate limit:** the poll goes through the same paced client as the section syncs. A first sweep of every source takes a minute or two. If section syncs start logging 429s, raise `POLL_MINUTES` in `core/mirror_jobs.py`.

## Turn it off

```bash
cd <app-dir> && sed -i 's/^MIRROR_SYNC_ENABLED=.*/MIRROR_SYNC_ENABLED=false/' .env && docker compose up -d && bash scripts/verify-deploy.sh
```

The schedule stops, and the copy in `/data/mirror.db` stays as it was. Devices keep the rows they have, and those are rows they were allowed. Nothing else depends on the mirror: each section keeps its own two-way sync with Notion (`core/two_way.py`).

## What it does not do

- **No screen reads it yet.** `mirrorRows()` in `web/src/shared/store/sync.js` has no caller, so turning it on changes nothing that anyone sees. It fills the copy on each device and keeps `/api/events` truthful.
- **`useMirrorEdit` and `undoEdit`** (`web/src/shared/store/mutations.js`) are the client side of `/api/mutations` and `/api/undo`, and they stay unwired on purpose. Every screen edits through its own section's route and two-way sync. An edit through the mirror's outbox would write the same Notion property a second way, raise a conflict on the next pass, and be the owner's alone (both routes are refused to the partner). They get a caller when a screen moves onto the mirror, together with that screen's section moving into `core/mirror_sources.py` (docs/phases/phase-2-data-and-structure.md).
- **The webhook stays off** until you set it up (`docs/runbooks/notion-webhook.md`). The 5-minute poll is enough.
