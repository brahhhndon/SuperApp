import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { setFolded, useFoldsOpen } from '../../shared/folds.js';
import { haptic } from '../../shared/haptic.js';
import { useBusy } from '../../shared/useBusy.js';
import TransactionSheet from './TransactionSheet.jsx';
import StreamSheet from './StreamSheet.jsx';
import { EMPTY, toSearch } from './activityFilters.js';
import { faceIdMessage, useFaceId, whereWords } from './faceid.js';
import StopPrivate, { stopPrivate, stoppedWords } from './StopPrivate.jsx';
import { partnerName, shortDate, txAmount, usd } from './lib.js';

/**
 * Settings' "Your changes" (2026-11-08: "I want easier settings to find
 * anything that has been changed. Which purchases and vendors have been
 * marked as private? Can I mark a single purchase private from a
 * non-private vendor?"): everything changed, in one place, from GET /changes
 * (apps/money/changes.py).
 *
 * Each group folds to its title and its count, one open at a time. Inside,
 * each part is a short list of rows; a row opens what changes it, through
 * the routes and Undo that already exist:
 *
 *   - a purchase: its own sheet (TransactionSheet), where its name, category,
 *     split, note, tags and privacy are changed, each with its Undo;
 *   - a recurring payment: its sheet (StreamSheet), with "Not recurring" and
 *     "I cancelled it" answered here with Undo, as Recurring does;
 *   - a shop's name, a merge, a rule, an account, a category or a target:
 *     the Settings list that edits it, opened and brought into view
 *     (`onJump`).
 *
 * Private (P1): folded, the group says only how many. Open, a shop whose
 * every purchase is private is counted until Face ID names it ("Show the
 * shops"), and a purchase private on its own is its label, date, amount and
 * account; Face ID adds its shop. The names are forgotten when the group
 * folds, so the next look takes Face ID again. A shop, named, can stop being
 * kept private here (StopPrivate.jsx, Nov 9), Face ID first, with Undo.
 */

export const GROUP_IDS = ['private', 'names', 'sorting', 'notes', 'other'];
export const groupFold = (id) => `money:changes-${id}`;
export const groupHeading = (id) => `money-changes-${id}`;
const FOLDS = GROUP_IDS.map(groupFold);

// What each group says while folded: counts only, never a name.
const COUNTS = {
  private: { shops: ['shop, every purchase', 'shops, every purchase'], purchases: ['purchase on its own', 'purchases on their own'] },
  names: { shops: ['shop renamed', 'shops renamed'], purchases: ['purchase renamed', 'purchases renamed'], merges: ['merge', 'merges'] },
  sorting: { rules: ['shop rule', 'shop rules'], name_rules: ['rule on words', 'rules on words'], by_hand: ['sorted by hand', 'sorted by hand'], kinds: ['kind changed', 'kinds changed'], recurring: ['recurring decision', 'recurring decisions'] },
  notes: { splits: ['split', 'splits'], notes: ['note', 'notes'], tags: ['tagged', 'tagged'],
    shop_tags: ['shop tagged as they arrive', 'shops tagged as they arrive'] },
  other: { accounts: ['hidden account', 'hidden accounts'], categories: ['hidden category', 'hidden categories'], targets: ['target', 'targets'], dismissed: ['dismissed alert', 'dismissed alerts'] },
};

/** "by Sam" on a change the partner made last (apps/money/who.py), else nothing. */
export function byWords(item) {
  return item?.by === 'partner' ? `by ${partnerName()}` : '';
}

const with_ = (...parts) => parts.filter(Boolean).join(' · ');

const WHY = {
  private: 'Just this purchase hides one purchase’s shop; the shop’s other purchases stay ordinary. Every purchase from this shop hides all of them, now and later.',
  names: 'Names you gave shops and purchases, and shops the bank names two ways, made one.',
  sorting: 'Rules, purchases you sorted yourself, and what you said about recurring payments.',
  notes: 'Purchases you split, wrote a note on or tagged, and shops whose new purchases are tagged as they arrive.',
  other: 'What you hid, the targets you set and the alerts you dismissed.',
};

const EMPTY_WORDS = {
  private: 'Nothing is private. To keep one purchase private, open it and tap Make it private: its shop stays ordinary.',
  names: 'No names changed yet. Rename a shop or one purchase from the purchase.',
  sorting: 'Nothing sorted by hand yet.',
  notes: 'No splits, notes or tags yet.',
  other: 'Nothing hidden, no targets, no dismissed alerts.',
};

/** "1 shop, every purchase · 2 purchases on their own". */
export function countWords(group) {
  const looked = `looked over by ${partnerName()}`;
  const words = { ...(COUNTS[group.id] || {}), looked_by_partner: [looked, looked] };
  return group.parts.filter((p) => p.count > 0)
    .map((p) => `${p.count} ${(words[p.id] || [p.title, p.title])[p.count === 1 ? 0 : 1]}`).join(' · ');
}

