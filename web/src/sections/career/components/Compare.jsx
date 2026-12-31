import { useCallback, useEffect, useState } from 'react';
import { career } from '../../../shared/api.js';
import DropFile from './DropFile.jsx';
import Fold from '../../../shared/Fold.jsx';

/**
 * An old résumé against the record.
 *
 * Its own tab because of how long it takes. Five résumés at twenty-five
 * bullets each is a hundred and twenty-five comparisons — not a sitting, and
 * not something to put in a card underneath the coach. A run is stored, every
 * row has a status, and you work through it over evenings.
 *
 * Nothing here changes the record. Each row is read, and the text that goes in
 * is the text in the box when you press the button — which may be the paper's
 * wording, or yours.
 */

const VERDICTS = {
  conflict: {
    label: 'Disagrees',
    blurb: 'The same claim, carrying a figure the record disagrees with or no longer has.',
  },
  missing: {
    label: 'Not in the record',
    blurb: 'Nothing in the record resembles this. Usually the reason to do this at all.',
  },
  changed: {
    label: 'Reworded',
    blurb: 'Recognizably the same claim, said differently. Sometimes the older wording is better.',
  },
  present: {
    label: 'Already said',
    blurb: 'Already in the record, said the same way. Nothing to do.',
  },
};

const ORDER = ['conflict', 'missing', 'changed', 'present'];

