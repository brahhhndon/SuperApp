-- Gmail, read on one label (core/mail.py; docs/runbooks/gmail.md).

-- The owner's Gmail consent: one row. The refresh token is sealed with
-- AES-GCM under MAIL_TOKEN_KEY (or MONEY_TOKEN_KEY), which lives only in .env,
-- so a copied mirror.db cannot read the mailbox.
CREATE TABLE mail_account (
    id           TEXT PRIMARY KEY,                -- always 'owner'
    sealed       BLOB NOT NULL,                   -- the refresh token, sealed
    email        TEXT NOT NULL DEFAULT '',        -- the address Google reported
    scopes       TEXT NOT NULL DEFAULT '',
    state        TEXT NOT NULL DEFAULT 'connected',  -- connected | expired
    error        TEXT NOT NULL DEFAULT '',
    connected_at TEXT NOT NULL DEFAULT '',
    refreshed_at TEXT NOT NULL DEFAULT ''
);

-- One row per labeled message read: what was taken from it, not the message.
-- `raw` (the HTML or text part) is kept only until `raw_until` so a parser
-- fix can re-read it, then cleared by every run.
CREATE TABLE mail_messages (
    message_id   TEXT PRIMARY KEY,                -- Gmail's id
    received_at  TEXT NOT NULL DEFAULT '',
    sender       TEXT NOT NULL DEFAULT '',        -- the address only
    subject      TEXT NOT NULL DEFAULT '',
    kind         TEXT NOT NULL DEFAULT '',        -- reservation | flight | lodging | order | ''
    source       TEXT NOT NULL DEFAULT '',        -- jsonld | microdata | resy | opentable | amazon | model | ''
    fields_json  TEXT NOT NULL DEFAULT '{}',
    -- applied: a section used it. draft: the model read it; waits for a press.
    -- stored: nobody handles this kind yet. no_match: handlers found nothing
    -- to change. nothing: no booking or order in it. ignored: the owner said so.
    -- failed: a handler raised.
    status       TEXT NOT NULL DEFAULT 'stored',
    result       TEXT NOT NULL DEFAULT '',
    raw          TEXT,
    raw_until    TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX mail_messages_status ON mail_messages (status, received_at);
