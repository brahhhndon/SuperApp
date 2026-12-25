-- A purchase you chose to show again stays shown: by hand, or by the date you gave it. Privacy is now
-- applied to a purchase whose shop Plaid corrects after it landed, and `private` = 0 alone can't tell
-- "never private" from "shown again". Marked here where something says it was shown: the label it kept,
-- the heads-up or the surprise that hid it. One shown with no label can't be told apart, and is left.
ALTER TABLE transactions ADD COLUMN shown_again INTEGER NOT NULL DEFAULT 0 CHECK (shown_again IN (0, 1));
UPDATE transactions SET shown_again = 1 WHERE private = 0 AND (private_label != ''
    OR id IN (SELECT transaction_id FROM heads_up WHERE transaction_id IS NOT NULL)
    OR id IN (SELECT transaction_id FROM plan_links WHERE hid = 1));
