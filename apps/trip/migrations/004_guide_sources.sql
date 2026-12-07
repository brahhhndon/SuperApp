-- The trip's four guide databases — Trip days, Día de Muertos events, Crawls
-- and Crawl stops — are read on each sync beside the Itinerary and Places,
-- but a failure to read one does not fail the sync: the plan is still worth
-- having without its headlines. What happened to each is kept here, as JSON
-- ({"days": {"rows": 11}, "crawls": {"error": "…"}}), and shown on screen.
ALTER TABLE syncs ADD COLUMN guide TEXT;

-- The snapshot held two sources and said so in a CHECK; it holds six now.
-- SQLite cannot change a CHECK in place, so the table is rebuilt with the
-- rows it has. Still a closed list: a typo in a source name should fail here,
-- not become a seventh source nobody reads.
CREATE TABLE pages_new (
    source  TEXT NOT NULL CHECK (source IN ('itinerary', 'places', 'days', 'muertos', 'crawls', 'crawl_stops')),
    id      TEXT NOT NULL,
    url     TEXT,
    edited  TEXT,
    props   TEXT NOT NULL,              -- JSON: {property name: flattened value}
    PRIMARY KEY (source, id)
);
INSERT INTO pages_new (source, id, url, edited, props) SELECT source, id, url, edited, props FROM pages;
DROP TABLE pages;
ALTER TABLE pages_new RENAME TO pages;
