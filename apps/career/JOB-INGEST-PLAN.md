# Job ingest and scoring — a scope, not a build

Nothing in here has been written. This is the document to disagree with first.

---

## 1. What exists today

The Tailor already takes a posting: a textarea, `job_text`, sent to a model
along with the candidate claims, which returns ids. `documents.job_text` keeps
the posting the résumé was built against.

So the *generation* half of "paste a job" works. What does not exist:

- a posting is a string in a box, not a row. Close the tab and it is gone.
- nothing reads the posting except the model that picks bullets from it.
- there is no answer to "what does this ask for that I cannot evidence?"
- there is no way to see the six jobs you are in the middle of.

The third of those is the one worth building for. It is the only feature on the
list that **feeds backwards into the record**: a posting that asks for
something you have done and never wrote down is a question the coach should be
asking you, and job postings are a far better source of those questions than
the record asking itself.

---

## 2. What this is not

Stated first because scope on this feature runs away quickly.

- **Not a scraper.** Postings are pasted, or read one page at a time through
  the existing `sources.read()` on an explicit paste of a URL. No crawling, no
  queue, no board monitoring — the reasoning that retired city's Meetup scraper
  applies unchanged. In practice most boards (Greenhouse, Lever, Workday) render
  client-side and return nothing useful anyway, so **paste is the primary path**
  and the URL is a convenience that will often fail. It should say so when it
  does, the way `sources.read` already does for YouTube.
- **Not an auto-applier.** Nothing submits anything anywhere.
- **Not a score out of 100.** "Your résumé scores 72" invites arguing with the
  number instead of fixing the bullets. The headline output is sentences —
  *"this posting asks for partner-ecosystem P&L four times and your record
  never mentions a number attached to one"* — with per-requirement scores
  existing only as a sort key underneath.
- **Not a CRM.** No contacts, no per-interview notes, no reminders.

---

## 3. The hard part, said plainly

**A requirement and a claim are written in different grammars.**

> Requirement: "10+ years leading pre-sales organizations in enterprise SaaS"
> Claim: "Grew the alliance pipeline 28% across four partner ecosystems"

These describe the same person and share almost no words. The `diff.similarity`
built for résumé comparison — token overlap, tuned on two documents that are
both résumés — will score this near zero, correctly, and uselessly.

This is the central design problem and every option below is a way of dodging
or confronting it. **Any plan that does not say how it handles this is a plan
that will produce a screen full of "not evidenced" for a job you are perfect
for**, which is worse than no screen at all: it is a screen you learn to
ignore.

### Option A — term coverage (deterministic)

Do not match requirements to claims at all. Instead pull the distinctive terms
out of the posting — `coach._terms()` already does this for career threads,
including adjacent pairs like "partner ecosystem" — and ask which appear
*anywhere* in the record: claims, role fields, technologies, talks, summaries.

Output: *"the posting says MEDDIC eleven times. Your record never says it."*

- **True, deterministic, cheap, and immediately actionable.** It is also
  literally how a résumé screen works, which is the thing being optimized for.
- Says nothing about whether you meet a requirement, only whether your record
  uses its vocabulary. That is a narrower claim, and an honest one.
- Existing machinery: `coach._terms()`, `coach._drop_fragments()`. Small build.

### Option B — requirement extraction + per-requirement matching (model)

Extract the requirement list with a model, then for each requirement ask which
claims evidence it.

- Directly answers the question you actually have.
- Nondeterministic on the axis that matters: run it twice, get two different
  "unevidenced" lists. The house rule so far has been that anything which
  *judges the record* is deterministic and anything which *proposes text* may
  be a model. This sits on the wrong side of that line.
- A confident false "evidenced" is invisible — you never look at that
  requirement again.
- Note the boundary is genuinely weaker here than elsewhere: extracting
  requirements from a posting writes nothing about you. It is somebody else's
  document. The risk is in the *matching* step, not the extraction step.

### Option C — both, in tiers (recommended)

1. **Tier 1, always, deterministic:** term coverage (Option A) plus a
   structural read of the posting — seniority words, team-size numbers, named
   technologies, region words — compared against the equivalent fields already
   on `roles` (`team_direct`, `team_indirect`, `technologies`, `scope`).
   Those fields exist and are mostly blank, which the coverage grid already
   complains about; this gives a second, external reason to fill them in.
2. **Tier 2, per job, on a button:** the model extracts requirements and
   proposes which are unevidenced. Its output is **proposals**, shown with the
   phrase from the posting they came from, and each one you accept becomes a
   coach question — not a claim.

