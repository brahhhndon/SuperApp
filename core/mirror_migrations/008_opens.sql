-- How often each section is opened (docs/PRODUCT.md, "The builder's guardrail"): a number per day,
-- section and kind of device, so a review can see whether a change got used. Nothing says what was
-- looked at, and the partner's opens are not counted.
CREATE TABLE opens (
    day      TEXT    NOT NULL,                 -- the server's own day, YYYY-MM-DD
    section  TEXT    NOT NULL,                 -- the first path segment: "/money"
    device   TEXT    NOT NULL DEFAULT 'other' CHECK (device IN ('phone', 'computer', 'other')),
    count    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, section, device)
) WITHOUT ROWID;
