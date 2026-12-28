import { useState } from 'react';
import { haptic } from '../../shared/haptic.js';
import { money } from '../../shared/api.js';
import CategoryOptions from './CategoryOptions.jsx';
import RulePreview from './RulePreview.jsx';
import TypedSelect from './TypedSelect.jsx';
import { categoryLabel } from './categories.js';
import { accountLine, partnerName, usd } from './lib.js';
import { isPartner } from '../../shared/viewer.js';

/**
 * Settings' rules (2026-11-06: "classify any merchant to a specific
 * category for future purchases"), version 2 (roadmap X8, migration 016).
 *
 * Each rule, a shop's or "names containing" words, shows its category and
 * what narrows it: an amount range ("$50 to $200"), one account, and
 * "Flagged to look over" (what it sorts still lands in Need you). Changing
 * its category or its conditions first asks the server what it would move
 * among purchases already here; when that is any, they are listed, ticked,
 * to untick any to leave (RulePreview.jsx), and nothing moves until a
 * button says so. A long list gets a search box, matched here on the
 * screen: nothing typed leaves the device.
 *
 * A private shop's rule shows its label; words that match a private
 * purchase never come back from the server, so such a rule says only that.
 *
 * Easy to see and fix (2026-11-09): each rule says in words what it does
 * and how many purchases it has sorted ("Every purchase from it goes to
 * Groceries as it arrives · 23 sorted by it"); a change, "Apply to earlier
 * purchases" (what it would move now, previewed with a tick on each) and
 * Stop each answer with Undo (the rule as it was, and what it moved). A
 * private rule's Stop leaves its shop private: only its category goes.
 * `onChanged` reads the list again.
 */

const SEARCH_FROM = 6;   // rules before the list gets a search box

const isName = (r) => r.kind === 'name';
const path = (r) => (isName(r) ? `/name-rules/${r.id}` : `/rules/${r.id}`);

function ruleName(r) {
  if (!isName(r)) return r.label || 'A shop';
  return r.pattern ? `Names containing “${r.pattern}”` : 'Names containing words you chose';
}

/** "$50 to $200 · On Amex ••1004 · Flagged to look over". */
function conditionWords(r, accounts = []) {
  const parts = [];
  const low = r.amount_min;
  const high = r.amount_max;
  if (low != null && high != null) parts.push(`${usd(low)} to ${usd(high)}`);
  else if (low != null) parts.push(`${usd(low)} or more`);
  else if (high != null) parts.push(`Up to ${usd(high)}`);
  if (r.account_id) {
    const a = accounts.find((x) => x.id === r.account_id);
    parts.push(a ? `On ${accountLine(a.name, a.mask, a.owner)}` : 'On an account no longer here');
  }
  if (r.flag) parts.push('Flagged to look over');
  return parts.join(' · ');
}

const blank = (v) => (v == null ? '' : String(v));

