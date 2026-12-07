-- The mirror database's first two tables (docs/ARCHITECTURE.md §2). Phase 2.2
-- adds the rest of the mirror (rows, change log, outbox, conflicts, ai_log).

-- One row per measurement a device reports: Core Web Vitals and the app's own
-- marks. `route` is the first path segment ("/dining"), never a full URL.
CREATE TABLE vitals (
    id          INTEGER PRIMARY KEY,
    at          TEXT    NOT NULL,                 -- UTC, ISO 8601
    name        TEXT    NOT NULL CHECK (name IN ('LCP', 'INP', 'CLS', 'FCP', 'TTFB', 'today-ready')),
    value       REAL    NOT NULL,
    rating      TEXT    NOT NULL DEFAULT '' CHECK (rating IN ('', 'good', 'needs-improvement', 'poor')),
    route       TEXT    NOT NULL DEFAULT '/',
    device      TEXT    NOT NULL DEFAULT 'other' CHECK (device IN ('phone', 'computer', 'other')),
    installed   INTEGER NOT NULL DEFAULT 0,
    nav         TEXT    NOT NULL DEFAULT '',     -- navigate, reload, back-forward, restore
    attribution TEXT    NOT NULL DEFAULT '',     -- what web-vitals blamed, short JSON
    build       TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX vitals_by_name_at ON vitals (name, at);

-- What the owner flags himself: "that felt slow", with where it happened.
CREATE TABLE usage (
    id          INTEGER PRIMARY KEY,
    at          TEXT    NOT NULL,
    kind        TEXT    NOT NULL CHECK (kind IN ('friction', 'note')),
    route       TEXT    NOT NULL DEFAULT '/',
    device      TEXT    NOT NULL DEFAULT 'other' CHECK (device IN ('phone', 'computer', 'other')),
    detail      TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX usage_at ON usage (at);
