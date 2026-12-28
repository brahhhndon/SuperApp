import { useState } from 'react';
import { career } from '../../../shared/api.js';

/**
 * The parts of a role that never reach a bullet.
 *
 * Nobody writes "reported to the CRO" in an achievement, so a reader infers
 * seniority from tone. And until these were fields, the coverage model was
 * guessing at all of them by running keyword patterns over prose — a team of
 * nine recorded as the number nine was never going to match a detector looking
 * for the word "engineers".
 *
 * Also the only place a role's own facts can be corrected. The editor could
 * show every achievement and not the company name above them, which was an
 * odd thing to have shipped.
 */

const FIELDS = [
  { key: 'company', label: 'Company' },
  { key: 'title', label: 'Title (on the paperwork)' },
  { key: 'presented_as', label: 'Presented as', hint: 'Leave blank to use the real one' },
  { key: 'location', label: 'Location' },
  { key: 'started_on', label: 'Started', hint: 'YYYY-MM' },
  { key: 'ended_on', label: 'Ended', hint: 'YYYY-MM, or blank for current' },
  { key: 'reported_to', label: 'Reported to', hint: 'The title, not the person' },
  { key: 'team_direct', label: 'Direct reports', type: 'number' },
  { key: 'team_indirect', label: 'Indirect', type: 'number' },
];

export default function RoleDetail({ role, onChanged, onDeleted }) {
  const [draft, setDraft] = useState(() => {
    const out = {};
    FIELDS.forEach((f) => { out[f.key] = role[f.key] ?? ''; });
    out.technologies = role.technologies || '';
    out.scope = role.scope || '';
    out.archived = role.archived || 0;
    return out;
  });
  const [state, setState] = useState('');
  const [confirming, setConfirming] = useState(false);

  const dirty = Object.keys(draft).some(
    (k) => String(draft[k] ?? '') !== String(role[k] ?? ''));

  async function save() {
    setState('saving');
    try {
      await career.put(`/roles/${role.id}`, draft);
      await onChanged();
      setState('saved');
    } catch (err) {
      // The schema refuses an impossible month and a role that ends before it
      // starts, and says which. Relayed rather than replaced.
      setState(err.message || 'could not save');
    }
  }

  return (
    <div className="career-role-editor">
      <div className="career-fields">
        {FIELDS.map((field) => (
          <label key={field.key} className="career-field">
            <span>{field.label}</span>
            <input
              type={field.type || 'text'}
              value={draft[field.key]}
              placeholder={field.hint || ''}
              onChange={(e) => {
                setDraft({ ...draft, [field.key]: e.target.value });
                setState('');
              }}
            />
          </label>
        ))}
      </div>

      <label className="career-field">
        <span>Technologies</span>
        <input
          autoComplete="off"
          type="text"
          value={draft.technologies}
          placeholder="ServiceNow, Salesforce, Apex, CMDB — comma separated"
          onChange={(e) => { setDraft({ ...draft, technologies: e.target.value }); setState(''); }}
        />
      </label>

      <label className="career-field">
        <span>Scope</span>
        <input
          autoComplete="off"
          type="text"
          value={draft.scope}
          placeholder="Budget, territory, P&L — whatever you were accountable for"
          onChange={(e) => { setDraft({ ...draft, scope: e.target.value }); setState(''); }}
        />
      </label>

      {/* Archive is the answer to "this is true and I do not want it on the
          page", and it had no control anywhere — so the only way to take a
          role off a résumé was to delete it, which loses it. The import set
          three roles archived and nothing could set a fourth. */}
      <label className="career-checkbox">
        <input
          type="checkbox"
          checked={!!Number(draft.archived)}
          onChange={(e) => { setDraft({ ...draft, archived: e.target.checked }); setState(''); }}
        />
        <span>
          Archived — kept in the record, never offered to the tailor, and not
          counted by the coach
        </span>
      </label>

      <div className="career-actions">
        <button type="button" className="btn btn-primary" disabled={!dirty || state === 'saving'} onClick={save}>
          {state === 'saving' ? 'Saving…' : 'Save'}
        </button>
        {state && state !== 'saving' && (
          <span className={state === 'saved' ? 'career-note' : 'career-error'}>{state}</span>
        )}

        {/* Deleting takes every achievement under it. Archiving is almost
            always what someone actually wants, so it is the control above and
            this one asks twice and counts what it will take. */}
        {onDeleted && (confirming ? (
          <>
            <button
              type="button"
              className="btn btn-danger"
              onClick={async () => {
                setState('');
                try {
                  await career.del(`/roles/${role.id}`);
                  await onDeleted();
                } catch (err) {
                  setState(err.message || 'Could not delete it.');
                }
              }}
            >
              Delete {role.company} and its {(role.achievements || []).length} claim
              {(role.achievements || []).length === 1 ? '' : 's'}
            </button>
            <button type="button" className="btn" onClick={() => setConfirming(false)}>
              Keep it
            </button>
          </>
        ) : (
          <button type="button" className="btn" onClick={() => setConfirming(true)}>
            Delete role
          </button>
        ))}
      </div>
    </div>
  );
}
