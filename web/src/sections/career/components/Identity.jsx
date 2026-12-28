import { useState } from 'react';
import { career } from '../../../shared/api.js';
import Fold from '../../../shared/Fold.jsx';

const FIELDS = [
  { key: 'full_name', label: 'Name' },
  { key: 'email', label: 'Email' },
  { key: 'phone', label: 'Phone' },
  { key: 'location', label: 'Location' },
  { key: 'linkedin', label: 'LinkedIn' },
];

/**
 * Who you are: contact, openings, education, and what must never be said.
 *
 * Education used to sit beside the talks, which put a biographical fact next
 * to a growing body of work for no reason other than both being leftovers.
 * The never-emit list was there too — a standing rule about you, filed under
 * speaking engagements. Both belong here: this is the page you set up once and
 * come back to rarely, and that is exactly what they are.
 */

/**
 * Contact details and the opening paragraphs.
 *
 * Summaries are stored rather than generated. The opening line is the most-read
 * sentence on a résumé and the one most likely to drift from fact if a model
 * writes it fresh each time, so there is one per target and an untargeted
 * default, all of them written by a person.
 */
export default function Identity({ data, onChanged }) {
  return (
    <section className="career-panel">
      <ProfileForm profile={data.profile} onChanged={onChanged} />
      <Summaries
        summaries={data.summaries}
        targets={data.targets}
        onChanged={onChanged}
      />
      <Education education={data.education} onChanged={onChanged} />
      <Exclusions exclusions={data.exclusions} onChanged={onChanged} />
    </section>
  );
}

function ProfileForm({ profile, onChanged }) {
  const [draft, setDraft] = useState(() =>
    Object.fromEntries(FIELDS.map((f) => [f.key, profile?.[f.key] || ''])));
  const [state, setState] = useState('');

  const dirty = FIELDS.some((f) => (draft[f.key] || '') !== (profile?.[f.key] || ''));

  async function save() {
    setState('saving');
    try {
      await career.put('/profile', draft);
      await onChanged();
      setState('saved');
    } catch (err) {
      setState(err.message || 'failed');
    }
  }

  return (
    <Fold id="career:contact" title="Contact" className="career-card">
      <div className="career-fields">
        {FIELDS.map((field) => (
          <label key={field.key} className="career-field">
            <span>{field.label}</span>
            <input
              autoComplete="off"
              type="text"
              value={draft[field.key]}
              onChange={(e) => {
                setDraft({ ...draft, [field.key]: e.target.value });
                setState('');
              }}
            />
          </label>
        ))}
      </div>
      <div className="career-actions">
        <button type="button" className="btn btn-primary" disabled={!dirty || state === 'saving'} onClick={save}>
          {state === 'saving' ? 'Saving…' : 'Save'}
        </button>
        {state && state !== 'saving' && <span className="career-note">{state}</span>}
      </div>
    </Fold>
  );
}

function Summaries({ summaries, targets, onChanged }) {
  /* One row per target plus the default, whether or not a summary exists for
     it — an empty slot is the thing you want to see, since a target with no
     opening falls back to the default and reads as generic. */
  const slots = [{ key: null, label: 'Default' }].concat(
    targets.map((t) => ({ key: t.key, label: t.label })));

  return (
    <Fold id="career:openings" title="Openings" className="career-card">
      <p className="career-note">
        Written, not generated. One per target, falling back to the default.
      </p>
      <div className="career-summaries">
        {slots.map((slot) => (
          <SummarySlot
            key={slot.key || '__default'}
            slot={slot}
            body={summaries.find((s) => (s.target_key || null) === slot.key)?.body || ''}
            onChanged={onChanged}
          />
        ))}
      </div>
    </Fold>
  );
}

