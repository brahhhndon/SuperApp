import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import { useBusy } from '../../shared/useBusy.js';
import { EMPTY, toSearch } from './activityFilters.js';
import { cadenceWords, shortDate, usd } from './lib.js';

const CADENCES = ['weekly', 'biweekly', 'semimonthly', 'monthly', 'yearly'];
const sentence = (words) => words.charAt(0).toUpperCase() + words.slice(1);
const cents = (n) => (Math.round(n * 100) / 100).toFixed(2);
// An emptied field means "the usual", not 0.
const number = (value) => {
  const words = String(value ?? '').replace(/[$,\s]/g, '');
  return words === '' ? null : Number(words);
};
import Pending from '../../shared/Pending.jsx';
import Problem from './Problem.jsx';

/**
 * One recurring payment, opened from Recurring (roadmap N14, Nov 7): every
 * charge it took, newest first, each price it has had, what it has cost in
 * all, and its purchases in Activity (GET /recurring/{id}). Its rows were a
 * dead end; their changes were reachable only from a single purchase.
 *
 * Changed from here too (N14): how often, subscription or bill, its amount
 * range and days early or late, with Undo (POST /recurring/{id}/edit, which
 * is "This repeats" said of its latest charge); and, from Recurring, "I
 * cancelled it" and "Not recurring" (`onAnswer`, Recurring's own, with its
 * Undo).
 *
 * stream: a Recurring row ({ id, name, cadence, ... }), or null when closed
 * onAnswer(stream, answer, words): Recurring's answer, when it can be given here
 * onChanged(): Recurring reads its list again
 * startEditing: opened from a row's menu at "Change it" (roadmap X2): the
 *   form opens once the stream is read
 */
