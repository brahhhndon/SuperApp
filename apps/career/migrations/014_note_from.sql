-- Where a note's words came from: '' is typed here, 'document' is a sentence the
-- model wrote from something it read (`/sources/keep`). A note can be accepted as
-- it stands, and without this the model's sentence went into the record as typed.
ALTER TABLE notes ADD COLUMN words_from TEXT NOT NULL DEFAULT ''
  CHECK (words_from IN ('', 'document'));
