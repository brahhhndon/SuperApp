# FAQ

### Can I use it?

You can run your own copy (see [setup.md](setup.md)), but know what you're getting: it was built for one household, not as a product. There are no accounts or user management, some sections are tuned for New York, and the author changes it often. It's best treated as a working example to learn from or fork.

It's MIT-licensed (see [LICENSE](../../LICENSE)): reuse what you like, keeping the copyright notice.

### Can more than one person use the same copy?

Not as general multi-user software. There is one owner, plus an optional partner who signs in with their own Google address and gets a narrower view (no Career, no schedules, and the owner's private purchases stay private). A few features assume a couple sharing a household (Date Night plans nights for two, Recipe Box is "one box, two cooks", Money knows whose each account is), but the app has one point of view, its owner's.

### Does it work outside New York?

Partly:

| Section | Outside New York |
| --- | --- |
| Recipe Box, Career, Money, Trip | Work anywhere |
| Date Night | The mechanics work anywhere. The booking-platform checks (Resy, OpenTable, SevenRooms, Tock) are not New York-specific, but the sample restaurants and the food-news discovery sources are |
| NYC Today | New York only. Its event sources, neighborhood maps and blogs are all New York ones |

### Does it ever book a table, buy something or move money?

No. Date Night only links out to book, and its live checks are read-only and anonymous: no account, one check per button press, never on a schedule. Money only uses read-only access to banks and a view-only key for Coinbase, and refuses a key that could trade or move funds.

### Where is my data?

On your server, in SQLite files under `./data`. Records you choose to keep in Notion (restaurants, recipes, saved events, the career record, a trip) are also in your Notion workspace. Money's data never goes to Notion. Nothing is sent to the app's author.

### What gets sent to AI providers?

Only what a feature needs, and personal data only to a paid Claude model. Public-data tasks (reading event listings and food news) may use free tiers. Search by meaning runs on your own server. Money's AI features never see private purchases, the other person's own accounts, or account numbers; Ask Money can read balances when a question needs them. Every call is logged on the AI log screen. More in [overview.md](overview.md#the-ai-layer) and [money.md](money.md#3-what-the-ai-can-and-cant-see).

### Do I need Notion?

No. Without `NOTION_TOKEN`, each section runs on its own database. With it, you can edit restaurants, recipes and the career record in Notion as well as in the app, and a trip has to be planned in Notion.

### Do I need Cloudflare?

No. It's one good way to reach the app from anywhere with an identity check in front. If you only use it at home or over Tailscale, list those networks in `TRUSTED_NETWORKS` and leave the Cloudflare keys blank. You'll want HTTPS somehow to install it as an app, get push notifications and use Face ID in Money.

### Why is it one big Python process instead of microservices?

It used to be three separate apps. Merging them gave one hostname (one sign-in per device instead of three) and one shared budget for AI calls, which lives in memory and only works within one process. For one household's traffic, one process with one worker is plenty.

### Why Notion and a SQLite mirror, instead of just a database?

Notion is a comfortable place to edit and browse records, and it's reachable from everywhere. It's also slow and rate-limited, so the app never reads from it directly: the server keeps a mirror, devices keep their own copy, and edits flow back to Notion in the background. You get Notion's editing with the app opening instantly, even offline.

### Why are there so many notes addressed to AI assistants?

Most of the code was written with Claude Code, and the repo is organized so an assistant can pick up any task safely: `CLAUDE.md` holds the standing rules, `.claude/rules/` adds rules by file type, and hooks lint every edit. Those files are accurate but terse. The guides in this folder are the human version.

### Does it work on Android or Windows?

It's a standard web app, so it runs in any modern browser. It's tuned and tested mainly for iPhone (Safari, installed to the Home Screen) and Mac (Safari's Add to Dock), with Chromium on desktop in the test matrix. Money's Face ID works on Windows through Windows Hello or by scanning a code with a phone that holds the passkey.

### Where do I report a problem?

Open an issue on GitHub. Please don't include anything from your `.env`; `bash scripts/show-env.sh` prints it with every secret replaced by its length.
