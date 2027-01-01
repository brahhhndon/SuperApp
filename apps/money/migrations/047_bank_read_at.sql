-- When Plaid last read the bank, as Plaid says it (/item/get, status.*.last_successful_update), beside
-- `synced_at`, which is when Money last asked. NULL where Plaid doesn't say: then `synced_at` stands.
ALTER TABLE logins ADD COLUMN read_at TEXT;
-- 1 when the last failure said the connection no longer exists at Plaid: signing in again can't mend it,
-- only Disconnect and Connect. Means something only while `status` is 'error'.
ALTER TABLE logins ADD COLUMN gone INTEGER NOT NULL DEFAULT 0;
