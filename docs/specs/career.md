# Career

The rule, only confirmed facts, should be visible in the interface. Show matched and missing requirements against a job, never add claims, explain each change, and list what was held back for lack of a record.

## Tabs: Record · Tailor · Coach (desktop first)

As built (2026-11-06): History (the record) · Tailor · Coach · Talks · More, where More holds Compare and Identity, the two pages visited least; `#compare` and `#identity` still open them. Five at most (DESIGN.md §6). A first visit still lands on Coach.

## Record

- An outline: Role → Achievements. Each achievement: statement, metric, evidence link, verified date, tags.
- Inline editing: Enter adds a sibling, Tab nests. Optimistic save to Notion with Undo.
- An unverified achievement shows a hollow dot and can never be used in Tailor.
- A save that fails says why, beside what was being saved. Removing a "Never emit" phrase offers Undo, with its reason.
- Records are written only by the owner. Nothing from the model or the web is ever written to them.

## Tailor (three panes)

- **Job (left):** summarized description (responsibilities and requirements, no benefits boilerplate); keywords grouped (hard skills, soft skills, emphasis) and marked Matched or Missing, clicking highlights them in the résumé; requirements marked met, partial or missing, each linked to records.
- **Résumé (middle):** include or exclude achievements by checkbox; AI rewording as tracked changes against the base résumé; Accept or Reject per change, each with a reason chip ("adds 'GTM'"). Verified wording in full ink, AI wording dimmer inside `AIBlock`.
- **Provenance (right):** the record and evidence behind the selected line, with the quoted text.
- **Levels:** Select (choose and order achievements only) and Reword (rewrite from verified facts only). No full rewrite.
- **Held back:** what the job asks for that no record supports, each with "Add a record?" handing off to Coach.
- **Output:** a named copy; the base never changes. Any score is labeled "keyword coverage", not an ATS score.

### Saved versions (as built)

- A saved version is stored once: the button reads "Saved" and rests until the document, its company, role, layout or the posting changes.
- Each one in the list opens, and has its PDF when the server can draw one. "Not sent" clears the date it went out, with Undo.
- One that was never sent can be removed, after a question. One marked sent can't be: it is the record of what they have. The server refuses it too (409), for a screen whose list is out of date, and the row then reloads and says why.

### What "verified" checks (as built)

`apps/career/verify.py`, run when a résumé is tailored and again when it is saved:

- **What leads.** A remembered or estimated claim may not be among the first three lines *as printed*: newest role first, then the chosen order within a role. The Selected list, the page and this check share one order (`verify.printed_order`).
- **Never-emit phrases** are looked for in every word on the page, read back from the page itself (`render.printed_text`): the title under the name, contact line, companies and job titles, talks and education as well as the document's own text. A stored résumé is drawn with today's talks and contact details, so a change to those after saving is not re-checked.
- **Figures in the opening** may come from anywhere in the record: achievements, a role's scope, notes, technologies and team sizes, talk counts, education, and the years the role dates span.
- A line written by the model may state no figure or name its source doesn't, however it is spelled ("tripled", "ten million dollars"). When a posting or document is longer than what was read, the screen says how much was.

## Coach

As built: a note's own words are in the box from the start and "Suggest bullets" is optional. An accepted note is marked remembered unless you say otherwise, and an edited suggestion is still recorded as having come from one. A talk found from a link opens in the talk editor first, with its kind and date marked as guesses.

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