Tier 1 is most of the value and about a fifth of the work. **Build Tier 1,
ship it, and decide about Tier 2 with a real screen in front of you.**

---

## 4. Schema

```sql
CREATE TABLE jobs (
  id            INTEGER PRIMARY KEY,
  company       TEXT NOT NULL,
  title         TEXT NOT NULL DEFAULT '',
  url           TEXT NOT NULL DEFAULT '',
  location      TEXT NOT NULL DEFAULT '',
  body          TEXT NOT NULL,              -- the posting, kept verbatim
  target_key    TEXT REFERENCES targets(key) ON DELETE SET NULL,
  status        TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'applied', 'talking', 'closed')),
  -- Why it ended. Kept because the pattern across ten of these is the useful
  -- part, and "closed" alone records nothing you can learn from.
  outcome       TEXT NOT NULL DEFAULT '',
  posted_on     TEXT NOT NULL DEFAULT '',   -- YYYY-MM-DD, range-checked
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
```

Four statuses, not seven. A pipeline with `screening / phone / onsite / offer`
is a pipeline you stop updating by the third job, and a status nobody updates
is worse than none — it makes the list lie.

**`documents` gains `job_id`.** Today a document keeps `job_text`, which was
right when a posting was a string. Once postings are rows, a copy of the text
on every document is the same fact stored twice and free to drift.
`job_text` stays for the documents that already exist; new ones set `job_id`.
This is a migration with a backfill and is the least interesting, most
error-prone part of the whole feature — worth naming now rather than
discovering in week two.

**Scoring is not stored.** It is derived from the posting and the record, both
of which change, and a cached score is a score that is wrong the moment you
accept a claim. Recomputed per request, like `coach.find()` — same reasoning,
same precedent.

**What a gap becomes is stored**, in the existing `questions` table, which
already has `gap`, `severity` and `status`. A job-derived question needs a
`source` column (or the existing `gap` key can carry `job:{id}:{term}`, which
is how `coach.Gap.gap_key` already namespaces itself — probably that, no
migration). Resolving works for free: `resolve_stale_questions()` closes a
question when the record answers it.

---

## 5. Surface

```
POST   /jobs                  paste a posting; deterministic parse of company/
                              title from the text where possible, all editable
GET    /jobs                  the list, with status and an open-gap count
GET    /jobs/{id}             the posting and its reading
PUT    /jobs/{id}             status, outcome, target, corrections
DELETE /jobs/{id}
GET    /jobs/{id}/reading     tier 1: term coverage and structural comparison
POST   /jobs/{id}/requirements   tier 2: model, proposes; writes nothing
POST   /jobs/{id}/questions   accept one proposed gap as a coach question
```

A **Jobs** tab. Not on the Tailor: the Tailor is a generation screen you visit
once per document, and this is a list you come back to.

The Tailor's textarea becomes a job picker with "or paste one" underneath, so
generating a résumé for a stored job stops meaning pasting the posting a
second time.

---

## 6. Phases

| # | What | Rough size |
|---|---|---|
| 1 | `jobs` table, CRUD, the tab, paste-and-keep | small |
| 2 | Tier 1 reading — term coverage + structural comparison | medium |
| 3 | Gaps become coach questions, namespaced by job | small |
| 4 | Tailor takes a `job_id`; `documents.job_id` + backfill | medium, fiddly |
| 5 | Tier 2 model requirements, opt-in per job | medium |

1–3 are the feature. 4 is tidying that will feel overdue by then. 5 is a
decision to take later with a real screen in front of you.

---

## 7. Questions I need answered before writing any of it

1. **Tracker or lens?** Are you tracking applications you have made, or
   analyzing postings to learn what your record is missing? Both are
   defensible; they produce different schemas. The plan above assumes *lens
   first, light tracking attached* — if you are actively applying to a dozen
   places this quarter, that is the wrong emphasis.

2. **Deterministic only, or is Tier 2 wanted?** Related: how much do you
   trust a model to say "you have not evidenced this"? My instinct is that
   Tier 1 will surprise you enough that Tier 2 stops feeling necessary, but
   that is a guess.

3. **Should a job gap become a coach question automatically, or only when
   accepted?** Automatic is less friction and risks a question queue full of
   noise from one badly-written posting. Accepting is consistent with
   everything else in this section.

4. **Postings for jobs you will not apply to.** Reading three postings for the
   role you want *next* is arguably the highest-value use of this whole
   feature and has nothing to do with applying. If that is a real use, status
   needs a value that is not on an application pipeline at all — `reference`,
   say.

5. **How much does the existing `job_text` matter?** If you are content for
   old documents to keep their pasted copy and only new ones to link, phase 4
   gets much smaller.
