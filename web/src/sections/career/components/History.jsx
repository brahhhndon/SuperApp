import { useEffect, useState } from 'react';
import RoleDetail from './RoleDetail.jsx';
import Reorder, { moved } from './Reorder.jsx';
import { career } from '../../../shared/api.js';
import { monthLabel, staleness } from '../lib.js';
import Fold from '../../../shared/Fold.jsx';
import { dayDate } from '../../../shared/time.js';

/**
 * Roles and their achievements — the part of the record a résumé is built from.
 *
 * Archived roles are collapsed behind a count rather than hidden or shown. They
 * are real history that fills a gap if anyone asks, and they are also five jobs
 * from before 2015 that should not be the first thing on the screen.
 */
export default function History({ data, onChanged }) {
  const active = data.roles.filter((r) => !r.archived);
  const archived = data.roles.filter((r) => r.archived);
  const [showArchived, setShowArchived] = useState(false);

  return (
    <section className="career-panel">
      {active.map((role) => (
        <Role key={role.id} role={role} targets={data.targets} onChanged={onChanged} />
      ))}

      <AddRole onChanged={onChanged} />

      {archived.length > 0 && (
        <>
          <button
            type="button"
            className="career-disclosure"
            aria-expanded={showArchived}
            onClick={() => setShowArchived((open) => !open)}
          >
            {archived.length} archived role{archived.length === 1 ? '' : 's'}
            <span aria-hidden="true">{showArchived ? ' ▾' : ' ▸'}</span>
          </button>
          {showArchived && archived.map((role) => (
            <Role key={role.id} role={role} targets={data.targets} onChanged={onChanged} archived />
          ))}
        </>
      )}
    </section>
  );
}

/** A claim you already know the wording of. The note-and-promote path is for
 *  something you are still shaping; this is for typing what you did. */
function AddAchievement({ roleId, onChanged }) {
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [open, setOpen] = useState(false);

  async function add() {
    setBusy(true);
    setError('');
    try {
      await career.post(`/roles/${roleId}/achievements`, { body });
      setBody('');
      setOpen(false);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not add it.');
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="career-actions">
        <button type="button" className="btn" onClick={() => setOpen(true)}>
          Add a claim
        </button>
      </div>
    );
  }
  return (
    <div className="career-add-claim">
      <textarea
        rows={2}
        value={body}
        placeholder="What changed because you were there…"
        onChange={(e) => { setBody(e.target.value); setError(''); }}
      />
      <div className="career-actions">
        <button type="button" className="btn btn-primary" disabled={busy || !body.trim()} onClick={add}>
          Add
        </button>
        <button type="button" className="btn" onClick={() => setOpen(false)}>
          Cancel
        </button>
        {error && <span className="career-error">{error}</span>}
      </div>
    </div>
  );
}

