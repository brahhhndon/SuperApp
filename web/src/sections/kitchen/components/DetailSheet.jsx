import { useEffect, useState } from 'react';
import { validateRecipe } from '@kitchen-lib/validate.js';
import { fmtTime, computeCoverage, coverageWords } from '../utils.js';
import { shortMoment } from '../../../shared/time.js';
import { STATUSES } from '../constants.js';
import { providerLabel, nextUnusedProvider } from '../providers.js';
import CookLog from './CookLog.jsx';
import InstructionSteps from './InstructionSteps.jsx';
import PlanDays from './PlanDays.jsx';
import CookMode, { readPlace } from './CookMode.jsx';
import RecipeCover from './RecipeCover.jsx';
import StarPicker from './StarPicker.jsx';
import { api } from '../api.js';
import { otherName } from '../people.js';

export default function DetailSheet({ recipe: r, onClose, onEdit, onDelete, onToggleFav, onSetRating, onSetStatus, onAuditRecipe, onApplyFix, onSuggestImprovement, onFetchPhoto, onRemovePhoto, onCooking, startCooking = false, pantry, onPlanned, toast }) {
  // `startCooking`: opened by Today's Start cooking. A recipe with no steps just opens.
  const [cooking, showCooking] = useState(Boolean(startCooking && r.instructions));
  // The sheet is told, so nothing done in Cook mode closes it (kitchen's App).
  const setCooking = (on) => { showCooking(on); onCooking?.(on); };
  // Said once, as it opens: after that setCooking says it.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (cooking) onCooking?.(true); }, []);
  const [planning, setPlanning] = useState(false);
  const [logChanges, setLogChanges] = useState(0);         // the cook log below reads again
  const logCook = async (cook) => {
    const entry = await api.addCookLog(r.id, cook);
    setLogChanges((n) => n + 1);
    toast?.('Saved to the cook log', {
      label: 'Undo',
      run: async () => { await api.deleteCookLog(r.id, entry.id); setLogChanges((n) => n + 1); },
    });
  };
  const leaveCook = () => {
    setCooking(false);
    if (readPlace(r)?.draft) toast?.('Not logged yet. Tap Cook to finish.');
  };
  const [auditing, setAuditing] = useState(false);
  const [applyingFix, setApplyingFix] = useState(false);
  const [fetchingPhoto, setFetchingPhoto] = useState(false);
  const [failedInsecureUrl, setFailedInsecureUrl] = useState('');
  const isInsecurePhoto = /^http:\/\//i.test(String(r.imageUrl || '').trim());
  const insecureFailed = isInsecurePhoto && failedInsecureUrl === r.imageUrl;
  const [improveRequest, setImproveRequest] = useState('');
  const [suggesting, setSuggesting] = useState(false);
  const steps = [...(r.steps || [])].sort((a, b) => b.t - a.t);
  const issues = validateRecipe(r);
  const coverage = computeCoverage(r, pantry);
  const canAudit = r.ingredients?.trim() && r.instructions?.trim();
  const audits = r.audits || []; // most recent first
  const checkedProviders = [...new Set(audits.map((a) => a.provider))];
  const nextAuditProvider = nextUnusedProvider(checkedProviders);

  const runAudit = async () => {
    setAuditing(true);
    try { await onAuditRecipe(r.id); } finally { setAuditing(false); }
  };

  const applyFix = async () => {
    setApplyingFix(true);
    try { await onApplyFix(r.id); } finally { setApplyingFix(false); }
  };

  const handleFetchPhoto = async () => {
    if (!onFetchPhoto) return;
    setFetchingPhoto(true);
    try { await onFetchPhoto(r.id); } finally { setFetchingPhoto(false); }
  };

  const submitImprovement = async () => {
    if (!improveRequest.trim()) return;
    setSuggesting(true);
    try {
      await onSuggestImprovement(r.id, improveRequest.trim());
      setImproveRequest('');
    } finally {
      setSuggesting(false);
    }
  };

  return (
    <>
      {/* Its title, Close, Escape, Back and focus are the shared Sheet's
          (App.jsx). Close stays at the top of the sheet as you read: on a
          phone a recipe runs to about 2,700px. */}
      <RecipeCover
        recipe={r}
        variant="detail"
        onPhotoError={(raw) => {
          if (/^http:\/\//i.test(String(raw || '').trim())) setFailedInsecureUrl(raw);
        }}
      />
      {insecureFailed && (
        <p className="sheet-sub">Photo link isn’t secure</p>
      )}
      {((r.url && onFetchPhoto) || (r.imageUrl && onRemovePhoto)) && (
        <div className="recipe-cover-actions">
          {r.url && onFetchPhoto && (
            <button type="button" className="btn" disabled={fetchingPhoto} onClick={handleFetchPhoto}>
              {fetchingPhoto ? 'Fetching photo...' : (r.imageUrl ? 'Replace photo' : 'Fetch photo')}
            </button>
          )}
          {r.imageUrl && onRemovePhoto && (
            <button type="button" className="btn btn-ghost" disabled={fetchingPhoto} onClick={() => onRemovePhoto(r)}>
              Remove photo
            </button>
          )}
        </div>
      )}
      <p className="sheet-sub">{r.cat}</p>
      {/* At the top, since cooking is what most openings are for. The one by the
          instructions stays, for when you have read down to them. */}
      <div className="cook-row">
        {r.instructions && (
          <button type="button" className="btn btn-primary cook-top" onClick={() => setCooking(true)}>Cook</button>
        )}
        <button type="button" className="btn" aria-expanded={planning} onClick={() => setPlanning((v) => !v)}>Plan</button>
      </div>
      {planning && <PlanDays recipe={r} onPlanned={onPlanned} />}
      <div className="favrow">
        <select
          className="status-select"
          aria-label="Recipe status"
          value={r.status}
          onChange={(e) => onSetStatus(r.id, e.target.value)}
        >
          {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <button className={`favtoggle ${r.fav ? 'on' : ''}`} aria-pressed={r.fav} onClick={() => onToggleFav(r.id)}>
          {r.fav ? '♥ Favorited' : '♡ Favorite'}
        </button>
        <StarPicker label="Rate this recipe" value={r.rating} onChange={(n) => onSetRating(r.id, n)} />
      </div>
      {/* Each cook's own (Nov 14): yours above, the other's here. */}
      {(r.otherRating > 0 || r.otherFav) && (
        <p className="othermarks">
          {otherName()}: {r.otherRating > 0 ? `${'★'.repeat(r.otherRating)}${'☆'.repeat(5 - r.otherRating)}` : 'not rated'}
          {r.otherFav ? ' · ♥ a favorite' : ''}
        </p>
      )}

      <div>
        <span className="badge">{r.cuisine}</span>
        {r.protein && r.protein !== 'n/a' && <span className="badge">{r.protein}</span>}
        <span className="badge">Prep {fmtTime(r.prepTime)}</span>
        <span className="badge">Cook {fmtTime(r.cookTime)}</span>
        {r.passiveTime ? <span className="badge" title={r.passiveWhy || ''}>Wait {fmtTime(r.passiveTime)}</span> : null}
        <span className="badge">Start to finish {fmtTime((r.prepTime || 0) + (r.cookTime || 0) + (r.passiveTime || 0))}</span>
        {r.servings ? <span className="badge">Serves {r.servings}</span> : null}
        {r.difficulty && <span className="badge">{r.difficulty}</span>}
        {(r.equipment || []).map((e) => <span className="badge" key={e}>{e}</span>)}
      </div>

      {coverage && (
        <div className="coverage" style={{ marginTop: 10 }} title={`${coverage.have} of ${coverage.total} ingredients on hand`}>
          <div className="matchbar"><span style={{ width: `${coverage.pct}%` }} /></div>
          <span className="coverage-label">{coverageWords(coverage, 'ingredients')}</span>
        </div>
      )}

      {r.url && (
        <p style={{ margin: '12px 0 0' }}>
          <a className="src" href={r.url} target="_blank" rel="noopener noreferrer">{r.url}</a>
        </p>
      )}
      {r.notes && (
        <div className="field" style={{ marginTop: 16 }}>
          <span className="field-label">Notes</span>
          <div className="notes">{r.notes}</div>
        </div>
      )}
      {r.swaps && (
        <div className="field">
          <span className="field-label">Our swaps</span>
          <div className="notes">{r.swaps}</div>
        </div>
      )}
      {r.passiveTime ? (
        <div className="field">
          <span className="field-label">Unattended time</span>
          <div className="timesaver">{fmtTime(r.passiveTime)} — {r.passiveWhy || 'waiting time'}. Not counted in prep or cook.</div>
        </div>
      ) : null}
      {r.timeSaver && (
        <div className="field">
          <span className="field-label">⏱ Time-saver</span>
          <div className="timesaver">{r.timeSaver}</div>
        </div>
      )}
      {r.tools && r.tools.length > 0 && (
        <div className="field">
          <span className="field-label">What you'll need</span>
          <div className="toolgrid">{r.tools.map((t) => <span className="tool" key={t}>{t}</span>)}</div>
        </div>
      )}

      {r.ingredients || r.instructions ? (
        <>
          {r.ingredients && <div className="field"><span className="field-label">Ingredients</span><div className="notes">{r.ingredients}</div></div>}
          {r.instructions && (
            <div className="field">
              <span className="field-label">Instructions</span>
              <button type="button" className="btn cook-open" onClick={() => setCooking(true)}>
                Cook this — one step at a time, screen stays on
              </button>
              <InstructionSteps instructions={r.instructions} />
            </div>
          )}
          {cooking && <CookMode recipe={r} onClose={leaveCook} onServed={logCook} />}
        </>
      ) : (
        <div className="field">
          <span className="field-label">Full recipe</span>
          <div className="notes" style={{ color: 'var(--k-muted)' }}>
            Not added yet — this is still just an idea. Ask to have it written out, or add it yourself via Edit.
          </div>
        </div>
      )}

      {steps.length ? (
        <div className="rail">
          <p className="rail-title">
            Working back from the table{r.passiveTime ? ` · plus ${fmtTime(r.passiveTime)} unattended` : ''}
          </p>
          <div className="rail-track">
            {steps.map((s, i) => (
              <div className={`rail-step ${s.h === 'passive' ? 'is-passive' : ''}`} key={i}>
                <div className="rail-stamp">T−{fmtTime(s.t)}</div>
                <div className="rail-label">{s.l}</div>
                {s.h && <div className="rail-hands">{s.h}</div>}
              </div>
            ))}
            <div className="rail-step serve">
              <div className="rail-stamp">SERVE</div>
              <div className="rail-label">On the table</div>
            </div>
          </div>
        </div>
      ) : (
        <p className="rail-title" style={{ marginTop: 16 }}>No prep timeline yet — add one when you cook it.</p>
      )}

      <div className="field" style={{ marginTop: 18 }}>
        <span className="field-label">Validation</span>
        {issues.map((i, idx) => (
          <div className={`vcheck v-${i.sev}`} key={idx}>
            <span className={`vbadge vb-${i.sev}`}>{i.sev === 'ok' ? 'pass' : i.sev}</span>{i.msg}
          </div>
        ))}
      </div>

      <div className="field">
        <span className="field-label">AI audit</span>
        {audits.length ? (
          audits.map((a, idx) => (
            <div className={`vcheck v-${a.ok ? 'ok' : 'error'}`} key={idx}>
              <span className={`vbadge vb-${a.ok ? 'ok' : 'error'}`}>{a.ok ? 'pass' : 'flagged'}</span>
              {providerLabel(a.provider)} · {shortMoment(a.auditedAt)}{a.note ? ` — ${a.note}` : ''}
            </div>
          ))
        ) : (
          <div className="emptyhint">Not audited yet — a second AI opinion on safety temps, unused ingredients, and equipment mismatches.</div>
        )}
        {canAudit ? (
          nextAuditProvider ? (
            <button className="btn" style={{ marginTop: 8 }} disabled={auditing} onClick={runAudit}>
              {auditing ? 'Auditing…' : `Audit with ${providerLabel(nextAuditProvider)}`}
            </button>
          ) : (
            <p className="emptyhint" style={{ marginTop: 8 }}>Every free provider has already audited this recipe.</p>
          )
        ) : (
          <p className="emptyhint" style={{ marginTop: 8 }}>Add ingredients and instructions to enable an AI audit.</p>
        )}
      </div>

      {canAudit && (
        <label className="field">
          <span className="field-label">Suggest an improvement</span>
          <p className="emptyhint" style={{ marginBottom: 8 }}>
            Describe a tweak — "more garlic", "let it marinate longer" — and get a rewritten
            ingredients/instructions to review before it's applied.
          </p>
          <textarea
            aria-label="Describe the improvement you want"
            placeholder="e.g. double the garlic and add a squeeze of lemon at the end"
            rows={2}
            value={improveRequest}
            onChange={(e) => setImproveRequest(e.target.value)}
          />
          <button className="btn" style={{ marginTop: 8 }} disabled={suggesting || !improveRequest.trim()} onClick={submitImprovement}>
            {suggesting ? 'Thinking…' : 'Suggest improvement'}
          </button>
        </label>
      )}

      {r.pendingFix && (
        <div className="field">
          <span className="field-label">Proposed fix</span>
          {r.pendingFixNote && (
            <p className="emptyhint" style={{ marginBottom: 8 }}>
              {r.pendingFixNote} — review before applying; nothing changes until you do.
            </p>
          )}
          <div className="field"><span className="field-label">Ingredients</span><div className="notes">{r.pendingFix.ingredients}</div></div>
          <div className="field"><span className="field-label">Instructions</span><InstructionSteps instructions={r.pendingFix.instructions} /></div>
          <button className="btn btn-primary" disabled={applyingFix} onClick={applyFix}>
            {applyingFix ? 'Applying…' : 'Apply fix'}
          </button>
        </div>
      )}

      <CookLog recipeId={r.id} recipe={r} changes={logChanges} />

      <div className="sheet-actions">
        {/* To the trash, with Undo. Hers to delete are the ones she added. */}
        {r.canDelete !== false && <button className="btn btn-danger" onClick={() => onDelete(r.id)}>Delete</button>}
        <span className="spacer" />
        <button className="btn" onClick={onClose}>Close</button>
        <button className="btn btn-primary" onClick={() => onEdit(r.id)}>Edit</button>
      </div>
    </>
  );
}
