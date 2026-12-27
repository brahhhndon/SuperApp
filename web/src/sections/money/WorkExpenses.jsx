import { useCallback, useEffect, useId, useState } from 'react';
import { Link } from 'react-router';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { viewerStorage, isPartner } from '../../shared/viewer.js';
import { workMonthLink, workTripLink } from './activityFilters.js';
import { monthName, monthShort, shortDate, usd } from './lib.js';

/**
 * Work expenses (the owner, 2026-11-12: "often my charges are related to work
 * trips that I can expense ... flag charges as being work expenses - they
 * should still show as coming from my account, but should be calculated
 * differently").
 *
 * A purchase flagged as work stays on its account (Who paid, balances and Cash
 * flow still count it: the money did leave) but is left out of Spending's own
 * totals unless "Include work expenses" is on (kept on this device, per
 * person). Two tiles:
 *
 *   * `WorkExpenses`: the trips with what each cost, its status (open,
 *     submitted, reimbursed) and what is still owed back; purchases that look
 *     like a trip's, with why, to tick (nothing is flagged until ticked);
 *     trips found in the calendar to confirm; "always work" shops. Every
 *     change has an Undo. She reads the numbers and changes none of it.
 *   * `SpendingAndWork`: a stacked bar per month, spending beside the work
 *     expenses split into named trips, with the same numbers as a table.
 */

const KEY = 'super-app:money:include-work';

/** [on, set]: whether Spending's own totals count work expenses; off until switched on. */
export function useIncludeWork() {
  const [on, setOn] = useState(() => {
    try {
      return viewerStorage()?.getItem(KEY) === 'on';
    } catch {
      return false;
    }
  });
  const set = (next) => {
    setOn(next);
    try {
      viewerStorage()?.setItem(KEY, next ? 'on' : 'off');
    } catch { /* it still applies this visit */ }
  };
  return [on, set];
}

/** The param a Spending read adds when work expenses are counted. */
export const workParams = (include) => (include ? { work: 'include' } : {});

const STATUS_WORDS = { open: 'Not submitted', submitted: 'Submitted', reimbursed: 'Reimbursed' };
const NONE = new Set();
const purchases = (n) => `${n} ${n === 1 ? 'purchase' : 'purchases'}`;

function owedWords(t) {
  if (t.status === 'reimbursed') return t.owed > 0 ? `${usd(t.owed, { whole: true })} still short` : 'Paid back in full';
  return `${usd(t.owed, { whole: true })} owed to you`;
}

