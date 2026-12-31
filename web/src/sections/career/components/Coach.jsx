import { useCallback, useEffect, useState } from 'react';
import { career } from '../../../shared/api.js';
import DropFile from './DropFile.jsx';
import FactsFrom from './FactsFrom.jsx';
import { TalkEditor, talkFrom } from './Talks.jsx';
import Fold from '../../../shared/Fold.jsx';
import InfoHint from '../../../shared/InfoHint.jsx';
import { dayDate } from '../../../shared/time.js';

/**
 * The coach: what the record is missing, and a way to fill it in.
 *
 * Three things on one screen, in the order they are useful.
 *
 * **A reading**, not a grade. "Eleven of your twenty-five bullets say what you
 * were responsible for rather than what changed" is a sentence you can act on.
 * "Your résumé scores 72" is not, and invites arguing with the number instead
 * of fixing the bullets.
 *
 * **Questions**, computed from the record rather than asked of a model. The
 * gaps are arithmetic — a role with no outcome, a target with no opening, a
 * claim tagged to nothing — so they are specific in a way "tell me about your
 * greatest achievement" never is.
 *
 * **Notes**, which is where anything you write lands first. An answer is
 * usually a paragraph and a bullet is a sentence, so shaping one into the other
 * is a separate step you take deliberately — and the rewrite is a proposal
 * until you accept it.
 */
export default function Coach({ data, onChanged }) {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setState(await career.get('/coach'));
      setError('');
    } catch (err) {
      setError(err.message || 'Could not read the record.');
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function refresh() {
    await load();
    await onChanged();
  }

  if (error) return <div className="career-card"><p className="career-error">{error}</p></div>;
  if (!state) return <div className="career-card"><p className="career-note">Reading&hellip;</p></div>;

  return (
    // In the phone's order throughout. From Large (styles.css, .career-board)
    // the cards pair up side by side, the gaps table keeps the full width its
    // nine columns need, and the questions go two to a row; below Large, one
    // column as before.
    <section className="career-panel">
      <div className="career-board">
        <Reading
          reading={state.reading}
          stale={state.stale}
          unshaped={state.unshaped}
        />
        <Arc arc={state.arc} />
      </div>
      <Coverage coverage={state.coverage} facets={state.facets} />
      <div className="career-board">
        <Source roles={data.roles} onDone={refresh} />
        <Digest />
      </div>
      <Questions questions={state.questions} roles={data.roles} onDone={refresh} />
      <div className="career-board">
        <Capture roles={data.roles} onDone={refresh} />
        <Notes notes={state.notes} roles={data.roles} onDone={refresh} />
      </div>
    </section>
  );
}

function Reading({ reading, stale, unshaped }) {
  const shortfall = reading.without_outcome;
  return (
    <Fold id="career:what-the-record-says" title="What the record says" className="career-card">
      <p className="career-note">
        {reading.bullets} claims across {reading.roles} roles.{' '}
        {shortfall > 0 ? (
          <>
            <strong className="career-count-warn">{shortfall}</strong> of them say what you
            were responsible for rather than what changed.
          </>
        ) : (
          <>Every one of them says what changed.</>
        )}
      </p>
      {/* The two things only visible over time, and the reason the monthly
          nudge exists at all: a figure nobody has reconfirmed, and something
          captured and never turned into anything. Neither is a gap in the
          record — both are the record quietly going out of date. */}
      {(stale?.length > 0 || unshaped > 0) && (
        <ul className="career-drift">
          {unshaped > 0 && (
            <li>
              {unshaped} note{unshaped === 1 ? '' : 's'} captured and not yet
              shaped into anything.
            </li>
          )}
          {stale?.length > 0 && (
            <li>
              {stale.length} figure{stale.length === 1 ? '' : 's'} last confirmed
              over {Math.min(...stale.map((s) => s.months))} months ago, still
              being asserted.
            </li>
          )}
        </ul>
      )}

      <dl className="career-stats reading">
        <div><dt>with an outcome</dt><dd>{reading.with_outcome}</dd></div>
        <div className={reading.without_outcome ? 'warn' : undefined}>
          <dt>remit only</dt><dd>{reading.without_outcome}</dd>
        </div>
        <div className={reading.unverified ? 'warn' : undefined}>
          <dt>unverified</dt><dd>{reading.unverified}</dd>
        </div>
        <div className={reading.untagged ? 'warn' : undefined}>
          <dt>untagged</dt><dd>{reading.untagged}</dd>
        </div>
        <div className={reading.thin_roles ? 'warn' : undefined}>
          <dt>thin roles</dt><dd>{reading.thin_roles}</dd>
        </div>
      </dl>
    </Fold>
  );
}