export default function StreamSheet({ stream, onClose, onAnswer, onChanged, startEditing = false }) {
  const [form, setForm] = useState(null);
  // The stream whose form the menu opened, so it opens once a time.
  const [editFor, setEditFor] = useState(null);
  const cadenceRef = useRef(null);
  const [said, setSaid] = useState(null);
  // A Save shows it waits (useBusy.js, Nov 8).
  const { busy, run, props: busyProps } = useBusy();
  const [failed, setFailed] = useState('');
  const asked = stream?.id ?? null;
  const [answer, setAnswer] = useState({ asked: null, data: null, error: '' });
  useEffect(() => {
    if (asked == null) return undefined;
    let live = true;
    money.get(`/recurring/${asked}`)
      .then((d) => { if (live) setAnswer({ asked, data: d, error: '' }); })
      .catch((err) => { if (live) setAnswer({ asked, data: null, error: err.message || 'Could not read it.' }); });
    return () => { live = false; };
  }, [asked]);
  const data = answer.asked === asked ? answer.data : null;
  const error = answer.asked === asked ? answer.error : '';
  const s = data?.stream;
  const close = () => { setForm(null); setSaid(null); setFailed(''); setEditFor(null); onClose(); };

  // The range and the window go only when they are the stream's own or you
  // changed them: sending the shown ±5% every time narrowed a subscription's
  // band (a later price rise stopped matching), refused a utility whose
  // amounts swing, and failed for rent in parts (its latest charge is a part).
  const startEdit = () => {
    const amount = Number(s.variable ? s.average : s.last_amount) || 0;
    setFailed('');
    setForm({ cadence: s.cadence, kind: s.kind === 'bill' ? 'bill' : 'subscription',
      min: s.amount_min != null ? cents(s.amount_min) : cents(amount * 0.95),
      max: s.amount_max != null ? cents(s.amount_max) : cents(amount * 1.05),
      rangeSet: s.amount_min != null,
      within: String(s.day_window ?? data.windows?.[s.cadence] ?? 5), withinSet: s.day_window != null });
  };
  if (startEditing && s && editFor !== asked) {
    setEditFor(asked);
    startEdit();
  }
  const editing = Boolean(form);
  useEffect(() => {
    if (startEditing && editing) cadenceRef.current?.focus();
  }, [startEditing, editing]);
  // A new rhythm brings its own usual window, unless you set one.
  const setCadence = (cadence) => setForm((f) => ({
    ...f, cadence, within: f.withinSet ? f.within : String(data.windows?.[cadence] ?? f.within) }));
  const save = async () => {
    setFailed('');
    try {
      const body = { cadence: form.cadence, kind: form.kind };
      if (form.rangeSet) Object.assign(body, { amount_min: number(form.min), amount_max: number(form.max) });
      if (form.withinSet) body.day_window = number(form.within);
      const r = await money.post(`/recurring/${asked}/edit`, body);
      setAnswer({ asked, data: r.detail, error: '' });
      setForm(null);
      setSaid({ text: `Changed: ${cadenceWords(r.detail.stream.cadence)}, a ${r.detail.stream.kind}`, undo: r.undo });
      onChanged?.();
    } catch (err) {
      setFailed(err.message || 'Could not change it.');
    }
  };
  const undo = async () => {
    const back = said?.undo;
    if (!back) return;
    setFailed('');
    // Kept until it has worked: a failed Undo took itself away with the change still standing.
    try {
      const r = await money.post(`/recurring/${asked}/edit/undo`, back);
      setSaid(null);
      setAnswer({ asked, data: r.detail, error: '' });
      onChanged?.();
    } catch (err) {
      setFailed(err.message || 'Could not undo that.');
    }
  };
  return (
    <Sheet open={asked != null} onClose={close} title={stream?.name || ''} titleId="money-stream-sheet" scope="section-money">
      {error && <Problem error={error} />}
      {!data && !error && <Pending label="Reading its charges" />}
      {s && (
        <div className="money-stack">
          <div className="money-stat">
            <p className="money-big-2">{s.variable ? 'About ' : ''}{usd(s.variable ? s.average : s.last_amount)} {cadenceWords(s.cadence)}</p>
            <p className="money-stat-note">
              {s.next_date ? `Next ${shortDate(s.next_date)}` : 'Not expected again'}
              {s.account_name ? ` · ${s.account_name}${s.account_mask ? ` ••${s.account_mask}` : ''}` : ''}
            </p>
          </div>
          {said && (
            <p className="money-said" role="status">
              {said.text}
              <button type="button" className="btn money-quiet" onClick={undo}>Undo</button>
            </p>
          )}
          {failed && <p className="money-error" role="alert">{failed}</p>}
          {form ? (
            <div className="money-repeat-form" role="group" aria-label={`Change ${s.name}`}>
              <label htmlFor="money-stream-cadence" className="money-label">How often</label>
              <select id="money-stream-cadence" ref={cadenceRef} className="money-select" value={form.cadence}
                onChange={(e) => setCadence(e.target.value)}>
                {CADENCES.map((c) => <option key={c} value={c}>{sentence(cadenceWords(c))}</option>)}
              </select>
              <div className="money-actions" role="group" aria-label="What it is">
                {[['subscription', 'Subscription'], ['bill', 'Bill']].map(([id, label]) => (
                  <button key={id} type="button" className="btn" aria-pressed={form.kind === id}
                    onClick={() => setForm({ ...form, kind: id })}>{label}</button>
                ))}
              </div>
              <div className="money-field-pair">
                <label className="money-field">
                  <span className="money-label">Amount from ($)</span>
                  <input className="money-input" inputMode="decimal" value={form.min} autoComplete="off"
                    onChange={(e) => setForm({ ...form, min: e.target.value, rangeSet: true })} />
                </label>
                <label className="money-field">
                  <span className="money-label">Amount to ($)</span>
                  <input className="money-input" inputMode="decimal" value={form.max} autoComplete="off"
                    onChange={(e) => setForm({ ...form, max: e.target.value, rangeSet: true })} />
                </label>
              </div>
              <label className="money-field">
                <span className="money-label">Within how many days of its date</span>
                <input className="money-input" type="number" inputMode="numeric" min={0} step={1} value={form.within}
                  onChange={(e) => setForm({ ...form, within: e.target.value, withinSet: true })} />
              </label>
              <p className="money-why">A charge here outside these is ordinary shopping: it doesn’t move this on.</p>
              <div className="money-actions">
                <button type="button" className="btn btn-primary" {...busyProps('save')} onClick={() => run('save', save)}>
                  {busy === 'save' ? 'Saving…' : 'Save'}
                </button>
                <button type="button" className="btn" onClick={() => setForm(null)}>Cancel</button>
              </div>
            </div>
          ) : (
            <div className="money-actions">
              <button type="button" className="btn" onClick={startEdit}>Change it</button>
              {onAnswer && s.kind === 'subscription' && s.answer !== 'cancelled' && (
                <button type="button" className="btn money-quiet"
                  onClick={() => { onAnswer(s, 'cancelled', 'watching for another charge'); close(); }}>I cancelled it</button>
              )}
              {onAnswer && s.answer !== 'not_one' && (
                <button type="button" className="btn money-quiet"
                  onClick={() => { onAnswer(s, 'not_one', s.kind === 'subscription' ? 'not a subscription' : 'not recurring'); close(); }}>
                  {s.kind === 'subscription' ? 'Not a subscription' : 'Not recurring'}
                </button>
              )}
            </div>
          )}
          <dl className="money-sum">
            <div><dt>Charges</dt><dd>{data.charges.length}</dd></div>
            <div><dt>In all</dt><dd>{usd(data.total)}</dd></div>
            {data.charges.length > 0 && <div><dt>Since</dt><dd>{shortDate(data.charges.at(-1).date)}</dd></div>}
          </dl>
          {data.prices.length > 1 && (
            <>
              <h3 className="money-h3">Its prices</h3>
              <ol className="money-rows" aria-label={`${s.name}’s prices`}>
                {data.prices.map((p, i) => (
                  <li className="money-row money-row-tight" key={`${p.date}-${i}`}>
                    <span className="money-row-main"><span className="money-row-name">From {shortDate(p.date)}</span></span>
                    <span className="money-row-amount">{usd(p.amount)}</span>
                  </li>
                ))}
              </ol>
            </>
          )}
          {data.charges.length > 0 && (
            <>
              <h3 className="money-h3">Every charge</h3>
              <ul className="money-rows" aria-label={`${s.name}’s charges`}>
                {data.charges.map((c) => (
                  <li className="money-row money-row-tight" key={c.id}>
                    <span className="money-row-main">
                      <span className="money-row-name">{shortDate(c.date)}</span>
                      {c.pending && <span className="money-row-sub">pending</span>}
                    </span>
                    <span className="money-row-amount">{usd(c.amount)}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {s.merchant_key && (
            <Link className="btn money-explain" onClick={onClose}
              to={{ search: toSearch({ ...EMPTY, shop: s.merchant_key, shopname: s.name }), hash: '#activity' }}>
              See them in Activity
            </Link>
          )}
        </div>
      )}
    </Sheet>
  );
}
