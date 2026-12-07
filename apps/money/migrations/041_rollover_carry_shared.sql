-- What a rolling-over target carried when it last changed, without his private purchases (Neon
-- review, Nov 22, #21): `rollover_carry` has them in it, so the partner (and what leaves Money)
-- read this one, and the month-by-month spend after it is theirs too. A carry stored before now was
-- made one way only; it starts as that, and the next target change makes both.
ALTER TABLE categories ADD COLUMN rollover_carry_shared REAL NOT NULL DEFAULT 0;
UPDATE categories SET rollover_carry_shared = rollover_carry;
