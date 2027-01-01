import { useEffect, useRef, useState } from 'react';
import { money } from '../../shared/api.js';
import { InsetChoice, InsetRow } from '../../shared/InsetList.jsx';
import { haptic } from '../../shared/haptic.js';
import CategoryOptions from './CategoryOptions.jsx';
import { categoryLabel } from './categories.js';
import { partnerName, usd } from './lib.js';

/**
 * Split a purchase (roadmap X6; Copilot's and Lunch Money's splits): one
 * charge as lines, each in its own category, with an optional note and its
 * own "Shared with the partner", by dollars or by percent. The lines must add up
 * to the purchase, and the form says what's left until they do. Two quick
 * starts: "50/50 with the partner" (his half in its category, hers the same and
 * marked shared, so it counts in With the partner's shared total as her half) and
 * equal shares.
 *
 * Every total in Money then reads the lines in the purchase's place
 * (apps/money/splits.py); Activity still lists it once, marked Split. Saving
 * says so with an Undo that puts back exactly what was there, and "Make it
 * one purchase" takes the split away (also with Undo).
 *
 * A private purchase can be split too. Its lines show as it does, by its
 * label: the server never sends their notes, so the form doesn't offer them
 * (a line saved without one keeps its note).
 *
 * Spreading a charge over 3, 6 or 12 months isn't offered: a line in another
 * month would part Spending from cash flow (splits.py says more).
 */

const toCents = (n) => Math.round(Number(n) * 100);
const fromCents = (c) => (c / 100).toFixed(2);
// What a typed amount or percent says: "$1,200.50" → 1200.5; '' or junk → NaN.
const number = (value) => {
  const words = String(value ?? '').replace(/[$,%\s]/g, '');
  return words === '' ? NaN : Number(words);
};

/** `n` equal shares of `cents`, the last taking what rounding leaves. */
export function equalShares(cents, n) {
  const each = Math.floor(cents / n);
  return Array.from({ length: n }, (_, i) => (i === n - 1 ? cents - each * (n - 1) : each));
}

/**
 * The lines as the server takes them ({ amount, category, note?, shared }),
 * in dollars of the purchase, or `null` while they don't add up. In percent,
 * each line is its share of the purchase to the cent, the last taking what
 * rounding leaves, so the dollars always add up exactly.
 */
export function toLines(rows, { mode, total, withNotes }) {
  const whole = Math.abs(toCents(total));
  const values = rows.map((r) => number(r.value));
  if (rows.length < 2 || values.some((v) => !Number.isFinite(v) || v <= 0)) return null;
  let cents;
  if (mode === 'percent') {
    if (Math.abs(values.reduce((a, b) => a + b, 0) - 100) > 0.001) return null;
    cents = values.map((v) => Math.round((whole * v) / 100));
    cents[cents.length - 1] = whole - cents.slice(0, -1).reduce((a, b) => a + b, 0);
    if (cents.some((c) => c <= 0)) return null;
  } else {
    cents = values.map(toCents);
    if (cents.reduce((a, b) => a + b, 0) !== whole) return null;
  }
  return rows.map((r, i) => ({
    amount: Number(fromCents(cents[i])), category: r.category || null, shared: Boolean(r.shared),
    ...(withNotes ? { note: r.note || '' } : {}),
  }));
}

/** What's left to place, in words: "$12.34 left", "$5.00 over", "Adds up". */
export function leftWords(rows, { mode, total }) {
  const whole = Math.abs(toCents(total));
  const sum = rows.reduce((a, r) => a + (Number.isFinite(number(r.value)) ? number(r.value) : 0), 0);
  const empty = rows.findIndex((r) => !(number(r.value) > 0));
  const needs = empty >= 0 ? { done: false, text: `Line ${empty + 1} needs an amount` } : null;
  if (mode === 'percent') {
    const left = Math.round((100 - sum) * 100) / 100;
    if (Math.abs(left) < 0.001) return needs || { done: true, text: 'Adds up to 100%' };
    const dollars = usd(Math.abs(left) / 100 * (whole / 100));
    return { done: false, text: left > 0 ? `${left}% left (${dollars})` : `${-left}% over (${dollars})` };
  }
  const left = whole - toCents(sum);
  if (left === 0) return needs || { done: true, text: `Adds up to ${usd(whole / 100)}` };
  return { done: false, text: left > 0 ? `${usd(left / 100)} left` : `${usd(-left / 100)} over` };
}

const blank = (category = '') => ({ category, value: '', note: '', shared: false });

/* In the purchase sheet it is one row (2026-11-08): "Split", and "No" or
   how many parts. `open` and `onToggle` are the sheet's, which keeps one
   row open at a time; opened, a purchase not split starts as two halves, and
   a split one shows its lines. `onDone` closes the row once a split is saved.
   `onDirty(bool)`: whether lines are changed and not saved (the row says
   "Unsaved", and the sheet asks before dropping them); a split already
   saved can be saved again only once something changed.
   `startOpen`: opened from a row's menu ("Split…", roadmap X2): the lines
   are open to edit as soon as they can be (a split one's once read). */
