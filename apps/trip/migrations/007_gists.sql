-- The short version of a long note (gist.py, phase 4.11): one line per note,
-- keyed by a hash of the note's text, so an edited note is read again and an
-- unchanged one never costs a second call. `line` is NULL when the model's
-- line could not be checked against the note — remembered, so it is not asked
-- again for the same words.
CREATE TABLE gists (
    text_hash   TEXT PRIMARY KEY,
    line        TEXT,
    quote       TEXT,
    model       TEXT,
    made_at     TEXT NOT NULL
);
