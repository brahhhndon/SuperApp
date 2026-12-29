import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import { InsetGroup, InsetRow } from '../../shared/InsetList.jsx';
import { useBusy } from '../../shared/useBusy.js';
import { EMPTY, shopLink, toSearch } from './activityFilters.js';
import { AskAbout } from './AskMoney.jsx';
import CategoryOptions from './CategoryOptions.jsx';
import MergeShop from './MergeShop.jsx';
import RulePreview from './RulePreview.jsx';
import YearBars from './YearBars.jsx';
import { categoryLabel } from './categories.js';
import { faceIdMessage, useFaceId, whereWords } from './faceid.js';
import { cadenceWords, monthName, monthShort, shortDate, txAmount, usd } from './lib.js';
import Pending from '../../shared/Pending.jsx';
import Problem from './Problem.jsx';
import { isPartner } from '../../shared/viewer.js';

/**
 * One shop, as a whole (roadmap N15; 2026-11-09: "if I want to search for
 * everything from a vendor and create a rule or rename or tag"). Opened from
 * Top shops, a purchase's sheet ("Open shop"), a row's menu or Activity
 * filtered to it; GET /shops/{key}. A private shop has no sheet: the server
 * answers 404 and nothing names it.
 *
 * Its months on one scale and what it has cost in all, then every action on
 * the shop in one inset grouped list (the purchase sheet's style,
 * InsetList.jsx), each row its label and its value, opening in place, one
 * at a time:
 *
 *   - Name: rename it, every purchase from it past and future and its
 *     recurring payment (POST /shop-names), or use the bank's name again.
 *   - Category rule: make one, change it (what it would move is listed
 *     first, to untick any: RulePreview), move earlier ones it missed, or
 *     stop it, each with Undo (the rule's batch, migration 027).
 *   - Tags: one tag on every purchase from it now, and (unless turned off,
 *     Nov 9: "If I tag a shop, I want future purchases tagged the same")
 *     on each later one as it arrives (POST /shops/tag); or one taken off
 *     all of them. Each with Undo. The tags it puts on new purchases are
 *     listed, each with Stop (and Undo); stopping leaves the tags on.
 *   - Looked over: every one still new, at once, with Undo.
 *   - Private: every purchase from it now and later shows only a label you
 *     give. Face ID first, as a selection's private is; Undo shows them
 *     again, behind Face ID too. The sheet then names it by that label.
 *   - Merge with…, and the shops merged into it with Unmerge (merges.py).
 *   - Recurring: each of its recurring payments, with "Not recurring" or
 *     "It recurs", with Undo.
 *
 * Feedback as the purchase sheet's (Nov 8): a pressed choice shows a check
 * (button.css); a row with a change not saved says "Unsaved"; closing the
 * sheet with one asks "Discard changes?"; a tap that waits says "Saving…"
 * (useBusy.js), then the status line and its Undo.
 *
 * `startRenaming` opens it at the name (a row's menu); `onChanged` lets the
 * list behind read again; `onSwitch` opens another shop in its place (a
 * merge that kept the other's name).
 */

const UNSAVED_WORDS = {
  name: 'The new name isn’t saved.', rule: 'The rule isn’t saved.', tags: 'The tag you typed isn’t added.',
  private: 'Keeping it private isn’t saved.',
};
const ANSWER_WORDS = { not_one: 'Not recurring', cancelled: 'You cancelled it' };
const sentence = (words) => words.charAt(0).toUpperCase() + words.slice(1);
const purchases = (n) => (n === 1 ? '1 purchase' : `${n.toLocaleString('en-US')} purchases`);

/**
 * One sheet per shop: keyed by it, as TransactionSheet is by its purchase.
 * The sheet changes shop in place (`onSwitch`, or closed and opened on
 * another from Spending), and a tap still waiting on the first shop kept
 * `busy`, so every control on the next one showed disabled until that
 * request settled (second review Nov 20, L1). A new shop is a new sheet:
 * nothing typed, opened or waiting carries over. Closing (no shop) keeps the
 * last key, so the sheet closes as itself rather than being remounted shut.
 */
