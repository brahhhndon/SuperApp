-- Each person's own note on a purchase (the owner, 2026-11-13: "She should have her own notes but we
-- should be able to see each others - just for notes though, not for renamed/private"). `note` stays the
-- owner's; `partner_note` is hers. Each writes only their own (PATCH /transactions/{id} with `note`
-- writes the asker's), each reads both, and a private purchase hides both (privacy.REVEALING).
ALTER TABLE transactions ADD COLUMN partner_note TEXT NOT NULL DEFAULT '';