export function WorkExpenses({ include, setInclude, onChanged }) {
  const headingId = useId();
  const partner = isPartner();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [said, setSaid] = useState(null);       // { text, undo }
  const [busy, setBusy] = useState('');
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    let live = true;
    money.get('/work')
      .then((d) => { if (live) { setData(d); setError(''); } })
      .catch((err) => { if (live) setError(err.message || 'Could not read work expenses.'); });
    return () => { live = false; };
  }, [version]);

  const changed = () => { reload(); onChanged?.(); };
  // One change: run it, say what it did, keep its Undo.
  const act = async (name, fn, words) => {
    setBusy(name);
    try {
      const r = await fn();
      setError('');
      setSaid({ text: typeof words === 'function' ? words(r) : words, undo: r?.undo ? () => money.post('/work/undo', { undo: r.undo }) : null });
      changed();
      return r;
    } catch (err) {
      setError(err.message || 'Could not change that.');
      return null;
    } finally {
      setBusy('');
    }
  };
  const undo = async () => {
    const run = said?.undo;
    if (!run) return;
    setBusy('undo');
    try {
      await run();
      setSaid({ text: 'Undone', undo: null });
      changed();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    } finally {
      setBusy('');
    }
  };

  if (error && !data) {
    return (
      <Fold id="money:spending-work" title="Work expenses" summary="" className="money-card" titleClassName="money-h2" headingId={headingId} region>
        <p className="money-error" role="alert">{error}</p>
      </Fold>
    );
  }
  if (!data?.trips || !data.unattached || !data.rules) return null;
  const hasAny = data.trips.length > 0 || data.unattached.count > 0 || data.rules.length > 0;
  // Nothing flagged, nothing to confirm and no way to flag: the partner has no tile.
  if (!hasAny && partner) return null;

  const summary = data.total ? `${usd(data.total, { whole: true })} · ${usd(data.owed, { whole: true })} owed` : '';
  return (
    <Fold id="money:spending-work" title="Work expenses" summary={summary} count={data.trips.length || null}
      className="money-card" titleClassName="money-h2" headingId={headingId} region>
      <p className="money-dim">
        Still on the account that paid, so Who paid and Cash flow count them. Spending’s totals leave them out{include ? ' unless the switch below is on, and it is' : ''}.
      </p>
      <label className="money-switch money-switch-small">
        <input type="checkbox" role="switch" checked={include} onChange={(e) => setInclude(e.target.checked)} />
        <span>Include work expenses in Spending</span>
      </label>

      {hasAny && (
        <p className="money-work-total" aria-label="Work expenses in all">
          {usd(data.total, { whole: true })}
          <span className="money-dim money-small"> in all · {usd(data.owed, { whole: true })} still to come back</span>
        </p>
      )}
      {!hasAny && (
        <p className="money-dim">
          Nothing is marked as a work expense. Mark one from its sheet, or select several in Activity and tap Work expense.
        </p>
      )}

      {said && (
        <p className="money-said" role="status">
          {said.text}
          {said.undo && <button type="button" className="money-link" disabled={busy === 'undo'} onClick={undo}> Undo</button>}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}

      <ul className="money-rows">
        {data.trips.map((t) => (
          <TripRow key={t.id} trip={t} trips={data.trips} partner={partner} busy={busy} act={act} />
        ))}
        {data.unattached.count > 0 && (
          <li className="money-row money-work-trip">
            <span className="money-row-main">
              <span className="money-work-head">
                <span className="money-row-name">Not on a trip</span>
                <span className="money-row-amount">{usd(data.unattached.total, { whole: true })}</span>
              </span>
              <span className="money-row-sub">{purchases(data.unattached.count)} marked as work, in no trip yet</span>
            </span>
          </li>
        )}
      </ul>

      {!partner && <TripTools act={act} busy={busy} rules={data.rules} />}
    </Fold>
  );
}

