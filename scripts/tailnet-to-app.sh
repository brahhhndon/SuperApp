#!/bin/bash
# Lets tailnet requests reach the app with their own 100.x address.
#
# Unraid advertises two subnet routes, so Tailscale marks everything it
# forwards from tailscale1 (0x40000, in ts-forward) and masquerades anything
# carrying that mark (ts-postrouting). That includes requests DNAT'd to the
# app's container, which then arrive as the Docker gateway (172.23.0.1) and
# the gate refuses them, as it should. See docs/runbooks/mcp.md.
#
# This clears the mark in mangle POSTROUTING, which runs before nat
# POSTROUTING, for tailnet connections that were DNAT'd from the app's host
# port (8090, which CLAUDE.md keeps fixed). Nothing else changes: the two
# routed devices and every other container are still masqueraded.
#
# Not a rule in nat POSTROUTING: Tailscale re-inserts its jump at position 1
# whenever it starts (util/linuxfw/iptables_runner.go, AddHooks), so a rule
# put ahead of it stops working after the plugin restarts or updates. It does
# not touch mangle POSTROUTING.
#
# Matched by the connection's original port, not the Docker network's subnet:
# User Scripts runs "At Startup of Array" scripts on disks_mounted, before
# Docker has started, and the subnet changes if the network is recreated.
#
# Runs as an Unraid User Script "At Startup of Array" (iptables rules do not
# survive a reboot). Running it again changes nothing.
# Undo: run it with --remove.
set -u

RULE=(POSTROUTING -s 100.64.0.0/10 -p tcp -m conntrack --ctstate DNAT --ctorigdstport 8090
      -m comment --comment superapp-tailnet -j MARK --set-xmark 0x0/0x40000)

if [ "${1:-}" = --remove ]; then
  while iptables -t mangle -D "${RULE[@]}" 2>/dev/null; do :; done
  echo "tailnet-to-app: removed"
  exit 0
fi

if iptables -t mangle -C "${RULE[@]}" 2>/dev/null; then
  echo "tailnet-to-app: already in place"
elif iptables -t mangle -A "${RULE[@]}"; then
  echo "tailnet-to-app: added; tailnet requests to port 8090 keep their address"
else
  echo "tailnet-to-app: iptables refused the rule; nothing changed" >&2
  exit 1
fi