/**
 * The shape of the whole thing.
 *
 * Every other panel reads one role or one bullet. A career has a through-line
 * neither can see — what got bigger, what you kept choosing, how long each
 * stint ran — and it is the part a person is worst at describing about
 * themselves, because they lived it one job at a time.
 *
 * Threads are the useful half. "Salesforce runs through three roles over six
 * years" is a sentence nobody writes about their own career and every reader
 * would want in the first paragraph.
 */
function Arc({ arc }) {
  if (!arc || !arc.roles?.length) return null;
  const years = arc.span ? `${arc.span.from}–${arc.span.to}` : '';

  return (
    <Fold id="career:the-shape-of-it" title="The shape of it" className="career-card">
      <p className="career-note">
        {arc.roles.length} roles, {years}.{' '}
        {arc.gaps.length === 0
          ? 'The history is contiguous — nothing to explain.'
          : `${arc.gaps.length} break${arc.gaps.length === 1 ? '' : 's'} worth a sentence.`}
      </p>

      <ol className="career-arc">
        {arc.roles.map((r) => (
          <li key={r.role_id} className={r.current ? 'current' : undefined}>
            <span className="career-arc-months">
              {r.months == null ? '—' : `${r.months} mo`}
            </span>
            <span className="career-arc-where">{r.where}</span>
            {/* Short stints are marked here rather than only asked about, so
                the pattern is visible at a glance — one is a story, three is
                a different story. */}
            {arc.short.some((s) => s.role_id === r.role_id) && (
              <span className="career-badge warn">short</span>
            )}
          </li>
        ))}
      </ol>

      {arc.threads.length > 0 && (
        <>
          <p className="career-badge-label" style={{ marginTop: 14 }}>
            Runs through more than one role
          </p>
          <div className="career-badges">
            {arc.threads.map((t) => (
              <span key={t.term} className="career-tag" title={`${t.roles} roles`}>
                {t.term} <span className="career-arc-span">{t.from}–{t.to}</span>
              </span>
            ))}
          </div>
        </>
      )}
    </Fold>
  );
}

/**
 * What has never been recorded at all.
 *
 * The questions below can only find holes in things that exist — a bullet with
 * no outcome, a role with no metric. A dimension never mentioned is invisible
 * to them, because there is nothing in the record to notice its absence. This
 * grid is the other half, and on the real imported history it was blank in 32
 * of 72 cells.
 *
 * A grid rather than a list because the shape is the information: one sparse
 * row is a role worth an evening, one sparse column is a habit.
 */