function ConditionsForm({ rule, accounts, onSave, onCancel }) {
  const [form, setForm] = useState({
    amount_min: blank(rule.amount_min), amount_max: blank(rule.amount_max),
    account_id: rule.account_id || '', flag: Boolean(rule.flag),
  });
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const clean = (v) => v.replace(/[$,\s]/g, '');
  const name = ruleName(rule);
  return (
    <form className="money-rule-form" aria-label={`Conditions for ${name}`} onSubmit={(e) => {
      e.preventDefault();
      onSave({
        amount_min: clean(form.amount_min) || null, amount_max: clean(form.amount_max) || null,
        account_id: form.account_id || null, flag: form.flag,
      });
    }}>
      <div className="money-field-pair">
        <label className="money-field">
          <span className="money-label">Only from ($)</span>
          <input className="money-input" inputMode="decimal" placeholder="Any" value={form.amount_min}
            onChange={(e) => set({ amount_min: e.target.value })} />
        </label>
        <label className="money-field">
          <span className="money-label">Up to ($)</span>
          <input className="money-input" inputMode="decimal" placeholder="Any" value={form.amount_max}
            onChange={(e) => set({ amount_max: e.target.value })} />
        </label>
      </div>
      <label className="money-field">
        <span className="money-label">Only on</span>
        <select className="money-select" value={form.account_id} onChange={(e) => set({ account_id: e.target.value })}>
          <option value="">Any account</option>
          {accounts.map((a) => <option key={a.id} value={a.id}>{accountLine(a.name, a.mask, a.owner)}</option>)}
          {form.account_id && !accounts.some((a) => a.id === form.account_id) && (
            <option value={form.account_id}>An account no longer here</option>
          )}
        </select>
      </label>
      <label className="money-switch">
        <input type="checkbox" role="switch" checked={form.flag} onChange={(e) => set({ flag: e.target.checked })} />
        <span>Flag for review</span>
      </label>
      <p className="money-dim">Flagged: a purchase it sorts still lands in Need you, for a look.</p>
      <div className="money-actions">
        <button type="submit" className="btn btn-primary">Save</button>
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

export default function RulesList({ rules, nameRules, categories, accounts, onChanged }) {
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState('');      // the key of the rule whose conditions are open
  const [pending, setPending] = useState(null);    // { rule, body, words, preview, to }
  const [busy, setBusy] = useState('');            // the key of the rule waiting, if any
  const [said, setSaid] = useState(null);          // { text, undo }
  const [error, setError] = useState('');
  const nameOf = (id) => categoryLabel(id, categories);

  const all = [
    ...rules.filter((r) => r.category).map((r) => ({ ...r, kind: 'shop', key: `s${r.id}` })),
    ...nameRules.map((r) => ({ ...r, kind: 'name', key: `n${r.id}` })),
  ];
  const words = query.trim().toLowerCase();
  const shown = words
    ? all.filter((r) => [ruleName(r), nameOf(r.category), conditionWords(r, accounts)].join(' ').toLowerCase().includes(words))
    : all;

  // One change, its words, and its Undo (the rule's batch: what it was, what it moved).
  const save = async (rule, fn, text) => {
    setBusy(rule.key);
    setError('');
    setSaid(null);
    try {
      const r = await fn();
      setSaid({ text: r?.changed > 0 ? `${text}; ${r.changed} moved` : text, undo: r?.undo || null });
      onChanged?.();
      return true;
    } catch (err) {
      setError(err.message || 'Could not save that.');
      return false;
    } finally {
      setBusy('');
    }
  };
  const undo = async () => {
    if (!said?.undo) return;
    haptic();
    setError('');
    try {
      await money.post('/transactions/batch/undo', { undo: said.undo });
      setSaid({ text: 'Undone', undo: null });
      onChanged?.();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    }
  };

  // Ask what it would move first; list them when there are any. False when it could not be saved.
  const change = async (rule, body, text, { nothing = '' } = {}) => {
    setError('');
    setBusy(rule.key);
    let preview;
    try {
      preview = await money.post(isName(rule) ? '/name-rules/preview' : '/rules/preview', { rule_id: rule.id, ...body });
    } catch {
      preview = null;      // A failed preview still saves: the server moves only what fits.
    }
    setBusy('');
    setEditing('');
    const category = body.category || rule.category;
    if (preview?.items?.length) {
      setPending({ rule, body, words: text, preview, to: nameOf(category) });
      return true;
    }
    if (nothing) {
      // A failed preview is not "nothing to move": it could not be checked (review Nov 15).
      if (preview === null) setError('Could not check the earlier purchases. Try again.');
      else setSaid({ text: nothing, undo: null });
      return true;
    }
    return save(rule, () => money.patch(path(rule), body), text);
  };

  const keep = async (only) => {
    const { rule, body, words: text } = pending;
    setPending(null);
    await save(rule, () => money.patch(path(rule), only === null ? body : { ...body, only }), text);
  };

  const stop = (r) => save(r, () => money.del(path(r)),
    isName(r) ? `${ruleName(r)}: stopped` : `${r.label || 'The shop'} is sorted purchase by purchase again`);

  const status = (
    <>
      {said && (
        <p className="money-said" role="status">
          {said.text}
          {said.undo && <button type="button" className="btn" onClick={undo}>Undo</button>}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
    </>
  );

  if (!all.length) return <>{status}<p className="money-dim">None yet.</p></>;

  const rows = (list, label) => list.length > 0 && (
    <ul className="money-rows" aria-label={label}>
      {list.map((r) => {
        const name = ruleName(r);
        const conditions = conditionWords(r, accounts);
        // The server's name until the category list has it (a type with its parent once it does).
        const to = categories.some((c) => c.id === r.category) ? nameOf(r.category) : r.category_name || r.category;
        const does = `${isName(r) ? 'Each one' : 'Every purchase from it'} goes to ${to} as it arrives`
          + (r.covers != null ? ` · ${r.covers} sorted by it` : '');
        const waiting = busy === r.key;
        // A rule on the bank's words is his (the server refuses her its changes): she reads it.
        const fixed = isName(r) && isPartner();
        return (
          <li className="money-row money-row-wrap" key={r.key}>
            <span className="money-row-main">
              <span className="money-row-name">{name}</span>
              <span className="money-row-sub">{does}</span>
              {/* Who changed it last (apps/money/who.py): hers says so, on both their screens. */}
              {r.by === 'partner' && <span className="money-row-sub">{isPartner() ? 'Made or changed by you' : `By ${partnerName()}`}</span>}
              {!isName(r) && r.private ? <span className="money-row-sub">Private</span> : null}
              {isName(r) && !r.pattern && <span className="money-row-sub">Private: they match a private purchase</span>}
              {conditions && <span className="money-row-sub">{conditions}</span>}
            </span>
            {!fixed && (
            <span className="money-actions">
              <TypedSelect id={`money-rule-${r.key}`} label={`Category for ${name}`} value={r.category}
                saving={waiting} disabled={Boolean(busy) && !waiting} saveAs={(id) => `Save as ${nameOf(id)}`}
                onSave={(id) => change(r, { category: id }, `${isName(r) ? name : r.label || 'The shop'}: ${nameOf(id)}`)}>
                <CategoryOptions categories={categories} keep={r.category} />
              </TypedSelect>
              <button type="button" className="btn" aria-expanded={editing === r.key}
                aria-label={`Conditions for ${name}`} onClick={() => setEditing((k) => (k === r.key ? '' : r.key))}>
                Conditions
              </button>
              <button type="button" className="btn" disabled={Boolean(busy)} aria-label={`Apply ${name} to earlier purchases`}
                onClick={() => change(r, { category: r.category }, `${isName(r) ? name : r.label || 'The shop'}: applied`,
                  { nothing: `${isName(r) ? name : r.label || 'The shop'}: nothing earlier to move` })}>
                Apply to earlier
              </button>
              <button type="button" className="btn" disabled={Boolean(busy)} aria-busy={waiting || undefined}
                aria-label={`Stop ${name}`} onClick={() => stop(r)}>Stop</button>
            </span>
            )}
            {editing === r.key && (
              <ConditionsForm rule={r} accounts={accounts} onCancel={() => setEditing('')}
                onSave={(body) => change(r, body, `${name}: saved`)} />
            )}
            {pending?.rule.key === r.key && (
              <RulePreview preview={pending.preview} to={pending.to} busy={Boolean(busy)} onSave={keep}
                onCancel={() => setPending(null)} />
            )}
          </li>
        );
      })}
    </ul>
  );

  return (
    <>
      {status}
      {all.length >= SEARCH_FROM && (
        <label className="money-field">
          <span className="money-label">Find a rule</span>
          <input type="search" className="money-input" value={query} autoComplete="off" enterKeyHint="search"
            placeholder="Shop, words or category" onChange={(e) => setQuery(e.target.value)} />
        </label>
      )}
      {words && <p className="money-dim" role="status">{shown.length} of {all.length}</p>}
      {rows(shown.filter((r) => !isName(r)), 'Shop rules')}
      {rows(shown.filter(isName), 'Rules on bank names')}
    </>
  );
}
