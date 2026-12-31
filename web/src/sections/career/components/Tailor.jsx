import { useCallback, useEffect, useState } from 'react';
import { career } from '../../../shared/api.js';
import { PROBLEM_LABELS, describeProblem, todayIso } from '../lib.js';
import Fold from '../../../shared/Fold.jsx';
import { dayDate } from '../../../shared/time.js';

/**
 * Paste a posting, see what the record says you should lead with.
 *
 * The screen is arranged around one idea: the interesting output is not the
 * résumé, it is the *disagreement* between what was selected and what the
 * database will vouch for. So problems are shown above the document rather
 * than below it, and a failing document is still rendered — it names which
 * claim drifted, which is the most useful thing this app can say.
 *
 * There is no "fix it for me". Every problem here is resolved by editing the
 * record or changing the selection, both of which are decisions about what is
 * true rather than about what reads well.
 */
export default function Tailor({ data }) {
  const [jobText, setJobText] = useState('');
  const [targetKey, setTargetKey] = useState('');
  const [allowInternal, setAllowInternal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [company, setCompany] = useState('');
  const [roleTitle, setRoleTitle] = useState('');
  const [saved, setSaved] = useState(null);
  const [pdf, setPdf] = useState(false);
  const [documents, setDocuments] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [template, setTemplate] = useState('classic');

  const loadDocuments = useCallback(
    () => career.get('/documents').then((r) => setDocuments(r.documents || [])).catch(() => {}),
    []);

  // Once. Asked again after every save, it put the layout back to the default,
  // so the next version was stored in one nobody had chosen.
  useEffect(() => {
    career.get('/pdf-available').then((r) => setPdf(!!r.available)).catch(() => setPdf(false));
    career.get('/templates')
      .then((r) => { setTemplates(r.templates || []); setTemplate(r.default || 'classic'); })
      .catch(() => {});
  }, []);
  useEffect(() => { loadDocuments(); }, [saved, loadDocuments]);

  async function generate() {
    setBusy(true);
    setError('');
    setResult(null);
    setSaved(null);
    try {
      setResult(await career.post('/tailor', {
        job_text: jobText,
        target_key: targetKey || null,
        allow_internal: allowInternal,
      }));
    } catch (err) {
      setError(err.message || 'Could not tailor that.');
    } finally {
      setBusy(false);
    }
  }

  // What Save stores. Once stored, the button rests until any of it changes: every save is a new
  // copy on the server, so a second tap on "Saved" kept the same one twice.
  const version = result && {
    document: result.document,
    company,
    role_title: roleTitle,
    job_text: jobText,
    allow_internal: allowInternal,
    template,
  };
  const stored = saved && version && saved.as === JSON.stringify(version) ? saved : null;

  async function save() {
    setBusy(true);
    setError('');
    try {
      const made = await career.post('/documents', version);
      setSaved({ ...made, as: JSON.stringify(version) });
    } catch (err) {
      setError(err.message || 'Could not save it.');
    } finally {
      setBusy(false);
    }
  }

  const byId = Object.fromEntries(
    (data.roles || []).flatMap((r) => (r.achievements || []).map((a) => [a.id, { a, role: r }])),
  );

  return (
    <section className="career-panel">
      <Fold id="career:tailor-to-a-posting" title="Tailor to a posting" className="career-card">
        <p className="career-note">
          The model picks and orders; it never writes. Every line below is read
          back out of your record.
        </p>

        <textarea
          rows={8}
          value={jobText}
          aria-label="Job posting"
          placeholder="Paste the job posting…"
          onChange={(e) => { setJobText(e.target.value); setError(''); }}
        />

        <div className="career-fields" style={{ marginTop: 12 }}>
          <label className="career-field">
            <span>Pitch it as</span>
            <select value={targetKey} onChange={(e) => setTargetKey(e.target.value)}>
              <option value="">No particular lane</option>
              {(data.targets || []).map((t) => (
                <option key={t.key} value={t.key}>{t.label}</option>
              ))}
            </select>
          </label>
          <label className="career-field">
            <span>Company</span>
            <input autoComplete="off" type="text" value={company} onChange={(e) => setCompany(e.target.value)} />
          </label>
          <label className="career-field">
            <span>Role</span>
            <input autoComplete="off" type="text" value={roleTitle} onChange={(e) => setRoleTitle(e.target.value)} />
          </label>
        </div>

        <label className="career-checkbox">
          <input
            type="checkbox"
            checked={allowInternal}
            onChange={(e) => setAllowInternal(e.target.checked)}
          />
          {/* Off by default and stated rather than implied: a default that
              leaks does it quietly, once, into something already sent. */}
          <span>
            Allow claims marked <strong>internal</strong> — they are excluded
            from the candidate list unless this is on
          </span>
        </label>

        <div className="career-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || jobText.trim().length < 40}
            onClick={generate}
          >
            {busy ? 'Working…' : 'Tailor'}
          </button>
          {error && <span className="career-error">{error}</span>}
        </div>
      </Fold>

      {result && (
        <>
          <Problems problems={result.problems} byId={byId} />

          <div className="career-card">
            <div className="career-result-head">
              <h2>Selected</h2>
              <span className="career-note">
                {result.document.bullets.length} of {result.considered} considered
                {' · '}via {result.provider}
                {result.dropped?.length > 0 && ` · ${result.dropped.length} discarded`}
              </span>
            </div>

            {result.cut && <p className="career-note career-found-note">{result.cut}</p>}

            {result.document.summary && (
              <p className="career-selected-summary">{result.document.summary}</p>
            )}

            <ol className="career-selected">
              {result.document.bullets.map((bullet, i) => {
                const found = byId[bullet.achievement_id];
                return (
                  <li key={`${bullet.achievement_id}-${i}`}>
                    <p>{bullet.text}</p>
                    <p className="career-row-meta">
                      {found ? found.role.company : 'unknown row'}
                      {found && found.a.confidence !== 'documented' && (
                        <span className="career-badge warn">{found.a.confidence}</span>
                      )}
                    </p>
                  </li>
                );
              })}
            </ol>

            <CitedLines
              key={result.document.bullets.map((b) => b.achievement_id).join('-')}
              jobText={jobText}
              ids={result.document.bullets.map((b) => b.achievement_id)}
              allowInternal={allowInternal}
            />

            {/* Reported because a model that regularly invents ids is worth
                knowing about even on a run whose output survived. */}
            {result.dropped?.length > 0 && (
              <details className="career-dropped">
                <summary>{result.dropped.length} selection(s) discarded</summary>
                <ul>{result.dropped.map((d, i) => <li key={i}>{d}</li>)}</ul>
              </details>
            )}

            <div className="career-actions">
              <button type="button" className="btn btn-primary" disabled={busy || Boolean(stored)} onClick={save}>
                {stored ? 'Saved' : 'Save this version'}
              </button>
              {stored && (
                <>
                  <a
                    className="btn"
                    href={`/api/career/documents/${stored.id}/html`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open
                  </a>
                  {pdf && (
                    <a
                      className="btn"
                      href={`/api/career/documents/${stored.id}/pdf`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      PDF
                    </a>
                  )}
                  {!stored.verified && (
                    <span className="career-error">saved, but it did not verify</span>
                  )}
                </>
              )}
            </div>
          </div>
        </>
      )}

      <Layouts
        templates={templates}
        chosen={template}
        onChoose={setTemplate}
      />

      {documents.length > 0 && (
        <Fold id="career:generated" title="Generated" className="career-card">
          <ul className="career-list">
            {documents.map((d) => (
              <GeneratedRow
                key={d.id}
                document={d}
                templates={templates}
                pdf={pdf}
                onChanged={loadDocuments}
                onRemoved={() => { if (saved?.id === d.id) setSaved(null); }}
              />
            ))}
          </ul>
        </Fold>
      )}
    </section>
  );
}

/**
 * The cited pass (docs/specs/ai.md "Career tailoring", two passes): the lines
 * chosen above, said for this posting, each under the sentence of the record it
 * cites. The model writes these, so they are labeled and kept apart: a line
 * that cites nothing, or carries a figure or a name its sentence does not, was
 * dropped on the server, and none of them is saved or exported. The version
 * you save is still the record's own lines above.
 */
export function CitedLines({ jobText, ids, allowInternal }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [cited, setCited] = useState(null);

  async function write() {
    setBusy(true);
    setError('');
    try {
      setCited(await career.post('/tailor/cited', { job_text: jobText, ids, allow_internal: allowInternal }));
    } catch (err) {
      setError(err.message || 'Could not write those.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="career-cited" aria-labelledby="career-cited-h">
      <h3 id="career-cited-h">Said for this posting</h3>
      <p className="career-note">
        AI: each line cites the sentence of your record it rests on. Not saved or exported.
      </p>
      <div className="career-actions">
        <button type="button" className="btn" disabled={busy || !ids.length} onClick={write}>
          {busy ? 'Writing…' : cited ? 'Write them again' : 'Write cited lines'}
        </button>
        {error && <span className="career-error">{error}</span>}
      </div>
      {cited && (
        <>
          <p className="career-badge-label">{cited.claims.length} lines · via {cited.provider}</p>
          {cited.cut && <p className="career-note career-found-note">{cited.cut}</p>}
          <ol className="career-selected">
            {cited.claims.map((claim, i) => (
              <li key={i}>
                <p>{claim.text}</p>
                {claim.citations.map((c) => (
                  <p key={c.achievement_id} className="career-row-meta career-cited-source">
                    {claim.verbatim ? 'As in your record' : 'From your record'}: “{c.cited_text}”
                  </p>
                ))}
              </li>
            ))}
          </ol>
          {cited.rejected?.length > 0 && (
            <details className="career-dropped">
              <summary>{cited.rejected.length} dropped</summary>
              <ul>{cited.rejected.map((r, i) => <li key={i}>“{r.text}” — {r.reason}</li>)}</ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}

/**
 * Above the document, not below it.
 *
 * A problem list under a good-looking résumé gets scrolled past. These are the
 * reason the section exists — each one is a place where what was generated and
 * what the record vouches for came apart.
 */
function Problems({ problems, byId }) {
  if (!problems || problems.length === 0) {
    return (
      <div className="career-verdict ok">
        <strong>Verified.</strong> Every line traces to a claim in your record.
      </div>
    );
  }
  return (
    <div className="career-verdict bad">
      <strong>
        {problems.length} problem{problems.length === 1 ? '' : 's'}.
      </strong>{' '}
      This document asserts something your record does not.
      <ul>
        {problems.map((p, i) => (
          <li key={i}>
            <span className="career-badge internal">{PROBLEM_LABELS[p.code] || p.code}</span>{' '}
            {describeProblem(p, byId)}
          </li>
        ))}
      </ul>
    </div>
  );
}


/**
 * One generated document, and whether it went anywhere.
 *
 * `sent_at` has been in the schema since documents existed and nothing could
 * set it, which made the list a pile of drafts — six résumés for the same
 * company and no way to tell which one Acme actually has. That matters beyond
 * tidiness: when you later correct a figure, "which of these did I send" is
 * the question that decides whether the correction is housekeeping or a
 * conversation you need to have.
 */
function GeneratedRow({ document: doc, templates, pdf, onChanged, onRemoved }) {
  const [marking, setMarking] = useState(false);
  const [when, setWhen] = useState(() => todayIso());
  const [removing, setRemoving] = useState(false);
  // The date "Not sent" just cleared, for its Undo.
  const [cleared, setCleared] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function save(value, layout) {
    setBusy(true);
    setError('');
    try {
      await career.put(`/documents/${doc.id}`,
        // A layout goes alone: the date here may be older than one another device just recorded.
        layout === undefined ? { sent_at: value } : { template: layout });
      setMarking(false);
      if (layout === undefined) setCleared(value ? '' : doc.sent_at);
      await onChanged();
    } catch (err) {
      // The schema range-checks this column, so a typed 2026-13-01 comes back
      // as a 400 naming the constraint rather than sorting into next January.
      setError(err.message || 'Could not record that.');
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError('');
    try {
      await career.del(`/documents/${doc.id}`);
      onRemoved();
      await onChanged();
    } catch (err) {
      setRemoving(false);
      setError(err.message || 'Could not remove it.');
      // Marked sent, or removed already, on another device: show it as it is now.
      if (err.status === 409 || err.status === 404) await onChanged();
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="career-row">
      <div>
        <p className="career-row-title">
          {doc.company || 'Untitled'}{doc.role_title && ` — ${doc.role_title}`}
        </p>
        <p className="career-row-meta">
          {doc.created_at?.slice(0, 10)}
          {doc.target_key && <> · {doc.target_key}</>}
          {doc.sent_at
            ? <span className="career-badge sent">sent {dayDate(doc.sent_at)}</span>
            : <span className="career-note">not sent</span>}
          {/* The text of a stored document is fixed — it is what was sent.
              The layout is not that kind of fact, and re-reading an old
              résumé in a different design is a reasonable thing to want. */}
          {templates?.length > 0 && (
            <select
              className="career-inline-select"
              value={doc.template || 'classic'}
              aria-label="Layout"
              disabled={busy}
              onChange={(e) => save(doc.sent_at, e.target.value)}
            >
              {templates.map((t) => (
                <option key={t.key} value={t.key}>{t.label}</option>
              ))}
            </select>
          )}
          {!doc.verified && <span className="career-badge internal">unverified</span>}
        </p>
        {marking && (
          <div className="career-actions">
            <label className="career-field">
              <span>Sent on</span>
              <input
                type="date"
                value={when}
                onChange={(e) => setWhen(e.target.value)}
              />
            </label>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => save(when)}>
              {busy ? 'Saving…' : 'Record it'}
            </button>
            <button type="button" className="btn" onClick={() => setMarking(false)}>
              Cancel
            </button>
          </div>
        )}
        <div role="status">
          {cleared && !doc.sent_at && (
            <p className="career-row-meta">
              No longer marked sent {dayDate(cleared)}.
              <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => save(cleared)}>Undo</button>
            </p>
          )}
        </div>
        {error && <p className="career-error" role="alert">{error}</p>}
      </div>
      {removing && !doc.sent_at ? (
        <div className="career-row-actions">
          <button type="button" className="btn btn-danger" disabled={busy} onClick={remove}>Delete this version</button>
          <button type="button" className="btn" onClick={() => setRemoving(false)}>Keep it</button>
        </div>
      ) : (
        <div className="career-row-actions">
          {doc.sent_at ? (
            <button type="button" className="btn" disabled={busy} onClick={() => save('')}>
              Not sent
            </button>
          ) : (
            <button type="button" className="btn" onClick={() => setMarking(!marking)}>
              Mark sent
            </button>
          )}
          <a
            className="btn"
            href={`/api/career/documents/${doc.id}/html`}
            target="_blank"
            rel="noreferrer"
          >
            Open
          </a>
          {pdf && (
            <a
              className="btn"
              href={`/api/career/documents/${doc.id}/pdf`}
              target="_blank"
              rel="noreferrer"
            >
              PDF
            </a>
          )}
          {/* Not for one that went out: that row is the record of what they have. */}
          {!doc.sent_at && (
            <button type="button" className="btn" disabled={busy} onClick={() => setRemoving(true)}>
              Remove
            </button>
          )}
        </div>
      )}
    </li>
  );
}


/**
 * Seeing a layout without generating anything.
 *
 * Going through the tailor to judge a design costs a model call and gives you
 * six bullets, which is the one length at which every layout looks fine. This
 * draws your *whole* record — every live claim, every talk — so a layout is
 * judged at the length that actually breaks it.
 *
 * It is not a résumé you would send. No selection has happened and nothing has
 * been verified; it is a proof sheet, and it says so.
 */
function Layouts({ templates, chosen, onChoose }) {
  if (!templates || templates.length === 0) return null;
  const current = templates.find((t) => t.key === chosen) || templates[0];

  return (
    <Fold id="career:layout" title="Layout" className="career-card">
      <p className="career-note">
        Used for anything you generate below, and changeable on a document
        afterwards. Preview draws your whole record — not a selection — because
        a design only fails at full length.
      </p>
      <div className="career-badges">
        {templates.map((t) => (
          <button
            key={t.key}
            type="button"
            className={`career-tag toggle${t.key === chosen ? ' on' : ''}`}
            aria-pressed={t.key === chosen}
            onClick={() => onChoose(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>
      <p className="career-note">{current.blurb}</p>
      <div className="career-actions">
        <a
          className="btn"
          href={`/api/career/preview?template=${encodeURIComponent(chosen)}`}
          target="_blank"
          rel="noreferrer"
        >
          Preview it
        </a>
        <span className="career-note">
          Opens a proof sheet in a new tab. Nothing is generated or stored.
        </span>
      </div>
    </Fold>
  );
}
