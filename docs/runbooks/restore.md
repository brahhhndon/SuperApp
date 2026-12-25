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
| `capture`, `notion-base`, `prefs`, `review`, `schedules`, `sync-notes`, `today` | `/data/<name>.db` | beside `SCHEDULES_DB_PATH` |
| `source-health` | `/data/city/source_health.db` | `HEALTH_DB`, else beside `DIGEST_DIR` |
| `digests` (`.tar.gz`) | `/data/city/digests/` | `DIGEST_DIR` |
| `host.env.enc` (R2 only) | `/mnt/user/appdata/super-app/.env` on the host | |

**In no backup on purpose** (`EXCUSED` in `core/shared_stores.py`, which a test
holds complete): `mirror.db` (a copy of Notion; it also holds the Gmail link and
the AI cost log, and whether to keep it is not decided), `meaning.db` and
`cache/search.db` (built again), and `timers.db` (over within hours). Only the
plugin's 7-day tarball has them, and it is on-box.

## The nightly and weekly jobs

| Time | Job | What it proves | Healthchecks slug |
|---|---|---|---|
| 03:00 to 04:45 | each section's `*_backup`, and `shared_backup` (03:20) for the stores no section owns | The snapshot was written and passed `integrity_check` | |
| 03:30 | `city_source_probe` | The NYC sources answered | `nyc-source-probe` |
| 04:50 | `backup_check` | Every target's newest backup is under `BACKUP_MAX_AGE_HOURS` (26) old and opens | `backup` |
| 04:52 | `offsite_backup` | The set reached R2. Shows "not configured" until the keys are set | `offsite-backup` |
| Sun 07:30 | `restore_drill` | The newest set restores: from R2 if configured, otherwise local. It downloads, checks each file's SHA-256 against the manifest, decrypts, runs `integrity_check`, then compares row counts per table with live | `restore-drill` |

Every run is recorded in the job history (`/schedules`). A failure pushes once
through the usual notify path. A Healthchecks check whose ping doesn't arrive
alerts from outside the server, which covers the cases the app can't report
itself: the container is down, it hangs, or the scheduler dies.

Everything has to finish before 05:00, when the plugin starts and later stops
the container. A retired target makes `backup_check` fail every night until
you list it in `BACKUP_CHECK_IGNORE=name1,name2`. After rolling back to a
version from before 2026-12-23, add
`capture,notion-base,prefs,review,schedules,sync-notes,today` there, and take
them out again when you roll forward.

## One-time setup (you)

1. **R2 keys**: follow setup-steps §5. That gives you `R2_ACCESS_KEY_ID`,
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
3. **Healthchecks** (setup-steps §6): create four checks with these slugs, all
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
   ssh root@<server> 'cd /mnt/user/appdata/super-app && git pull && docker compose up -d --build --force-recreate'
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
   (or the newest from R2, below). For `recipes` or `tracker`, also put back
   `notion-base-*` **of the same night** as `data/notion-base.db`, the same way:
   it says what they last agreed with Notion, and a newer one makes an older
   value in the restored file look like an edit to send there.
2. Stop the app, put the file in place, remove the old WAL sidecars, and fix the
   owner:

   ```bash
   ssh root@<server> 'cd /mnt/user/appdata/super-app && docker compose stop super-app && cp data/career/career.db data/career/career.db.before-restore && cp data/backups/career-YYYYMMDD-HHMMSS.db data/career/career.db && rm -f data/career/career.db-wal data/career/career.db-shm && chown 99:100 data/career/career.db && docker compose start super-app'
   ```
3. Check `/healthz` and the section.

**`recipes.db` and `tracker.db` also sync both ways with Notion**, within five
minutes of the start (the restaurant list within the hour), so put the file in
place **before** the first start: an empty database that starts first is already
syncing. What the restored file lacks comes back from Notion (a recipe or a
restaurant it has no record of deleting, or three or more meals, pantry items or
planned nights when that is over half of them), and Needs you says so. Fewer
than that, up to half of the week, the pantry or the nights, read as deleted in
the app, and their pages go to Notion's trash, where they stay for 30 days:
look there after a restore. A field changed
since the backup can be sent to Notion with its older value, so look over
recent edits afterwards.

## Restoring everything (the server is gone)

You need the key from Apple Passwords. Nothing else of the old server is
required.

### From R2, on a Mac

```bash
cd <your-checkout> && uv venv -p 3.15 /tmp/restore-venv && uv pip install -p /tmp/restore-venv/bin/python cryptography httpx && read -rs -p "BACKUP_ENCRYPTION_KEY: " BACKUP_ENCRYPTION_KEY && echo && export BACKUP_ENCRYPTION_KEY R2_ACCESS_KEY_ID=... R2_SECRET_ACCESS_KEY=... R2_ENDPOINT=https://<ACCOUNT_ID>.r2.cloudflarestorage.com R2_BUCKET=... && /tmp/restore-venv/bin/python -m core.offsite list && /tmp/restore-venv/bin/python -m core.offsite download ~/restore
```

To recover after losing the R2 token too: in the Cloudflare dashboard, create
a new token (setup-steps §5), or download the objects from the dashboard and
decrypt each one:
`python -m core.offsite decrypt money-....db.enc money.db`.

`download` checks each object against `manifest.json`, decrypts it, and writes
it to `~/restore`, with `.env` at mode 0600. A wrong key fails every file with
"wrong key, or the file is damaged". Pass a folder from `list`
(`super-app/daily/2026-11-14/`) as the first argument to pick an older set, or
use `monthly/`.

### Onto a new host

1. Clone the repo into `/mnt/user/appdata/super-app`.
2. Copy `~/restore/.env` to `/mnt/user/appdata/super-app/.env`, then run
   `chmod 600` on it.
3. Put each database where the target table above says, under `./data/`. For
   example, `money-....db` goes to `data/money/money.db`. Extract the digests
   tarball into `data/city/` (`tar -xzf digests-....tar.gz -C data/city`).
   Then run `chown -R 99:100 data`.
4. `docker compose up -d --build`, then check `/healthz`. Then run
   `bash scripts/restore-drill.sh --source local`, which compares the restored
   files with the backups.
5. Push subscriptions come back with `push.db`. If push.db is lost, each phone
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
- a table with fewer than half its live rows (and at least 20 rows live)
- an R2 set older than 36 hours
- a set with no `.env`

Small differences are only last night's edits. A table "in live, not in the
backup" usually means a migration ran since. The last report is kept at
`/data/restore-drill.json`.