function TripRow({ trip: t, trips = [], partner, busy, act }) {
  const [asking, setAsking] = useState(false);
  const [amount, setAmount] = useState('');
  const [finding, setFinding] = useState(null);       // { items, ticked } while the suggestions are open
  const [failed, setFailed] = useState('');
  const status = (next, words, body = {}) => act(`status-${t.id}`, () => money.post(`/work/trips/${t.id}/status`, { status: next, ...body }), words);

  const find = async () => {
    setFailed('');
    try {
      const r = await money.get(`/work/trips/${t.id}/suggest`);
      setFinding({ items: r.items.filter((i) => !i.flagged || i.on_trip !== t.id), more: r.more, ticked: new Set() });
    } catch (err) {
      setFailed(err.message || 'Could not look for purchases.');
    }
  };
  // Marking one moves it here, so it says which trip it is on now (review, Dec 24 2026).
  const onNow = (i) => (i.on_trip == null || i.on_trip === t.id ? ''
    : `On ${trips.find((x) => x.id === i.on_trip)?.name || 'another trip'} now; ticking it moves it here`);
  const tick = (id) => setFinding((f) => {
    const ticked = new Set(f.ticked);
    if (ticked.has(id)) ticked.delete(id); else ticked.add(id);
    return { ...f, ticked };
  });
  const ticked = finding ? finding.ticked : NONE;
  const attach = async () => {
    const ids = [...ticked];
    const r = await act(`attach-${t.id}`, () => money.post('/work/flag', { ids, on: true, trip_id: t.id }),
      (res) => `${purchases(res.changed)} marked as work expenses on ${t.name}`);
    if (r) setFinding(null);
  };

  const busyHere = busy === `status-${t.id}` || busy === `attach-${t.id}`;
  return (
    <li className="money-row money-work-trip">
      <span className="money-row-main">
        <span className="money-work-head">
          <span className="money-row-name">{t.name}</span>
          <span className="money-row-amount">{usd(t.total, { whole: true })}</span>
        </span>
        <span className="money-row-sub">
          {shortDate(t.start)} to {shortDate(t.end)}{t.city ? ` · ${t.city}` : ''} · {purchases(t.count)}
        </span>
        <span className="money-row-sub">
          <strong>{STATUS_WORDS[t.status] || t.status}</strong> · {owedWords(t)}
        </span>
        <span className="money-actions">
          {t.count > 0 && (
            <Link className="money-link" aria-label={`See ${t.name} purchases`} to={{ search: workTripLink(t.id), hash: '#activity' }}>See them</Link>
          )}
          {!partner && t.status === 'open' && (
            <button type="button" className="btn" disabled={Boolean(busy)} onClick={() => status('submitted', `${t.name} marked as submitted`)}>Mark submitted</button>
          )}
          {!partner && t.status !== 'reimbursed' && !asking && (
            <button type="button" className="btn" disabled={Boolean(busy)} onClick={() => { setAmount(String(t.total)); setAsking(true); }}>Mark reimbursed</button>
          )}
          {!partner && t.status !== 'open' && (
            <button type="button" className="money-link" disabled={Boolean(busy)} onClick={() => status('open', `${t.name} reopened`)}>Reopen</button>
          )}
          {!partner && !finding && (
            <button type="button" className="btn" disabled={Boolean(busy)} onClick={find}>Find purchases</button>
          )}
        </span>
        {asking && (
          <form className="money-trip-form" onSubmit={async (e) => {
            e.preventDefault();
            const r = await status('reimbursed', `${t.name} marked as reimbursed`, { amount });
            if (r) setAsking(false);
          }}>
            <label className="money-field">
              <span className="money-label">Amount that came back</span>
              <input className="money-input" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </label>
            <div className="money-actions">
              <button type="submit" className="btn btn-primary" disabled={busyHere}>Mark reimbursed</button>
              <button type="button" className="btn" onClick={() => setAsking(false)}>Cancel</button>
            </div>
          </form>
        )}
        {failed && <span className="money-error" role="alert">{failed}</span>}
        {finding && (
          <div className="money-work-find">
            {finding.items.length === 0 ? (
              <p className="money-dim">No purchases look like part of {t.name} that are not already marked.</p>
            ) : (
              <>
                <p className="money-dim money-small">
                  Purchases near {t.name}’s dates, with why each was picked. Nothing is marked until you tick it.
                </p>
                <ul className="money-rows">
                  {finding.items.map((i) => (
                    <li className="money-row" key={i.id}>
                      <label className="money-work-pick">
                        <input type="checkbox" checked={ticked.has(i.id)} onChange={() => tick(i.id)}
                          aria-label={[i.name, usd(i.amount), shortDate(i.date), onNow(i)].filter(Boolean).join(', ')} />
                        <span className="money-row-main">
                          <span className="money-row-name">{i.name}</span>
                          <span className="money-row-sub">{shortDate(i.date)} · {i.why.join(', ')}</span>
                          {onNow(i) && <span className="money-row-sub"><strong>{onNow(i)}</strong></span>}
                        </span>
                      </label>
                      <span className="money-row-amount">{usd(i.amount)}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            <div className="money-actions">
              {finding.items.length > 0 && (
                <button type="button" className="btn btn-primary" disabled={ticked.size === 0 || Boolean(busy)} onClick={attach}>
                  Mark {ticked.size || ''} as work expenses
                </button>
              )}
              <button type="button" className="btn" onClick={() => setFinding(null)}>Close</button>
            </div>
          </div>
        )}
      </span>
    </li>
  );
}

/** Adding a trip, finding trips in the calendar, and the "always work" shops. */
function TripTools({ act, busy, rules }) {
  const [form, setForm] = useState(null);
  const [found, setFound] = useState(null);        // calendar suggestions
  const [pasting, setPasting] = useState(null);    // pasted events text
  const [note, setNote] = useState('');

  const add = async (body, words) => act('trip', () => money.post('/work/trips', body), words);
  const submit = async (e) => {
    e.preventDefault();
    const r = await add({ name: form.name, start: form.start, end: form.end, city: form.city, source: 'manual' }, `${form.name || 'The trip'} added`);
    if (r) setForm(null);
  };
  const look = async (body) => {
    setNote('');
    try {
      const r = await money.post('/work/calendar/suggest', body);
      setFound(r.items || []);
      if (!(r.items || []).length) setNote('No work trips found. A trip needs a flight and a stay on the same days, or a title that says it is for work.');
    } catch (err) {
      setFound(null);
      setNote(err.message || 'Could not read the calendar.');
    }
  };
  const lookPasted = () => {
    let events;
    try {
      events = JSON.parse(pasting);
      if (!Array.isArray(events)) throw new Error('not a list');
    } catch {
      setNote('That is not a list of events. Paste the JSON a Claude session read from your calendar.');
      return;
    }
    look({ events });
  };
  const confirm = async (s) => {
    const r = await add({ name: s.name, start: s.start, end: s.end, city: s.city, event_ids: s.event_ids, source: 'calendar' }, `${s.name} added as a work trip`);
    if (r) setFound((list) => list.filter((x) => x !== s));
  };

  return (
    <div className="money-work-tools">
      <div className="money-actions">
        {!form && <button type="button" className="btn" onClick={() => setForm({ name: '', start: '', end: '', city: '' })}>Add a work trip</button>}
        <button type="button" className="btn" disabled={Boolean(busy)} onClick={() => look({})}>Find trips in my calendar</button>
        {pasting === null && <button type="button" className="money-link" onClick={() => setPasting('')}>Paste calendar events</button>}
      </div>
      {form && (
        <form className="money-trip-form" onSubmit={submit}>
          <label className="money-field">
            <span className="money-label">Name</span>
            <input className="money-input" value={form.name} maxLength={80} placeholder="Chicago offsite" autoComplete="off" required
              onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </label>
          <label className="money-field">
            <span className="money-label">City</span>
            <input className="money-input" value={form.city} maxLength={80} placeholder="Chicago" autoComplete="off"
              onChange={(e) => setForm({ ...form, city: e.target.value })} />
          </label>
          <div className="money-field-pair">
            <label className="money-field">
              <span className="money-label">First day</span>
              <input type="date" className="money-input" value={form.start} required onChange={(e) => setForm({ ...form, start: e.target.value })} />
            </label>
            <label className="money-field">
              <span className="money-label">Last day</span>
              <input type="date" className="money-input" value={form.end} min={form.start || undefined} required onChange={(e) => setForm({ ...form, end: e.target.value })} />
            </label>
          </div>
          <div className="money-actions">
            <button type="submit" className="btn btn-primary" disabled={Boolean(busy)}>Add</button>
            <button type="button" className="btn" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </form>
      )}
      {pasting !== null && (
        <div className="money-trip-form">
          <label className="money-field">
            <span className="money-label">Calendar events (JSON)</span>
            <textarea className="money-input" rows={4} value={pasting} onChange={(e) => setPasting(e.target.value)} />
          </label>
          <div className="money-actions">
            <button type="button" className="btn" disabled={!pasting.trim()} onClick={lookPasted}>Find trips in these</button>
            <button type="button" className="btn" onClick={() => setPasting(null)}>Close</button>
          </div>
        </div>
      )}
      {note && <p className="money-dim" role="status">{note}</p>}
      {found && found.length > 0 && (
        <>
          <p className="money-dim money-small">Trips the calendar suggests. Nothing is added until you add it.</p>
          <ul className="money-rows">
            {found.map((s) => (
              <li className="money-row money-row-wrap" key={`${s.start}-${s.name}`}>
                <span className="money-row-main">
                  <span className="money-row-name">{s.name}</span>
                  <span className="money-row-sub">{shortDate(s.start)} to {shortDate(s.end)}{s.city ? ` · ${s.city}` : ''} · {s.confidence}</span>
                  {s.why && <span className="money-row-sub">{Array.isArray(s.why) ? s.why.join(', ') : s.why}</span>}
                </span>
                <button type="button" className="btn" disabled={Boolean(busy)} onClick={() => confirm(s)}>Add trip</button>
              </li>
            ))}
          </ul>
        </>
      )}
      {rules.length > 0 && (
        <>
          <h3 className="money-h3">Always work</h3>
          <ul className="money-rows">
            {rules.map((r) => (
              <li className="money-row" key={r.merchant_key}>
                <span className="money-row-main"><span className="money-row-name">{r.label || r.merchant_key}</span>
                  <span className="money-row-sub">New purchases here are marked as work expenses</span></span>
                <button type="button" className="money-link" disabled={Boolean(busy)}
                  onClick={() => act('rule', () => money.del('/work/rules', { body: { merchant_key: r.merchant_key } }), `${r.label || 'That shop'} is no longer always work`)}>
                  Stop
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

// One swatch per trip, by its id so a trip keeps its color month to month; "not on a trip" is neutral.
const SWATCHES = ['violet', 'amber', 'rose', 'indigo', 'lime'];
const swatchOf = (trip) => (trip == null ? 'none' : SWATCHES[trip % SWATCHES.length]);

/**
 * "Spending and work": per month, what Spending counts and the work expenses
 * beside it, the work ones in a segment per named trip. The same numbers are a
 * table (the switch under the chart), and a tap on a bar opens that month's
 * work purchases.
 */
export function SpendingAndWork() {
  const headingId = useId();
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [table, setTable] = useState(false);
  useEffect(() => {
    let live = true;
    money.get('/work/chart', { params: { months: 12 } })
      .then((d) => { if (live) setData(d); })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, []);
  if (failed) {
    return (
      <Fold id="money:spending-and-work" title="Spending and work" summary="" className="money-card" titleClassName="money-h2" headingId={headingId} region>
        <p className="money-dim">Couldn’t load this just now. It will try again when you open Spending again.</p>
      </Fold>
    );
  }
  if (!data?.months) return null;
  const months = data.months;
  // Nothing marked anywhere: the chart would be Spending's own history again.
  if (!months.some((m) => m.work > 0)) return null;

  const tallest = Math.max(1, ...months.map((m) => m.personal + m.work));
  const trips = new Map();
  for (const m of months) for (const s of m.segments) {
    const k = s.trip ?? 'none';
    trips.set(k, { trip: s.trip, name: s.name, total: (trips.get(k)?.total || 0) + s.amount });
  }
  const legend = [...trips.values()].sort((a, b) => b.total - a.total);
  const words = (m) => `${monthName(m.month)}: ${usd(m.personal, { whole: true })} spending, ${usd(m.work, { whole: true })} work expenses${
    m.segments.length ? ` (${m.segments.map((s) => `${s.name} ${usd(s.amount, { whole: true })}`).join(', ')})` : ''}`;

  return (
    <Fold id="money:spending-and-work" title="Spending and work" summary={`${usd(months.reduce((s, m) => s + m.work, 0), { whole: true })} work`}
      className="money-card" titleClassName="money-h2" headingId={headingId} region>
      <ul className="money-legend" aria-label="Key">
        <li><span className="money-work-swatch is-spending" aria-hidden="true" /> Spending</li>
        {legend.map((l) => (
          <li key={l.trip ?? 'none'}><span className={`money-work-swatch is-${swatchOf(l.trip)}`} aria-hidden="true" /> {l.name}</li>
        ))}
      </ul>
      {!table ? (
        <ol className="money-history money-work-bars" aria-label="Spending and work expenses, the last twelve months">
          {months.map((m) => (
            <li key={m.month}>
              <Link className="money-work-bar" to={{ search: workMonthLink(m.month), hash: '#activity' }} aria-label={`${words(m)}; see the work purchases`}
                style={{ height: `${Math.max(4, ((m.personal + m.work) / tallest) * 100)}%` }}>
                {m.segments.map((s) => (
                  <span key={s.trip ?? 'none'} className={`money-work-seg is-${swatchOf(s.trip)}`} style={{ flexGrow: s.amount }} title={`${s.name}: ${usd(s.amount, { whole: true })}`} />
                ))}
                {m.personal > 0 && <span className="money-work-seg is-spending" style={{ flexGrow: m.personal }} />}
              </Link>
              <span className="money-history-label" aria-hidden="true">{monthShort(m.month)}</span>
            </li>
          ))}
        </ol>
      ) : (
        <table className="money-table">
          <caption className="money-sr">Spending and work expenses by month</caption>
          <thead><tr><th scope="col">Month</th><th scope="col">Spending</th><th scope="col">Work</th><th scope="col">Trips</th></tr></thead>
          <tbody>
            {months.map((m) => (
              <tr key={m.month}>
                <th scope="row">{monthName(m.month)}</th>
                <td>{usd(m.personal, { whole: true })}</td>
                <td>{usd(m.work, { whole: true })}</td>
                <td>{m.segments.map((s) => `${s.name} ${usd(s.amount, { whole: true })}`).join(', ') || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <label className="money-switch money-switch-small">
        <input type="checkbox" role="switch" checked={table} onChange={(e) => setTable(e.target.checked)} />
        <span>Show as a table</span>
      </label>
      <p className="money-dim money-small">
        Spending is what Spending counts without work expenses. A bar is spending plus work; tap one for that month’s work purchases.
      </p>
    </Fold>
  );
}
