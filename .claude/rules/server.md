---
paths:
  - "server/**/*"
  - "core/**/*"
  - "apps/**/*.py"
---

# Server rules

The server is Python (FastAPI on uvicorn, one worker; see `docs/ARCHITECTURE.md` §1). `core/` is shared by every section; each section is a package under `apps/`; `server/main.py` mounts them.

- Notion: API version `2026-03-11` and data-source endpoints (`/v1/data_sources/:id/query`). Discover each database's data source ID once and store it. No new code may call `/v1/databases/:id/query`.
- Every Notion request goes through the one rate-limited queue (about 2.5 requests a second, honoring `Retry-After` on 429 and 529). After a 503 on a write, re-read the page before retrying.
- Reads for the app come from the section's own SQLite file, never live from Notion.
- Writes to Notion: only the fields that changed, decided by `core/two_way.py` against what both sides last agreed. A field both changed keeps Notion's value, and the app's goes to Needs-you through `core/sync_notes.py`.
- Anything a model had to interpret (capture, Gmail fallback parsing) is saved as a draft for the owner to confirm; only deterministic parses write directly. Never write Career records from model output. Never change the meaning of app-owned Date Night properties or touch Starred.
- Any path that bypasses Cloudflare Access must also be exempted explicitly in the app gate, verify a signature, and do nothing but enqueue work. Never widen `TRUSTED_NETWORKS`.
- Scheduled work (brief, alarms, timer pushes, syncs) runs on the server. The phone does not run background code.
- Live availability checks (`core/availability.py`): read-only, anonymous, one per button press, never on a schedule, and they never book. The one exception is Measure all (2026-11-05): one press reads each Resy calendar still to measure, or every rolling Resy place's, in turn and paced, stops if Resy refuses three in a row, and saves nothing until he reviews. The owner approved them on 2026-10-21 and wants the highest capability that stays within that line.
- Model calls: log prompt, response, model, tokens, latency and outcome to the `ai_log` table. Personal data (career, voice, /now) only to paid tiers. The capture filer has no outbound tools.
