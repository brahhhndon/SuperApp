-- Page bodies read on request (body.py): the write-up under a Place or a stop.
-- `edited` is Notion's last_edited_time for the page when the body was read;
-- the sync keeps the current one on `pages`, and a difference means read again.
CREATE TABLE bodies (
    page_id     TEXT PRIMARY KEY,
    markdown    TEXT NOT NULL,
    skipped     INTEGER NOT NULL DEFAULT 0,
    edited      TEXT,
    fetched_at  TEXT NOT NULL
);