export default function Compare({ data, onChanged }) {
  const [runs, setRuns] = useState([]);
  const [openId, setOpenId] = useState(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setRuns((await career.get('/compare')).imports || []);
      setError('');
    } catch (err) {
      setError(err.message || 'Could not read the comparisons.');
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const roles = (data.roles || []).filter((r) => !r.archived);
  // Archived roles too: a claim that was accepted is in the record wherever it sits.
  const record = (data.roles || []).flatMap(
    (r) => (r.achievements || []).map((a) => ({ id: a.id, body: a.body, role_id: r.id })));

  return (
    <section className="career-panel">
      <StartOne
        onStarted={async (run) => { await load(); setOpenId(run.id); }}
        onError={setError}
      />
      {error && <p className="career-error">{error}</p>}

      {runs.length > 0 && (
        <Fold id="career:comparisons" title="Comparisons" className="career-card">
          <ul className="career-list">
            {runs.map((run) => (
              <RunRow
                key={run.id}
                run={run}
                open={openId === run.id}
                onToggle={() => setOpenId(openId === run.id ? null : run.id)}
                onChanged={load}
              />
            ))}
          </ul>
        </Fold>
      )}

      {openId && (
        <Review
          importId={openId}
          roles={roles}
          record={record}
          onChanged={async () => { await load(); await onChanged(); }}
        />
      )}
    </section>
  );
}

function StartOne({ onStarted, onError }) {
  const [label, setLabel] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    try {
      const created = await career.post('/compare', { label, body });
      setBody('');
      setLabel('');
      await onStarted(created);
    } catch (err) {
      onError(err.message || 'Could not compare that.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Fold id="career:compare-an-old-r-sum" title="Compare an old résumé" className="career-card">
      <p className="career-note">
        Paste one you sent years ago. Nobody writes a bullet about work they did
        not do, and nobody remembers which bullets they dropped for space — so
        an old version is the best available record of what you have stopped
        mentioning. Headings, dates and contact lines are skipped.
      </p>
      <p className="career-note">
        No model is involved. The comparison is word overlap and arithmetic on
        the figures, so it gives the same answer twice.
      </p>
      <label className="career-field wide">
        <span>What is it</span>
        <input
          autoComplete="off"
          type="text"
          value={label}
          placeholder="2019 résumé"
          onChange={(e) => setLabel(e.target.value)}
        />
      </label>
      {/* The file rather than a paste, because copying out of a PDF loses the
          line breaks and the claim splitter reads lines. The name fills the
          label if you have not typed one — it is almost always right. */}
      <DropFile
        label="Read a résumé file"
        hint="PDF or Word — or paste below"
        onText={(text, found) => {
          setBody(text);
          if (!label.trim() && found?.filename) {
            setLabel(found.filename.replace(/\.[^.]+$/, ''));
          }
        }}
      />
      <textarea
        rows={8}
        value={body}
        aria-label="Another résumé, or an old record"
        placeholder="Paste the whole thing…"
        onChange={(e) => setBody(e.target.value)}
      />
      <div className="career-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || body.trim().length < 120}
          onClick={run}
        >
          {busy ? 'Comparing…' : 'Compare it'}
        </button>
        <span className="career-note">Nothing is added to your record by this.</span>
      </div>
    </Fold>
  );
}

function RunRow({ run, open, onToggle, onChanged }) {
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState('');
  const left = Number(run.pending || 0);
  const conflicts = Number(run.conflicts || 0);

  async function remove() {
    setError('');
    try {
      await career.del(`/compare/${run.id}`);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not delete it.');
    }
  }

  return (
    <li className="career-row">
      <div>
        <p className="career-row-title">{run.label || 'Untitled comparison'}</p>
        <p className="career-row-meta">
          {(run.created_at || '').slice(0, 10)}
          {' · '}
          {left > 0 ? `${left} of ${run.claims} left to review` : `all ${run.claims} reviewed`}
          {conflicts > 0 && (
            <span className="career-badge conflict">{conflicts} disagree</span>
          )}
        </p>
        {error && <p className="career-error" role="alert">{error}</p>}
      </div>
      <div className="career-row-actions">
        {confirming ? (
          <>
            <button type="button" className="btn btn-danger" onClick={remove}>
              Delete the review
            </button>
            <button type="button" className="btn" onClick={() => setConfirming(false)}>
              Keep it
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn" aria-expanded={open} onClick={onToggle}>
              {open ? 'Close' : 'Review'}
            </button>
            {/* What was accepted stays. Deleting the review does not delete
                the claims it built — they are yours now. */}
            <button type="button" className="btn" onClick={() => setConfirming(true)}>
              Remove
            </button>
          </>
        )}
      </div>
    </li>
  );
}

function Review({ importId, roles, record, onChanged }) {
  const [run, setRun] = useState(null);
  const [showing, setShowing] = useState('open');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setRun(await career.get(`/compare/${importId}`));
    } catch (err) {
      setError(err.message || 'Could not read that comparison.');
    }
  }, [importId]);

  useEffect(() => { load(); }, [load]);

  async function refresh() {
    await load();
    await onChanged();
  }

  if (error) return <div className="career-card"><p className="career-error">{error}</p></div>;
  if (!run) return <div className="career-card"><p className="career-note">Reading…</p></div>;

  const claims = run.claims || [];
  const open = claims.filter((c) => c.status === 'pending');
  const done = claims.filter((c) => c.status !== 'pending');
  const shown = showing === 'open'
    ? open
    : showing === 'done' ? done : open.filter((c) => c.verdict === showing);

  const counts = ORDER.map((v) => [v, open.filter((c) => c.verdict === v).length]);

  return (
    <Fold id="career:run-label-untitled-comparison" title={<>{run.label || 'Untitled comparison'}</>} className="career-card">
      <p className="career-note">
        {open.length} still to review, {done.length} done. Most interesting first.
      </p>

      <div className="career-badges">
        <Chip on={showing === 'open'} onClick={() => setShowing('open')}>
          Everything open ({open.length})
        </Chip>
        {counts.filter(([, n]) => n > 0).map(([verdict, n]) => (
          <Chip key={verdict} on={showing === verdict} onClick={() => setShowing(verdict)}>
            {VERDICTS[verdict].label} ({n})
          </Chip>
        ))}
        <Chip on={showing === 'done'} onClick={() => setShowing('done')}>
          Reviewed ({done.length})
        </Chip>
      </div>

      {showing !== 'open' && showing !== 'done' && (
        <p className="career-note">{VERDICTS[showing].blurb}</p>
      )}

      {shown.length === 0 ? (
        <p className="career-note">Nothing here.</p>
      ) : (
        <ul className="career-list">
          {shown.map((claim) => (
            <ClaimRow key={claim.id} claim={claim} roles={roles} record={record} onChanged={refresh} />
          ))}
        </ul>
      )}
    </Fold>
  );
}

