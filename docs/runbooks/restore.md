# Backups and restore

How the app's data is protected, how to get it back, and how we know the copy
works. Code: `core/backup.py` (each section's nightly snapshot),
`core/offsite.py` (the R2 copy and the local check), `core/restore_drill.py`
(the Sunday drill), `core/healthchecks.py` (pings), `core/backup_jobs.py`
(schedules).

## Where the copies are

| Copy | What | Kept | Survives |
|---|---|---|---|
| `/data/backups` (`core/backup.py`) | Each section's SQLite snapshot, plus the city digests tarball. Checked when written. | 14 per target | a bad edit, a corrupt live file |
| Unraid Appdata Backup plugin (05:00) | A tarball of `/mnt/user/appdata/super-app/data` to `/mnt/user/backup/` | 7 days | a deleted appdata folder |
| **Cloudflare R2** (`offsite_backup`, 04:52) | The newest backup **that opens** of each target, plus the host `.env`, every file encrypted | 30 daily sets, 12 monthly | **losing the server**: fire, theft, ransomware, two disks under single parity |

The first two are on the same array as the data. Only R2 is off-site, and only
R2 holds the `.env`. That matters because the `.env` holds `MONEY_TOKEN_KEY`:
without it the bank tokens in `money.db` can't be decrypted, and you would
connect every bank again in Money, Settings. Each carries on its
history; if Money asks which bank it is, choose the old one ("Carry on this one"), or its purchases count
twice. The old connections can then only be ended at my.plaid.com, and bill until they are.

### What the targets are

| Target (file prefix) | Live file | Env var |
|---|---|---|
| `tracker` | `/data/dining/tracker.db` | `DINING_DB_PATH` |
| `recipes` | `/data/kitchen/recipes.db` | `KITCHEN_DB_PATH` |
| `career` | `/data/career/career.db` | `CAREER_DB_PATH` |
| `trip` | `/data/trip/trip.db` | `TRIP_DB_PATH` |
| `money` | `/data/money/money.db` | `MONEY_DB_PATH` |
| `push` | `/data/push.db` | `PUSH_DB_PATH` |
| `saved-events` | `/data/city/saved_events.db` | `SAVED_DB` |
| `capture`, `mirror`, `notion-base`, `prefs`, `review`, `schedules`, `sync-notes`, `today` | `/data/<name>.db` | beside `SCHEDULES_DB_PATH` |
| `source-health` | `/data/city/source_health.db` | `HEALTH_DB`, else beside `DIGEST_DIR` |
| `digests` (`.tar.gz`) | `/data/city/digests/` | `DIGEST_DIR` |
| `host.env.enc` (R2 only) | `/mnt/user/appdata/super-app/.env` on the host | |

**In no backup on purpose** (`EXCUSED` in `core/shared_stores.py`, which a test
holds complete): `meaning.db` and
`cache/search.db` (built again), and `timers.db` (over within hours). Only the
plugin's 7-day tarball has them, and it is on-box.

**`mirror` is a chosen copy** (`core/records.py`): the app's speed on your devices,
how often each section is opened, your "that felt slow" notes, and every model
call's cost. The words of prompts and replies are blank in it, and the Gmail link
and its messages are left out, because an email's text is deleted here after a few
days and a backup would keep it for months.

**The Google connections are in no backup either**: `data/token.json` (your
Calendar) and the Gmail link in `mirror.db`. After losing the server you connect
them again. Your partner's Calendar is in `tracker.db` and comes back with it.

## The nightly and weekly jobs

| Time | Job | What it proves | Healthchecks slug |
|---|---|---|---|
| 02:55 | `shared_backup`: the stores no section owns, `notion-base` among them | As below. Before Recipe Box and Date Night, so what it says they agreed with Notion is never ahead of their own copies | |
| 03:00 to 04:45 | each section's `*_backup` | The snapshot was written and passed `integrity_check` | |
| 03:30 | `city_source_probe` | The NYC sources answered | `nyc-source-probe` |
| 04:50 | `backup_check` | Every target's newest backup is under `BACKUP_MAX_AGE_HOURS` (26) old, opens, and has not lost the rows older ones have | `backup` |
| 04:52 | `offsite_backup` | The set reached R2. It counts as complete only when every target passed the check above. Shows "not configured" until the keys are set | `offsite-backup` |
| Sun 07:30 | `restore_drill` | The newest set restores: from R2 if configured, otherwise local. It downloads, checks each file's SHA-256 against the manifest, decrypts, runs `integrity_check`, then compares row counts per table with live, and names live data the set lacks | `restore-drill` |

Every run is recorded in the job history (`/schedules`). A failure pushes once
through the usual notify path. A Healthchecks check whose ping doesn't arrive
alerts from outside the server, which covers the cases the app can't report
itself: the container is down, it hangs, or the scheduler dies.

Everything has to finish before 05:00, when the plugin starts and stops the
container for a few seconds. A backup or bank sync that was due while the app
was down, or was cut short, runs a few minutes after the next start. A retired target makes `backup_check` fail every night until
you list it in `BACKUP_CHECK_IGNORE=name1,name2`. After rolling back to a
version from before 2026-12-23, add
`capture,mirror,notion-base,prefs,review,schedules,sync-notes,today` there; to a
version from before 2026-12-28, `mirror` alone. Take them out again when you roll
forward.

## One-time setup (you)

1. **R2 keys**: in the Cloudflare dashboard, under R2, make a bucket and an API
   token for it (Object Read & Write). That gives you `R2_ACCESS_KEY_ID`,
   `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT` (`https://<ACCOUNT_ID>.r2.cloudflarestorage.com`,
   with no bucket in it) and `R2_BUCKET`. A bucket lock rule (for example 30
   days) is a good idea. Any prune it refuses shows in the job message and
   doesn't fail the job.
2. **The encryption key.** Make one, save it in **Apple Passwords first**, then
   put the same value in `.env`:

   ```bash
   openssl rand -base64 32
   ```

   In Apple Passwords, make a new entry named `super-app BACKUP_ENCRYPTION_KEY`
   and paste the key as the password. **Without this key, nothing in the
   bucket can be read, and the server's copy of it is in the `.env` you'd be
   trying to restore.** Then add it to `.env`:

   ```bash
   ssh -t root@<server> 'cd /mnt/user/appdata/super-app && read -rs -p "Paste BACKUP_ENCRYPTION_KEY: " v && echo && printf "BACKUP_ENCRYPTION_KEY=%s\n" "$v" >> .env && echo saved'
   ```
3. **Healthchecks** (healthchecks.io, free): create four checks with these slugs, all
   in time zone America/New_York:

   | Slug | Schedule | Grace |
   |---|---|---|
   | `backup` | `50 4 * * *` | 1 hour |
   | `offsite-backup` | `52 4 * * *` | 1 hour |
   | `restore-drill` | `30 7 * * 0` | 6 hours |
   | `nyc-source-probe` | `30 3 * * *` | 2 hours |

   Then set `HEALTHCHECKS_PING_BASE=https://hc-ping.com/<ping-key>`.
4. **Recreate the container**, not restart. Compose now mounts `./.env`
   read-only at `/run/host.env` and adds the `/run/super-app` tmpfs. The entrypoint
   copies the file there for the app user (uid 99 can't read the root-owned
   0600 original). It is never written under `/data`.

   ```bash
   ssh root@<server> 'cd /mnt/user/appdata/super-app && git pull && GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build --force-recreate'
   ```
5. **Check it.** The first command should report `"configured": true` and
   `"host_env_readable": true`. The second command uploads now:

   ```bash
   ssh root@<server> 'docker exec -u 99:100 super-app python -m core.offsite status'
   ssh root@<server> 'docker exec -u 99:100 super-app python -m core.offsite upload'
   bash scripts/restore-drill.sh --source r2
   ```
6. **Prove the Apple Passwords copy works** by decrypting a file on the Mac with
   it (see "From R2, on a Mac" below). Do this once now, not on the day you
   need it.

The copy of `.env` in the container is as fresh as the container. After editing
`.env`, recreate the container (which you do anyway for the change to take
effect). The next nightly run then uploads the new one.

## Restoring one section (the server is fine)

Example: career.db is corrupt, or a bad edit has to be undone.

1. Pick the backup: `ls -lt /mnt/user/appdata/super-app/data/backups/career-*`
   (or the newest from R2, below).
2. Put it in place. Change the two names at the front: `B`, the backup's path
   under `data/backups/`, and `L`, the live file under `data/` (table above):

   ```bash
   ssh root@<server> 'cd /mnt/user/appdata/super-app && B=career-YYYYMMDD-HHMMSS.db L=career/career.db && cp "data/backups/$B" "data/$L.restoring" && chown 99:100 "data/$L.restoring" && docker compose stop super-app && A="data/before-restore/$(date +%Y%m%d-%H%M%S)" && mkdir -p "$A" && for f in "data/$L" "data/$L-wal" "data/$L-shm"; do [ ! -e "$f" ] || mv "$f" "$A/"; done && mv "data/$L.restoring" "data/$L"; docker compose start super-app'
   ```

   A wrong backup name stops it before the app does. The old file goes to
   `data/before-restore/` **with** its `-wal` and `-shm`, which hold its newest
   edits: keep the three together. Delete that folder once you're happy.
3. Check `/healthz` and the section.

**`recipes` and `tracker` also sync both ways with Notion**, within five
minutes of the start (the restaurant list within the hour). So:

- **Restore `notion-base` with them**, the one from the same night (02:55): run
  the command for it first, with `B=notion-base-….db L=notion-base.db`. It
  says what the app and Notion last agreed on. With a newer one, the older
  values in the restored file look like your edits and are sent to Notion.
- Then what changed in Notion since that night comes into the app, and so do
  recipes, restaurants, planned nights, meals and pantry items added since.
- What Notion doesn't hold stays as it was that night: cook logs, scan history,
  and whether a night was a surprise. A night that comes back is hidden from
  your partner until you say otherwise.
- **No base from that night?** Then expect more to check. A field that differs
  may go to Notion with its older value. What the file lacks comes back when it
  is a recipe or a restaurant, or three or more meals, pantry items or nights
  that are over half of them. Fewer than that read as deleted in the app, and
  their pages go to Notion's trash for 30 days: look there. Needs you says what
  was put back.

**After restoring an older copy on purpose**, `backup_check` may say the
database lost rows, since newer copies have more. If it's what you meant:
`docker exec -u 99:100 super-app python -m core.offsite accept career`

### When `backup_check` says "lost rows"

The newest copy has under half the rows of an older one, or the database was
made anew. A file that goes missing is made again, empty, at the next start,
and an empty database opens and verifies like any other. Until it's settled no
older copy is deleted, here or in R2, and each night's R2 set is marked
incomplete, so a restore uses the last good one. The message names the copy
that has the rows: restore it with the command above. If you removed the rows
yourself, run the `accept` command instead.

What the app clears itself doesn't count: an earlier week's shopping list, trip
calendar events, the last events search, notes about a sync, and captures you
didn't keep (`CLEARED` in `core/backup_loss.py`).

## Undoing a deploy

Before each deploy, keep the image that is running:

```bash
ssh root@<server> 'cd /mnt/user/appdata/super-app && docker tag super-app:latest super-app:previous && git pull && GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build && bash scripts/verify-deploy.sh'
```

To go back to it, in seconds and with nothing to build:

```bash
ssh root@<server> 'cd /mnt/user/appdata/super-app && docker tag super-app:previous super-app:latest && docker compose up -d --no-build super-app'
```

That undoes the code, not what a migration did to the data. The app copies a
database just before it migrates it, to `data/backups/before-update/`, and keeps
the last three of each: `career.044_name.db` is career.db as it was before
`044_name.sql`. If the older version can't read the newer database, restore
that copy with the command above (`B=before-update/career.044_name.db`). It
costs the edits made since the deploy.

## Restoring everything (the server is gone)

You need the key from Apple Passwords. The set holds every database in the
table above and the `.env`. It doesn't hold the two Google connections, which
you make again in the last step.

### From R2, on a Mac

First the set's names, then the newest one. Each command asks for what it needs
and shows nothing you paste. From the Cloudflare dashboard, under R2, make a
new API token (Object Read) for the bucket if the old keys went with the
server.

```bash
cd <your-checkout> && uv venv -p 3.15 /tmp/restore-venv && uv pip install -p /tmp/restore-venv/bin/python cryptography httpx
```

```bash
cd <your-checkout> && printf 'R2 access key ID: ' && read -rs R2_ACCESS_KEY_ID && printf '\nR2 secret access key: ' && read -rs R2_SECRET_ACCESS_KEY && echo && export R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY R2_ENDPOINT=https://<ACCOUNT_ID>.r2.cloudflarestorage.com R2_BUCKET=<bucket> && /tmp/restore-venv/bin/python -m core.offsite list && /tmp/restore-venv/bin/python -m core.offsite download ~/restore
```

`download` asks for `BACKUP_ENCRYPTION_KEY`, checks each object against
`manifest.json`, decrypts it, and writes it to `~/restore`, with `.env` at mode
0600. A wrong key fails every file with "wrong key, or the file is damaged".
Pass a folder from `list` (`super-app/daily/2026-11-14/`) before `~/restore` to
pick an older set; `list monthly` shows the monthly ones.

Without the API, download the objects from the dashboard and decrypt each one:
`/tmp/restore-venv/bin/python -m core.offsite decrypt money-....db.enc money-....db`.

### Onto a new host

**Put the files in before the first start.** An app that starts without them
makes empty databases, and those start syncing with Notion.

1. Clone the repo into `/mnt/user/appdata/super-app`, and copy the Mac's
   `~/restore` to `/mnt/user/appdata/super-app/restore`.
2. From the app's folder, put everything in place. This fills `data/backups`
   too, so the drill in step 4 has something to compare with:

   ```bash
   cd /mnt/user/appdata/super-app && bash scripts/place-restore.sh restore
   ```
3. `docker compose up -d --build`, then check `/healthz`.
4. Compare the live files with the backups:

   ```bash
   docker exec -u 99:100 super-app python -m core.restore_drill --source local
   ```
5. Make again what no backup holds:
   - **Google Calendar**: Date Night, **Connect Google**.
   - **Gmail**, if you used it: the Display menu, **Connect Gmail**
     ([gmail.md](gmail.md)).
6. Delete `restore/` on the server and `~/restore` on the Mac: both hold the
   `.env` and every database, unencrypted.

Push subscriptions come back with `push.db`. If push.db is lost, each phone
re-subscribes the next time it opens the app.

## The drill by hand

```bash
bash scripts/restore-drill.sh              # R2 when configured, else local
bash scripts/restore-drill.sh --json       # every table's backup and live counts
```

Each target gets one line: `ok` or `FAIL`, its tables and rows, and the live
rows. Then a `PROBLEM:` line for anything that fails the drill:

- a file that doesn't open or fails `integrity_check`
- a file whose checksum or key is wrong
- a table with under half the rows on one side, backup or live, of what the
  other has (when that is 20 or more)
- live data with rows that the set doesn't hold (`BACKUP_CHECK_IGNORE` applies)
- with `--source local`, a database that lost rows (above)
- an R2 set older than 36 hours
- a set with no `.env`

Small differences are only last night's edits. A table "in live, not in the
backup" usually means a migration ran since. The last report is kept at
`/data/restore-drill.json`.