/** A role you have just started, or an old one that never made it in. */
function AddRole({ onChanged }) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState({ company: '', title: '', started_on: '', location: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function add() {
    setBusy(true);
    setError('');
    try {
      await career.post('/roles', draft);
      setDraft({ company: '', title: '', started_on: '', location: '' });
      setOpen(false);
      await onChanged();
    } catch (err) {
      // The schema refuses an impossible month and says which, so it is
      // relayed rather than replaced with "invalid input".
      setError(err.message || 'Could not add it.');
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="career-actions">
        <button type="button" className="btn" onClick={() => setOpen(true)}>
          Add a role
        </button>
      </div>
    );
  }
  return (
    <Fold id="career:a-new-role" title="A new role" className="career-card">
      <div className="career-fields">
        {[
          { key: 'company', label: 'Company' },
          { key: 'title', label: 'Title' },
          { key: 'started_on', label: 'Started', hint: 'YYYY-MM' },
          { key: 'location', label: 'Location' },
        ].map((f) => (
          <label key={f.key} className="career-field">
            <span>{f.label}</span>
            <input
              autoComplete="off"
              type="text"
              value={draft[f.key]}
              placeholder={f.hint || ''}
              onChange={(e) => { setDraft({ ...draft, [f.key]: e.target.value }); setError(''); }}
            />
          </label>
        ))}
      </div>
      <div className="career-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || !draft.company.trim() || !draft.started_on.trim()}
          onClick={add}
        >
          Add it
        </button>
        <button type="button" className="btn" onClick={() => setOpen(false)}>
          Cancel
        </button>
        {error && <span className="career-error">{error}</span>}
      </div>
    </Fold>
  );
}

function Role({ role, targets, onChanged, archived }) {
  const title = role.presented_as || role.title;
  const [editing, setEditing] = useState(false);
  const [ordering, setOrdering] = useState(false);
  const [error, setError] = useState('');

  /* What this order does and does not do, since the two are easy to conflate:
     it sets the order you read them in here and the order the tailor sees the
     menu in. It is *not* the order they appear on a finished résumé — within a
     role, that is whatever order the tailor chose for that document. Putting
     your strongest claim first still matters, because a menu is read in
     order too. */
  async function move(from, to) {
    setOrdering(true);
    setError('');
    try {
      await career.put(`/roles/${role.id}/achievements/order`, {
        ids: moved(role.achievements, from, to).map((a) => a.id),
      });
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not save that order.');
    } finally {
      setOrdering(false);
    }
  }

  /* The four things that never appear in a bullet. Shown as a summary line
     rather than hidden behind the edit button, because an empty one is the
     thing worth noticing — this is where the coverage grid's blanks live. */
  const detail = [
    role.reported_to && `reports to ${role.reported_to}`,
    (role.team_direct || role.team_indirect)
      && `${role.team_direct || 0} direct${role.team_indirect ? `, ${role.team_indirect} indirect` : ''}`,
    role.technologies,
    role.scope,
  ].filter(Boolean);

  return (
    <article className={`career-role${archived ? ' archived' : ''}`}>
      <header className="career-role-head">
        <div>
          <h2>{title}</h2>
          {/* Shown only when they differ. The whole reason both columns exist
              is that a preferred label must never quietly become a claim about
              a job title, and that is only legible if the real one is here. */}
          {role.presented_as && role.presented_as !== role.title && (
            <p className="career-note">
              on paper: <strong>{role.title}</strong>
            </p>
          )}
          <p className="career-role-meta">
            {role.company}
            {role.location && <> · {role.location}</>}
            {' · '}
            {monthLabel(role.started_on)} – {role.ended_on ? monthLabel(role.ended_on) : 'present'}
          </p>
        </div>
        <button
          type="button"
          className="btn"
          aria-expanded={editing}
          onClick={() => setEditing((open) => !open)}
        >
          {editing ? 'Close' : 'Details'}
        </button>
      </header>

      {detail.length > 0 && !editing && (
        <p className="career-role-detail">{detail.join(' · ')}</p>
      )}

      {editing && (
        <RoleDetail
          role={role}
          onChanged={onChanged}
          onDeleted={async () => { setEditing(false); await onChanged(); }}
        />
      )}

      <AddAchievement roleId={role.id} onChanged={onChanged} />
      {error && <p className="career-error" role="alert">{error}</p>}

      {role.achievements.length === 0 ? (
        <p className="career-note">No achievements recorded.</p>
      ) : (
        <ul className="career-achievements">
          {role.achievements.map((a, i) => (
            <Achievement
              key={a.id}
              achievement={a}
              targets={targets}
              onChanged={onChanged}
              order={{
                index: i,
                count: role.achievements.length,
                onMove: move,
                busy: ordering,
              }}
            />
          ))}
        </ul>
      )}
    </article>
  );
}

function Achievement({ achievement, targets, onChanged, order }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState('');
  const [editing, setEditing] = useState(false);
  const stale = staleness(achievement.as_of);

  async function setConfidence(value) {
    setBusy(true);
    setFailed('');
    try {
      await career.put(`/achievements/${achievement.id}`, { confidence: value });
      await onChanged();
    } catch (err) {
      // The api client throws on any non-2xx. Without this the promise
      // rejects unhandled, the control snaps back to its old value with no
      // explanation, and the edit looks like it was ignored on purpose.
      setFailed(err.message || 'Could not save that.');
    } finally {
      setBusy(false);
    }
  }

  const tagged = Object.entries(achievement.targets || {})
    .sort((a, b) => b[1] - a[1]);

  if (editing) {
    return (
      <li className="career-achievement">
        <AchievementEditor
          achievement={achievement}
          targets={targets}
          onDone={async () => { setEditing(false); await onChanged(); }}
          onCancel={() => setEditing(false)}
        />
      </li>
    );
  }

  return (
    <li className="career-achievement">
      {/* The whole point of the coach is telling you a bullet says what you
          were responsible for rather than what changed. Until this button
          existed there was no way to act on that — the only path to a better
          bullet was writing a note and promoting it, which adds a second one
          and leaves the first where it was. */}
      <p className="career-achievement-body">
        {achievement.body}{' '}
        <button type="button" className="career-inline-edit" onClick={() => setEditing(true)}>
          edit
        </button>
      </p>

      <div className="career-badges">
        {order && <Reorder {...order} what="bullet" />}
        {/* Not a badge among badges: this one decides whether a claim may lead
            a résumé or appear in a cover letter at all, so it is the control. */}
        <label className="career-confidence">
          <span className="career-badge-label">evidence</span>
          <select
            value={achievement.confidence}
            disabled={busy}
            onChange={(e) => setConfidence(e.target.value)}
            className={achievement.confidence === 'documented' ? '' : 'unverified'}
          >
            <option value="documented">documented</option>
            <option value="remembered">remembered</option>
            <option value="estimated">estimated</option>
          </select>
        </label>

        {achievement.sensitivity === 'internal' && (
          <span className="career-badge internal" title="Opt-in per document">internal</span>
        )}

        {achievement.as_of && (
          <span
            className={`career-badge${stale.stale ? ' warn' : ''}`}
            title={stale.stale
              ? 'This figure has not been confirmed since it was recorded'
              : 'The date this figure was true'}
          >
            as of {achievement.as_of}{stale.stale ? ` · ${stale.months} mo` : ''}
          </span>
        )}

        {tagged.map(([key, weight]) => (
          <span key={key} className="career-tag" title={`weight ${weight}`}>
            {targets.find((t) => t.key === key)?.label || key}
          </span>
        ))}

        {failed && <span className="career-error" role="status">{failed}</span>}
      </div>
    </li>
  );
}


/**
 * One claim, all of it.
 *
 * Body, evidence, sensitivity, the date a figure was true, and which target
 * lanes it belongs to — the last of which the coach has been asking about
 * (`untagged`: "which lanes does it belong to?") with no way to answer.
 *
 * Deleting is two clicks and the second one quotes what it will remove. A
 * claim removed by a misplaced click is one you find missing weeks later with
 * no idea what it said.
 */
function AchievementEditor({ achievement, targets, onDone, onCancel }) {
  const [draft, setDraft] = useState({
    body: achievement.body || '',
    confidence: achievement.confidence || 'documented',
    sensitivity: achievement.sensitivity || 'public',
    as_of: achievement.as_of || '',
    archived: achievement.archived || 0,
  });
  const [tags, setTags] = useState(() => ({ ...(achievement.targets || {}) }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState(false);

  async function save() {
    setBusy(true);
    setError('');
    try {
      await career.put(`/achievements/${achievement.id}`, draft);
      // Tags are replaced wholesale, and go in a second call because they are
      // a different resource — the editor sends the set it is showing.
      await career.put(`/achievements/${achievement.id}/targets`, { targets: tags });
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not save that.');
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await career.del(`/achievements/${achievement.id}`);
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not remove it.');
      setBusy(false);
    }
  }

  function toggle(key) {
    const next = { ...tags };
    if (key in next) delete next[key];
    else next[key] = 5;
    setTags(next);
  }

  return (
    <div className="career-achievement-editor">
      <CitedIn achievementId={achievement.id} />
      <textarea
        rows={3}
        value={draft.body}
        onChange={(e) => { setDraft({ ...draft, body: e.target.value }); setError(''); }}
        aria-label="What you did"
      />

      <div className="career-fields">
        <label className="career-field">
          <span>Evidence</span>
          <select
            value={draft.confidence}
            onChange={(e) => setDraft({ ...draft, confidence: e.target.value })}
          >
            <option value="documented">documented</option>
            <option value="remembered">remembered</option>
            <option value="estimated">estimated</option>
          </select>
        </label>
        <label className="career-field">
          <span>Sensitivity</span>
          <select
            value={draft.sensitivity}
            onChange={(e) => setDraft({ ...draft, sensitivity: e.target.value })}
          >
            <option value="public">public</option>
            <option value="internal">internal — opt in per document</option>
          </select>
        </label>
        <label className="career-field">
          <span>Figure true as of</span>
          <input
            autoComplete="off"
            type="text"
            value={draft.as_of}
            placeholder="YYYY-MM-DD, if it can go stale"
            onChange={(e) => setDraft({ ...draft, as_of: e.target.value })}
          />
        </label>
      </div>

      {/* Retiring a claim without losing it. The only alternative was Remove,
          which is not the same thing — a figure that is no longer current is
          still a record of what was true. */}
      <label className="career-checkbox">
        <input
          type="checkbox"
          checked={!!Number(draft.archived)}
          onChange={(e) => setDraft({ ...draft, archived: e.target.checked })}
        />
        <span>Archived — kept, but never offered to the tailor</span>
      </label>

      <p className="career-badge-label" style={{ marginTop: 8 }}>
        Which kinds of role this belongs to
      </p>
      <div className="career-badges">
        {targets.map((t) => (
          <button
            key={t.key}
            type="button"
            className={`career-tag toggle${t.key in tags ? ' on' : ''}`}
            aria-pressed={t.key in tags}
            onClick={() => toggle(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="career-actions">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={save}>
          {busy ? 'Saving…' : 'Save'}
        </button>
        <button type="button" className="btn" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
        {confirming ? (
          <>
            <button type="button" className="btn btn-danger" disabled={busy} onClick={remove}>
              Delete “{draft.body.slice(0, 28)}…”
            </button>
            <button type="button" className="btn" onClick={() => setConfirming(false)}>
              Keep it
            </button>
          </>
        ) : (
          <button type="button" className="btn" onClick={() => setConfirming(true)}>
            Remove
          </button>
        )}
        {error && <span className="career-error">{error}</span>}
      </div>
    </div>
  );
}


/**
 * Where this claim has already been asserted.
 *
 * Above the box you are about to type in, not below it. The question it
 * answers is only useful *before* the edit: correcting "35% of pipeline" to
 * 28% is housekeeping if the claim has never left the building, and a
 * conversation you need to have if the old figure is in a résumé Acme read
 * last week.
 *
 * `document_achievements` carries a bare achievement id with no foreign key
 * precisely so this survives — the audit trail has to outlive the claim it
 * describes, including the claim being deleted.
 */
function CitedIn({ achievementId }) {
  const [documents, setDocuments] = useState(null);

  useEffect(() => {
    let live = true;
    career.get(`/achievements/${achievementId}/documents`)
      /* A failure here is silent on purpose. This is context on an edit, not
         the edit — an error banner over the textarea would make a working
         save look broken. */
      .then((r) => { if (live) setDocuments(r.documents || []); })
      .catch(() => { if (live) setDocuments([]); });
    return () => { live = false; };
  }, [achievementId]);

  if (!documents || documents.length === 0) return null;

  const sent = documents.filter((d) => d.sent_at);

  return (
    <div className={`career-cited${sent.length ? ' sent' : ''}`}>
      <p className="career-badge-label">
        {sent.length > 0
          ? `Already sent — in ${sent.length} document${sent.length === 1 ? '' : 's'} that went out`
          : `In ${documents.length} generated document${documents.length === 1 ? '' : 's'}, none sent`}
      </p>
      <ul>
        {documents.map((d) => (
          <li key={d.id}>
            <a href={`/api/career/documents/${d.id}/html`} target="_blank" rel="noreferrer">
              {d.company || 'Untitled'}{d.role_title && ` — ${d.role_title}`}
            </a>
            {d.sent_at
              ? <> · sent {dayDate(d.sent_at)}</>
              : <> · drafted {(d.created_at || '').slice(0, 10)}</>}
          </li>
        ))}
      </ul>
    </div>
  );
}