function Chip({ on, onClick, children }) {
  return (
    <button
      type="button"
      className={`career-tag toggle${on ? ' on' : ''}`}
      aria-pressed={on}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

/**
 * One comparison, and the three things you can do with it.
 *
 * The body starts as what the paper said and is editable before it is
 * accepted. That is the whole of "stored as written": what goes into the
 * record is the string in this box, not a regeneration of it and not the
 * original if you changed it.
 */
function ClaimRow({ claim, roles, record, onChanged }) {
  // What accepting this row wrote, if that is still in the record.
  const madeId = Number((claim.promoted_to || '').split(':')[1]) || null;
  const made = madeId ? record.find((a) => a.id === madeId) : null;
  const matched = record.find((a) => a.id === claim.matched_id);

  const [open, setOpen] = useState(false);
  const [body, setBody] = useState(made?.body || claim.text);
  // The role of the claim it resembles, else a question. It was the first role
  // on the list, so a 2015 line went under this year's job unless you noticed.
  const [roleId, setRoleId] = useState(() => (
    roles.some((r) => r.id === matched?.role_id) ? String(matched.role_id) : ''));
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState('');

  const reviewed = claim.status !== 'pending';

  async function act(fn) {
    setBusy(true);
    setError('');
    try {
      await fn();
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not do that.');
      setBusy(false);
    }
  }

  const accept = (payload) =>
    act(() => career.post(`/compare/claims/${claim.id}/accept`, { body, ...payload }));
  async function remove() {
    await act(() => career.del(`/achievements/${made.id}`));
    setConfirming(false);
    setBusy(false);
  }
  const setStatus = (status) =>
    act(() => career.put(`/compare/claims/${claim.id}`, { status }));

  return (
    <li className={`career-row compare ${claim.verdict}`}>
      <div>
        <p className="career-row-title">{claim.text}</p>
        <p className="career-row-meta">
          <span className={`career-badge ${claim.verdict}`}>
            {VERDICTS[claim.verdict].label}
          </span>
          {claim.matched_body && <>matches: “{claim.matched_body}” ({claim.score}%)</>}
          {reviewed && <span className="career-badge">{claim.status}</span>}
        </p>
        {error && <p className="career-error">{error}</p>}

        {open && !reviewed && (
          <div className="career-talk-detail">
            <label className="career-field wide">
              <span>What goes in the record</span>
              <textarea
                rows={3}
                value={body}
                onChange={(e) => setBody(e.target.value)}
              />
            </label>

            {made && (
              <p className="career-note">
                Already in your record as “{made.body}”. Update it, or remove it
                to file the line somewhere else.
              </p>
            )}

            {!made && roles.length > 0 && (
              <label className="career-field">
                <span>Under which role</span>
                <select value={roleId} onChange={(e) => setRoleId(e.target.value)}>
                  <option value="">Which role?</option>
                  {roles.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.company} — {r.presented_as || r.title}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <div className="career-actions">
              {made ? (
                <>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || !body.trim()}
                    onClick={() => accept({ replace_id: made.id })}
                  >
                    {busy ? 'Saving…' : 'Update that claim'}
                  </button>
                  {/* Never the claim it matched: that one was yours before this
                      review, and removing it would lose more than the line. */}
                  {made.id !== claim.matched_id && (confirming ? (
                    <>
                      <button type="button" className="btn btn-danger" disabled={busy} onClick={remove}>
                        Remove it from the record
                      </button>
                      <button type="button" className="btn" onClick={() => setConfirming(false)}>
                        Keep it
                      </button>
                    </>
                  ) : (
                    <button type="button" className="btn" onClick={() => setConfirming(true)}>
                      Remove
                    </button>
                  ))}
                </>
              ) : (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || !body.trim() || !roleId}
                  onClick={() => accept({ role_id: Number(roleId) })}
                >
                  {busy ? 'Saving…' : 'Add as a new claim'}
                </button>
              )}

              {/* Only where there is something to replace. Correcting a
                  figure means editing the claim you have, not adding a second
                  one that says something different about the same work. */}
              {!made && claim.matched_id && (
                <button
                  type="button"
                  className="btn"
                  disabled={busy || !body.trim()}
                  onClick={() => accept({ replace_id: claim.matched_id })}
                >
                  Replace the one it matched
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      <div className="career-row-actions">
        {reviewed ? (
          /* Reversible on purpose. Working through a hundred rows, the mistake
             you will make is setting aside something you meant to keep. */
          <button type="button" className="btn" disabled={busy}
                  onClick={() => setStatus('pending')}>
            Reopen
          </button>
        ) : (
          <>
            <button type="button" className="btn" aria-expanded={open}
                    onClick={() => setOpen(!open)}>
              {open ? 'Close' : 'Keep it'}
            </button>
            <button type="button" className="btn" disabled={busy}
                    onClick={() => setStatus('dismissed')}>
              Set aside
            </button>
          </>
        )}
      </div>
    </li>
  );
}
