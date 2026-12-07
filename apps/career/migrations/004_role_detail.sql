-- The things about a role that never make it into a bullet.
--
-- Who you reported to, how many people, what it was built on, what you
-- controlled. Nobody writes "reported to the CRO" in an achievement, so a
-- reader has to infer seniority from tone — and the coverage model has been
-- guessing at all four by running keyword patterns over prose.
--
-- As fields they stop being guesses. `coverage` reads them directly, so
-- filling one in genuinely answers the question rather than happening to use a
-- word a detector knows. And when job scoring arrives, matching a stack
-- against a posting needs a list, not a regex over sentences.
--
-- Five columns, not fifteen. A role editor that asks for everything is one
-- nobody completes, and an empty field is indistinguishable from an unknown
-- one — which is exactly the ambiguity this schema exists to remove.
--
-- No CHECK constraints: SQLite cannot add one to an existing table without
-- rebuilding it, and unlike the talks vocabulary these are not values anything
-- branches on. The repo layer coerces the two integers.

ALTER TABLE roles ADD COLUMN reported_to TEXT NOT NULL DEFAULT '';
ALTER TABLE roles ADD COLUMN team_direct INTEGER NOT NULL DEFAULT 0;
ALTER TABLE roles ADD COLUMN team_indirect INTEGER NOT NULL DEFAULT 0;

-- Comma-separated rather than a join table. A technology here is a label on a
-- role, never a row anything points at, and a join table would buy referential
-- integrity for a set that has no referents.
ALTER TABLE roles ADD COLUMN technologies TEXT NOT NULL DEFAULT '';

-- Budget, territory, P&L, headcount you did not manage but were accountable
-- for. Deliberately free text: the shape of "what you controlled" differs so
-- much between a solution architect and a field CTO that any set of columns
-- would be wrong for one of them.
ALTER TABLE roles ADD COLUMN scope TEXT NOT NULL DEFAULT '';