export default function ShopSheet(props) {
  const id = props.shop ? props.shop.key || props.shop.name || 'shop' : null;
  const [last, setLast] = useState(id || 'none');
  if (id && id !== last) setLast(id);
  // What a merge said, and its Undo, for the sheet of the shop it became: said on the old
  // shop's sheet, they went with it (review, Dec 24 2026).
  const [carried, setCarried] = useState(null);     // { key, text, undo }
  // Closed, it has been read: opened again later, neither the words nor the Undo come back.
  if (!id && carried) setCarried(null);
  return <OneShopSheet key={id || last} {...props} carry={setCarried} carried={carried?.key === id ? carried : null} />;
}

function OneShopSheet({ shop, month, onClose, startRenaming = false, onChanged, onSwitch, carry, carried }) {
  const navigate = useNavigate();
  const asked = shop?.key ? `${shop.key}|${month}` : null;
  const [answer, setAnswer] = useState({ asked: null, data: null, error: '' });
  const [reading, setReading] = useState({ asked: null, at: null });
  const [categories, setCategories] = useState([]);
  const [labels, setLabels] = useState([]);
  useEffect(() => {
    if (!asked) return undefined;
    let live = true;
    const [key, m] = [asked.slice(0, asked.lastIndexOf('|')), asked.slice(asked.lastIndexOf('|') + 1)];
    money.get(`/shops/${encodeURIComponent(key)}`, { params: { month: m } })
      .then((d) => { if (live) setAnswer({ asked, data: d, error: '' }); })
      .catch((err) => { if (live) setAnswer({ asked, data: null, error: err.message || 'Could not read the shop.' }); });
    return () => { live = false; };
  }, [asked]);
  const data = answer.asked === asked ? answer.data : null;
  const error = answer.asked === asked ? answer.error : '';
  const at = reading.asked === asked ? reading.at : null;
  const shown = at != null && data ? data.history[at] : null;

  // The one row open, for this shop: { asked, row }.
  const [opened, setOpened] = useState(null);
  const openRow = opened?.asked === asked ? opened.row : '';
  // What is being typed or chosen in the open row, for this shop.
  const [form, setForm] = useState(null);           // { asked, name, ruleTo, tag, label }
  const draft = form?.asked === asked ? form : {};
  const [rulePicks, setRulePicks] = useState(null); // { asked, category, preview }
  const picks = rulePicks?.asked === asked ? rulePicks : null;
  const [said, setSaid] = useState(carried ? { asked, text: carried.text, undo: carried.undo } : null);  // { asked, text, undo }
  const told = said?.asked === asked ? said : null;
  const [failed, setFailed] = useState({ at: '', text: '' });
  const [confirm, setConfirm] = useState(null);      // "Discard changes?": { then }
  // Kept private from here: { asked, label, undo }. The sheet names it by the label from then on.
  const [kept, setKept] = useState(null);
  const hidden = kept?.asked === asked ? kept : null;
  const [renameFor, setRenameFor] = useState(null);
  const { busy, run, props: busyProps } = useBusy();
  const nameRef = useRef(null);
  const keepRef = useRef(null);
  // Fetched ahead, so "Keep every purchase private" and its Undo go straight to Face ID.
  const faceId = useFaceId(openRow === 'private' || Boolean(hidden?.undo));
  const check = useRef(faceId.check);
  useEffect(() => { check.current = faceId.check; });

  useEffect(() => {
    if (!asked) return undefined;
    let live = true;
    money.get('/categories').then((r) => { if (live) setCategories(r?.items || []); }).catch(() => {});
    return () => { live = false; };
  }, [asked]);
  const wantsLabels = openRow === 'private';
  useEffect(() => {
    if (!wantsLabels) return undefined;
    let live = true;
    money.get('/labels').then((r) => { if (live) setLabels(r?.items || []); }).catch(() => {});
    return () => { live = false; };
  }, [wantsLabels]);

  if (startRenaming && data && renameFor !== asked) {
    setRenameFor(asked);
    setOpened({ asked, row: 'name' });
    setForm({ asked, name: data.name });
  }
  const naming = openRow === 'name';
  useEffect(() => {
    if (naming) nameRef.current?.focus();
  }, [naming]);
  const asking = Boolean(confirm);
  useEffect(() => {
    if (asking) keepRef.current?.focus();
  }, [asking]);

  // A type with its parent ("Bills › Phone"); the server's name until the list is here.
  const nameOf = (id, fallback = '') => (categories.some((c) => c.id === id) ? categoryLabel(id, categories) : fallback || id);
  const errorAt = (row) => (failed.at === row ? failed.text : '');
  const fail = (row, err, words) => setFailed({ at: row, text: err?.message || words });
  const match = { shop: data?.key };
  const reread = async () => {
    const d = await money.get(`/shops/${encodeURIComponent(shop?.key)}`, { params: { month } });
    setAnswer({ asked, data: d, error: '' });
    onChanged?.();
  };
  const say = (text, undo = null) => setSaid({ asked, text, undo });

  // What is changed and not saved, by row.
  const nameDirty = naming && Boolean((draft.name || '').trim()) && (draft.name || '').trim() !== data?.name;
  const ruleDirty = openRow === 'rule' && Boolean(draft.ruleTo) && draft.ruleTo !== data?.rule?.category;
  const tagDirty = openRow === 'tags' && Boolean((draft.tag || '').trim());
  const privateDirty = openRow === 'private' && Boolean((draft.label || '').trim());
  const unsavedRow = nameDirty ? 'name' : ruleDirty ? 'rule' : tagDirty ? 'tags' : privateDirty ? 'private' : '';
  const guard = (then) => {
    if (unsavedRow) { setConfirm({ then }); return; }
    then();
  };
  // The question stands only while it is true: saved while it was up, it goes.
  if (confirm && !unsavedRow) setConfirm(null);
  const closeRow = () => { setOpened(null); setForm(null); setRulePicks(null); setFailed({ at: '', text: '' }); };
  const toggle = (row) => () => guard(() => {
    if (openRow === row) { closeRow(); return; }
    closeRow();
    setOpened({ asked, row });
    setForm({ asked, name: row === 'name' ? data?.name || '' : '', ruleTo: '', tag: '', label: '', future: true });
  });
  const edit = (patch) => setForm({ ...draft, asked, ...patch });

  // ── Name ──
  // The name as it was, put back: yours, or the bank's when there was none.
  const putBack = (before, id) => async () => {
    if (before) await money.post('/shop-names', { merchant_key: shop?.key, name: before });
    else if (id) await money.del(`/shop-names/${id}`);
    await reread();
  };
  const saveName = async (name) => {
    setFailed({ at: '', text: '' });
    const before = data?.bank_name ? data.name : '';
    try {
      let id = data?.name_id;
      if (name) id = (await money.post('/shop-names', { merchant_key: shop?.key, name })).id;
      else if (id) await money.del(`/shop-names/${id}`);
      closeRow();
      say(name ? `Every purchase from it is now “${name}”` : 'Back to the bank’s name', putBack(before, id));
      await reread();
    } catch (err) {
      fail('name', err, 'Could not rename it.');
    }
  };

  // ── Category rule ──
  const firstId = data?.purchases?.[0]?.id;
  const ruleUndo = (undo) => async () => {
    await money.post('/transactions/batch/undo', { undo });
    await reread();
  };
  // What the rule would move first; listed to untick when there are any.
  const askRule = async (category) => {
    setFailed({ at: '', text: '' });
    let found;
    try {
      found = await money.post('/rules/preview', data?.rule
        ? { rule_id: data.rule.id, category } : { transaction_id: firstId, category });
    } catch {
      found = null;      // A failed preview still saves: the server moves only what fits.
    }
    if (found?.items?.length) {
      setRulePicks({ asked, category, preview: found });
      return;
    }
    await saveRule(category);
  };
  const saveRule = async (category, only = null) => {
    setFailed({ at: '', text: '' });
    try {
      const body = { category, ...(only ? { only } : {}) };
      const r = data?.rule ? await money.patch(`/rules/${data.rule.id}`, body)
        : await money.post('/rules', { transaction_id: firstId, ...body });
      closeRow();
      const moved = r.changed > 0 ? `; ${purchases(r.changed)} moved` : '';
      say(`Every purchase from ${data?.name} goes to ${nameOf(category)}${moved}`, r.undo ? ruleUndo(r.undo) : null);
      await reread();
    } catch (err) {
      fail('rule', err, 'Could not save the rule.');
    }
  };
  const stopRule = async () => {
    setFailed({ at: '', text: '' });
    try {
      const r = await money.del(`/rules/${data?.rule?.id}`);
      closeRow();
      say(`${data?.name} is sorted purchase by purchase again`, r?.undo ? ruleUndo(r.undo) : null);
      await reread();
    } catch (err) {
      fail('rule', err, 'Could not stop the rule.');
    }
  };

  // ── Tags, on every purchase from it now, and later ones unless turned off ──
  const tagAll = async (words, off) => {
    setFailed({ at: '', text: '' });
    try {
      const later = !off && draft.future !== false;
      const r = off ? await money.post('/transactions/batch', { action: 'untag', match, tag: words })
        : await money.post('/shops/tag', { shop: data?.key, tag: words, future: later });
      const n = off ? r.untagged : r.tagged;
      const word = r.tag?.name || words;
      closeRow();
      say(off ? `Took “${word}” off ${purchases(n)}`
        : `Tagged ${purchases(n)} “${word}”${later ? ', and each new one from it' : ''}`, async () => {
        await money.post('/transactions/batch/undo', { undo: r.undo });
        await reread();
      });
      await reread();
    } catch (err) {
      fail('tags', err, 'Could not tag them.');
    }
  };

  // Later purchases no longer get the tag; those that have it keep it.
  const stopAuto = async (t) => {
    setFailed({ at: '', text: '' });
    try {
      const r = await money.del(`/shop-tags/${t.id}`);
      say(`New purchases from it aren’t tagged “${t.name}” any more`, async () => {
        await money.post('/transactions/batch/undo', { undo: r.undo });
        await reread();
      });
      await reread();
    } catch (err) {
      fail('tags', err, 'Could not stop it.');
    }
  };

  // ── Looked over ──
  const lookedAll = async () => {
    setFailed({ at: '', text: '' });
    try {
      const r = await money.post('/transactions/batch', { action: 'looked', match });
      say(`${purchases(r.accepted)} looked over`, async () => {
        await money.post('/review/unaccept', { ids: r.ids, guessed: r.guessed || [] });
        await reread();
      });
      await reread();
    } catch (err) {
      fail('looked', err, 'Could not mark them.');
    }
  };

  // ── Private: every purchase, now and later. The tap's first step is Face ID. ──
  const keepPrivate = async () => {
    setFailed({ at: '', text: '' });
    try {
      const headers = await faceId.check();
      const label = (draft.label || '').trim();
      const r = await money.post('/transactions/batch', { action: 'private', every: true, match, label }, { headers });
      closeRow();
      setKept({ asked, label: label || 'A private purchase', undo: r.undo });
      onChanged?.();
    } catch (err) {
      setFailed({ at: 'private', text: faceIdMessage(err) });
    }
  };
  const showAgain = async () => {
    setFailed({ at: '', text: '' });
    try {
      // Showing them again shows the shop: Face ID again, if it has run out.
      await money.post('/transactions/batch/undo', { undo: hidden?.undo }, { headers: await check.current() });
      setKept(null);
      say('Ordinary again: its purchases show the shop');
      await reread();
    } catch (err) {
      setFailed({ at: '', text: faceIdMessage(err) });
    }
  };

  // ── Merge ──
  const merged = async (r) => {
    closeRow();
    const text = `“${r.other}” and “${data?.name}” are one shop now, “${r.name}”`;
    if (r.into !== shop?.key && onSwitch) {
      // The other's name kept: the sheet is that shop's now, and Undo brings this one back.
      const was = { key: shop?.key, name: data?.name };
      carry({ key: r.into, text, undo: async () => {
        await money.post('/shop-merges/undo', { before: r.undo });
        carry({ key: was.key, text: 'Undone', undo: null });
        onChanged?.();
        onSwitch(was);
      } });
      onChanged?.();
      onSwitch({ key: r.into, name: r.name });
      return;
    }
    say(text, async () => {
      await money.post('/shop-merges/undo', { before: r.undo });
      await reread();
    });
    await reread();
  };
  const unmerge = async (m) => {
    setFailed({ at: '', text: '' });
    try {
      const r = await money.post('/shop-merges/unmerge', { merchant_key: m.key });
      say(`${m.name || 'That shop'} is its own shop again`, async () => {
        await money.post('/shop-merges/undo', { before: r.undo });
        await reread();
      });
      await reread();
    } catch (err) {
      fail('merge', err, 'Could not unmerge it.');
    }
  };

  // ── Recurring: Recurring's own answer, with its Undo ──
  const answerStream = async (s, value) => {
    setFailed({ at: '', text: '' });
    try {
      await money.patch(`/recurring/${s.id}`, { answer: value });
      closeRow();
      say(value === 'not_one' ? 'Not recurring: it leaves Recurring and the forecast' : 'Recurring again', async () => {
        await money.patch(`/recurring/${s.id}`, { answer: s.answer || '' });
        await reread();
      });
      await reread();
    } catch (err) {
      fail(`stream-${s.id}`, err, 'Could not change that.');
    }
  };

  // The status (and its Undo) is replaced only once the Undo has worked: cleared first, a failed
  // one left the change standing with no Undo to try again (review Nov 20, M5).
  const undo = async () => {
    const back = told?.undo;
    setFailed({ at: '', text: '' });
    try {
      await back?.();
      say('Undone');
    } catch (err) {
      setFailed({ at: '', text: err.message || 'Could not undo that.' });
    }
  };

  const reset = () => {
    closeRow(); setSaid(null); setRenameFor(null); setKept(null); setConfirm(null);
  };
  const close = () => { reset(); onClose(); };
  // `back`: the phone's Back (useBackCloses), whose entry is pushed again when the sheet stays.
  const requestClose = (details, back) => {
    if (unsavedRow) {
      details?.cancel?.();
      back?.cancel?.();
      setConfirm({ then: close });
      return;
    }
    close();
  };
  const discard = () => {
    const then = confirm?.then;
    setConfirm(null);
    closeRow();
    then?.();
  };
  const go = (search) => { close(); navigate({ search, hash: '#activity' }); };
  // `?.`: the React Compiler memoizes these on `shop` and `data` and reads
  // them while drawing, before the shop has loaded (as Activity found, Nov 1).
  const monthOf = (m) => shopLink(shop?.key, data?.name, m);
  const all = () => toSearch({ ...EMPTY, show: 'spending', shop: shop?.key, shopname: data?.name });

  const rule = data?.rule;
  const tagNames = (data?.tags || []).map((t) => t.name);
  const title = hidden ? hidden.label : data?.name || shop?.name || '';

  return (
    <Sheet open={Boolean(asked)} onClose={requestClose} title={title} titleId="money-shop-sheet" scope="section-money">
      {error && <Problem error={error} />}
      {!data && !error && <Pending label="Reading the shop" />}
      {data && hidden && (
        <div className="money-stack">
          <p className="money-said" role="status">
            Kept private. Every purchase from it shows only “{hidden.label}” now, and later ones too.
            <button type="button" className="btn btn-ghost" {...busyProps('again')} onClick={() => run('again', showAgain)}>
              {busy === 'again' ? 'Undoing…' : 'Undo'}
            </button>
          </p>
          {failed.text && <p className="money-error" role="alert">{failed.text}</p>}
        </div>
      )}
      {data && !hidden && (
        <div className="money-stack">
          <div className="money-stat">
            <p className="money-big-2">{usd(data.history.at(-1).spent, { whole: true })} in {monthName(month)}</p>
            <p className="money-stat-note">
              {usd(data.total, { whole: true })} over {data.count} {data.count === 1 ? 'purchase' : 'purchases'} since {shortDate(data.first)}
            </p>
          </div>
          {/* A name you gave the shop (X5), with the bank's beside it. */}
          {data.bank_name && !naming && <p className="money-dim">Bank’s text: {data.bank_name}</p>}

          {confirm && (
            <div className="money-discard" role="alertdialog" aria-labelledby="money-shop-discard-h"
              aria-describedby="money-shop-discard-p">
              <p className="money-discard-h" id="money-shop-discard-h">Discard changes?</p>
              <p className="money-why" id="money-shop-discard-p">{UNSAVED_WORDS[unsavedRow]}</p>
              <div className="money-actions">
                <button type="button" ref={keepRef} className="btn btn-primary" onClick={() => setConfirm(null)}>Keep editing</button>
                <button type="button" className="btn btn-danger" onClick={discard}>Discard</button>
              </div>
            </div>
          )}
          {told && (
            <p className="money-said" role="status">
              {told.text}
              {told.undo && (
                <button type="button" className="btn btn-ghost" {...busyProps('undo')} onClick={() => run('undo', undo)}>
                  {busy === 'undo' ? 'Undoing…' : 'Undo'}
                </button>
              )}
            </p>
          )}
          {failed.at === '' && failed.text && <p className="money-error" role="alert">{failed.text}</p>}

          <InsetGroup title="Every purchase from it">
            {/* A shop's name, its privacy and its merges are his (2026-11-13): she reads the name. */}
            {isPartner() && <InsetRow label="Name" value={data.name} />}
            {!isPartner() && (
            <InsetRow label="Name" value={data.name} unsaved={nameDirty} open={naming} onToggle={toggle('name')}
              error={errorAt('name')}>
              <form className="money-rename" aria-label="Rename the shop" onSubmit={(e) => {
                e.preventDefault();
                if (nameDirty) run('name', () => saveName((draft.name || '').trim()));
              }}>
                <label htmlFor="money-shop-rename" className="money-sr">Name</label>
                <input id="money-shop-rename" ref={nameRef} className="money-input" value={draft.name || ''} maxLength={80}
                  autoComplete="off" autoCapitalize="words" placeholder={data.bank_name || data.name}
                  onChange={(e) => edit({ name: e.target.value })} />
                <p className="money-why">Past and future purchases, and its recurring payment. Sorting still reads the bank’s text.</p>
                <div className="money-actions">
                  <button type="submit" className="btn btn-primary" disabled={!nameDirty || Boolean(busy)}
                    aria-busy={busy === 'name' || undefined}>{busy === 'name' ? 'Saving…' : 'Save'}</button>
                  <button type="button" className="btn btn-ghost" onClick={closeRow}>Cancel</button>
                  {data.bank_name && (
                    <button type="button" className="btn btn-ghost" {...busyProps('bank')} onClick={() => run('bank', () => saveName(''))}>
                      {busy === 'bank' ? 'Saving…' : 'Use the bank’s name'}
                    </button>
                  )}
                </div>
              </form>
            </InsetRow>
            )}

            <InsetRow label="Category rule" value={rule ? nameOf(rule.category, rule.category_name) : 'None'}
              tag={rule?.flag ? 'Flagged' : ''} unsaved={ruleDirty} open={openRow === 'rule'} onToggle={toggle('rule')}
              error={errorAt('rule')}>
              <p className="money-why">
                {rule ? `Every purchase from it goes to ${nameOf(rule.category, rule.category_name)} as it arrives. `
                  + `${purchases(rule.covers || 0)} sorted by it now.`
                  : 'No rule: each purchase is sorted on its own. A rule files every purchase from it, now and later.'}
              </p>
              <label htmlFor="money-shop-rule" className="money-label">{rule ? 'Change it to' : 'Always use'}</label>
              <select id="money-shop-rule" className="money-select" value={draft.ruleTo || ''}
                onChange={(e) => edit({ ruleTo: e.target.value })}>
                <option value="">Choose a category</option>
                <CategoryOptions categories={categories} kinds={['spend', 'bills']} keep={rule?.category} />
              </select>
              {picks ? (
                <RulePreview key={picks.category} preview={picks.preview} to={nameOf(picks.category)} busy={busy === 'rule'}
                  onSave={(only) => run('rule', () => saveRule(picks.category, only))} onCancel={() => setRulePicks(null)} />
              ) : (
                <div className="money-actions">
                  <button type="button" className="btn btn-primary" {...busyProps('rule')} disabled={!ruleDirty || !firstId || Boolean(busy)}
                    onClick={() => run('rule', () => askRule(draft.ruleTo))}>
                    {busy === 'rule' ? 'Saving…' : rule ? 'Save' : 'Make the rule'}
                  </button>
                  {rule && (
                    <button type="button" className="btn" {...busyProps('again')}
                      onClick={() => run('again', () => askRule(rule.category))}>
                      {busy === 'again' ? 'Checking…' : 'Apply to earlier purchases'}
                    </button>
                  )}
                  {rule && (
                    <button type="button" className="btn btn-ghost" {...busyProps('stop')} onClick={() => run('stop', stopRule)}>
                      {busy === 'stop' ? 'Stopping…' : 'Stop the rule'}
                    </button>
                  )}
                </div>
              )}
            </InsetRow>

            <InsetRow label="Tags" value={tagNames.length ? tagNames.join(', ') : 'None'} unsaved={tagDirty}
              open={openRow === 'tags'} onToggle={toggle('tags')} error={errorAt('tags')}>
              <form className="money-field" aria-label="Tag every purchase from it" onSubmit={(e) => {
                e.preventDefault();
                if (tagDirty) run('tag', () => tagAll((draft.tag || '').trim(), false));
              }}>
                <label htmlFor="money-shop-tag" className="money-label">Add a tag to all {data.count}</label>
                <input id="money-shop-tag" className="money-input" value={draft.tag || ''} maxLength={40} placeholder="work"
                  autoComplete="off" onChange={(e) => edit({ tag: e.target.value })} />
                <label className="money-switch">
                  <input type="checkbox" role="switch" checked={draft.future !== false}
                    onChange={(e) => edit({ future: e.target.checked })} />
                  <span>Also tag future purchases from this shop</span>
                </label>
                <p className="money-why">
                  {draft.future !== false
                    ? 'Tags the purchases here now, and each new one from it as it arrives. Take it off one and it stays off.'
                    : 'Tags the purchases here now only. Later ones from it aren’t tagged.'}
                </p>
                <div className="money-actions">
                  <button type="submit" className="btn btn-primary" disabled={!tagDirty || Boolean(busy)}
                    aria-busy={busy === 'tag' || undefined}>{busy === 'tag' ? 'Saving…' : `Tag all ${data.count}`}</button>
                </div>
              </form>
              {(data.auto_tags || []).length > 0 && (
                <ul className="money-rows" aria-label="Tagged as they arrive">
                  {data.auto_tags.map((t) => (
                    <li className="money-row money-row-tight" key={t.id}>
                      <span className="money-row-main">
                        <span className="money-row-name">{t.name}</span>
                        <span className="money-row-sub">On each new purchase from it</span>
                      </span>
                      <button type="button" className="btn btn-ghost" aria-label={`Stop tagging new purchases ${t.name}`}
                        {...busyProps(`auto-${t.id}`)} onClick={() => run(`auto-${t.id}`, () => stopAuto(t))}>
                        {busy === `auto-${t.id}` ? 'Saving…' : 'Stop'}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {(data.tags || []).length > 0 && (
                <ul className="money-rows" aria-label="Tags on its purchases">
                  {data.tags.map((t) => (
                    <li className="money-row money-row-tight" key={t.id}>
                      <span className="money-row-main">
                        <span className="money-row-name">{t.name}</span>
                        <span className="money-row-sub">On {purchases(t.count)}</span>
                      </span>
                      <button type="button" className="btn btn-ghost" aria-label={`Take ${t.name} off all ${t.count}`}
                        {...busyProps(`untag-${t.id}`)} onClick={() => run(`untag-${t.id}`, () => tagAll(t.name, true))}>
                        {busy === `untag-${t.id}` ? 'Saving…' : 'Take off all'}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </InsetRow>

            {data.new > 0 && (
              <InsetRow label={`Mark all ${data.new} looked over`} onClick={() => run('looked', lookedAll)}
                value={busy === 'looked' ? 'Saving…' : ''} error={errorAt('looked')} />
            )}

            {!isPartner() && (
            <InsetRow label="Private" value="Off" unsaved={privateDirty} open={openRow === 'private'} onToggle={toggle('private')}
              error={errorAt('private')}>
              <p className="money-why">
                Every purchase from it, now and later, shows only the name you give, and is left out of the brief,
                Needs you and Claude. It still counts in your totals. Face ID first.
              </p>
              <label htmlFor="money-shop-label" className="money-label">Shows as</label>
              <input id="money-shop-label" className="money-input" value={draft.label || ''} maxLength={80}
                placeholder="Christmas present" autoComplete="off" onChange={(e) => edit({ label: e.target.value })} />
              {labels.length > 0 && (
                <div className="money-chips" role="group" aria-label="Recent names">
                  {labels.map((l) => (
                    <button key={l} type="button" className="money-chip" aria-pressed={draft.label === l}
                      onClick={() => edit({ label: l })}>{l}</button>
                  ))}
                </div>
              )}
              {whereWords(faceId.ready) && <p className="money-dim money-small">{whereWords(faceId.ready)}</p>}
              <div className="money-actions">
                <button type="button" className="btn btn-primary" {...busyProps('private')} onClick={() => run('private', keepPrivate)}>
                  {busy === 'private' ? 'Saving…' : 'Keep every purchase private'}
                </button>
                <button type="button" className="btn btn-ghost" onClick={closeRow}>Cancel</button>
              </div>
            </InsetRow>
            )}
          </InsetGroup>

          {!isPartner() && (
          <InsetGroup title="The bank’s other names for it">
            <InsetRow label="Merge with…" open={openRow === 'merge'} onToggle={toggle('merge')} error={errorAt('merge')}>
              <MergeShop shopKey={data.key} name={data.name} onMerged={merged} onCancel={closeRow} />
            </InsetRow>
          </InsetGroup>
          )}
          {data.merged?.length > 0 && !isPartner() && (
            <div className="money-field">
              <p className="money-label">Merged into it</p>
              <ul className="money-rows" aria-label="Shops merged into this one">
                {data.merged.map((m) => (
                  <li className="money-row money-row-tight" key={m.key}>
                    <span className="money-row-main"><span className="money-row-name">{m.name}</span></span>
                    <button type="button" className="btn money-quiet" aria-label={`Unmerge ${m.name}`}
                      onClick={() => unmerge(m)}>Unmerge</button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <InsetGroup title="Recurring">
            {(data.streams || []).map((s) => {
              const counted = !['not_one', 'cancelled'].includes(s.answer);
              const amount = s.variable ? `about ${usd(s.average)}` : usd(s.last_amount);
              return (
                <InsetRow key={s.id} label={`${sentence(cadenceWords(s.cadence))}, ${amount}`}
                  value={ANSWER_WORDS[s.answer] || (s.kind === 'bill' ? 'A bill' : 'A subscription')}
                  open={openRow === `stream-${s.id}`} onToggle={toggle(`stream-${s.id}`)} error={errorAt(`stream-${s.id}`)}>
                  <p className="money-why">
                    {counted ? `In Recurring${s.next_date ? `, next about ${shortDate(s.next_date)}` : ''}.`
                      : 'Left out of Recurring and the forecast.'}
                  </p>
                  <div className="money-actions">
                    <button type="button" className="btn" {...busyProps(`s${s.id}`)}
                      onClick={() => run(`s${s.id}`, () => answerStream(s, counted ? 'not_one' : ''))}>
                      {busy === `s${s.id}` ? 'Saving…' : counted ? 'Not recurring' : 'It recurs'}
                    </button>
                  </div>
                </InsetRow>
              );
            })}
          </InsetGroup>

          <YearBars history={data.history} average={null} month={month} at={at}
            onAt={(i) => setReading({ asked, at: i })} onMonth={(m) => go(monthOf(m))}
            label={`${data.name}, the last twelve months`} />
          <p className="money-forecast-read" aria-live="polite">
            {shown ? (
              <>
                <strong>{monthName(shown.month)}: {usd(shown.spent, { whole: true })}</strong>
                {' '}
                <button type="button" className="btn money-quiet" onClick={() => go(monthOf(shown.month))}>
                  See {monthShort(shown.month)}’s purchases
                </button>
              </>
            ) : <span className="money-dim">Tap a month to read it</span>}
          </p>
          <h3 className="money-h3">Latest</h3>
          <ul className="money-rows" aria-label={`${data.name}’s latest purchases`}>
            {data.purchases.map((p) => (
              <li className="money-row money-row-tight" key={p.id}>
                <span className="money-row-main">
                  <span className="money-row-name">{shortDate(p.date)}</span>
                  <span className="money-row-sub">{[p.category_name, p.account_name].filter(Boolean).join(' · ')}</span>
                </span>
                <span className="money-row-amount">{txAmount(p.amount)}</span>
              </li>
            ))}
          </ul>
          <button type="button" className="btn money-explain" onClick={() => go(all())}>
            See all {data.count} in Activity
          </button>
          <AskAbout key={asked} context={{ shop_key: data.key || shop?.key, month }} about={data.name} onLeave={close} />
        </div>
      )}
    </Sheet>
  );
}