function SummarySlot({ slot, body, onChanged }) {
  const [draft, setDraft] = useState(body);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const dirty = draft !== body;

  async function save() {
    setBusy(true);
    setError('');
    try {
      await career.put('/summaries', { target_key: slot.key, body: draft });
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="career-summary">
      <div className="career-summary-head">
        <span className="career-badge-label">{slot.label}</span>
        {!body && <span className="career-note">empty — falls back to the default</span>}
      </div>
      <textarea
        rows={4}
        value={draft}
        aria-label={slot.label}
        placeholder={slot.key ? 'An opening pitched at this kind of role…' : 'The default opening…'}
        onChange={(e) => setDraft(e.target.value)}
      />
      {dirty && (
        <div className="career-actions">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={save}>
            {busy ? 'Saving…' : 'Save'}
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => { setDraft(body); setError(''); }}>
            Discard
          </button>
          {error && <span className="career-error" role="alert">{error}</span>}
        </div>
      )}
    </div>
  );
}


/** Education. One or two rows, edited in place, and rarely touched. */
function Education({ education, onChanged }) {
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState('');

  return (
    <Fold id="career:education" title="Education" className="career-card">
      <ul className="career-list">
        {(education || []).map((row) => (
          <EducationRow key={row.id} row={row} onChanged={onChanged} />
        ))}
      </ul>
      {adding ? (
        <EducationEditor
          row={{ institution: '', credential: '', location: '',
                 started_on: '', ended_on: '', notes: '' }}
          onSave={async (draft) => {
            setError('');
            try {
              await career.post('/education', draft);
              setAdding(false);
              await onChanged();
            } catch (err) {
              setError(err.message || 'Could not add it.');
            }
          }}
          saveLabel="Add it"
          onCancel={() => { setAdding(false); setError(''); }}
        />
      ) : (
        <div className="career-actions">
          <button type="button" className="btn" onClick={() => setAdding(true)}>
            Add
          </button>
        </div>
      )}
      {error && <p className="career-error" role="alert">{error}</p>}
    </Fold>
  );
}

function EducationRow({ row, onChanged }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState('');

  async function save(draft) {
    try {
      await career.put(`/education/${row.id}`, draft);
      setOpen(false);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    }
  }

  async function remove() {
    try {
      await career.del(`/education/${row.id}`);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not remove it.');
    }
  }

  return (
    <li className="career-row">
      <div>
        <p className="career-row-title">{row.credential || '(no credential)'}</p>
        <p className="career-row-meta">
          {row.institution}
          {row.location && <> · {row.location}</>}
        </p>
        {error && <p className="career-error">{error}</p>}
        {open && (
          <EducationEditor
            row={row}
            onSave={save}
            onDelete={remove}
            onCancel={() => setOpen(false)}
          />
        )}
      </div>
      <button type="button" className="btn" onClick={() => setOpen(!open)}>
        {open ? 'Close' : 'Edit'}
      </button>
    </li>
  );
}

const EDUCATION_FIELDS = [
  { key: 'credential', label: 'Credential', wide: true },
  { key: 'institution', label: 'Institution', wide: true },
  { key: 'location', label: 'Location' },
  { key: 'started_on', label: 'Started', hint: 'YYYY-MM' },
  { key: 'ended_on', label: 'Ended', hint: 'YYYY-MM' },
  { key: 'notes', label: 'Notes', wide: true },
];

