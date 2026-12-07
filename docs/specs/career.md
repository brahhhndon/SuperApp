# Career

The rule, only confirmed facts, should be visible in the interface. Show matched and missing requirements against a job, never add claims, explain each change, and list what was held back for lack of a record.

## Tabs: Record · Tailor · Coach (desktop first)

As built (2026-11-06): History (the record) · Tailor · Coach · Talks · More, where More holds Compare and Identity, the two pages visited least; `#compare` and `#identity` still open them. Five at most (DESIGN.md §6). A first visit still lands on Coach.

## Record

- An outline: Role → Achievements. Each achievement: statement, metric, evidence link, verified date, tags.
- Inline editing: Enter adds a sibling, Tab nests. Optimistic save to Notion with Undo.
- An unverified achievement shows a hollow dot and can never be used in Tailor.
- Records are written only by the owner. Nothing from the model or the web is ever written to them.

## Tailor (three panes)

- **Job (left):** summarized description (responsibilities and requirements, no benefits boilerplate); keywords grouped (hard skills, soft skills, emphasis) and marked Matched or Missing, clicking highlights them in the résumé; requirements marked met, partial or missing, each linked to records.
- **Résumé (middle):** include or exclude achievements by checkbox; AI rewording as tracked changes against the base résumé; Accept or Reject per change, each with a reason chip ("adds 'GTM'"). Verified wording in full ink, AI wording dimmer inside `AIBlock`.
- **Provenance (right):** the record and evidence behind the selected line, with the quoted text.
- **Levels:** Select (choose and order achievements only) and Reword (rewrite from verified facts only). No full rewrite.
- **Held back:** what the job asks for that no record supports, each with "Add a record?" handing off to Coach.
- **Output:** a named copy; the base never changes. Any score is labeled "keyword coverage", not an ATS score.

## Coach

Conversation for drafting new records: anything it proposes lands as an unverified draft that the owner confirms before it becomes a record.

## Phone

Review only: swipe to accept or reject tracked changes, read the requirements list, capture a win by voice as an unverified draft.

## Generation [phase 4]

Two passes (see `ai.md`): cited prose grounded only in the records passed in, then structuring. A bullet without a citation can't be exported; numbers must match the cited text.

## Acceptance criteria

- [ ] No code path writes model output to Career records; drafts are a separate status (test asserts on the sync layer).
- [ ] [phase 4] Every exported bullet carries at least one citation to an existing record; export is blocked otherwise.
- [ ] [phase 4] Numbers in a bullet match a number in its cited text (regex check with tests).
- [ ] Accept and Reject per change work by keyboard and touch; the base résumé is unchanged after tailoring.
- [ ] The Held back list appears whenever a requirement has no supporting record.
- [ ] [phase 4] Career personal data never goes to a free-tier model (checked in the model router).
