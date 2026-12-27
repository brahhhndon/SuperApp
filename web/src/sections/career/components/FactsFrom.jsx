import { useState } from 'react';
import { career } from '../../../shared/api.js';

/**
 * Facts out of a document, offered one at a time.
 *
 * Lifted out of the coach's Source card because a second caller appeared: a
 * talk now keeps its transcript, and the obvious thing to do while looking at
 * a transcript is mine it. Two copies of an accept flow is two places for the
 * accept step to quietly stop being an accept step, which is the one property
 * this whole app is built around.
 *
 * Nothing here writes to the record. A fact is kept as a *note*, which is the
 * same provisional shelf a typed thought lands on — a model reading a document
 * is not a shortcut past the accept step, it is a faster way to reach it.
 *
 * `pdf`: the PDF the text in `body` was read from. Then the file itself goes
 * to Claude (a document block, so tables and columns read as laid out), and the
 * server checks each fact against the PDF's own text layer, as it would a paste.
 */
export default function FactsFrom({ body, roles, onDone, label = 'Find the facts', pdf = null }) {
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [kept, setKept] = useState({});

  const enough = (body || '').trim().length >= 120;

  async function read() {
    setBusy(true);
    setError('');
    setResult(null);
    try {
      if (pdf) {
        const form = new FormData();
        form.append('upload', pdf);
        setResult(await career.upload('/sources/extract-file', form));
      } else {
        setResult(await career.post('/sources/extract', { body }));
      }
    } catch (err) {
      setError(err.message || 'Could not read that.');
    } finally {
      setBusy(false);
    }
  }

  async function keep(fact, index) {
    try {
      await career.post('/sources/keep', { body: fact.text, role_id: fact.role_id });
      setKept({ ...kept, [index]: true });
      if (onDone) await onDone();
    } catch (err) {
      setError(err.message || 'Could not keep that.');
    }
  }

  return (
    <>
      <div className="career-actions">
        <button type="button" className="btn btn-primary" disabled={busy || !enough} onClick={read}>
          {busy ? 'Reading…' : label}
        </button>
        {pdf && enough && <span className="career-note">Reads {pdf.name} as the PDF itself.</span>}
        {!enough && (body || '').trim() && (
          <span className="career-note">Too short to read — paste the whole thing.</span>
        )}
        {error && <span className="career-error">{error}</span>}
      </div>

      {result && (
        <>
          <p className="career-badge-label" style={{ marginTop: 14 }}>
            {result.facts.length} found · via {result.provider}
          </p>
          {result.cut && <p className="career-note career-found-note">{result.cut}</p>}
          {result.facts.length === 0 && (
            <p className="career-note">
              Nothing in it that reads as a fact about you. That happens with a
              transcript that is mostly other people talking.
            </p>
          )}
          <ul className="career-list">
            {result.facts.map((fact, i) => {
              const role = (roles || []).find((r) => r.id === fact.role_id);
              return (
                <li key={i} className="career-row">
                  <div>
                    <p className="career-row-title">{fact.text}</p>
                    <p className="career-row-meta">
                      {role ? role.company : 'unattributed'}
                      {/* The citation is what makes it checkable. A quote the
                          document does not contain was dropped server-side
                          rather than shown, so anything here is findable. */}
                      {fact.quote && <>· “{fact.quote}”</>}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="btn"
                    disabled={kept[i]}
                    onClick={() => keep(fact, i)}
                  >
                    {kept[i] ? 'Kept' : 'Keep'}
                  </button>
                </li>
              );
            })}
          </ul>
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
    </>
  );
}
