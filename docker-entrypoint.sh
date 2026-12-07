#!/bin/sh
# Fix ownership of the bind-mounted volume, then drop privileges.
#
# The container starts as root purely so this can run. Unraid shares are
# nobody:users (99:100) and the compose file passes that pair as PUID/PGID; a
# mismatch here means every write fails with EACCES on the first request rather
# than at boot, which is a confusing way to find out.
set -e

PUID="${PUID:-99}"
PGID="${PGID:-100}"

# One directory per section under /data, so a restore or a wipe can be done to
# one section without touching the other two.
for dir in /data /data/dining /data/kitchen /data/city /data/city/digests /data/backups /data/cache; do
  mkdir -p "$dir"
done
chown -R "$PUID:$PGID" /data /home/app 2>/dev/null || true

# The host .env, for the encrypted off-site copy (core/offsite.py). Compose
# mounts it read-only at /run/host.env; on the host it is root's and 0600, which
# the app user cannot read, so it is copied here, while still root, to a tmpfs
# (compose `tmpfs: /run/super-app`) that only the app user can read. Never into
# /data: a plaintext copy there would land in the host's own tarballs. The copy
# is as fresh as the container, which is also when the app's env was read.
if [ -f /run/host.env ] && [ -d /run/super-app ]; then
  cp /run/host.env /run/super-app/host.env
  chown "$PUID:$PGID" /run/super-app /run/super-app/host.env
  chmod 0700 /run/super-app
  chmod 0400 /run/super-app/host.env
fi

exec gosu "$PUID:$PGID" "$@"
