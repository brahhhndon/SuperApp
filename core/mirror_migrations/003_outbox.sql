-- Phase 2.3: what the outbox needs to undo, retry and report an edit, and
-- each data source's property types, so an edit becomes a Notion PATCH.

-- The row's values for the patched properties before the edit: Undo puts
-- them back, in the mirror before the push and in Notion after it.
ALTER TABLE outbox ADD COLUMN before_json TEXT NOT NULL DEFAULT '{}';
-- Notion's values for the patched properties when the edit was made. At push
-- time a property Notion has changed since then is a conflict (ARCHITECTURE
-- §2, Conflicts). Taken per edit, not from the row: a poll between the edit
-- and the push refreshes the row's base and would hide the change.
ALTER TABLE outbox ADD COLUMN base_json TEXT NOT NULL DEFAULT '{}';
-- 'edit' from the app; 'undo' is the inverse of a pushed edit; 'resolve' is a
-- conflict settled in the app's favor.
ALTER TABLE outbox ADD COLUMN kind TEXT NOT NULL DEFAULT 'edit';
ALTER TABLE outbox ADD COLUMN created_at TEXT NOT NULL DEFAULT '';
ALTER TABLE outbox ADD COLUMN pushed_at TEXT NOT NULL DEFAULT '';
ALTER TABLE outbox ADD COLUMN error TEXT NOT NULL DEFAULT '';
CREATE INDEX outbox_due ON outbox (status, not_before);
CREATE INDEX outbox_by_page ON outbox (page_id, status);

-- What a conflict was, and how it ended: 'notion' (Notion's value kept by
-- rule), 'app' (ours sent by rule or by the owner), or '' while it waits.
ALTER TABLE conflicts ADD COLUMN data_source TEXT NOT NULL DEFAULT '';
ALTER TABLE conflicts ADD COLUMN outbox_id TEXT NOT NULL DEFAULT '';
ALTER TABLE conflicts ADD COLUMN outcome TEXT NOT NULL DEFAULT '';

-- Property name -> Notion type, per data source, read at each sweep.
CREATE TABLE source_schemas (
    data_source TEXT PRIMARY KEY,
    schema_json TEXT NOT NULL DEFAULT '{}',
    fetched_at  TEXT NOT NULL DEFAULT ''
);
