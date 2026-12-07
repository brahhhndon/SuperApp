-- Whose each account is (2026-11-06: "I would also like to be able
-- to apply an account to myself, the partner, or both. So that bank accounts and
-- cards can show who they belong to").
--
--   me     the owner's own. Unlabeled on screen.
--   partner the partner's own. Labeled "the partner's"; her checking is not his to spend,
--          so it stays out of Safe to spend and the forecast, and her card's
--          statement is not counted as leaving his checking.
--   both   Joint. Labeled "Joint"; counts toward Safe to spend as before.
--
-- `joint` stays, now meaning "not only the owner's" (owner != 'me'), so every
-- privacy rule that reads it (Claude's tools and sorting, the subscription
-- audit, Needs you naming the account instead of the shop) treats a partner-only
-- account exactly as carefully as a joint one. The two triggers below keep the
-- columns in step whichever one is written.
ALTER TABLE accounts ADD COLUMN owner TEXT NOT NULL DEFAULT 'me' CHECK (owner IN ('me', 'partner', 'both'));

UPDATE accounts SET owner = 'both' WHERE joint = 1;

-- Writing owner sets joint.
CREATE TRIGGER accounts_owner_sets_joint AFTER UPDATE OF owner ON accounts
WHEN NEW.joint IS NOT (NEW.owner != 'me')
BEGIN
  UPDATE accounts SET joint = (NEW.owner != 'me') WHERE id = NEW.id;
END;

-- Writing joint (older clients, the joint switch) sets owner: on means both,
-- unless the account is already the partner's; off means the owner's.
CREATE TRIGGER accounts_joint_sets_owner AFTER UPDATE OF joint ON accounts
WHEN (NEW.joint = 1 AND NEW.owner = 'me') OR (NEW.joint = 0 AND NEW.owner != 'me')
BEGIN
  UPDATE accounts SET owner = CASE WHEN NEW.joint = 1 THEN 'both' ELSE 'me' END WHERE id = NEW.id;
END;
