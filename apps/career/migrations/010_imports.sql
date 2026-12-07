-- A comparison you can come back to.
--
-- Five résumés at roughly twenty-five bullets each is a hundred and twenty-five
-- comparisons, which is not a sitting. Held in a request and rendered once,
-- pasting the 2017 version, accepting three rows and closing the tab loses the
-- other twenty-two and there is no way to know which three were done.
--
-- So a run is stored, and every comparison in it is a row with a status. The
-- review is the artifact; accepting is a thing you do to it over days.
--
-- `body` keeps what was pasted. The comparison is only as good as the rules
-- that produced it, and those will change — being able to re-run last month's
-- paste against this month's record is the difference between a tool and a
-- one-shot.

CREATE TABLE imports (
  id            INTEGER PRIMARY KEY,
  -- "2019 résumé". Free text: this is a label for a human, not a key.
  label         TEXT NOT NULL DEFAULT '',
  body          TEXT NOT NULL,
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE import_claims (
  id            INTEGER PRIMARY KEY,
  import_id     INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
  -- The line as it appeared in the document, never rewritten in place. What
  -- you accept may differ from this; this is what the paper said.
  text          TEXT NOT NULL,
  verdict       TEXT NOT NULL DEFAULT 'missing'
                CHECK (verdict IN ('conflict', 'missing', 'changed', 'present')),
  -- The closest thing already in the record. A bare id with NO foreign key,
  -- for the same reason `document_achievements` has none: the comparison is a
  -- fact about a moment, and it has to survive the row it matched being
  -- reworded or deleted afterwards.
  matched_id    INTEGER,
  matched_body  TEXT NOT NULL DEFAULT '',
  score         INTEGER NOT NULL DEFAULT 0 CHECK (score BETWEEN 0 AND 100),
  status        TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'accepted', 'dismissed')),
  -- Set when accepted, as "achievements:14" — the same convention `notes`
  -- uses, so the original wording survives whatever it became.
  promoted_to   TEXT NOT NULL DEFAULT '',
  sort          INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX import_claims_by_import ON import_claims (import_id, sort);
-- The review queue: what is still waiting, most interesting first.
CREATE INDEX import_claims_pending ON import_claims (status, verdict, score DESC);
