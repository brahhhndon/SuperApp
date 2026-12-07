-- Face ID for private purchases: a passkey on the owner's devices (decided
-- Nov 1: on by default, can be turned off). The server keeps only public
-- keys; the private half never leaves the phone's Secure Enclave or iCloud
-- Keychain. See apps/money/passkeys.py.

-- One passkey. `id` is the credential id, base64url, as the browser sends it.
-- `rp_id` is the host it was made for: a passkey made at one address does not
-- work at another, so the unlock offers only this address's passkeys.
CREATE TABLE passkeys (
  id          TEXT PRIMARY KEY,
  public_key  BLOB NOT NULL,
  sign_count  INTEGER NOT NULL DEFAULT 0,
  rp_id       TEXT NOT NULL,
  transports  TEXT NOT NULL DEFAULT '',
  name        TEXT NOT NULL DEFAULT '',
  backed_up   INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  used_at     TEXT
);

-- A challenge the server handed out, used at most once and only until it
-- expires (five minutes).
CREATE TABLE passkey_challenges (
  challenge   TEXT PRIMARY KEY,
  kind        TEXT NOT NULL CHECK (kind IN ('register', 'unlock')),
  rp_id       TEXT NOT NULL,
  expires_at  TEXT NOT NULL
);

-- What a Face ID check buys: a few minutes in which private purchases show
-- their shop. Stored as a hash, so the database never holds a usable one.
CREATE TABLE unlocks (
  token_hash  TEXT PRIMARY KEY,
  expires_at  TEXT NOT NULL
);
