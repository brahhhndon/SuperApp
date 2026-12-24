-- Whether this tie has already hidden its purchase. A plan made a surprise after its charge was tied to it
-- must still hide that charge, and a charge you chose to show again must stay shown: `private` alone can't
-- tell those two apart.
ALTER TABLE plan_links ADD COLUMN hid INTEGER NOT NULL DEFAULT 0;
UPDATE plan_links SET hid = 1 WHERE transaction_id IN (SELECT id FROM transactions WHERE private = 1
    -- or was, and you have shown it since (server/nights.py SURPRISE_LABEL, which showing it keeps)
    OR private_label = 'Surprise date night');
