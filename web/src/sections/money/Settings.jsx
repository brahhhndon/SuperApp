import { useCallback, useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import { openLink } from './plaidLink.js';
import useSameBank from './SameBank.jsx';
import Reconnected from './Reconnected.jsx';
import CoinbaseKey from './CoinbaseKey.jsx';
import CategoryOptions from './CategoryOptions.jsx';
import RulesList from './RulesList.jsx';
import RenamedShops from './RenamedShops.jsx';
import MergedShops from './MergedShops.jsx';
import CategoryOrder from './CategoryOrder.jsx';
import { isPartner } from '../../shared/viewer.js';
import { OWNERS, accountLine, dateWithYear, isoDay, namesWords, ownerLabel, partnerName, setPartnerName, shortDate, usd, whenLocal } from './lib.js';
import { faceIdMessage, unlockHeaders, useFaceId, useRelock, whereWords } from './faceid.js';
import StopPrivate, { stopPrivate, stoppedWords } from './StopPrivate.jsx';
import Pending, { usePending } from '../../shared/Pending.jsx';
import Fold from '../../shared/Fold.jsx';
import { useFold } from '../../shared/folds.js';
import TagSettings from './TagSettings.jsx';
import Problem from './Problem.jsx';
import YourChanges, { GROUP_IDS, groupFold, groupHeading } from './YourChanges.jsx';
import FindSetting, { goTo } from './FindSetting.jsx';
import TypedSelect from './TypedSelect.jsx';


// An account kind, in words, for a connection's health (N20).
const ROLE_NAMES = { checking: 'checking account', savings: 'savings account', card: 'card', loan: 'loan', investment: 'investment account', other: 'other account' };
/**
 * Money's settings: the things you set once and the one you reach for before
 * a surprise.
 *
 * - Something private coming: about how much, on which card, within how many
 *   days, and its name. The first charge that fits is private the moment it
 *   lands (apps/money/sorting.py), so nothing about it ever shows first.
 * - Safe to spend: the cushion kept back, and payday found or pinned.
 * - Accounts: what each one is for the arithmetic (checking counts toward
 *   Safe to spend), whose it is (the owner, the partner or both: 2026-11-06,
 *   "so that bank accounts and cards can show who they belong to"), hidden.
 *   The partner's and joint accounts' purchases are named by account, not shop, in
 *   Needs you; the partner's own checking and card stay out of Safe to spend.
 *   "Let Claude see joint accounts" (off at first; 2026-11-06: "Add
 *   the switch to allow for joint accounts") lets Ask Money, the monthly
 *   subscription check and Claude's sorting read joint (Both) accounts.
 *   The partner's own are never sent to Claude, whatever it says (db.claude_accounts).
 * - Connections: when each bank last answered, sign in again, disconnect, and
 *   connect another (the first-run Connect page is gone once one bank is in).
 *   Coinbase connects with a view-only key pasted here (CoinbaseKey.jsx), and
 *   a refused key is replaced the same way.
 * - Targets: a number per category, shown as "$420 of $600", never a warning,
 *   and each can roll over what's left (or went over) into the next month.
 *   Only top-level categories: a subcategory counts in its parent's.
 * - Categories: each category's subcategories (Bills › Internet and TV),
 *   renamed or hidden here, and a new one added under any category
 *   (2026-11-06: "optional subcategories would be great"). "Change the
 *   order" puts the categories and each one's subcategories in your order,
 *   by dragging a grip or with Move up and down (CategoryOrder.jsx), and
 *   every list of categories follows it.
 * - Renamed shops: each name you gave a shop, beside the bank's text, with
 *   Edit and Remove (RenamedShops.jsx, roadmap X5).
 * - Merged shops: each shop merged into another, with Unmerge
 *   (MergedShops.jsx, X5).
 * - Private: Face ID (on by default; once set up, turning it off, adding a
 *   device and removing one each take Face ID first), the devices that have
 *   it, and the shops on the private list (named only behind Face ID). It
 *   says plainly that one purchase can be private on its own ("Just this
 *   purchase") while its shop stays ordinary (2026-11-08). Since Nov 9 the
 *   list holds private rules too, and each shop on it, named, has "Stop
 *   keeping it private" (StopPrivate.jsx), Face ID first, with Undo; and the
 *   card says which devices have Face ID, so a device without one knows
 *   before iOS offers only "Scan QR code".
 *
 * At the top (2026-11-08: "easier settings to find anything that has been
 * changed"): "Find a setting" (FindSetting.jsx: words matched here, never
 * sent, and a match opens its fold and scrolls to it), then "Your changes"
 * (YourChanges.jsx: everything changed, grouped and counted, each opening
 * what changes it).
 *
 * Each long list folds to its title, its count and one line, and stays as you
 * left it on this device (Fold.jsx; 2026-11-07). Categories start
 * folded (31 rows set once); the private shops start folded, say only how
 * many, and forget their names when folded again, so the next look takes
 * Face ID again.
 */

const PRIVATE_SHOPS = 'money:settings-private-shops';
// Settings cards closed to the owner's partner (the server refuses them too).
// Safe to spend is hers to set since 2026-11-14: her own cushion and payday, never his.
const PARTNER_HIDDEN = ['heads', 'names', 'merges', 'privacy', 'private-shops', 'changes'];

// Where "Find a setting" can take you: each Settings card, by the words it
// answers to. `folds` are opened outermost first; `heading` comes into view.
const PLACES = [
  { key: 'heads', title: 'Something private coming', heading: 'money-heads',
    words: 'heads up expect private surprise gift charge coming hide before you buy' },
  { key: 'safe', title: 'Safe to spend', heading: 'money-safe-set', words: 'cushion payday paycheck kept back' },
  { key: 'accounts', title: 'Accounts', heading: 'money-accts', folds: ['money:settings-accounts'],
    words: 'account checking savings card loan investment owner whose partner joint both hidden shown claude' },
  { key: 'connections', title: 'Connections', heading: 'money-conns',
    words: 'bank connect sign in again reconnect disconnect coinbase brokerage robinhood plaid synced' },
  { key: 'rules', title: 'Shop rules', heading: 'money-rules', folds: ['money:settings-rules'],
    words: 'rule rules category always sort sorting names containing words bank text auto accept claude guesses 14 days' },
  { key: 'names', title: 'Renamed shops', heading: 'money-names', folds: ['money:settings-names'],
    words: 'rename renamed name shop vendor merchant bank text' },
  { key: 'merges', title: 'Merged shops', heading: 'money-merges', folds: ['money:settings-merges'],
    words: 'merge merged duplicate unmerge shop vendor merchant one' },
  { key: 'categories', title: 'Categories', heading: 'money-subcats', folds: ['money:settings-categories'],
    words: 'category categories subcategory subcategories order reorder hide hidden add new' },
  { key: 'targets', title: 'Targets', heading: 'money-targets', folds: ['money:settings-targets'],
    words: 'target targets budget roll over rollover month limit' },
  { key: 'tags', title: 'Tags', heading: 'money-tags-h', folds: ['money:settings-tags'], words: 'tag tags trip work gift' },
  { key: 'privacy', title: 'Private purchases', heading: 'money-priv',
    words: 'private face id passkey device devices lock unlock windows hello just this purchase' },
  { key: 'private-shops', title: 'Always-private shops', heading: 'money-private-shops', where: 'Private purchases',
    folds: [PRIVATE_SHOPS], words: 'always private shops vendors every purchase from this shop' },
  { key: 'changes', title: 'Your changes', heading: 'money-changes-h', words: 'changed changes edits undo everything' },
];

// "Your changes" groups as places too, by what they hold.
const GROUP_PLACES = {
  private: ['Private', 'private secret hidden surprise shop vendor purchase just this every purchase from this shop face id'],
  names: ['Names', 'renamed shops purchases merged names'],
  sorting: ['Sorting', 'rules sorted by hand category kind what it is recurring not recurring cancelled count as one bill'],
  notes: ['Splits, notes, tags and work', 'split splits note notes tag tags tagged work expense expenses'],
  other: ['Hidden, targets and alerts', 'hidden accounts categories targets dismissed alerts'],
};
// Where a row in "Your changes" takes you to edit it.
const JUMPS = { names: 'names', merges: 'merges', rules: 'rules', accounts: 'accounts', categories: 'categories',
  targets: 'targets' };

/** Every place "Find a setting" knows: the cards, the groups, and what is in them. */
function placesFrom(changes, partner = false) {
  // What she may not open is not offered by "Find a setting" either.
  const out = PLACES.filter((p) => !partner || !PARTNER_HIDDEN.includes(p.key));
  if (partner) return out;
  for (const id of GROUP_IDS) {
    const group = changes?.groups?.find((g) => g.id === id);
    const [title, words] = GROUP_PLACES[id];
    const where = 'Your changes';
    out.push({ key: `group-${id}`, title, where, words, folds: [groupFold(id)], heading: groupHeading(id) });
    // Each change by its own name (as locked: a private shop is never in it).
    for (const part of group?.parts || []) {
      for (const [i, item] of (part.items || []).entries()) {
        if (!item.title) continue;
        out.push({ key: `${id}-${part.id}-${item.id ?? item.key ?? i}`, title: item.title,
          where: `${where} › ${title} › ${part.title}`, words: item.sub || '', folds: [groupFold(id)],
          heading: groupHeading(id) });
      }
    }
  }
  return out;
}

/** "1 shop", "2 shops". */
const howMany = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/* An account's kind in a folded card's line: "2 checking, 3 cards". */
const KIND_WORDS = {
  checking: ['checking', 'checking'], savings: ['savings', 'savings'], card: ['card'], investment: ['investment'],
  loan: ['loan'], other: ['other', 'other'],
};

const ROLES = [
  ['checking', 'Checking'], ['savings', 'Savings'], ['card', 'Card'], ['investment', 'Investments'],
  ['loan', 'Loan'], ['other', 'Other'],
];

// A server timestamp (UTC) as the day it was here.
const localDay = (ts) => (ts ? shortDate(isoDay(new Date(ts))) : '');

export default function Settings({ onChanged }) {
  const [data, setData] = useState(null);
  // A wait shows after 200ms and stays 400ms once shown (Pending.jsx).
  const pendingNow = usePending(!data);
  const [error, setError] = useState('');
  const [said, setSaid] = useState('');
  const [heads, setHeads] = useState({ amount: '', account_id: '', days: '7', label: '', show_after: '' });
  // A category target that isn't an amount, said under its own field: { id, text }.
  const [targetError, setTargetError] = useState({ id: null, text: '' });
  // The cushion's field refuses what isn't an amount, in place (review Nov 20, L4).
  const [cushionError, setCushionError] = useState('');
  const [shopNames, setShopNames] = useState(null);
  const relock = useCallback(() => setShopNames(null), []);
  useRelock(Boolean(shopNames), relock);
  // Adding a subcategory: { parent, name } while the form is open.
  const [adding, setAdding] = useState(null);
  // Categories in order mode: the drag lists in place of the names.
  const [ordering, setOrdering] = useState(false);
  const faceOn = data?.settings?.face_id === 'on';
  const devices = data?.faceId?.devices || [];
  // Options fetched ahead of the taps that need Face ID (faceid.js).
  const guard = useFaceId(faceOn);
  // Adding a device takes Face ID first, then a second tap: its own options
  // are fetched only once a check has been made here, so opening Settings
  // asks POST /face-id/begin once, not once per button (Nov 9).
  const [checked, setChecked] = useState(false);
  const adder = useFaceId(devices.length > 0 && checked, { add: true });
  // Stopping a shop's privacy: the key of the one open, the one waiting, and what was said.
  const [stopping, setStopping] = useState('');
  const [stopBusy, setStopBusy] = useState('');
  const [shopSaid, setShopSaid] = useState(null);     // { text, undo }
  // Names shown behind Face ID are forgotten when the list is folded (set
  // while drawing, React's way to reset state when an input changes).
  const [shopsOpen] = useFold(PRIVATE_SHOPS, false);
  if (!shopsOpen && shopNames) setShopNames(null);
  // What "Your changes" holds, for "Find a setting".
  const [changes, setChanges] = useState(null);

  const load = useCallback(async () => {
    try {
      // Heads-ups, private shops and Face ID are his: the server refuses all three to his partner, and
      // one refusal inside Promise.all would blank the whole screen, her connections included.
      const hers = isPartner();
      const [settings, overview, status, cats, headsUp, shops, faceId, rules] = await Promise.all([
        money.get('/settings'), money.get('/overview'), money.get('/status'), money.get('/categories'),
        hers ? { items: [] } : money.get('/heads-up'),
        hers ? { count: 0, locked: false, items: [] } : money.get('/private-shops'),
        hers ? { devices: [] } : money.get('/face-id', { keep: false }),
        money.get('/rules').catch(() => ({ items: [] })),
      ]);
      setData({ settings, accounts: overview.accounts, logins: status.logins, ending: status.ending || [], ready: Boolean(status.plaid?.ready && status.vault?.ready), vault: Boolean(status.vault?.ready), categories: cats.items, headsUp: headsUp.items, shops, faceId, rules: rules?.items || [], nameRules: rules?.names || [] });
      setError('');
    } catch (err) {
      setError(err.message || 'Could not read the settings.');
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const act = async (fn, words, describe = (err) => err.message || 'Could not save that.') => {
    setError('');
    setSaid('');
    try {
      const done = await fn();
      setSaid(typeof words === 'function' ? words(done) : words);
      await load();
      onChanged?.();
      return true;
    } catch (err) {
      setError(describe(err));
      return false;
    }
  };

  // Another bank, card or Robinhood: the same window as the first-run page.
  // Busy from the tap, since Plaid's window takes a moment to load and a
  // second tap would open a second one. Closing it says nothing; a failure
  // always says something.
  const [connecting, setConnecting] = useState('');
  const [sameBank, chooseBank] = useSameBank();
  // The Coinbase form: 'new', or the id of a connection whose key to replace.
  const [coinbaseFor, setCoinbaseFor] = useState(null);
  const coinbaseDone = async () => {
    setCoinbaseFor(null);
    setError('');
    setSaid('Coinbase connected. Its balance and history arrive in a minute.');
    await load();
    onChanged?.();
  };
  const connect = async (kind) => {
    setConnecting(kind);
    setError('');
    setSaid('');
    try {
      const done = await openLink({ kind, onChoose: chooseBank });
      if (done) {
        setSaid(typeof done === 'string' ? done : 'Connected. The first two years of history take a few minutes to arrive.');
        await load();
        onChanged?.();
      }
    } catch (err) {
      setError(err?.message || 'Could not connect. Try again.');
    } finally {
      setConnecting('');
    }
  };

  // Each is one tap, and each tap's first step is Face ID (Safari's rule).
  const withFaceId = (fn, words) => act(fn, words, faceIdMessage);
  const guardCheck = async () => {
    const headers = await guard.check();
    setChecked(true);
    return headers;
  };
  const switchFaceId = (on) => withFaceId(async () => {
    const headers = !on && devices.length ? await guardCheck() : undefined;
    await money.patch('/settings', { face_id: on ? 'on' : 'off' }, { headers });
    if (!on) setShopNames(null);
  }, on ? 'Face ID on' : 'Face ID off');
  const setUpFaceId = () => withFaceId(() => guard.check(), 'Face ID is set up');
  const removeDevice = (d) => withFaceId(async () => {
    const headers = await guardCheck();
    await money.del(`/face-id/devices/${encodeURIComponent(d.id)}`, { headers });
  }, `${d.name} no longer has Face ID for Money`);
  const addDevice = () => {
    if (unlockHeaders() && adder.ready) return withFaceId(() => adder.check(), 'This device has Face ID for Money');
    // Unlocked elsewhere (a purchase's sheet): fetch the options, then the next tap adds it.
    if (unlockHeaders()) {
      setChecked(true);
      setSaid('Ready. Tap “Add this device” again to add it.');
      return undefined;
    }
    // Two passkey calls can't share one tap: check first, then ask again.
    return withFaceId(() => guardCheck(), 'Face ID checked. Tap “Add this device” again to add it.');
  };
  const showShops = () => withFaceId(async () => {
    const headers = await guardCheck();
    setShopNames((await money.get('/private-shops', { keep: false, headers })).items);
  }, '');
  // "Stop keeping it private": Face ID first (it shows the shop), then Undo.
  const stopShop = async (p, ordinary) => {
    if (stopBusy) return;
    setError('');
    setShopSaid(null);
    setStopBusy(p.merchant_key);
    try {
      const headers = await guardCheck();
      const r = await stopPrivate(p.merchant_key, ordinary, headers);
      setStopping('');
      setShopNames((list) => list && list.filter((x) => x.merchant_key !== p.merchant_key));
      setShopSaid({ text: stoppedWords(p.shop, r), undo: async () => {
        await money.post('/transactions/batch/undo', { undo: r.undo });
        // Kept private again: its name goes back behind Face ID.
        setShopNames(null);
        setShopSaid({ text: `Kept private again: shows as “${p.label || 'A private purchase'}”`, undo: null });
        await load();
        onChanged?.();
      } });
      await load();
      onChanged?.();
    } catch (err) {
      setError(faceIdMessage(err));
    } finally {
      setStopBusy('');
    }
  };
  const undoShop = async () => {
    const back = shopSaid?.undo;
    if (!back) return;
    setError('');
    try {
      await back();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    }
  };

  if (error && !data) return <Problem error={error} onRetry={load} />;
  if (!data || pendingNow) return pendingNow ? <Pending label="Reading settings" /> : null;

  const cards = data.accounts.filter((a) => a.role === 'card' || a.role === 'checking');
  const waiting = data.headsUp.filter((h) => !h.transaction_id);
  const spendCats = data.categories.filter((c) => c.kind === 'spend' && !c.hidden && !c.parent);
  // Spending's categories and Bills, each with every subcategory, hidden ones too.
  const parents = data.categories.filter((c) => !c.parent && !c.hidden && ['spend', 'bills'].includes(c.kind));
  const typesOf = (id) => data.categories.filter((c) => c.parent === id);
  // What each folded card says.
  const shopRules = data.rules.filter((r) => r.category);
  const ruleCount = shopRules.length + data.nameRules.length;
  const rulesWords = [
    shopRules.length ? howMany(shopRules.length, 'shop') : '',
    data.nameRules.length ? `${data.nameRules.length} on bank names` : '',
  ].filter(Boolean).join(', ');
  const subs = parents.flatMap((p) => typesOf(p.id));
  const subsHidden = subs.filter((t) => t.hidden).length;
  const targeted = spendCats.filter((c) => c.target != null);
  const kinds = ROLES.map(([id]) => [id, data.accounts.filter((a) => a.role === id).length])
    .filter(([, n]) => n > 0).map(([id, n]) => howMany(n, ...KIND_WORDS[id]));
  const hiddenAccounts = data.accounts.filter((a) => a.hidden).length;
  // Named: behind Face ID, or with Face ID off (the server names them then).
  const named = shopNames || (data.shops.locked ? null : data.shops.items);
  const where = whereWords(guard.ready);
  const shopsWords = data.shops.count
    ? `${data.shops.count} ${data.shops.count === 1 ? 'shop is' : 'shops are'} always private${data.shops.locked && !shopNames ? ', named behind Face ID' : ''}.`
    : 'No shops are always private yet. Make a purchase private and tick “Every purchase there” to add its shop.';

  // His partner has no owner switch, private lists or his connections here (the server refuses them too);
  // her cushion and payday are her own.
  const partner = isPartner();

  return (
    <div className="money-stack">
      <FindSetting places={placesFrom(changes, partner)} />
      {said && <p className="money-said" role="status">{said}</p>}
      {error && <p className="money-error" role="alert">{error}</p>}

      {!partner && (
        <YourChanges faceOn={faceOn} onLoaded={setChanges} onChanged={() => { load(); onChanged?.(); }}
          onJump={(to) => { const place = PLACES.find((p) => p.key === JUMPS[to]); if (place) goTo(place); }} />
      )}

      {!partner && (
        <section className="money-card" aria-labelledby="money-heads">
          <h2 className="money-h2" id="money-heads">Something private coming?</h2>
          <p className="money-dim">Say so before you buy. The charge is private the moment it lands, so nothing about it shows first.</p>
          <form className="money-form" onSubmit={async (e) => {
            e.preventDefault();
            // Cleared only once it is saved: a refused heads-up keeps what was typed (review Nov 15).
            const saved = await act(() => money.post('/heads-up', {
              amount: Number(heads.amount), days: Number(heads.days), label: heads.label,
              account_id: heads.account_id || null, show_after: heads.show_after || null,
            }), 'Watching for it');
            if (saved) setHeads({ amount: '', account_id: '', days: '7', label: '', show_after: '' });
          }}>
            <label className="money-field"><span className="money-label">About</span>
              <input className="money-input" inputMode="decimal" required placeholder="300" value={heads.amount}
                onChange={(e) => setHeads({ ...heads, amount: e.target.value.replace(/[^\d.]/g, '') })} />
            </label>
            <label className="money-field"><span className="money-label">On</span>
              <select className="money-select" value={heads.account_id} onChange={(e) => setHeads({ ...heads, account_id: e.target.value })}>
                <option value="">Any card</option>
                {cards.map((a) => <option key={a.id} value={a.id}>{accountLine(a.name, a.mask, a.owner)}</option>)}
              </select>
            </label>
            <label className="money-field"><span className="money-label">Within</span>
              <select className="money-select" value={heads.days} onChange={(e) => setHeads({ ...heads, days: e.target.value })}>
                {['3', '7', '14', '30'].map((d) => <option key={d} value={d}>{d} days</option>)}
              </select>
            </label>
            <label className="money-field"><span className="money-label">Shows as</span>
              <input className="money-input" maxLength={80} placeholder="Christmas present" value={heads.label}
                onChange={(e) => setHeads({ ...heads, label: e.target.value })} />
            </label>
            <label className="money-field"><span className="money-label">Show it again after (optional)</span>
              <input className="money-input" type="date" value={heads.show_after}
                onChange={(e) => setHeads({ ...heads, show_after: e.target.value })} />
            </label>
            {{
              both: <p className="money-warn-text">That is a joint account: its own app shows the charge to both of you, where Money can’t hide it.</p>,
              partner: <p className="money-warn-text">That is {partnerName()}’s account: its own app shows her the charge, where Money can’t hide it.</p>,
            }[cards.find((a) => a.id === heads.account_id)?.owner] || null}
            <button type="submit" className="btn btn-primary">Expect it</button>
          </form>
          {waiting.length > 0 && (
            <ul className="money-rows">
              {waiting.map((h) => (
                <li className="money-row" key={h.id}>
                  <span className="money-row-main">
                    <span className="money-row-name">{h.label || 'Something private'}, about {usd(h.amount, { whole: true })}</span>
                    <span className="money-row-sub">{h.account_name || 'Any card'} · until {shortDate(h.closes)}</span>
                  </span>
                  <button type="button" className="btn" onClick={() => act(() => money.del(`/heads-up/${h.id}`), 'No longer expected')}>Cancel</button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Each person's own (2026-11-14): for her, her own cushion and payday (the server keeps them apart from his). */}
      {(
        <section className="money-card" aria-labelledby="money-safe-set">
          <h2 className="money-h2" id="money-safe-set">Safe to spend</h2>
          {partner && (
            <p className="money-dim">Worked out from the checking on the banks you connected, your paychecks and the cards
              they pay. Only you change these.</p>
          )}
          <label className="money-field"><span className="money-label">Cushion kept back</span>
            <input className="money-input" inputMode="decimal" defaultValue={data.settings.cushion}
              aria-invalid={cushionError ? true : undefined} aria-describedby={cushionError ? 'money-cushion-error' : undefined}
              onBlur={(e) => {
                // "$1,000" is an amount, as the targets read it; an emptied field is refused, not sent as a
                // $0 cushion (it said "Cushion saved" and Safe to spend kept nothing back: review Nov 20, L4).
                const value = e.target.value.replace(/[$,\s]/g, '');
                if (value === String(data.settings.cushion)) { setCushionError(''); return; }
                const cushion = value ? Number(value) : NaN;
                if (!(Number.isFinite(cushion) && cushion >= 0)) {
                  setCushionError('The cushion is a dollar amount, like 500, or 0 to keep nothing back.');
                  return;
                }
                setCushionError('');
                act(() => money.patch('/settings', { cushion: value }), 'Cushion saved');
              }} />
          </label>
          {cushionError && <p className="money-error" id="money-cushion-error" role="alert">{cushionError}</p>}
          <label className="money-field"><span className="money-label">Next payday</span>
            <input className="money-input" type="date" defaultValue={data.settings.payday === 'auto' ? '' : data.settings.payday}
              onBlur={(e) => {
                // Only a change is sent, as the cushion does (review Nov 15: every blur saved and re-read).
                const payday = e.target.value || 'auto';
                if (payday === (data.settings.payday || 'auto')) return;
                act(() => money.patch('/settings', { payday }), e.target.value ? 'Payday pinned' : 'Payday found from your deposits');
              }} />
            <span className="money-dim">Leave empty to find it from your paychecks.</span>
          </label>
        </section>
      )}

      <Fold id="money:settings-accounts" title="Accounts" count={data.accounts.length || null}
        summary={[kinds.join(', '), hiddenAccounts ? `${hiddenAccounts} hidden` : ''].filter(Boolean).join(' · ')}
        className="money-card" titleClassName="money-h2" headingId="money-accts" region>
        <ul className="money-rows">
          {data.accounts.map((a) => (
            <li className="money-row money-row-wrap" key={a.id}>
              <span className="money-row-main">
                <span className="money-row-name">{a.name}{a.mask ? ` ••${a.mask}` : ''}</span>
                <span className="money-row-sub">{a.institution_name}{ownerLabel(a.owner) ? ` · ${ownerLabel(a.owner)}` : ''}</span>
                {/* One account two people linked counts once (relink.py): his to say. */}
                {a.counted_once && <span className="money-row-sub">Linked twice, counted once</span>}
                {a.may_be && <span className="money-row-sub money-warn-text">May be {a.may_be.name} at {a.may_be.institution_name}, linked by both of you: everything on it counts twice.</span>}
                {!partner && (a.may_be || a.counted_once) && (
                  <span className="money-actions">
                    {a.may_be && (
                      <button type="button" className="btn" onClick={() => act(() => money.patch(`/accounts/${encodeURIComponent(a.id)}`, { same_account: true }), `${a.name}: counted once`)}>Count it once</button>
                    )}
                    <button type="button" className="btn" onClick={() => act(() => money.patch(`/accounts/${encodeURIComponent(a.id)}`, { same_account: false }), `${a.name}: a separate account`)}>It is a separate account</button>
                  </span>
                )}
              </span>
              <span className="money-actions">
                {!partner && (
                  <span className="money-owner" role="group" aria-label={`Whose ${a.name} is`}>
                    {OWNERS.map((o) => (
                      <button key={o.id} type="button" className="btn" aria-pressed={(a.owner || 'me') === o.id}
                        onClick={() => {
                          if ((a.owner || 'me') !== o.id) {
                            act(() => money.patch(`/accounts/${encodeURIComponent(a.id)}`, { owner: o.id }),
                              `${a.name}: ${o.label}`);
                          }
                        }}>{o.choice}</button>
                    ))}
                  </span>
                )}
                {/* What an account is and whether it shows are his: his partner takes only Paid from, on a card. */}
                {!partner && (
                  <>
                    <TypedSelect id={`money-role-${a.id}`} label={`What ${a.name} is`} className="money-select money-select-small" value={a.role}
                      saveAs={(role) => `Save as ${ROLES.find(([id]) => id === role)?.[1]}`}
                      onSave={(role) => act(() => money.patch(`/accounts/${encodeURIComponent(a.id)}`, { role }), `${a.name}: saved`)}>
                      {ROLES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                    </TypedSelect>
                    <label className="money-switch">
                      <input type="checkbox" role="switch" checked={!a.hidden} disabled={a.counted_once}
                        onChange={(e) => act(() => money.patch(`/accounts/${encodeURIComponent(a.id)}`, { hidden: !e.target.checked }), `${a.name}: saved`)} />
                      <span>Shown</span>
                    </label>
                  </>
                )}
              </span>
            </li>
          ))}
        </ul>
        {!partner && (
          <p className="money-dim">
            Checking counts toward Safe to spend, unless it is {partnerName()}’s alone. For {partnerName()}’s and joint
            (Both) accounts, Needs you names the account, not the shop.
          </p>
        )}
        {!partner && (
          <>
          <label className="money-field"><span className="money-label">Partner’s name</span>
            <input className="money-input" maxLength={30} autoComplete="off" defaultValue={data.settings.partner_name}
              onBlur={(e) => {
                const name = e.target.value.trim();
                if (name && name !== data.settings.partner_name) {
                  act(async () => setPartnerName((await money.patch('/settings', { partner_name: name }))?.partner_name),
                    `Written as ${name}`);
                }
              }} />
            <span className="money-dim">How Money writes the partner’s accounts and what you share with her.</span>
          </label>
          <label className="money-switch">
            <input type="checkbox" role="switch" checked={data.settings.claude_joint === 'on'}
              onChange={(e) => act(() => money.patch('/settings', { claude_joint: e.target.checked ? 'on' : 'off' }),
                e.target.checked ? 'Claude can see joint accounts' : 'Joint accounts are kept from Claude')} />
            <span>Let Claude see joint accounts</span>
          </label>
          <p className="money-dim">
            Ask Money, the monthly subscription check and Claude’s sorting then include joint (Both) purchases.
            {partnerName()}’s own accounts are never sent to Claude.
          </p>
          </>
        )}
      </Fold>

      <section className="money-card" aria-labelledby="money-conns">
        <h2 className="money-h2" id="money-conns">Connections</h2>
        <ul className="money-rows">
          {/* His partner sees only the connections she made (the server refuses the rest to her too). */}
          {data.logins.filter((l) => !partner || l.owner === 'partner').map((l) => (
            <li className="money-row money-row-wrap" key={l.id}>
              <span className="money-row-main">
                <span className="money-row-name">{l.institution_name || 'A bank'}</span>
                <span className="money-row-sub">
                  {l.status === 'ok' ? `Last read ${l.read_at || l.synced_at ? whenLocal(l.read_at || l.synced_at) : 'not yet'}` : l.status_detail || 'Needs attention'}
                  {l.consent_expires ? ` · sign in again by ${dateWithYear(l.consent_expires)}` : ''}
                </span>
                {/* What it actually brings in (roadmap N20). */}
                {l.health && (
                  <>
                    <span className="money-row-sub">
                      {l.health.count
                        ? Object.entries(l.health.accounts).map(([role, n]) => `${n} ${ROLE_NAMES[role] || role}${n === 1 ? '' : 's'}`).join(', ')
                        : 'No accounts'}
                      {' · shares '}{l.health.shares.join(' and ')}
                      {l.health.runs?.daily?.at ? ` · daily ${whenLocal(l.health.runs.daily.at)}` : ''}
                    </span>
                    {l.health.skipped.map((k) => (
                      <span className="money-row-sub" key={k.part}>Skipped {k.part}: {k.why}</span>
                    ))}
                    {l.health.warning && <span className="money-row-sub money-warn-text" role="note">{l.health.warning}</span>}
                  </>
                )}
              </span>
              <span className="money-actions">
                {/* A refused key needs a new one; an outage ('error') needs only time. */}
                {l.status === 'reconnect' && l.source === 'coinbase' && (
                  <button type="button" className="btn" disabled={coinbaseFor != null} onClick={() => setCoinbaseFor(l.id)}>
                    Paste a new key
                  </button>
                )}
                {/* One that no longer exists at Plaid can't be signed in to: its words say what to do. */}
                {l.status !== 'ok' && !l.gone && l.source !== 'coinbase' && (
                  <button type="button" className="btn" onClick={() => act(async () => {
                    const signed = await openLink({ loginId: l.id, onDone: () => money.post(`/logins/${l.id}/reconnected`, {}) });
                    // Closing Plaid's window changed nothing, so nothing is said (as Choose accounts).
                    if (!signed) throw new Error('');
                  }, 'Signed in again', (err) => err.message)}>
                    Sign in again
                  </button>
                )}
                {/* Plaid's account selection on the same login (#24): tick a
                    brokerage account a bank login never shared, or untick one. */}
                {l.source !== 'coinbase' && !l.gone && (
                  <button type="button" className="btn" onClick={() => act(async () => {
                    const picked = await openLink({
                      loginId: l.id,
                      chooseAccounts: true,
                      onDone: () => money.post(`/logins/${l.id}/reconnected`, { choose_accounts: true }),
                    });
                    // Closing Plaid's window changed nothing, so nothing is said.
                    if (!picked) throw new Error('');
                  }, 'Accounts updated', (err) => err.message)}>
                    Choose accounts
                  </button>
                )}
                <button type="button" className="btn" onClick={() => {
                  const also = l.source === 'coinbase' ? ' Delete the key in Coinbase’s portal too.' : '';
                  if (globalThis.confirm?.(`Disconnect ${l.institution_name || 'this bank'}? Its history stays; nothing new arrives.${l.source === 'coinbase' ? '' : ' Connect it again later and it carries on.'}${also}`)) {
                    act(() => money.del(`/logins/${l.id}`), (done) => done?.message || 'Disconnected');
                  }
                }}>Disconnect</button>
              </span>
              {!partner && l.health?.unsure > 0 && <Reconnected login={l} onChanged={() => { load(); onChanged?.(); }} />}
            </li>
          ))}
          {/* Disconnected here, and still open (and billed) at Plaid. */}
          {data.ending.map((e) => (
            <li className="money-row money-row-wrap" key={`ending-${e.id}`}>
              <span className="money-row-main">
                <span className="money-row-name">{e.name}</span>
                <span className="money-row-sub money-warn-text">
                  {e.unreadable
                    ? 'An old connection Money can no longer end: its key does not open. Plaid goes on billing it until you end it at my.plaid.com.'
                    : 'Disconnected here. Plaid has not been told yet; Money tries again with every sync.'}
                </span>
              </span>
              {!partner && e.unreadable && (
                <span className="money-actions">
                  <button type="button" className="btn" onClick={() => act(() => money.post(`/ending/${e.id}/done`, {}), 'Noted')}>I ended it</button>
                </span>
              )}
            </li>
          ))}
        </ul>
        {sameBank}
        <div className="money-actions">
          <button type="button" className="btn" disabled={!data.ready || !!connecting} onClick={() => connect('bank')}>
            {connecting === 'bank' ? 'Opening…' : 'Connect a bank or card'}
          </button>
          <button type="button" className="btn" disabled={!data.ready || !!connecting} onClick={() => connect('investments')}>
            {connecting === 'investments' ? 'Opening…' : 'Connect a brokerage'}
          </button>
          {!partner && coinbaseFor == null && !data.logins.some((l) => l.source === 'coinbase') && (
            <button type="button" className="btn" disabled={!data.vault} onClick={() => setCoinbaseFor('new')}>
              Connect Coinbase
            </button>
          )}
        </div>
        {coinbaseFor != null && (
          <CoinbaseKey replacing={coinbaseFor !== 'new'} onConnected={coinbaseDone} onCancel={() => setCoinbaseFor(null)} />
        )}
        {!data.vault && <p className="money-dim">MONEY_TOKEN_KEY isn't set on the server, so nothing can be connected.</p>}
        {data.vault && !data.ready && <p className="money-dim">Plaid's keys aren't set on the server, so banks and Robinhood can't connect. Coinbase can.</p>}
      </section>

      {/* Shop rules (2026-11-06: "classify any merchant to a specific
          category for future purchases"): made from any purchase ("Always use
          Groceries for Whole Foods"); changed or removed here. A private shop's
          rule shows its label, never the shop. Under them, rules on the bank's
          words ("Names containing “AMZN”"); words that match a private
          purchase come back without them. */}
      <Fold id="money:settings-rules" title="Shop rules" count={ruleCount || null} summary={rulesWords || 'None yet'}
        className="money-card" titleClassName="money-h2" headingId="money-rules" region>
        <p className="money-dim">
          Every purchase from a shop with a rule goes to its category as it arrives. Make one from any purchase:
          “Always use Groceries for Whole Foods”. Conditions narrow a rule to an amount or an account, or flag what
          it sorts so it still lands in Need you.
        </p>
        {/* Each with its conditions, changed through a preview (roadmap X8). */}
        <RulesList rules={data.rules} nameRules={data.nameRules} categories={data.categories}
          accounts={data.accounts} onChanged={() => { load(); onChanged?.(); }} />
        {!partner && (
          <>
          <label className="money-switch">
            <input type="checkbox" role="switch" checked={data.settings.auto_accept !== 'off'}
              onChange={(e) => act(() => money.patch('/settings', { auto_accept: e.target.checked ? 'on' : 'off' }),
                e.target.checked ? 'Claude’s guesses are accepted after 14 days' : 'Claude’s guesses wait for you')} />
            <span>Accept Claude’s sorting after 14 days</span>
          </label>
          <p className="money-dim">
            Each night, Claude’s guesses you haven’t touched in 14 days are accepted as they are; Activity says how many, with Undo.
          </p>
          </>
        )}
      </Fold>

      {/* Names you gave shops (roadmap X5), each beside the bank's text. */}
      {!partner && (
        <RenamedShops onChanged={onChanged} />
      )}
      {/* Shops merged into one (X5), each with Unmerge. */}
      {!partner && (
        <MergedShops onChanged={onChanged} />
      )}

      <Fold id="money:settings-categories" title="Categories" count={parents.length || null} defaultOpen={false}
        summary={`${howMany(subs.length, 'subcategory', 'subcategories')}${subsHidden ? `, ${subsHidden} hidden` : ''}`}
        className="money-card" titleClassName="money-h2" headingId="money-subcats" region>
        <div className="money-card-head">
          <p className="money-dim">
            A subcategory splits a category, like Bills into rent and internet. It counts in its category everywhere,
            and the category’s target covers it. Hidden ones aren’t offered for new purchases.
          </p>
          <button type="button" className="btn money-quiet"
            onClick={() => setOrdering((on) => !on)}>{ordering ? 'Done' : 'Change the order'}</button>
        </div>
        {ordering && <CategoryOrder categories={data.categories} parents={parents} onChanged={() => { load(); onChanged?.(); }} />}
        {!ordering && (<>
        <ul className="money-subcats">
          {parents.map((p) => (
            <li key={p.id}>
              <div className="money-subcat-head">
                <h3 className="money-h3">{p.name}</h3>
                {adding?.parent !== p.id && (
                  <button type="button" className="btn money-quiet" aria-label={`Add a subcategory to ${p.name}`}
                    onClick={() => setAdding({ parent: p.id, name: '' })}>Add a subcategory</button>
                )}
              </div>
              {typesOf(p.id).length > 0 && (
                <ul className="money-rows" aria-label={`${p.name}’s subcategories`}>
                  {typesOf(p.id).map((t) => (
                    <li className="money-row money-row-wrap" key={t.id}>
                      <label className="money-sr" htmlFor={`money-subcat-${t.id}`}>Name of {p.name} › {t.name}</label>
                      <input id={`money-subcat-${t.id}`} key={t.name} className="money-input money-subcat-name" maxLength={40}
                        defaultValue={t.name} onBlur={(e) => {
                          const name = e.target.value.trim();
                          if (!name || name === t.name) { e.target.value = t.name; return; }
                          act(() => money.patch(`/categories/${t.id}`, { name }), `${t.name} is now ${name}`);
                        }} />
                      <label className="money-switch">
                        <input type="checkbox" role="switch" checked={!t.hidden}
                          onChange={(e) => act(() => money.patch(`/categories/${t.id}`, { hidden: !e.target.checked }),
                            `${p.name} › ${t.name}: ${e.target.checked ? 'shown' : 'hidden'}`)} />
                        <span>Shown</span>
                      </label>
                    </li>
                  ))}
                </ul>
              )}
              {adding?.parent === p.id && (
                <form className="money-subcat-add" onSubmit={(e) => {
                  e.preventDefault();
                  const name = adding.name.trim();
                  if (!name) return;
                  act(() => money.post('/categories', { name, parent: p.id }), `Added ${p.name} › ${name}`);
                  setAdding(null);
                }}>
                  <label className="money-field">
                    <span className="money-label">New subcategory of {p.name}</span>
                    <input className="money-input" maxLength={40} autoComplete="off" placeholder="Car insurance"
                      value={adding.name} onChange={(e) => setAdding({ parent: p.id, name: e.target.value })} />
                  </label>
                  <span className="money-actions">
                    <button type="submit" className="btn btn-primary" disabled={!adding.name.trim()}>Add</button>
                    <button type="button" className="btn" onClick={() => setAdding(null)}>Cancel</button>
                  </span>
                </form>
              )}
            </li>
          ))}
        </ul>
        {/* A new category of its own (roadmap N23): the server took only
            subcategories before. */}
        {adding?.parent === '' ? (
          <form className="money-subcat-add" onSubmit={(e) => {
            e.preventDefault();
            const name = adding.name.trim();
            if (!name) return;
            act(() => money.post('/categories', { name }), `Added ${name}`);
            setAdding(null);
          }}>
            <label className="money-field">
              <span className="money-label">New category</span>
              <input className="money-input" maxLength={40} autoComplete="off" placeholder="Pets"
                value={adding.name} onChange={(e) => setAdding({ parent: '', name: e.target.value })} />
            </label>
            <span className="money-actions">
              <button type="submit" className="btn btn-primary" disabled={!adding.name.trim()}>Add</button>
              <button type="button" className="btn" onClick={() => setAdding(null)}>Cancel</button>
            </span>
          </form>
        ) : (
          <button type="button" className="btn money-quiet" onClick={() => setAdding({ parent: '', name: '' })}>Add a category</button>
        )}
        </>)}
      </Fold>

      <Fold id="money:settings-targets" title="Targets" count={targeted.length || null}
        summary={targeted.length ? namesWords(targeted.map((c) => `${c.name} ${usd(c.target, { whole: true })}`)) : 'None set'}
        className="money-card" titleClassName="money-h2" headingId="money-targets" region>
        <p className="money-dim">
          A number a month for the categories you care about. Spending shows it as “$420 of $600”, never as a warning.
          Roll over carries what’s left, or what went over, into the next month, from this month on.
        </p>
        <p className="money-dim">
          A target is a budget for both people: it counts everything spent in its category, whoever paid.
        </p>
        <ul className="money-rows">
          {spendCats.map((c) => (
            <li className="money-row money-row-wrap" key={c.id}>
              <label className="money-row-main" htmlFor={`money-target-${c.id}`}><span className="money-row-name">{c.name}</span></label>
              <span className="money-actions">
                {c.target != null && (
                  <label className="money-switch money-switch-small">
                    <input type="checkbox" role="switch" checked={Boolean(c.rollover)}
                      onChange={(e) => act(() => money.patch(`/categories/${c.id}`, { rollover: e.target.checked }),
                        `${c.name}: ${e.target.checked ? 'rolls over from this month' : 'no longer rolls over'}`)} />
                    <span>Roll over</span>
                  </label>
                )}
                <input id={`money-target-${c.id}`} className="money-input money-input-small" inputMode="decimal" placeholder="None"
                  defaultValue={c.target ?? ''} aria-invalid={targetError.id === c.id || undefined}
                  aria-describedby={targetError.id === c.id ? `money-target-error-${c.id}` : undefined}
                  onBlur={(e) => {
                    // "$600" and "1,200" are amounts, as every other amount field reads them; anything
                    // else is refused here, not sent as null and cleared (review Nov 15).
                    const value = e.target.value.replace(/[$,\s]/g, '');
                    if (value === String(c.target ?? '')) { setTargetError({ id: null, text: '' }); return; }
                    const target = value ? Number(value) : null;
                    if (target !== null && !(Number.isFinite(target) && target >= 0)) {
                      setTargetError({ id: c.id, text: 'A target is a dollar amount, like 600, or empty for none.' });
                      return;
                    }
                    setTargetError({ id: null, text: '' });
                    act(() => money.patch(`/categories/${c.id}`, { target }), `${c.name}: target saved`);
                  }} />
              </span>
              {targetError.id === c.id && (
                <p className="money-error" id={`money-target-error-${c.id}`} role="alert">{targetError.text}</p>
              )}
            </li>
          ))}
        </ul>
      </Fold>

      <TagSettings />

      {!partner && (
        <section className="money-card" aria-labelledby="money-priv">
          <h2 className="money-h2" id="money-priv">Private purchases</h2>
          {/* 2026-11-08: "Can I mark a single purchase private from a
              non-private vendor?" Yes, and this says so plainly. */}
          <ul className="money-rows money-private-ways" aria-label="Two ways to keep a purchase private">
            <li className="money-row">
              <span className="money-row-main">
                <span className="money-row-name">Just this purchase</span>
                <span className="money-row-sub">
                  Open the purchase and tap Make it private. Only that purchase hides its shop; the shop’s other purchases
                  stay ordinary.
                </span>
              </span>
            </li>
            <li className="money-row">
              <span className="money-row-main">
                <span className="money-row-name">Every purchase from this shop</span>
                <span className="money-row-sub">
                  Tick “Every purchase there” as you make one private. Its purchases now and later are private, listed
                  below as always-private shops.
                </span>
              </span>
            </li>
          </ul>
          <label className="money-switch">
            <input type="checkbox" role="switch" checked={faceOn} onChange={(e) => switchFaceId(e.target.checked)} />
            <span>Face ID to show a private purchase’s shop</span>
          </label>
          {faceOn && !devices.length && (
            <div className="money-actions">
              <p className="money-dim">Not set up yet: the first “Show the shop” sets it up, or do it now.</p>
              <button type="button" className="btn" onClick={setUpFaceId}>Set up Face ID</button>
            </div>
          )}
          {devices.length > 0 && (
            <>
              <ul className="money-rows" aria-label="Devices with Face ID for Money">
                {devices.map((d) => (
                  <li className="money-row money-row-wrap" key={d.id}>
                    <span className="money-row-main">
                      <span className="money-row-name">{d.name}</span>
                      <span className="money-row-sub">
                        Since {localDay(d.created_at)}{d.used_at ? ` · last used ${localDay(d.used_at)}` : ''}
                        {d.backed_up ? ' · synced to your other devices' : ''}
                      </span>
                    </span>
                    <button type="button" className="btn" onClick={() => removeDevice(d)}>Remove</button>
                  </li>
                ))}
              </ul>
              {devices.length === 1 && (
                <p className="money-dim">
                  This is the only one. Remove it and private shops aren’t protected until Face ID is set up again:
                  add its replacement first.
                </p>
              )}
              {where && <p className="money-dim">{where}</p>}
              <div className="money-actions">
                <button type="button" className="btn" onClick={addDevice}>Add this device</button>
              </div>
              <p className="money-dim">
                A passkey made on the iPhone reaches the Mac through iCloud Keychain. The Windows laptop needs its
                own: there, tap “Add this device”, choose your iPhone when Windows offers it, then tap again for
                Windows Hello. Turning Face ID off, adding a device and removing one each take Face ID first.
              </p>
            </>
          )}
          {/* Folded, it says how many and never a name. */}
          <Fold id={PRIVATE_SHOPS} title="Always-private shops" count={data.shops.count || null} level={3}
            defaultOpen={false} summary={shopsWords} titleClassName="money-h3" headingId="money-private-shops">
            <p className="money-dim">{shopsWords}</p>
            {shopSaid && (
              <p className="money-said" role="status">
                {shopSaid.text}
                {shopSaid.undo && <button type="button" className="btn" onClick={undoShop}>Undo</button>}
              </p>
            )}
            {data.shops.count > 0 && data.shops.locked && !shopNames && (
              <div className="money-actions">
                <button type="button" className="btn" onClick={showShops}>Show their names</button>
              </div>
            )}
            {named && named.length > 0 && (
              <ul className="money-rows" aria-label="Shops that are always private">
                {named.map((p) => (
                  <li className="money-row money-row-wrap" key={p.merchant_key}>
                    <span className="money-row-main">
                      <span className="money-row-name">{p.shop || 'A shop'}</span>
                      <span className="money-row-sub">
                        Shows as “{p.label || 'Private'}”
                        {p.count != null ? ` · ${p.count} ${p.count === 1 ? 'purchase' : 'purchases'}` : ''}
                        {p.rule_id && !p.on_list ? ' · by its rule' : ''}
                      </span>
                    </span>
                    {stopping !== p.merchant_key && (
                      <button type="button" className="btn" aria-label={`Stop keeping ${p.shop || 'this shop'} private`}
                        onClick={() => setStopping(p.merchant_key)}>Stop keeping private…</button>
                    )}
                    {stopping === p.merchant_key && (
                      <StopPrivate shop={p} busy={stopBusy === p.merchant_key} onStop={(ordinary) => stopShop(p, ordinary)}
                        onCancel={() => setStopping('')} />
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Fold>
        </section>
      )}
    </div>
  );
}