export default function SplitEditor({
  tx, categories, onChanged, onSaid, open = false, onToggle, onDone, onDirty, startOpen = false,
}) {
  const [lines, setLines] = useState(null);         // the saved lines, once read
  const [form, setForm] = useState(null);           // { mode, rows } while editing
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const total = Math.abs(Number(tx.amount) || 0);
  const path = `/transactions/${encodeURIComponent(tx.id)}/split`;
  const withNotes = !tx.private;

  useEffect(() => {
    if (!tx.split) return undefined;
    let live = true;
    money.get(path).then((r) => { if (live) setLines(r?.lines || []); }).catch(() => {});
    return () => { live = false; };
  }, [path, tx.split]);

  const nameOf = (id) => (id ? categoryLabel(id, categories) : 'Not sorted');
  const halves = (category) => equalShares(toCents(total), 2).map((c) => ({ ...blank(category), value: fromCents(c) }));

  const start = () => {
    setError('');
    const saved = tx.split && lines?.length ? lines : null;
    setForm({
      mode: 'dollars',
      rows: saved ? saved.map((x) => ({ category: x.category || '', value: fromCents(toCents(Math.abs(x.amount))),
        note: x.note || '', shared: Boolean(x.shared) })) : halves(tx.category || ''),
    });
  };
  // Opened: a purchase not split goes straight to its two halves; a split
  // one shows its lines, or (from the menu, the first time) its lines to
  // edit once they're read. Closed: whatever was being typed goes.
  const [seen, setSeen] = useState(false);
  const [first, setFirst] = useState(startOpen);
  if (open && !seen && (!tx.split || lines)) {
    setSeen(true);
    setFirst(false);
    if (!tx.split || first) start();
  }
  if (!open && seen) {
    setSeen(false);
    setForm(null);
    setError('');
  }
  const formRef = useRef(null);
  const opened = Boolean(form);
  const touched = Boolean(form?.touched);
  useEffect(() => { onDirty?.(touched); }, [onDirty, touched]);
  // Opened from the menu: the first line's category has the keyboard.
  useEffect(() => {
    if (startOpen && opened) formRef.current?.querySelector('select, input')?.focus();
  }, [startOpen, opened]);
  const setRow = (i, patch) => setForm((f) => ({ ...f, touched: true, rows: f.rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) }));
  // A new way of counting starts each line at its share in that way.
  const setMode = (mode) => setForm((f) => {
    if (f.mode === mode) return f;
    const whole = toCents(total) || 1;
    const rows = f.rows.map((r) => {
      const v = number(r.value);
      if (!Number.isFinite(v)) return r;
      return { ...r, value: mode === 'percent' ? String(Math.round((toCents(v) / whole) * 10000) / 100) : fromCents(Math.round((whole * v) / 100)) };
    });
    return { mode, rows, touched: true };
  });
  const halfAndHalf = () => setForm((f) => {
    const [mine, hers] = halves(f.rows[0]?.category || tx.category || '');
    const theirs = { ...hers, shared: true, note: withNotes ? `${partnerName()}’s half` : '' };
    return f.mode === 'percent'
      ? { ...f, touched: true, rows: [{ ...mine, value: '50' }, { ...theirs, value: '50' }] }
      : { ...f, touched: true, rows: [mine, theirs] };
  });
  const equal = () => setForm((f) => {
    const n = Math.max(2, f.rows.length);
    const shares = f.mode === 'percent'
      ? equalShares(10000, n).map((c) => String(c / 100))
      : equalShares(toCents(total), n).map(fromCents);
    return { ...f, touched: true, rows: Array.from({ length: n }, (_, i) => ({ ...(f.rows[i] || blank(tx.category || '')), value: shares[i] })) };
  });

  const ready = form ? toLines(form.rows, { mode: form.mode, total, withNotes }) : null;
  const left = form ? leftWords(form.rows, { mode: form.mode, total }) : null;

  const send = async (body, words) => {
    haptic();
    setBusy(true);
    setError('');
    try {
      const r = await money.put(path, body);
      setLines(r.lines || []);
      setForm(null);
      onChanged(r.transaction);
      onDone?.();
      onSaid({
        text: words(r),
        undo: async () => {
          const back = await money.post(`${path}/undo`, { undo: r.undo });
          setLines(back.lines || []);
          onChanged(back.transaction);
        },
      });
    } catch (err) {
      setError(err.message || 'Could not save the split.');
    } finally {
      setBusy(false);
    }
  };
  const save = () => ready && send({ lines: ready }, (r) => `Split into ${r.lines.length}: ${r.lines.map((x) => nameOf(x.category)).join(', ')}`);
  const unsplit = () => send({ lines: [] }, () => `One purchase again, in ${nameOf(tx.category)}`);

  const shownLines = tx.split ? lines : [];
  if (!tx.split && total < 0.02) return null;
  const parts = shownLines?.length;
  return (
    <InsetRow label="Split" value={tx.split ? (parts ? `${parts} parts` : 'Yes') : 'No'} unsaved={touched} open={open} onToggle={onToggle}
      error={error}>
      <div className="money-split" role="group" aria-labelledby="money-split-h">
        <p className="money-sr" id="money-split-h">{tx.split ? 'Split' : 'Split this purchase'}</p>
        {/* `split` is 0 or 1, and a bare 0 would be drawn. */}
        {Boolean(tx.split) && !form && (
          <>
            {!shownLines && <p className="money-dim">Reading its lines…</p>}
            {shownLines?.length > 0 && (
              <ul className="money-split-lines">
                {shownLines.map((x) => (
                  <li key={x.line} className="money-split-line">
                    <span className="money-row-main">
                      <span className="money-row-name">{nameOf(x.category)}</span>
                      {(x.note || x.shared) && (
                        <span className="money-row-sub">
                          {[x.note, x.shared ? `Shared with ${partnerName()}` : ''].filter(Boolean).join(' · ')}
                        </span>
                      )}
                    </span>
                    <span className="money-row-amount">{usd(x.amount)}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="money-why">Each line counts in its own category; Activity lists it once.</p>
            <div className="money-actions">
              <button type="button" className="btn" disabled={busy || !shownLines} onClick={start}>Change the split</button>
              <button type="button" className="btn btn-ghost" disabled={busy} aria-busy={busy || undefined} onClick={unsplit}>
                {busy ? 'Saving…' : 'Make it one purchase'}
              </button>
            </div>
          </>
        )}
        {form && (
          <div className="money-split-form" ref={formRef}>
            <InsetChoice label="Split by" options={[['dollars', 'By $'], ['percent', 'By %']]} value={form.mode} onChange={setMode} />
            <div className="money-chips" role="group" aria-label="Quick splits">
              <button type="button" className="money-chip" onClick={halfAndHalf}>50/50 with {partnerName()}</button>
              <button type="button" className="money-chip" onClick={equal}>Equal shares</button>
            </div>
            {form.rows.map((r, i) => (
              <fieldset key={i} className="money-split-row">
                <legend className="money-sr">Line {i + 1}</legend>
                <div className="money-split-pair">
                  <label className="money-field">
                    <span className="money-label">Line {i + 1}</span>
                    <select className="money-select" value={r.category} onChange={(e) => setRow(i, { category: e.target.value })}>
                      <option value="">Not sorted</option>
                      <CategoryOptions categories={categories} kinds={['spend', 'bills']} keep={r.category} />
                    </select>
                  </label>
                  <label className="money-field money-split-amount">
                    <span className="money-label">{form.mode === 'percent' ? 'Percent' : 'Amount ($)'}</span>
                    <input className="money-input" inputMode="decimal" autoComplete="off" value={r.value}
                      placeholder={form.mode === 'percent' ? '50' : '0.00'}
                      onChange={(e) => setRow(i, { value: e.target.value })} />
                  </label>
                </div>
                {withNotes && (
                  <label className="money-field">
                    <span className="money-sr">Note for line {i + 1}</span>
                    <input className="money-input" value={r.note} maxLength={200} placeholder="Note (optional)"
                      autoComplete="off" onChange={(e) => setRow(i, { note: e.target.value })} />
                  </label>
                )}
                <div className="money-split-row-end">
                  <label className="money-switch">
                    <input type="checkbox" checked={r.shared} onChange={(e) => setRow(i, { shared: e.target.checked })} />
                    <span>Shared with {partnerName()}</span>
                  </label>
                  {form.rows.length > 2 && (
                    <button type="button" className="btn btn-ghost" aria-label={`Remove line ${i + 1}`}
                      onClick={() => setForm((f) => ({ ...f, touched: true, rows: f.rows.filter((_, j) => j !== i) }))}>Remove</button>
                  )}
                </div>
              </fieldset>
            ))}
            <button type="button" className="btn btn-ghost" disabled={form.rows.length >= 20}
              onClick={() => setForm((f) => ({ ...f, touched: true, rows: [...f.rows, blank()] }))}>Add a line</button>
            <p className={`money-split-left${left.done ? '' : ' money-up'}`} role="status">{left.text}</p>
            <div className="money-actions">
              <button type="button" className="btn btn-primary" disabled={!ready || busy || (Boolean(tx.split) && !touched)}
                aria-busy={busy || undefined} onClick={save}>{busy ? 'Saving…' : 'Save the split'}</button>
              <button type="button" className="btn btn-ghost"
                onClick={() => { setForm(null); setError(''); if (!tx.split) onDone?.(); }}>Cancel</button>
            </div>
          </div>
        )}
      </div>
    </InsetRow>
  );
}