/** One open at a time: opening a group folds the one that was open. */
function useOneOpen(ids) {
  const opens = useFoldsOpen(ids, false);
  const was = useRef(opens);
  useEffect(() => {
    const opened = ids.find((id, i) => opens[i] && !was.current[i]);
    was.current = opens;
    if (opened) ids.forEach((id, i) => { if (id !== opened && opens[i]) setFolded(id, true); });
  });
  return opens;
}

const hiddenWords = (n) => (n === 1 ? '1 more is at a shop kept private.' : `${n} more are at shops kept private.`);

function Chevron() {
  return <span className="money-chev" aria-hidden="true" />;
}

/** A row that opens something: label left, value right, a chevron; and,
 * for a decision that can be taken back here, its button beside it. */
function OpenRow({ title, sub, value, onOpen, label, action }) {
  return (
    <li className={action ? 'money-change-item' : undefined}>
      <button type="button" className="money-row money-row-open money-change-row" onClick={onOpen} aria-label={label}>
        <span className="money-row-main">
          <span className="money-row-name">{title}</span>
          {sub && <span className="money-row-sub">{sub}</span>}
        </span>
        {value != null && value !== '' && <span className="money-row-amount">{value}</span>}
        <Chevron />
      </button>
      {action}
    </li>
  );
}

// A recurring payment you set aside, put back with one tap (Undo after).
const PUT_BACK = { not_one: ['It recurs', 'recurring again'], cancelled: ['Still active', 'still active'] };

function PlainRow({ title, sub, value }) {
  return (
    <li className="money-row money-change-row">
      <span className="money-row-main">
        <span className="money-row-name">{title}</span>
        {sub && <span className="money-row-sub">{sub}</span>}
      </span>
      {value != null && value !== '' && <span className="money-row-amount">{value}</span>}
    </li>
  );
}

const txSub = (t, extra) => [shortDate(t.date), t.account, extra].filter(Boolean).join(' · ');

