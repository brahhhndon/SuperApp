-- How many times a message's read has failed because the model could not be
-- asked (over the hourly budget, Anthropic down). Such a message is `unread`:
-- not known yet, so the next run reads it again from Gmail, up to
-- core/mail.py MAX_READ_ATTEMPTS times within RETRY_DAYS, then `failed`
-- (review Nov 15, core F3: one failure used to be final).
ALTER TABLE mail_messages ADD COLUMN read_attempts INTEGER NOT NULL DEFAULT 0;
