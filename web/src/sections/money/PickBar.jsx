import { useEffect, useRef, useState } from 'react';
import { money } from '../../shared/api.js';
import { InsetChoice } from '../../shared/InsetList.jsx';
import CategoryOptions from './CategoryOptions.jsx';
import RulePreview from './RulePreview.jsx';
import { categoryLabel } from './categories.js';
import { faceIdMessage, useFaceId, whereWords } from './faceid.js';
import { isPartner } from '../../shared/viewer.js';
import { txShop, usd } from './lib.js';

/**
 * What to do with the purchases picked in Activity's Select (owner,
 * 2026-11-07, with 237 needing him; Lunch Money's and Copilot's bulk edit):
 * the count and what they add up to, Accept, and beside it a category for
 * all of them, "Not recurring" when any is a charge of a recurring payment,
 * "Make a rule…" when they share a shop (with how many earlier purchases it
 * would move, before you confirm), and "Make private…", which asks Face ID
 * first, as making one ordinary again does.
 *
 * Every action is one request (POST /transactions/batch), in one transaction
 * on the server, and each answers with `undo` (a rule's too, since Nov 9:
 * the rule as it was and what it moved). Private's Undo is behind the same
 * Face ID.
 *
 * "Tag…" (roadmap X7) puts one tag on every pick, or takes it off, with
 * Undo: the tags already on them, then the tags made and the suggested
 * ones, are a tap away.
 *
 * All of a search (2026-11-09: "search for everything from a vendor and
 * create a rule or rename or tag"): with `match` (Activity's filters and
 * words, sent in the body, never the address: P6) the bar acts on every
 * purchase the list finds, all its pages, `count` of them; the server counts
 * them again in the preview, and that number is the one shown. It also
 * offers, where they fit: "Rename the shop…" and "Open shop" when they share
 * one with nothing private there, "Mark N looked over", private for "Every
 * purchase from the shop" (the private list) as well as just these, and,
 * when words were typed, "Names containing…", a rule on the bank's words
 * previewed with a tick on each purchase it would move.
 *
 * `onDone(words, undo)` reports what happened and how to put it back; what
 * went wrong is said in the bar, beside what was tried. Nothing here names a
 * private shop: a rule for one is "this shop", and the preview answers in
 * numbers only.
 */
