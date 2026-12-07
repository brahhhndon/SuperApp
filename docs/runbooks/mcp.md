# Connecting Claude to SuperApp (MCP, read-only)

SuperApp answers the Model Context Protocol at `POST /api/mcp`
(`server/mcp.py`, phase 4.8). Claude can then answer "what's on this week?",
"what was that taquería a friend liked?" or "how long does the pozole take?" from
the app's own data. It can only read: the tools hold four read functions and
nothing that writes.

## The tools

| Tool | What it answers |
| --- | --- |
| `whats_on` | A day, or up to 14 from a date: trip stops, the Date Night reservation, the meal at home, saved NYC events |
| `search` | Restaurants, recipes, saved events, career entries, trip places and stops, by words (not by meaning: that would send the question to a free embedding model) |
| `get_recipe` | One recipe in full, by title |
| `get_place` | A Date Night restaurant, else a trip place, by name |

## Claude Code or Claude Desktop on the Mac (over Tailscale)

The endpoint is under `/api/`, so the access gate decides who reaches it, as it
does for the app. The tailnet is trusted (`TRUSTED_NETWORKS`), so a
Mac whose requests arrive with its tailnet address connects with nothing else
to set up.

**Blocked as of 2026-10-27.** From the Mac Mini, `/whoami` over the tailnet
says `"client_ip": "172.23.0.1"`, `no-token`: tailnet traffic reaches the
container as the Docker gateway, not as `100.x`. The cause, read on the
server: Unraid advertises two subnet routes (`<lan-device-a>/32`,
`<lan-device-b>/32`) with `NoSNAT: false`, so Tailscale marks everything it
forwards from `tailscale1` (`ts-forward`, mark `0x40000`) and masquerades it
(`ts-postrouting`) — including traffic DNAT'd to the app on 8090. That also
closes the tailnet as the way in when Cloudflare is down. Never "fix" it by
trusting `172.x` (CLAUDE.md).

The fix, waiting for the owner's yes: `scripts/tailnet-to-app.sh` clears that
mark in mangle `POSTROUTING` (which runs before nat `POSTROUTING`) for tailnet
connections DNAT'd from port 8090 only, installed as a User Script that runs
at array start (`--remove` undoes it). It matches the port, not the Docker
subnet, because array-start scripts run before Docker is up. Not a rule ahead of Tailscale's in nat `POSTROUTING`: Tailscale
re-inserts its jump at position 1 whenever it starts, which would quietly undo
it. Not `tailscale set --snat-subnet-routes=false`: the two routed devices
would get requests from `100.x` addresses they have no route back to.

Once tailnet addresses reach the gate again:

1. Check that the Mac is let in (expect `"allowed": true`, `trusted-network`):

   ```bash
   curl -s http://<server-tailnet-ip>:8090/whoami
   ```

2. Add the server to Claude Code, for every project:

   ```bash
   claude mcp add --transport http --scope user superapp http://<server-tailnet-ip>:8090/api/mcp
   ```

3. In Claude Code, `/mcp` lists `superapp` with four tools. Ask "what's on this
   week in SuperApp?".

Plain HTTP is fine here: Tailscale carries it inside WireGuard.

## Not yet: Claude on the phone or claude.ai

Those connect from Anthropic's servers, through the Cloudflare tunnel, and
Access has no way to log them in: a connector there needs OAuth, or a
Cloudflare service token, which the gate does not accept yet (its JWT carries
no email; `core/access.py` refuses `token-without-email`). Both are open; the
same service-token change would also let the "Send to SuperApp" Shortcut in.

## Protocol notes

- Dual-era: 2026-07-28 requests (per-request `_meta`, mirrored headers,
  `server/discover`) and 2025-03-26 to 2025-11-25 clients (`initialize`, no
  session minted), checked against modelcontextprotocol.io on 2026-10-27.
- One JSON answer per POST; GET and DELETE are 405.
- 60 tool calls a minute; an `Origin` from another site is refused (403).
- Tests: `server/tests/test_mcp.py` (the protocol, without a server) and
  `TestMcp` in `server/tests/test_merged.py` (the real databases).