export default function YourChanges({ onJump, onChanged, onLoaded, faceOn = true }) {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [named, setNamed] = useState(null);          // /changes as Face ID opened it
  const [error, setError] = useState('');
  // The Undo waiting on the server (useBusy.js).
  const { busy, run, props: busyProps } = useBusy();
  const [said, setSaid] = useState(null);            // { text, undo }
  const [tx, setTx] = useState(null);                // the purchase whose sheet is open
  const [stream, setStream] = useState(null);        // the recurring payment whose sheet is open
  const [version, setVersion] = useState(0);
  const opens = useOneOpen(FOLDS);
  const privateOpen = opens[0];
  // Names shown behind Face ID are forgotten when Private folds (set while
  // drawing, React's way to reset state when an input changes).
  if (!privateOpen && named) setNamed(null);
  const guard = useFaceId(faceOn && privateOpen);
  // "Stop keeping it private": the shop's key while its panel is open, and while it waits.
  const [stopping, setStopping] = useState('');
  const [stopBusy, setStopBusy] = useState('');

  // The parent's onLoaded as it is now, without reading again when it changes (useEffectEvent).
  const loaded = useEffectEvent((body) => onLoaded?.(body));
  useEffect(() => {
    let live = true;
    money.get('/changes', { keep: false })
      .then((d) => {
        if (!live) return;
        const body = d?.groups ? d : { groups: [], count: 0, locked: true };
        setData(body);
        loaded(body);
      })
      .catch((err) => { if (live) setError(err.message || 'Could not read your changes.'); });
    return () => { live = false; };
  }, [version]);
  const load = useCallback(() => { setNamed(null); setVersion((v) => v + 1); }, []);

  const showShops = async () => {
    setError('');
    try {
      const headers = await guard.check();
      setNamed(await money.get('/changes', { keep: false, headers }));
    } catch (err) {
      setError(faceIdMessage(err));
    }
  };

  const stopShop = async (item, ordinary) => {
    if (stopBusy) return;
    setError('');
    setStopBusy(item.key);
    try {
      const headers = await guard.check();
      const r = await stopPrivate(item.key, ordinary, headers);
      setStopping('');
      setSaid({ text: stoppedWords(item.shop, r), undo: () => money.post('/transactions/batch/undo', { undo: r.undo }) });
      load();
      onChanged?.();
    } catch (err) {
      setError(faceIdMessage(err));
    } finally {
      setStopBusy('');
    }
  };

  // A shop's tag rule stopped (its purchases keep the tag), with Undo.
  const stopShopTag = async (item) => {
    setError('');
    try {
      const r = await money.del(`/shop-tags/${item.id}`);
      setSaid({ text: `New purchases from ${item.title} aren’t tagged “${item.tag}” any more`,
        undo: () => money.post('/transactions/batch/undo', { undo: r.undo }) });
      load();
    } catch (err) {
      setError(err.message || 'Could not stop it.');
    }
  };

  const openTx = async (id) => {
    setError('');
    try {
      setTx(await money.get(`/transactions/${encodeURIComponent(id)}`, { keep: false }));
    } catch (err) {
      setError(err.message || 'Could not open that purchase.');
    }
  };
  // An answer that lands after the sheet closed never opens it again (review Nov 15).
  const stillOpen = (next) => setTx((now) => (now?.id === next?.id ? next : now));
  const closeTx = () => { setTx(null); load(); onChanged?.(); };

  // Recurring's own answer, with its Undo (Recurring.jsx `answer`).
  const answer = async (s, value, words) => {
    setError('');
    try {
      await money.patch(`/recurring/${s.id}`, { answer: value });
      const before = s.answer || '';
      setSaid({ text: `${s.name || s.title}: ${words}`, undo: () => money.patch(`/recurring/${s.id}`, { answer: before }) });
      load();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    }
  };
  // One Undo at a time, saying so (useBusy.js, which gives the haptic): a double tap sent
  // /transactions/batch/undo twice, and the second either failed under "Undone" or replayed
  // the restore (review Nov 20, L6).
  const undo = () => run('undo', async () => {
    const back = said?.undo;
    if (!back) return;
    setError('');
    try {
      await back();
      setSaid({ text: 'Undone', undo: null });
      load();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    }
  });

  const jump = (where) => () => onJump?.(where);

  const row = (part, item, i) => {
    const key = `${part.id}-${item.id ?? item.key ?? i}`;
    switch (item.type) {
      case 'tx': {
        const extra = item.shop ? `Shop: ${item.shop}` : item.sub;
        const until = item.until ? `shows again after ${shortDate(item.until)}` : '';
        return (
          <OpenRow key={key} title={item.title} value={txAmount(item.amount)}
            sub={txSub(item, [extra, until, byWords(item)].filter(Boolean).join(' · '))}
            label={`${item.title}, ${shortDate(item.date)}, ${txAmount(item.amount)}: open the purchase`}
            onOpen={() => openTx(item.id)} />
        );
      }
      case 'private_shop':
        return (
          <li key={key} className="money-row money-row-wrap money-change-row">
            <span className="money-row-main">
              <span className="money-row-name">{item.shop}</span>
              <span className="money-row-sub">Shows as “{item.label}” · {item.count} {item.count === 1 ? 'purchase' : 'purchases'}</span>
            </span>
            {item.key && stopping !== item.key && (
              <button type="button" className="btn money-quiet" aria-label={`Stop keeping ${item.shop} private`}
                onClick={() => setStopping(item.key)}>Stop keeping private…</button>
            )}
            {item.key && stopping === item.key && (
              <StopPrivate shop={item} busy={stopBusy === item.key} onStop={(ordinary) => stopShop(item, ordinary)}
                onCancel={() => setStopping('')} />
            )}
          </li>
        );
      case 'shop_tag':
        return (
          <li key={key} className="money-row money-row-wrap money-change-row">
            <span className="money-row-main">
              <span className="money-row-name">{item.title}</span>
              <span className="money-row-sub">{item.sub}</span>
            </span>
            <button type="button" className="btn money-quiet" aria-label={`Stop tagging new purchases from ${item.title} “${item.tag}”`}
              onClick={() => { haptic(); stopShopTag(item); }}>Stop</button>
          </li>
        );
      case 'shop_name':
        return <OpenRow key={key} title={item.title} sub={`Bank’s text: ${item.bank_name || 'none'}`}
          value={`${item.count}`} label={`${item.title}: edit in Renamed shops`} onOpen={jump('names')} />;
      case 'merge':
        return <OpenRow key={key} title={item.title} sub={`Counts as ${item.into}`}
          label={`${item.title}, counts as ${item.into}: open Merged shops`} onOpen={jump('merges')} />;
      case 'rule':
      case 'name_rule':
        return <OpenRow key={key} title={item.title} sub={with_(item.category ? `Always ${item.category}` : '', byWords(item))}
          label={`${item.title}: open Shop rules`} onOpen={jump('rules')} />;
      case 'stream': {
        const back = PUT_BACK[item.answer];
        return <OpenRow key={key} title={item.title} sub={[item.sub, item.account].filter(Boolean).join(' · ')}
          label={`${item.title}, ${item.sub}: open the payment`} onOpen={() => setStream({ ...item, name: item.title })}
          action={back && (
            <button type="button" className="btn money-quiet" aria-label={`${item.title}: ${back[0]}`}
              onClick={() => { haptic(); answer({ ...item, name: item.title }, '', back[1]); }}>{back[0]}</button>
          )} />;
      }
      case 'account':
        return <OpenRow key={key} title={item.title} sub="Hidden" label={`${item.title}: open Accounts`} onOpen={jump('accounts')} />;
      case 'category':
        return <OpenRow key={key} title={item.title} sub={with_('Hidden', byWords(item))} label={`${item.title}: open Categories`} onOpen={jump('categories')} />;
      case 'target':
        return <OpenRow key={key} title={item.title} value={usd(item.target, { whole: true })}
          sub={with_(item.rollover ? 'A month, rolls over' : 'A month', byWords(item))} label={`${item.title}: open Targets`} onOpen={jump('targets')} />;
      default:
        return null;
    }
  };

  const part = (group, p) => {
    const more = p.count - p.items.length;
    const locked = group.id === 'private' && p.id === 'shops' && p.count > 0 && !p.items.length;
    return (
      <div className="money-change-part" key={p.id}>
        <h4 className="money-change-head">
          <span>{p.title}</span>{' '}
          <span className="money-change-count">{p.count}</span>
        </h4>
        {locked && (
          <ul className="money-rows money-change-rows">
            <PlainRow title={`${p.count} ${p.count === 1 ? 'shop' : 'shops'}`} sub="Named behind Face ID" />
          </ul>
        )}
        {group.id === 'other' && p.id === 'dismissed' && (
          <ul className="money-rows money-change-rows">
            <PlainRow title={`${p.count} ${p.count === 1 ? 'alert' : 'alerts'}`} sub={p.note} />
          </ul>
        )}
        {p.items.length > 0 && (
          <ul className="money-rows money-change-rows" aria-label={p.title}>
            {p.items.map((item, i) => row(p, item, i))}
          </ul>
        )}
        {more > 0 && !locked && p.items.length > 0 && (
          <p className="money-dim">The newest {p.items.length} of {p.count}.</p>
        )}
        {p.hidden > 0 && <p className="money-dim">{hiddenWords(p.hidden)}</p>}
      </div>
    );
  };

  if (error && !data) return <p className="money-error" role="alert">{error}</p>;
  if (!data) return null;
  const groups = GROUP_IDS.map((id) => {
    const g = (named && id === 'private' ? named : data).groups.find((x) => x.id === id);
    return g || { id, title: id, count: 0, parts: [] };
  });
  const privateGroup = groups[0];
  const canName = !named && data.locked && privateGroup.parts.some((p) => p.id === 'shops' ? p.count > 0 : p.items.length > 0);

  return (
    <section className="money-card" aria-labelledby="money-changes-h">
      <div className="money-card-head">
        <h2 className="money-h2" id="money-changes-h">Your changes</h2>
        <span className="money-change-count">{data.count || 0}<span className="money-sr"> in all</span></span>
      </div>
      <p className="money-dim">Everything you’ve changed, in one place. Tap one to see it, change it or undo it.</p>
      {said && (
        <p className="money-said" role="status">
          {said.text}
          {said.undo && (
            <button type="button" className="btn" {...busyProps('undo')} onClick={undo}>
              {busy === 'undo' ? 'Undoing…' : 'Undo'}
            </button>
          )}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      <div className="money-change-groups">
        {groups.map((g) => (
          <Fold key={g.id} id={groupFold(g.id)} title={TITLES[g.id]} count={g.count} defaultOpen={false} level={3}
            summary={g.count ? countWords(g) : 'None'} headingId={groupHeading(g.id)}
            className="money-change-group" titleClassName="money-h3">
            <p className="money-dim">{WHY[g.id]}</p>
            {g.id === 'private' && canName && (
              <div className="money-actions">
                <button type="button" className="btn" onClick={showShops}>Show the shops</button>
              </div>
            )}
            {g.id === 'private' && canName && whereWords(guard.ready) && (
              <p className="money-dim money-small">{whereWords(guard.ready)}</p>
            )}
            {g.parts.length ? g.parts.map((p) => part(g, p)) : <p className="money-dim">{EMPTY_WORDS[g.id]}</p>}
          </Fold>
        ))}
      </div>

      <TransactionSheet key={tx?.id || 'none'} tx={tx} onClose={closeTx} onChanged={stillOpen} onRenamed={stillOpen}
        onMerged={load}
        onShowShop={(shop, shopname) => {
          setTx(null);
          navigate({ search: toSearch({ ...EMPTY, shop, shopname }), hash: '#activity' });
        }} />
      <StreamSheet stream={stream} onClose={() => { setStream(null); load(); }} onAnswer={answer} onChanged={load} />
    </section>
  );
}

const TITLES = { private: 'Private', names: 'Names', sorting: 'Sorting', notes: 'Splits, notes, tags and work', other: 'Hidden, targets and alerts' };
