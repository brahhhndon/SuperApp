import { useCallback, useEffect, useRef, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { setFolded } from '../../shared/folds.js';
import { getViewer } from '../../shared/viewer.js';
import Sheet from '../../shared/Sheet.jsx';
import Icon from '../../shared/Icon.jsx';
import { accountLine, dateWithYear, labelOf, shortDate, usd } from './lib.js';

/**
 * Goals and money set aside (roadmap X10; Copilot's and Monarch's goals): a
 * target, an optional date, and what funds it, a linked savings account's
 * balance or amounts you note yourself. Each says how far along it is, what
 * a month gets it there by its date, and whether it's on track, in words
 * with an icon, never by color alone. The arithmetic is the server's
 * (apps/money/goals.py). Read only toward the bank: linking an account reads
 * its balance, and nothing here moves money.
 *
 * On Overview as an arrangeable card that folds to its count and how many
 * are on track (Fold.jsx); a goal opens its sheet to note an amount, edit or
 * remove it, each with Undo.
 */
const FOLD = 'money:overview-goals';
const SHOWN_NOTES = 5;

const STATE_ICON = { reached: 'check', on_track: 'check', behind: 'clock', past: 'clock' };
const STATE_TONE = { reached: 'paid', on_track: 'paid', behind: 'soon', past: 'late', no_date: 'none' };

/** Where a goal stands, in words. */
export function goalWords(g) {
  const by = g.due ? dateWithYear(g.due) : '';
  switch (g.state) {
    case 'reached': return 'Reached';
    case 'on_track': return `On track · ${usd(g.monthly, { whole: true })} a month gets there by ${by}`;
    case 'behind': return `Behind by ${usd(g.behind_by, { whole: true })} · ${usd(g.monthly, { whole: true })} a month gets there by ${by}`;
    case 'past': return `Its date, ${by}, has passed · ${usd(g.to_go, { whole: true })} to go`;
    default: return `${usd(g.to_go, { whole: true })} to go · no date set`;
  }
}

function State({ goal }) {
  const icon = STATE_ICON[goal.state];
  return (
    <span className={`money-cardrow-due is-${STATE_TONE[goal.state] || 'none'}`}>
      {icon && <Icon name={icon} />}<span>{goalWords(goal)}</span>
    </span>
  );
}

/* Spans, as they sit inside a row's button too; `money-goal-bar` makes the bar a block. */
function Progress({ goal }) {
  return (
    <>
      <span className="money-cat-bar money-goal-bar" role="img"
        aria-label={`${usd(goal.has, { whole: true })} of ${usd(goal.target, { whole: true })}, ${Math.round(goal.progress * 100)}%`}>
        <span className="money-cat-fill" style={{ width: `${goal.progress * 100}%` }} />
      </span>
      <span className="money-row-sub">
        {usd(goal.has, { whole: true })} of {usd(goal.target, { whole: true })} · {Math.round(goal.progress * 100)}%
      </span>
    </>
  );
}

/** Why a goal's account no longer funds it (goals.py `_why_not`), in words. */
export function unlinkedWords(why) {
  const now = {
    hidden: 'is hidden now',
    partner: `is marked ${labelOf('partner') || 'the partner’s'} now`,
    // Her goal, whose account is marked his now (goals.py `_why_not`).
    owner: `is marked ${getViewer().ownerName}’s now`,
    disconnected: 'is at a bank that’s disconnected',
  }[why] || 'is gone';
  return `Its account ${now}, so its balance doesn’t count toward this goal. Edit the goal to fund it another way.`;
}

const blank = { name: '', target: '', due: '', account_id: '', saved: '' };

function GoalForm({ start, accounts, goalId, unlinked = null, onSubmit, onCancel, busy }) {
  const [form, setForm] = useState(start);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const submit = (event) => {
    event.preventDefault();
    onSubmit(form);
  };
  return (
    <form className="money-trip-form" onSubmit={submit}>
      <label className="money-field">
        <span className="money-label">Name</span>
        <input className="money-input" value={form.name} maxLength={80} required placeholder="Emergency fund"
          autoComplete="off" onChange={set('name')} />
      </label>
      <div className="money-field-pair">
        <label className="money-field">
          <span className="money-label">Target</span>
          <input className="money-input" inputMode="decimal" value={form.target} required placeholder="5000"
            autoComplete="off" onChange={set('target')} />
        </label>
        <label className="money-field">
          <span className="money-label">By (optional)</span>
          <input type="date" className="money-input" value={form.due} onChange={set('due')} />
        </label>
      </div>
      <label className="money-field">
        <span className="money-label">Funded by</span>
        <select className="money-select" value={form.account_id} onChange={set('account_id')}>
          <option value="">Amounts I note myself</option>
          {/* Kept as it was, so a name-only edit leaves the link be; never picked anew. */}
          {unlinked && <option value={unlinked.id} disabled>Its account, no longer linked</option>}
          {accounts.map((a) => (
            <option key={a.id} value={a.id} disabled={a.goal_id != null && a.goal_id !== goalId}>
              {accountLine(a.name, a.mask, a.owner)}: {usd(a.balance, { whole: true })}
              {a.goal_id != null && a.goal_id !== goalId ? ' (funds another goal)' : ''}
            </option>
          ))}
        </select>
      </label>
      {goalId == null && !form.account_id && (
        <label className="money-field">
          <span className="money-label">Already set aside (optional)</span>
          <input className="money-input" inputMode="decimal" value={form.saved} placeholder="0" autoComplete="off"
            onChange={set('saved')} />
        </label>
      )}
      <p className="money-dim money-small">
        {form.account_id ? 'The account’s balance is what the goal has. Linking it moves nothing.'
          : 'Note what you put aside as you go. Nothing here moves money.'}
      </p>
      <div className="money-actions">
        <button type="submit" className="btn btn-primary" disabled={busy}>{goalId == null ? 'Add' : 'Save'}</button>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

const asNumber = (text) => Number(String(text).replace(/[$,\s]/g, ''));

function payload(form, { saved = true } = {}) {
  return {
    name: form.name, target: asNumber(form.target), due: form.due || null, account_id: form.account_id || null,
    ...(saved && form.saved ? { saved: asNumber(form.saved) } : {}),
  };
}

function GoalSheet({ goal, accounts, onClose, act, busy }) {
  const [editing, setEditing] = useState(false);
  const [amount, setAmount] = useState('');
  const [allNotes, setAllNotes] = useState(false);
  const g = goal;
  const note = (sign) => {
    const value = asNumber(amount);
    if (!value) return;
    act(async () => {
      const r = await money.post(`/goals/${g.id}/amounts`, { amount: sign * Math.abs(value) });
      setAmount('');
      return { text: `${sign > 0 ? 'Put aside' : 'Took out'} ${usd(value)} for ${g.name}`,
        undo: () => money.del(`/goals/${g.id}/amounts/${r.amount_id}`) };
    });
  };
  const removeNote = (n) => act(async () => {
    await money.del(`/goals/${g.id}/amounts/${n.id}`);
    return { text: `Removed ${n.amount < 0 ? '−' : '+'}${usd(Math.abs(n.amount))} from ${g.name}`,
      undo: () => money.post(`/goals/${g.id}/amounts`, { amount: n.amount, day: n.day }) };
  });
  const notes = allNotes ? g?.amounts || [] : (g?.amounts || []).slice(0, SHOWN_NOTES);
  return (
    <Sheet open={Boolean(g)} onClose={onClose} title={g?.name || 'Goal'} titleId="money-goal-title" scope="section-money">
      {g && !editing && (
        <div className="money-stack">
          <div className="money-stat">
            <p className="money-big-2">{usd(g.has, { whole: true })}</p>
            <p className="money-stat-note">of {usd(g.target, { whole: true })}{g.due ? ` by ${dateWithYear(g.due)}` : ''}</p>
          </div>
          <Progress goal={g} />
          <State goal={g} />
          {g.state === 'on_track' && g.ahead_by > 0 && (
            <p className="money-dim money-small">{usd(g.ahead_by, { whole: true })} ahead of a steady pace to its date.</p>
          )}
          <p className="money-dim money-small">
            {g.account
              ? `Funded by ${accountLine(g.account.name, g.account.mask, g.account.owner)}: its balance${g.account.balance_at ? ` as of ${shortDate(String(g.account.balance_at).slice(0, 10))}` : ''}. Read only.`
              : g.unlinked ? unlinkedWords(g.unlinked.why) : 'Funded by the amounts you note.'}
          </p>
          {!g.account && !g.unlinked && (
            <div className="money-field">
              <label className="money-label" htmlFor="money-goal-amount">An amount</label>
              <div className="money-actions">
                <input id="money-goal-amount" className="money-input money-input-small" inputMode="decimal"
                  value={amount} placeholder="100" autoComplete="off" onChange={(e) => setAmount(e.target.value)} />
                <button type="button" className="btn btn-primary" disabled={busy} onClick={() => note(1)}>Put aside</button>
                <button type="button" className="btn" disabled={busy} onClick={() => note(-1)}>Took out</button>
              </div>
            </div>
          )}
          {!g.account && !g.unlinked && g.amounts.length > 0 && (
            <>
              <h3 className="money-h3">Noted</h3>
              <ul className="money-rows">
                {notes.map((n) => (
                  <li className="money-row money-row-tight" key={n.id}>
                    <span className="money-row-main"><span className="money-row-name">{shortDate(n.day)}</span></span>
                    <span className="money-row-amount">{n.amount < 0 ? '−' : '+'}{usd(n.amount)}</span>
                    <button type="button" className="money-link" disabled={busy} onClick={() => removeNote(n)}
                      aria-label={`Remove ${n.amount < 0 ? 'the amount taken out' : 'the amount put aside'} on ${shortDate(n.day)}, ${usd(n.amount)}`}>Remove</button>
                  </li>
                ))}
              </ul>
              {g.amounts.length > SHOWN_NOTES && (
                <button type="button" className="money-link" onClick={() => setAllNotes(!allNotes)}>
                  {allNotes ? 'Show fewer' : `Show all ${g.amounts.length}`}
                </button>
              )}
            </>
          )}
          {/* Each person's goals are their own (2026-11-14: "Give her her own"): she edits hers. */}
          {(
          <div className="money-actions">
            <button type="button" className="btn" onClick={() => setEditing(true)}>Edit</button>
            <button type="button" className="btn btn-danger" onClick={() => act(async () => {
              await money.del(`/goals/${g.id}`);
              onClose();
              return { text: `Removed ${g.name}`, undo: () => money.post(`/goals/${g.id}/restore`, {}) };
            })}>Remove</button>
          </div>
          )}
        </div>
      )}
      {g && editing && (
        <GoalForm goalId={g.id} accounts={accounts} unlinked={g.unlinked}
          start={{ name: g.name, target: String(g.target), due: g.due || '', account_id: g.account?.id || g.unlinked?.id || '' }}
          onCancel={() => setEditing(false)}
          onSubmit={(form) => act(async () => {
            const r = await money.patch(`/goals/${g.id}`, payload(form, { saved: false }));
            setEditing(false);
            return { text: `Saved ${r.goal.name}`, undo: () => money.post(`/goals/${g.id}/undo`, { undo: r.undo }) };
          })} />
      )}
    </Sheet>
  );
}

export default function Goals() {
  const [data, setData] = useState(null);
  const [adding, setAdding] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [said, setSaid] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => money.get('/goals').then((d) => { setData(d); return d; }), []);
  useEffect(() => {
    let live = true;
    money.get('/goals').then((d) => { if (live) setData(d); }).catch(() => {});
    return () => { live = false; };
  }, []);

  // Every change: do it, say what changed with its Undo, read the list again.
  // One at a time: a double tap on Put aside noted the amount twice (review, Dec 24 2026).
  const acting = useRef(false);
  const act = async (fn) => {
    if (acting.current) return;
    acting.current = true;
    setBusy(true);
    try {
      const told = await fn();
      setSaid(told || null);
      setError('');
    } catch (err) {
      setError(err.message || 'Could not save that.');
    } finally {
      acting.current = false;
      setBusy(false);
      await load().catch(() => {});
    }
  };
  const undo = () => said?.undo && act(async () => { await said.undo(); return { text: 'Undone', undo: null }; });

  if (!Array.isArray(data?.items)) return null;
  const items = data.items;
  const accounts = data.accounts || [];
  const opened = items.find((g) => g.id === openId) || null;
  const dated = items.filter((g) => g.due);
  const onTrack = dated.filter((g) => g.state === 'on_track' || g.state === 'reached').length;
  const summary = !items.length ? 'None yet'
    : dated.length ? `${onTrack} of ${dated.length} with a date on track` : `${items.length} without a date`;

  return (
    <Fold id={FOLD} title="Goals" count={items.length || null} summary={summary}
      className="money-card" titleClassName="money-h2" headingId="money-goals" region
      aside={!adding && <button type="button" className="btn" onClick={() => { setFolded(FOLD, false); setAdding(true); }}>Add a goal</button>}>
      {said && (
        <p className="money-said" role="status">
          {said.text}
          {said.undo && <button type="button" className="btn" onClick={undo}>Undo</button>}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      {items.length === 0 && !adding && (
        <p className="money-dim">
          Money set aside for something: an amount, and a date if there is one. Fund it from a savings account’s
          balance, or note what you put aside yourself. Nothing here moves money.
        </p>
      )}
      {adding && (
        <GoalForm start={blank} accounts={accounts} busy={busy} onCancel={() => setAdding(false)}
          onSubmit={(form) => act(async () => {
            const g = await money.post('/goals', payload(form));
            setAdding(false);
            return { text: `Added ${g.name}`, undo: () => money.del(`/goals/${g.id}`) };
          })} />
      )}
      {items.length > 0 && (
        <ul className="money-rows">
          {items.map((g) => (
            <li key={g.id}>
              <button type="button" className="money-row money-row-wrap money-row-open" onClick={() => setOpenId(g.id)}
                aria-label={`${g.name}: ${usd(g.has, { whole: true })} of ${usd(g.target, { whole: true })}, ${goalWords(g)}. Open it`}>
                <span className="money-row-main">
                  <span className="money-row-name">{g.name}</span>
                  <Progress goal={g} />
                  <State goal={g} />
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <GoalSheet key={openId ?? 'none'} goal={opened} accounts={accounts} onClose={() => setOpenId(null)} act={act} busy={busy} />
    </Fold>
  );
}