function EducationEditor({ row, onSave, onDelete, onCancel, saveLabel = 'Save' }) {
  const [draft, setDraft] = useState(() => ({ ...row }));
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);

  return (
    <div className="career-talk-detail">
      <div className="career-fields">
        {EDUCATION_FIELDS.map((f) => (
          <label key={f.key} className={`career-field${f.wide ? ' wide' : ''}`}>
            <span>{f.label}</span>
            <input
              autoComplete="off"
              type="text"
              value={draft[f.key] ?? ''}
              placeholder={f.hint || ''}
              onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
            />
          </label>
        ))}
      </div>
      <div className="career-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy}
          onClick={async () => { setBusy(true); try { await onSave(draft); } finally { setBusy(false); } }}
        >
          {busy ? 'Saving…' : saveLabel}
        </button>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
        {onDelete && (confirming ? (
          <>
            <button type="button" className="btn btn-danger" onClick={onDelete}>
              Delete “{(draft.credential || '').slice(0, 26)}”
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
      </div>
    </div>
  );
}

/**
 * The never-emit list.
 *
 * A standing rule about you, which is why it lives here rather than beside the
 * talks. Checked against a finished document as a literal, case-insensitive
 * match — after generation, not as an instruction to a model.
 */
function Exclusions({ exclusions, onChanged }) {
  const [phrase, setPhrase] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  // The phrase just removed, for its Undo: the reason is the half that can't be worked out again.
  const [removed, setRemoved] = useState(null);

  async function add() {
    if (!phrase.trim()) return;
    setBusy(true);
    try {
      await career.post('/exclusions', { phrase: phrase.trim(), reason: reason.trim() });
      setPhrase(''); setReason(''); setError('');
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not add it.');
    } finally {
      setBusy(false);
    }
  }

  async function remove(row) {
    setBusy(true);
    setError('');
    try {
      await career.del(`/exclusions/${row.id}`);
      setRemoved(row);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not remove it.');
    } finally {
      setBusy(false);
    }
  }

  async function putBack() {
    setBusy(true);
    setError('');
    try {
      const { phrase: words, reason: why = '', active = 1 } = removed;
      await career.post('/exclusions', { phrase: words, reason: why, active });
      setRemoved(null);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not put it back.');
    } finally {
      setBusy(false);
    }
  }

  /* Pausing rather than deleting, because the two are different decisions and
     only one of them is reversible. A phrase is usually here because of a
     specific employer or a specific document, and "not for this one" is the
     common case — deleting to allow it once loses the reason it was ever
     added, which is the half you cannot reconstruct later. The verifier reads
     `active`, so a paused rule stops applying immediately. */
  async function setActive(row, active) {
    setBusy(true);
    setError('');
    try {
      await career.put(`/exclusions/${row.id}`, { active });
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not change it.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Fold id="career:never-emit" title="Never emit" className="career-card">
      <p className="career-note">
        Checked against the finished document as a literal, case-insensitive
        match — after generation, not as an instruction to a model. Pause one
        to let it through without losing why it was ever added.
      </p>
      <ul className="career-list">
        {(exclusions || []).map((row) => {
          const active = row.active === undefined ? true : !!row.active;
          return (
            <li key={row.id} className={`career-row${active ? '' : ' paused'}`}>
              <div>
                <p className="career-row-title">
                  {row.phrase}
                  {!active && <span className="career-badge paused">paused</span>}
                </p>
                {row.reason && <p className="career-row-meta">{row.reason}</p>}
                {!active && (
                  <p className="career-note">
                    Not checked against anything until you resume it.
                  </p>
                )}
              </div>
              <div className="career-row-actions">
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={() => setActive(row, !active)}
                >
                  {active ? 'Pause' : 'Resume'}
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={() => remove(row)}
                >
                  Remove
                </button>
              </div>
            </li>
          );
        })}
      </ul>
      <div role="status">
        {removed && (
          <p className="career-row-meta">
            Removed “{removed.phrase}”.
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={putBack}>Undo</button>
          </p>
        )}
      </div>

      <div className="career-fields">
        <label className="career-field">
          <span>Phrase</span>
          <input
            autoComplete="off"
            type="text"
            value={phrase}
            onChange={(e) => { setPhrase(e.target.value); setError(''); }}
            placeholder="An employer, a metric, a name"
          />
        </label>
        <label className="career-field">
          <span>Why</span>
          <input
            autoComplete="off"
            type="text"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="So the reason survives you forgetting it"
          />
        </label>
      </div>
      <div className="career-actions">
        <button type="button" className="btn btn-primary" disabled={busy || !phrase.trim()} onClick={add}>
          Add
        </button>
        {error && <span className="career-error">{error}</span>}
      </div>
    </Fold>
  );
}
