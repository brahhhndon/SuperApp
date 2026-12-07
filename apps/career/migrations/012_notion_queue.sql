-- What keeps an edit made here from being undone by the hourly pull.
--
-- `notion_pending`: a row changed here that Notion has not been told about yet.
-- One row per record, so ten quick edits are one write of the latest state;
-- `gen` counts edits, so a write that finished while a newer edit arrived does
-- not mark the newer one sent. The pull leaves a pending record alone (Notion
-- holds an older copy of it) until its write has gone through.
--
-- `notion_tombstones`: a record deleted here. A page Notion still has for it is
-- trashed on the next pass rather than imported again as new.
--
-- `notion_seen`: the App ids that had a Notion page at the last pass. A record
-- in it with no page now was deleted in Notion, and is deleted here.

CREATE TABLE notion_pending (
  table_name  TEXT NOT NULL,
  row_id      INTEGER NOT NULL,
  gen         INTEGER NOT NULL DEFAULT 1,
  failed      TEXT NOT NULL DEFAULT '',
  queued_at   TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (table_name, row_id)
);

CREATE TABLE notion_tombstones (
  table_name  TEXT NOT NULL,
  app_id      INTEGER NOT NULL,
  deleted_at  TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (table_name, app_id)
);

CREATE TABLE notion_seen (
  table_name  TEXT NOT NULL,
  app_id      INTEGER NOT NULL,
  PRIMARY KEY (table_name, app_id)
);
