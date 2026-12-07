-- The partner's read of the mirror (core/mirror_partner.py; security review 2026-11-14).
--
-- `partner_seq` is the change at which what SHE may see of a row last changed, and
-- `partner_hash` a fingerprint of that view. Her /api/sync pages by `partner_seq`, so a
-- change to a property she never receives (a restaurant's live check on the evening of
-- a surprise) does not re-deliver the row to her at that moment. Filled in lazily, on
-- her reads, for every row whose `seq` is past `partner_marks.checked`.
ALTER TABLE rows ADD COLUMN partner_seq INTEGER NOT NULL DEFAULT 0;
ALTER TABLE rows ADD COLUMN partner_hash TEXT NOT NULL DEFAULT '';
CREATE INDEX rows_by_partner_seq ON rows (partner_seq);

CREATE TABLE partner_marks (
    key   TEXT    PRIMARY KEY,
    value INTEGER NOT NULL DEFAULT 0
);
