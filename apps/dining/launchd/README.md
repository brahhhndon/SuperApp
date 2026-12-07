# The launchpad daemon

`scripts/launchpad_daemon.py` opens the booking page for a starred
restaurant's drop at the exact second — see the script's own docstring, and
the "Launch pad" section of the main README, for what it does and doesn't do.

This runs it unattended in the background on your Mac, via `launchd`
(macOS's own service manager — nothing extra to install). It only fires while
you're logged in and the Mac is awake; it does not run across a reboot before
you sign back in, and it does nothing while the machine is asleep.

## Before loading it: test it stands alone

```bash
python3 scripts/launchpad_daemon.py --test-notify
```

Confirms `open` and `osascript` work on this Mac — you should see a new
browser tab and a notification. If that works, everything the daemon does at
T-0 works.

Then a dry run against the real server, to see it correctly find (or not
find) your actual upcoming drops without opening anything:

```bash
LAUNCHPAD_BASE_URL="http://<server-ip>:5057" python3 scripts/launchpad_daemon.py --dry-run
```

(Swap in whatever address reaches your server from this Mac — LAN IP,
Tailscale IP, or Tailscale MagicDNS name. `Ctrl-C` to stop; it runs forever
otherwise, same as it will under launchd.)

## Installing it

```bash
mkdir -p ~/Library/LaunchAgents
cp launchd/com.example.date-night-launchpad.plist.example \
   ~/Library/LaunchAgents/com.example.date-night-launchpad.plist
```

Edit the copy (not the template in the repo) and fill in the three
`REPLACE_` markers:

- The absolute path to `scripts/launchpad_daemon.py` in this checkout
- `LAUNCHPAD_BASE_URL` — the same address you tested with above
- Your home directory, for the log path

```bash
sed -i '' \
  -e "s|REPLACE_WITH_ABSOLUTE_PATH_TO_REPO|$(pwd)|g" \
  -e "s|REPLACE_WITH_SERVER_ADDRESS|<server-ip>|g" \
  -e "s|REPLACE_WITH_HOME|$HOME|g" \
  ~/Library/LaunchAgents/com.example.date-night-launchpad.plist
```

Then load it — this is the step that actually turns it on:

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.example.date-night-launchpad.plist
```

## Checking it

```bash
launchctl print gui/$(id -u)/com.example.date-night-launchpad | head -20
```

```bash
tail -f ~/Library/Logs/date-night-launchpad.log
```

You should see a `starting —` line immediately, then either a long sleep (if
nothing's upcoming or the next drop is far out) or `warming:` / `GO:` lines as
one approaches.

## Turning it off

```bash
launchctl bootout gui/$(id -u)/com.example.date-night-launchpad
```

That's a full stop — nothing runs again until you `bootstrap` it a second
time. To remove it entirely, also delete the plist from
`~/Library/LaunchAgents/`.

## Keeping the Mac awake

`launchd` will run the daemon whenever the Mac is awake and you're logged in,
but it can't wake a sleeping machine. If a hard drop is coming and the Mac
might be asleep, either plug in and adjust Energy Saver settings, or just for
that window:

```bash
caffeinate -s
```

(leave that running in a terminal tab; `Ctrl-C` when you're done needing it awake).