function Coverage({ coverage, facets }) {
  if (!coverage?.length || !facets?.length) return null;
  const blank = coverage.reduce(
    (n, row) => n + facets.filter((f) => !row.facets[f.key]).length, 0);

  return (
    <Fold
      id="career:what-is-not-there"
      title="What is not there"
      className="career-card"
      aside={(
        <InfoHint label="About the coverage grid" title="Reading the grid">
          <p>
            A sparse row is one role worth an evening; a sparse column is
            something you never think to write down.
          </p>
        </InfoHint>
      )}
    >
      <p className="career-note">
        {blank} of {coverage.length * facets.length} role-and-dimension pairs have nothing recorded.
      </p>
      {/* Focusable, so a keyboard can scroll the table sideways on a phone. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="career-grid-scroll" data-scroll-hint tabIndex={0} role="region" aria-label="What is recorded, by role">
        <table className="career-grid">
          <thead>
            <tr>
              <th scope="col">Role</th>
              {facets.map((f) => (
                <th key={f.key} scope="col"><span>{f.label}</span></th>
              ))}
            </tr>
          </thead>
          <tbody>
            {coverage.map((row) => (
              <tr key={row.role_id}>
                <th scope="row">
                  {row.company}
                  <span className="career-row-meta">{row.title}</span>
                </th>
                {facets.map((f) => (
                  <td key={f.key} className={row.facets[f.key] ? 'on' : 'off'}>
                    <span className="visually-hidden">
                      {row.facets[f.key] ? 'recorded' : 'nothing recorded'}
                    </span>
                    <i aria-hidden="true" />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Fold>
  );
}

/**
 * Read something already written, and offer the facts in it.
 *
 * The material that makes a record deep is usually not in your head — it is in
 * a performance review, a recommendation, an interview transcript, a
 * conference abstract. Somebody else already wrote down the things you do not
 * think of as achievements.
 */
function Source({ roles, onDone }) {
  const [body, setBody] = useState('');
  // The PDF the box was read from, while the box still holds just that.
  const [pdf, setPdf] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [url, setUrl] = useState('');
  const [found, setFound] = useState(null);
  const [filing, setFiling] = useState(false);
  const [filed, setFiled] = useState(false);

  /** Fetch one page and show what is on it. Costs a request, not a model call
   *  — mining it for facts is the separate button below, so nothing is spent
   *  before anyone has looked at what came back. */
  async function readUrl() {
    setBusy(true);
    setError('');
    setFound(null);
    setFiling(false);
    setFiled(false);
    try {
      const f = await career.post('/sources/read', { url });
      setFound(f);
      if (f.text) { setBody(f.text); setPdf(null); }
    } catch (err) {
      setError(err.message || 'Could not read that link.');
    } finally {
      setBusy(false);
    }
  }

  /** File it as a talk, as corrected in the same editor Talks uses. Separate
   *  from reading it, because a piece is worth recording whether or not there
   *  is a transcript to mine. */
  async function fileIt(draft) {
    setBusy(true);
    setError('');
    try {
      await career.post('/talks', draft);
      setFiling(false);
      setFiled(true);
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not file it.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Fold
      id="career:read-something-you-already-have"
      title="Read something you already have"
      className="career-card"
      aside={(
        <InfoHint label="How reading a source works" title="Mining existing material">
          <p>
            Paste a link and it reads the page; paste text and it reads that — a
            performance review, recommendation, interview transcript, or
            conference abstract. Nothing is added to your record until you keep
            each fact, one at a time, with its source phrase.
          </p>
        </InfoHint>
      )}
    >
      <div className="career-url-row">
        <input
          autoComplete="off"
          type="url"
          value={url}
          placeholder="…or paste a link to an interview, article or video"
          aria-label="A link to read"
          onChange={(e) => { setUrl(e.target.value); setError(''); }}
          onKeyDown={(e) => { if (e.key === 'Enter' && url.trim()) readUrl(); }}
        />
        <button type="button" className="btn" disabled={busy || !url.trim()} onClick={readUrl}>
          {busy ? 'Reading…' : 'Read link'}
        </button>
      </div>
      {error && <p className="career-error">{error}</p>}

      {found && (
        <div className="career-found">
          <p className="career-row-title">{found.title || '(no title found)'}</p>
          <p className="career-row-meta">
            <span className="career-badge">{found.kind}</span>
            {found.venue}
            {found.happened_on && <> · {dayDate(found.happened_on)}</>}
            {/* An offset into the video ("1:02:03"), not a date. */}
            {found.starts_at && <> · from {found.starts_at}</>}
          </p>
          {/* The honest half. YouTube gives a title and a channel and no
              transcript, and most recorded interviews are video — so this says
              what is missing rather than handing back an empty extraction that
              looks like the model failed. */}
          {found.note && <p className="career-note career-found-note">{found.note}</p>}
          <div className="career-actions">
            {found.already_recorded ? (
              <span className="career-note">Already in your talks.</span>
            ) : !filing && (
              <button type="button" className="btn btn-primary" disabled={busy || filed} onClick={() => setFiling(true)}>
                {filed ? 'Filed' : 'Add to talks'}
              </button>
            )}
          </div>
          {filing && (
            <TalkEditor talk={talkFrom(found)} roles={roles} busy={busy} onSave={fileIt} saveLabel="Add it" fromPage />
          )}
        </div>
      )}

      <textarea
        rows={5}
        value={body}
        aria-label="The document’s text"
        placeholder="Paste the whole document, or a transcript…"
        onChange={(e) => { setBody(e.target.value); setPdf(null); setError(''); }}
      />
      {/* A review or a recommendation that exists as a PDF: its text comes into
          the box to look at, and the PDF itself is what Claude reads. */}
      <DropFile
        label="Read a document file"
        hint="A PDF, .docx or .txt"
        onText={(text, payload, file) => { setBody(text); setPdf(payload?.kind === 'pdf' ? file : null); }}
      />
      {/* The extract-and-accept flow itself lives in one component, shared
          with the talk editor. Two copies of an accept step is two places for
          it to quietly stop being one. */}
      <FactsFrom body={body} roles={roles} onDone={onDone} pdf={pdf} />
    </Fold>
  );
}

function Questions({ questions, roles, onDone }) {
  const [activeId, setActiveId] = useState(null);
  const [drafts, setDrafts] = useState({});
  // A saved answer's follow-ups, by question. Held here, not in Question, because Question
  // remounts on every Previous and Skip: kept there, stepping away and back reopened an
  // answered question as an empty box, ready to be answered twice. A save that lands after
  // stepping away still reaches its own question.
  const [answered, setAnswered] = useState({});

  if (!questions.length) {
    return (
      <div className="career-verdict ok">
        <strong>Nothing outstanding.</strong> Every gap the record can see has been
        answered or set aside.
      </div>
    );
  }

  const found = activeId ? questions.findIndex((q) => q.id === activeId) : -1;
  const activeIndex = found >= 0 ? found : 0;
  const current = questions[activeIndex];
  const step = (delta) => {
    if (questions.length <= 1) return;
    const next = (activeIndex + delta + questions.length) % questions.length;
    setActiveId(questions[next].id);
  };
  const clearDraftAndDone = (id) => () => {
    setDrafts((prev) => {
      if (!(id in prev)) return prev;
      const next = { ...prev };
      delete next[id];
      return next;
    });
    return onDone();
  };

  return (
    <Fold id="career:worth-answering" title="Worth answering" count={questions.length} className="career-card">
      <p className="career-note">
        Computed from your record, hardest-hitting first. One question at a time —
        shaping it into a bullet comes later.
      </p>
      <div className="career-triage-head">
        <div className="career-triage-meta">
          <span className="career-triage-pos">
            Question {activeIndex + 1} of {questions.length}
          </span>
          {questions.length > 1 && (
            <div className="career-triage-nav">
              <button
                type="button"
                className="btn btn-ghost"
                aria-label="Previous question"
                onClick={() => step(-1)}
              >
                ‹ Previous
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                aria-label="Skip to next question"
                onClick={() => step(1)}
              >
                Skip ›
              </button>
            </div>
          )}
        </div>
        <div className="career-triage-bar" aria-hidden="true">
          <span
            className="career-triage-fill"
            style={{ transform: `scaleX(${(activeIndex + 1) / questions.length})` }}
          />
        </div>
      </div>
      <div className="career-triage-stage">
        <Question
          key={current.id}
          question={current}
          roles={roles}
          draft={drafts[current.id] || ''}
          onDraft={(text) => setDrafts((prev) => ({ ...prev, [current.id]: text }))}
          followUps={answered[current.id] || null}
          onAnswered={(list) => setAnswered((prev) => ({ ...prev, [current.id]: list }))}
          onDone={clearDraftAndDone(current.id)}
        />
      </div>
    </Fold>
  );
}

function Question({ question, roles, draft, onDraft, followUps, onAnswered, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  /**
   * Saving an answer does not refresh the screen.
   *
   * It would be the obvious thing, and it is wrong: the moment to ask "how
   * long did that take" is while the answer is still in mind, and a reload
   * puts the follow-up on a page you come back to on Thursday. So the answer
   * is saved, the question stays where it is, and what a listener would ask
   * next appears underneath it.
   */
  async function saveAnswer() {
    setBusy(true);
    setError('');
    try {
      const r = await career.post(`/coach/questions/${question.id}/answer`,
        { body: draft, role_id: question.role_id });
      onDraft('');
      onAnswered(r.follow_ups || []);
    } catch (err) {
      setError(err.message || 'Could not save that.');
    } finally {
      setBusy(false);
    }
  }

  async function send(path, body) {
    setBusy(true);
    setError('');
    try {
      await career.post(path, body);
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not save that.');
      setBusy(false);
    }
  }

  const role = roles.find((r) => r.id === question.role_id);

  if (followUps) {
    return (
      <div className="career-question answered">
        <p className="career-row-meta">Saved. {followUps.length > 0 && 'And then:'}</p>
        {followUps.length === 0 ? (
          <div className="career-actions">
            <span className="career-note">
              That answer covered everything worth asking about.
            </span>
            <button type="button" className="btn" onClick={onDone}>
              Next question
            </button>
          </div>
        ) : (
          <FollowUpChain
            followUps={followUps}
            roleId={question.role_id}
            onDone={onDone}
          />
        )}
      </div>
    );
  }

  return (
    <div className="career-question">
      <p className="career-question-body">{question.body}</p>
      {role && <p className="career-row-meta">{role.company}</p>}
      <textarea
        rows={4}
        aria-label="Your answer"
        value={draft}
        placeholder="However it comes out — full sentences are not the point yet."
        onChange={(e) => { onDraft(e.target.value); setError(''); }}
      />
      <div className="career-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || !draft.trim()}
          onClick={saveAnswer}
        >
          Save answer
        </button>
        <button
          type="button"
          className="btn"
          disabled={busy}
          onClick={() => send(`/coach/questions/${question.id}/dismiss`, {})}
        >
          Not this one
        </button>
        {error && <span className="career-error">{error}</span>}
      </div>
    </div>
  );
}

/**
 * One follow-up at a time, and the next one comes from the last answer.
 *
 * Not a list of three boxes: three questions on screen is a form, and a form
 * gets one-word answers or gets abandoned. One question, then whatever is
 * still missing after you answer it, is a conversation — and it ends on its
 * own when nothing is left to ask.
 */
function FollowUpChain({ followUps, roleId, onDone }) {
  const [queue, setQueue] = useState(followUps);
  const [answer, setAnswer] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const current = queue[0];
  if (!current) {
    return (
      <div className="career-actions">
        <span className="career-note">Nothing else to ask about that one.</span>
        <button type="button" className="btn" onClick={onDone}>
          Next question
        </button>
      </div>
    );
  }

  async function answerIt() {
    setBusy(true);
    setError('');
    try {
      const r = await career.post('/coach/follow-up', { body: answer, role_id: roleId });
      setAnswer('');
      // What is still missing after *this* answer, not the rest of the
      // original list — the earlier queue was computed against a paragraph
      // that has since grown.
      setQueue(r.follow_ups || []);
    } catch (err) {
      setError(err.message || 'Could not save that.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="career-followup">
      <p className="career-question-body">{current.body}</p>
      <textarea
        rows={2}
        value={answer}
        aria-label="Your answer"
        placeholder="A sentence is plenty."
        onChange={(e) => { setAnswer(e.target.value); setError(''); }}
      />
      <div className="career-actions">
        <button type="button" className="btn btn-primary" disabled={busy || !answer.trim()} onClick={answerIt}>
          Save
        </button>
        <button
          type="button"
          className="btn"
          disabled={busy}
          onClick={() => setQueue(queue.slice(1))}
        >
          Skip
        </button>
        <button type="button" className="btn" disabled={busy} onClick={onDone}>
          Done with this
        </button>
        {error && <span className="career-error">{error}</span>}
      </div>
    </div>
  );
}

function Capture({ roles, onDone }) {
  const [body, setBody] = useState('');
  const [roleId, setRoleId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function add() {
    setBusy(true);
    setError('');
    try {
      await career.post('/notes', { body, role_id: roleId ? Number(roleId) : null });
      setBody('');
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not keep that.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Fold
      id="career:something-to-add"
      title="Something to add"
      className="career-card"
      aside={(
        <InfoHint label="About quick career notes" title="Low-friction capture">
          <p>
            A media interview, a responsibility you remembered, or a paragraph
            from a review. No date or evidence level required up front.
          </p>
        </InfoHint>
      )}
    >
      <textarea
        rows={3}
        value={body}
        aria-label="Your note"
        placeholder="Paste or type anything worth keeping…"
        onChange={(e) => setBody(e.target.value)}
      />
      <div className="career-actions">
        <select value={roleId} onChange={(e) => setRoleId(e.target.value)} aria-label="Which role this is about">
          <option value="">Not sure which role</option>
          {roles.filter((r) => !r.archived).map((r) => (
            <option key={r.id} value={r.id}>{r.company} — {r.presented_as || r.title}</option>
          ))}
        </select>
        <button type="button" className="btn btn-primary" disabled={busy || !body.trim()} onClick={add}>
          Keep it
        </button>
        {error && <span className="career-error" role="alert">{error}</span>}
      </div>
    </Fold>
  );
}

function Notes({ notes, roles, onDone }) {
  if (!notes.length) return null;
  return (
    <Fold id="career:unshaped" title="Unshaped" className="career-card">
      <p className="career-note">
        {notes.length} note{notes.length === 1 ? '' : 's'} waiting to become
        something. Nothing here is in your résumé yet.
      </p>
      {notes.map((note) => (
        <Note key={note.id} note={note} roles={roles} onDone={onDone} />
      ))}
    </Fold>
  );
}

function Note({ note, roles, onDone }) {
  const [result, setResult] = useState(null);
  // The note's own words to begin with: a note already worth keeping should not
  // need a model call before it can be kept.
  const [chosen, setChosen] = useState(note.body);
  // Whether the box holds a model's sentence, edited since or not: a suggestion,
  // or a note that was itself drawn out of a document.
  const drawn = note.words_from === 'document';
  const [suggested, setSuggested] = useState(drawn);
  const [confidence, setConfidence] = useState('remembered');
  const [roleId, setRoleId] = useState(note.role_id ? String(note.role_id) : '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  function pick(text) {
    setChosen(text);
    setSuggested(drawn || text !== note.body);
  }

  function type(text) {
    setChosen(text);
    // Emptied and started over, or put back to the note.
    if (!text.trim()) setSuggested(false);
    else if (text === note.body) setSuggested(drawn);
  }

  async function rewrite() {
    setBusy(true);
    setError('');
    try {
      const r = await career.post(`/notes/${note.id}/propose`, { role_id: note.role_id });
      setResult(r);
      if (r.candidates[0]) pick(r.candidates[0]);
    } catch (err) {
      setError(err.message || 'Could not rewrite that.');
    } finally {
      setBusy(false);
    }
  }

  async function accept() {
    setBusy(true);
    setError('');
    try {
      await career.post(`/notes/${note.id}/promote`, {
        body: chosen,
        role_id: Number(roleId),
        // Said rather than inferred: whether the sentence being stored came
        // from a model or from you is a fact about the record, not a guess. A
        // suggestion you then edited still came from one.
        origin: suggested ? 'accepted' : 'typed',
        confidence,
      });
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not accept that.');
      setBusy(false);
    }
  }

  return (
    <div className="career-note-card">
      <p className="career-note-body">{note.body}</p>

      {result && (
        <>
          <p className="career-badge-label">Pick one, or edit it</p>
          {result.cut && <p className="career-note career-found-note">{result.cut}</p>}
          <ul className="career-candidates">
            {[...result.candidates, note.body].map((c, i) => (
              <li key={i}>
                <label>
                  <input
                    type="radio"
                    name={`c-${note.id}`}
                    checked={chosen === c}
                    onChange={() => pick(c)}
                  />
                  <span>{i === result.candidates.length ? 'The note as it is' : c}</span>
                </label>
              </li>
            ))}
          </ul>
          {/* Shown, not swallowed. A model that keeps inventing figures is
              worth knowing about, and dropping two of three candidates in
              silence looks like a model that is merely unhelpful. */}
          {result.rejected?.length > 0 && (
            <details className="career-dropped">
              <summary>{result.rejected.length} rejected for inventing something</summary>
              <ul>
                {result.rejected.map((r, i) => (
                  <li key={i}>“{r.text}” — {r.reason}</li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
      <textarea
        rows={2}
        value={chosen}
        onChange={(e) => type(e.target.value)}
        aria-label="The sentence that will be stored"
      />

      <div className="career-actions">
        {!result && (
          <button type="button" className="btn" disabled={busy} onClick={rewrite}>
            {busy ? 'Thinking…' : 'Suggest bullets'}
          </button>
        )}
        <select value={roleId} onChange={(e) => setRoleId(e.target.value)} aria-label="Which role this is about">
          <option value="">Which role?</option>
          {roles.filter((r) => !r.archived).map((r) => (
            <option key={r.id} value={r.id}>{r.company} — {r.presented_as || r.title}</option>
          ))}
        </select>
        {/* Asked, because the answer decides whether the line may open a résumé. */}
        <select value={confidence} onChange={(e) => setConfidence(e.target.value)} aria-label="What backs it up">
          <option value="remembered">remembered</option>
          <option value="estimated">estimated</option>
          <option value="documented">documented</option>
        </select>
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || !roleId || !(chosen || '').trim()}
          onClick={accept}
        >
          Add to record
        </button>
        {error && <span className="career-error">{error}</span>}
      </div>
    </div>
  );
}


/**
 * The monthly digest, read on demand.
 *
 * The route has always existed and nothing on screen reached it, so the only
 * way to know what the first of the month would say was to wait for it. That
 * is a bad property for the one message the app sends unprompted: a digest you
 * cannot preview is a digest you cannot tell is wrong.
 *
 * Behind a button rather than on load. It re-reads the whole record, every
 * note and every question, and the coach screen above already answers "what
 * should I do now" — this answers the narrower "what is it about to tell me".
 */
function Digest() {
  const [digest, setDigest] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function run() {
    setBusy(true);
    setError('');
    try {
      setDigest(await career.get('/review'));
    } catch (err) {
      setError(err.message || 'Could not run it.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Fold id="career:this-month-s-digest" title={<>This month&rsquo;s digest</>} className="career-card">
      <p className="career-note">
        The same message the scheduled job sends, run now — including the
        things only visible over time: a figure going stale, notes captured and
        never shaped.
      </p>
      <div className="career-actions">
        <button type="button" className="btn" disabled={busy} onClick={run}>
          {busy ? 'Reading the record…' : digest ? 'Run it again' : 'Show me'}
        </button>
        {error && <span className="career-error">{error}</span>}
      </div>

      {digest && (
        <div className="career-digest">
          {/* The message verbatim, because what is worth checking is the
              wording that actually gets sent, not a second rendering of the
              same counts. */}
          {(digest.message || '').split('\n').filter(Boolean).map((line, i) => (
            <p key={i}>{line}</p>
          ))}
          {!(digest.message || '').trim() && (
            <p className="career-note">
              Nothing worth sending this month — which is the digest working,
              not the digest broken.
            </p>
          )}
        </div>
      )}
    </Fold>
  );
}