export default function PickBar({
  chosen, categories, onAccept, accepting = '', onDone, match = null, count = null, total: matchTotal = null, sample = null,
  words = '', onOpenShop,
}) {
  const ids = chosen.map((tx) => tx.id);
  // What the selection is, as the server is sent it, and as one string for effects.
  const key = match ? `m:${JSON.stringify(match)}` : ids.join(',');
  const sel = () => (match ? { match } : { ids });
  // { one_shop, recurring, private, new, tags, open_shop } for the picks, read as they change.
  const [preview, setPreview] = useState(null);
  const [panel, setPanel] = useState('');        // '', 'rule', 'private', 'tag', 'rename' or 'words'
  const [tagWords, setTagWords] = useState('');
  const [tagNames, setTagNames] = useState([]);   // tags to offer, once read
  const [ruleTo, setRuleTo] = useState('');
  const [ruleWould, setRuleWould] = useState(null); // { category, would_change }
  const [label, setLabel] = useState('');
  const [privateScope, setPrivateScope] = useState('these');
  const [newName, setNewName] = useState('');
  const [pattern, setPattern] = useState('');
  const [found, setFound] = useState(null);         // a name rule's preview: { pattern, category, ... }
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  // Fetched ahead, so "Keep private" goes straight to Face ID (Safari's rule),
  // and kept fetched while its Undo is offered: once the unlock has run out,
  // Undo is a Face ID tap of its own and needs options in hand just the same.
  const [privateUndo, setPrivateUndo] = useState(false);
  const faceId = useFaceId(panel === 'private' || privateUndo);
  // The latest check, with the latest options: the one Undo closed over had
  // spent its options on "Keep private", so every Undo tap after the unlock
  // ran out failed the same way.
  const check = useRef(faceId.check);
  useEffect(() => { check.current = faceId.check; });

  const has = match ? Boolean(match) : ids.length > 0;
  useEffect(() => {
    if (!has) return undefined;
    let live = true;
    const body = key.startsWith('m:') ? { match: JSON.parse(key.slice(2)) } : { ids: key.split(',') };
    const t = setTimeout(() => {
      money.post('/transactions/batch/preview', body)
        .then((r) => { if (live) setPreview(r ? { ...r, key } : null); })
        .catch((err) => { if (live) setPreview({ key, failed: err?.message || 'Could not count them.' }); });
    }, 150);
    return () => { live = false; clearTimeout(t); };
  }, [key, has]);

  useEffect(() => {
    if (!has || panel !== 'rule' || !ruleTo) return undefined;
    let live = true;
    const body = key.startsWith('m:') ? { match: JSON.parse(key.slice(2)) } : { ids: key.split(',') };
    money.post('/transactions/batch/preview', { ...body, category: ruleTo })
      .then((r) => { if (live) setRuleWould(r?.rule ? { category: ruleTo, ...r.rule } : null); }).catch(() => {});
    return () => { live = false; };
  }, [key, has, panel, ruleTo]);

  useEffect(() => {
    if (panel !== 'tag') return undefined;
    let live = true;
    money.get('/tags').then((r) => {
      if (live) setTagNames([...(r?.items || []).map((t) => t.name), ...(r?.suggested || [])].slice(0, 10));
    }).catch(() => {});
    return () => { live = false; };
  }, [panel]);

  // "Names containing…": what the words find, once typing pauses. In the body: they can be a shop's name.
  const words3 = pattern.trim();
  useEffect(() => {
    if (panel !== 'words' || words3.length < 3 || !ruleTo) return undefined;
    let live = true;
    const t = setTimeout(() => {
      money.post('/name-rules/preview', { pattern: words3, category: ruleTo })
        .then((r) => { if (live) setFound({ ...r, pattern: words3, category: ruleTo }); }).catch(() => {});
    }, 300);
    return () => { live = false; clearTimeout(t); };
  }, [panel, words3, ruleTo]);

  // Only what was read for these picks: a new pick waits for its own answer.
  const known = preview?.key === key && !preview.failed ? preview : null;
  // The server refused to count them (more than it acts on at once): nothing may change them.
  const refused = preview?.key === key && preview.failed ? preview.failed : '';
  const n = match ? (known?.count ?? count ?? 0) : chosen.length;
  const total = match ? Number(matchTotal || 0) : chosen.reduce((sum, tx) => sum + Number(tx.amount || 0), 0);
  const nameOf = (id) => categoryLabel(id, categories);
  const anyPrivate = match ? Boolean(known?.private) : chosen.some((tx) => tx.private);
  // Only the picks' own words, and a private one's never: "this shop".
  const first = sample || chosen[0] || {};
  const shop = anyPrivate || first.private ? 'this shop' : txShop(first);
  const oneShop = n > 0 && Boolean(known?.one_shop);
  const openShop = oneShop && Boolean(known?.open_shop) && Boolean(first.merchant_key) && !first.private;
  const purchases = (k) => (k === 1 ? '1 purchase' : `${k.toLocaleString('en-US')} purchases`);
  const them = n === 1 ? 'it' : `all ${n.toLocaleString('en-US')}`;
  const close = () => {
    setPanel(''); setRuleTo(''); setRuleWould(null); setLabel(''); setTagWords(''); setNewName(''); setPattern('');
    setFound(null); setPrivateScope('these');
  };
  const openPanel = (name) => { close(); setError(''); setPanel(name); };

  const run = async (what, fn, describe = (err) => err?.message || 'Could not change them.') => {
    if (busy) return;
    setBusy(what);
    setError('');
    try {
      await fn();
      close();
    } catch (err) {
      setError(describe(err));
    } finally {
      setBusy('');
    }
  };
  const undoBatch = (undo) => () => money.post('/transactions/batch/undo', { undo });

  const moveTo = (category) => category && run('move', async () => {
    const r = await money.post('/transactions/batch', { action: 'category', ...sel(), category });
    onDone(`${r.changed} moved to ${nameOf(category)}`, undoBatch(r.undo));
  });

  // Work expenses (work.py): still his account's, left out of Spending's own totals. His alone.
  const allWork = !match && chosen.length > 0 && chosen.every((tx) => tx.work);
  const workFlag = () => run('work', async () => {
    const on = !allWork;
    const r = await money.post('/work/flag', { ids, on });
    onDone(on ? `${purchases(r.changed)} marked as work expenses` : `${purchases(r.changed)} are not work expenses`,
      () => money.post('/work/undo', { undo: r.undo }));
  });

  const notRecurring = () => run('recurring', async () => {
    const r = await money.post('/transactions/batch', { action: 'not_recurring', ...sel() });
    onDone(r.streams === 1 ? 'Not recurring: it leaves Recurring and the forecast'
      : `Not recurring: ${r.streams} leave Recurring and the forecast`, undoBatch(r.undo));
  });

  const makeRule = () => run('rule', async () => {
    const category = ruleWould?.category || ruleTo;
    const r = await money.post('/transactions/batch', { action: 'rule', ...sel(), category });
    const moved = r.changed > 0 ? `; ${purchases(r.changed)} moved` : '';
    onDone(`Every purchase from ${shop} goes to ${nameOf(category)}${moved}`, r.undo ? undoBatch(r.undo) : null);
  });

  // One tag on every pick, or off: Undo puts back only what changed.
  const tagAll = (off, name = tagWords) => run(off ? 'untag' : 'tag', async () => {
    const tag = String(name || '').trim();
    if (!tag) return;
    const r = await money.post('/transactions/batch', { action: off ? 'untag' : 'tag', ...sel(), tag });
    const k = off ? r.untagged : r.tagged;
    const word = r.tag?.name || tag;
    onDone(off ? `Took ${word} off ${purchases(k)}` : `Tagged ${purchases(k)} ${word}`, undoBatch(r.undo));
  });

  const looked = () => run('looked', async () => {
    const r = await money.post('/transactions/batch', { action: 'looked', ...sel() });
    onDone(`${r.accepted.toLocaleString('en-US')} looked over`,
      r.ids?.length ? () => money.post('/review/unaccept', { ids: r.ids, guessed: r.guessed || [] }) : null);
  });

  const rename = () => run('rename', async () => {
    const name = newName.trim();
    const r = await money.post('/transactions/batch', { action: 'rename', ...sel(), name });
    onDone(`Every purchase from this shop is now “${name}”`, () => money.post(
      `/transactions/${encodeURIComponent(r.undo.transaction_id)}/name/undo`, r.undo.before));
  });

  const nameRule = (only = null) => run('words', async () => {
    const r = await money.post('/name-rules', { pattern: words3, category: ruleTo, ...(only ? { only } : {}) });
    const moved = r.changed > 0 ? `; ${purchases(r.changed)} moved` : '';
    onDone(`Bank names containing “${words3}” go to ${nameOf(ruleTo)}${moved}`, r.undo ? undoBatch(r.undo) : null);
  });

  // The tap's first step is Face ID; nothing is awaited before it.
  const keepPrivate = () => run('private', async () => {
    const headers = await faceId.check();
    const said = label.trim();
    const every = privateScope === 'every';
    const r = await money.post('/transactions/batch',
      { action: 'private', ...sel(), label: said, ...(every ? { every: true } : {}) }, { headers });
    setPrivateUndo(true);
    const shows = `only “${said || 'A private purchase'}” shows`;
    onDone(every ? `Every purchase from the shop is private, now and later: ${shows}` : `${r.made_private} private: ${shows}`,
      async () => {
        // Making them ordinary shows their shops: the same Face ID again, if it's run out.
        try {
          await money.post('/transactions/batch/undo', { undo: r.undo }, { headers: await check.current() });
        } catch (err) {
          throw new Error(faceIdMessage(err), { cause: err });   // Activity says it as it is
        }
        setPrivateUndo(false);
      });
  }, faceIdMessage);

  // The tags on them first (to take off), then every tag and the suggested ones.
  const onThem = (known?.tags || []).map((t) => t.name);
  const offer = [...onThem, ...tagNames.filter((t) => !onThem.some((o) => o.toLowerCase() === t.toLowerCase()))].slice(0, 12);
  const chosenTag = tagWords.trim().toLowerCase();
  const tagOn = onThem.some((t) => t.toLowerCase() === chosenTag);

  return (
    <div className="money-pick-bar" role="group" aria-label="The selected purchases">
      <div className="money-pick-row">
        <span role="status">
          {n === 0 && !match ? 'Tap purchases to select them'
            : match && !known ? `All ${count != null ? count.toLocaleString('en-US') : ''} results · counting…`
              : `${match ? `All ${n.toLocaleString('en-US')} results` : `${n} selected`} · ${total < 0 ? `${usd(-total)} back` : usd(total)}`}
        </span>
        {onAccept && (
          <button type="button" className="btn btn-primary" disabled={n === 0 || Boolean(busy) || Boolean(accepting)}
            aria-busy={accepting === 'accept' || undefined} onClick={() => onAccept(ids)}>
            {accepting === 'accept' ? 'Saving…' : `Accept${n ? ` ${n}` : ''}`}
          </button>
        )}
        {/* Also these shops' earlier purchases in the same category, and a
            rule for what comes next (2026-11-10), with Undo for all of it. */}
        {onAccept && (
          <button type="button" className="btn" disabled={n === 0 || Boolean(busy) || Boolean(accepting)}
            aria-busy={accepting === 'accept-shops' || undefined}
            title="Also looks over the same shops' earlier purchases, and sorts their later ones this way"
            onClick={() => onAccept(ids, { shops: true })}>
            {accepting === 'accept-shops' ? 'Saving…' : 'Accept and remember shops'}
          </button>
        )}
        {!onAccept && known?.new > 0 && (
          <button type="button" className="btn btn-primary" disabled={Boolean(busy)} aria-busy={busy === 'looked' || undefined}
            onClick={looked}>
            {busy === 'looked' ? 'Saving…' : `Mark ${known.new === 1 ? '1' : known.new.toLocaleString('en-US')} looked over`}
          </button>
        )}
      </div>
      {refused && (
        <p className="money-error" role="alert">{refused} Nothing here changes them until then.</p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      {n > 0 && !panel && (
        <div className="money-pick-row">
          <label className="money-pick-move">
            <span className="money-sr">Move the selected to a category</span>
            <select className="money-select" value="" disabled={Boolean(busy) || Boolean(refused)} aria-busy={busy === 'move' || undefined}
              onChange={(e) => moveTo(e.target.value)}>
              <option value="">{busy === 'move' ? 'Saving…' : 'Move to…'}</option>
              <CategoryOptions categories={categories} kinds={['spend', 'bills']} />
            </select>
          </label>
          {oneShop && <button type="button" className="btn" disabled={Boolean(busy) || Boolean(refused)} onClick={() => openPanel('rule')}>Make a rule…</button>}
          {match && words.trim().length >= 3 && known && !known.private && !isPartner() && (
            <button type="button" className="btn" disabled={Boolean(busy) || Boolean(refused)}
              onClick={() => { openPanel('words'); setPattern(words.trim()); }}>Names containing…</button>
          )}
          {known?.recurring > 0 && (
            <button type="button" className="btn" disabled={Boolean(busy) || Boolean(refused)} aria-busy={busy === 'recurring' || undefined}
              onClick={notRecurring}>{busy === 'recurring' ? 'Saving…' : 'Not recurring'}</button>
          )}
          {!match && !isPartner() && (
            <button type="button" className="btn" disabled={Boolean(busy) || Boolean(refused)} aria-pressed={allWork}
              aria-busy={busy === 'work' || undefined} onClick={workFlag}>
              {busy === 'work' ? 'Saving…' : allWork ? 'Not a work expense' : 'Work expense'}
            </button>
          )}
          <button type="button" className="btn" disabled={Boolean(busy) || Boolean(refused)} onClick={() => openPanel('tag')}>Tag…</button>
          {/* Naming a shop and keeping purchases private are his (the server refuses both to her). */}
          {openShop && !isPartner() && (
            <button type="button" className="btn" disabled={Boolean(busy) || Boolean(refused)}
              onClick={() => { openPanel('rename'); setNewName(txShop(first)); }}>Rename the shop…</button>
          )}
          {!isPartner() && (
            <button type="button" className="btn" disabled={Boolean(busy) || Boolean(refused)} onClick={() => openPanel('private')}>Make private…</button>
          )}
          {openShop && onOpenShop && (
            <button type="button" className="btn" disabled={Boolean(refused)} onClick={() => onOpenShop({ key: first.merchant_key, name: txShop(first) })}>
              Open shop
            </button>
          )}
        </div>
      )}
      {n > 0 && panel === 'rule' && (
        <div className="money-pick-panel">
          <label className="money-field">
            <span className="money-label">Every purchase from {shop} goes to</span>
            <select className="money-select" value={ruleTo} onChange={(e) => setRuleTo(e.target.value)}>
              <option value="">Choose a category</option>
              <CategoryOptions categories={categories} kinds={['spend', 'bills']} />
            </select>
          </label>
          {ruleWould && ruleWould.category === ruleTo && (
            <p className="money-dim" role="status">
              {ruleWould.would_change === 0 ? 'No earlier purchases would move.'
                : `${ruleWould.would_change} ${ruleWould.would_change === 1 ? 'purchase' : 'purchases'} you didn’t sort by hand would move to ${nameOf(ruleTo)}.`}
            </p>
          )}
          <p className="money-why">Later purchases from it go there as they arrive. Undo takes the rule back, and what it moved.</p>
          <div className="money-actions">
            <button type="button" className="btn btn-primary" disabled={!ruleWould || ruleWould.category !== ruleTo || Boolean(busy)}
              aria-busy={busy === 'rule' || undefined} onClick={makeRule}>{busy === 'rule' ? 'Saving…' : 'Make the rule'}</button>
            <button type="button" className="btn" onClick={close}>Cancel</button>
          </div>
        </div>
      )}
      {n > 0 && panel === 'words' && (
        <div className="money-pick-panel">
          <label className="money-field">
            <span className="money-label">Bank names containing</span>
            <input className="money-input" value={pattern} maxLength={60} autoComplete="off" spellCheck={false}
              onChange={(e) => setPattern(e.target.value)} />
          </label>
          <label className="money-field">
            <span className="money-label">Go to</span>
            <select className="money-select" value={ruleTo} onChange={(e) => setRuleTo(e.target.value)}>
              <option value="">Choose a category</option>
              <CategoryOptions categories={categories} kinds={['spend', 'bills']} />
            </select>
          </label>
          <p className="money-why" aria-live="polite">
            {words3.length < 3 ? 'At least 3 letters, the part every one shares, like “AMZN MKTP”.'
              : !ruleTo ? 'The bank’s own words, not the name you see: “Show the bank’s text” shows them.'
                : found?.pattern === words3 && found?.category === ruleTo
                  ? `Finds ${purchases(found.matches)} you didn’t sort by hand; ${found.would_change} would move to ${nameOf(ruleTo)}.`
                  : 'Counting…'}
          </p>
          {found?.pattern === words3 && found?.category === ruleTo && found.items?.length > 0 ? (
            <RulePreview key={`${found.pattern}|${found.category}`} preview={found} to={nameOf(ruleTo)} busy={busy === 'words'}
              onSave={(only) => nameRule(only)} onCancel={close} />
          ) : (
            <div className="money-actions">
              <button type="button" className="btn btn-primary" disabled={words3.length < 3 || !ruleTo || Boolean(busy)}
                aria-busy={busy === 'words' || undefined} onClick={() => nameRule()}>
                {busy === 'words' ? 'Saving…' : 'Make the rule'}
              </button>
              <button type="button" className="btn" onClick={close}>Cancel</button>
            </div>
          )}
        </div>
      )}
      {n > 0 && panel === 'tag' && (
        <div className="money-pick-panel">
          <label className="money-field">
            <span className="money-label">Tag</span>
            <input className="money-input" value={tagWords} maxLength={40} placeholder="trip" autoComplete="off"
              onChange={(e) => setTagWords(e.target.value)} />
          </label>
          {offer.length > 0 && (
            <div className="money-chips" role="group" aria-label="Tags">
              {offer.map((name) => (
                <button key={name} type="button" className="money-chip" aria-pressed={chosenTag === name.toLowerCase()}
                  onClick={() => setTagWords(name)}>{name}</button>
              ))}
            </div>
          )}
          {tagOn && (
            <p className="money-dim">
              On {(known.tags.find((t) => t.name.toLowerCase() === chosenTag)?.count || 0).toLocaleString('en-US')} of them now.
            </p>
          )}
          <div className="money-actions">
            <button type="button" className="btn btn-primary" disabled={!tagWords.trim() || Boolean(busy)}
              aria-busy={busy === 'tag' || undefined} onClick={() => tagAll(false)}>
              {busy === 'tag' ? 'Saving…' : `Tag ${them}`}
            </button>
            <button type="button" className="btn" disabled={!tagWords.trim() || Boolean(busy)}
              aria-busy={busy === 'untag' || undefined} onClick={() => tagAll(true)}>
              {busy === 'untag' ? 'Saving…' : 'Take it off'}
            </button>
            <button type="button" className="btn" onClick={close}>Cancel</button>
          </div>
        </div>
      )}
      {n > 0 && panel === 'rename' && (
        <form className="money-pick-panel" aria-label="Rename the shop" onSubmit={(e) => {
          e.preventDefault();
          if (newName.trim() && newName.trim() !== txShop(first)) rename();
        }}>
          <label className="money-field">
            <span className="money-label">Every purchase from it, past and future, shows as</span>
            <input className="money-input" value={newName} maxLength={80} autoComplete="off" autoCapitalize="words"
              onChange={(e) => setNewName(e.target.value)} />
          </label>
          <p className="money-why">Its recurring payment too. Sorting still reads the bank’s text.</p>
          <div className="money-actions">
            <button type="submit" className="btn btn-primary" disabled={!newName.trim() || newName.trim() === txShop(first) || Boolean(busy)}
              aria-busy={busy === 'rename' || undefined}>{busy === 'rename' ? 'Saving…' : 'Rename'}</button>
            <button type="button" className="btn" onClick={close}>Cancel</button>
          </div>
        </form>
      )}
      {n > 0 && panel === 'private' && (
        <div className="money-pick-panel">
          {oneShop && (
            <InsetChoice label="Which" value={privateScope} onChange={setPrivateScope}
              options={[['these', n === 1 ? 'Just this one' : `Just these ${n.toLocaleString('en-US')}`],
                ['every', `Every purchase from ${shop}`]]} />
          )}
          <label className="money-field">
            <span className="money-label">Show them as</span>
            <input className="money-input" value={label} maxLength={80} placeholder="Christmas present"
              onChange={(e) => setLabel(e.target.value)} />
          </label>
          <p className="money-dim">
            {privateScope === 'every'
              ? 'Every purchase from the shop, now and later, shows only this name, and is left out of the brief, Needs you and Claude. Face ID first.'
              : 'Only this name shows, and they’re left out of the brief, Needs you and Claude. Face ID first.'}
          </p>
          {whereWords(faceId.ready) && <p className="money-dim money-small">{whereWords(faceId.ready)}</p>}
          <div className="money-actions">
            <button type="button" className="btn btn-primary" disabled={Boolean(busy)} aria-busy={busy === 'private' || undefined}
              onClick={keepPrivate}>
              {busy === 'private' ? 'Saving…' : privateScope === 'every' ? 'Keep every purchase private' : `Keep ${n === 1 ? 'it' : `${n}`} private`}
            </button>
            <button type="button" className="btn" onClick={close}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}
