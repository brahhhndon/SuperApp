import { Suspense, lazy, useCallback, useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { useBackOnline } from '../../shared/store/status.js';
import { money } from '../../shared/api.js';
import './inline-triage.css';
import FilterChips from '../../shared/FilterChips.jsx';
import Icon from '../../shared/Icon.jsx';
import SavedSearches from '../../shared/SavedSearches.jsx';
import SwipeRow from '../../shared/SwipeRow.jsx';
import Fold from '../../shared/Fold.jsx';
import ListDetail, { useListDetailSplit } from '../../shared/ListDetail.jsx';
import RowMenu, { PRESS_CLASS, useRowMenu } from '../../shared/RowMenu.jsx';
import { haptic } from '../../shared/haptic.js';
import { FINE, atLeast, useMediaQuery } from '../../shared/breakpoints.js';
import { register } from '../../shared/shortcuts.js';
import TransactionSheet, { recurs } from './TransactionSheet.jsx';
import CategoryOptions from './CategoryOptions.jsx';
import PickBar from './PickBar.jsx';
import RulePreview from './RulePreview.jsx';
import ShopSheet from './ShopSheet.jsx';
import ReviewCards from './ReviewCards.jsx';
import { previewMerchantRule, saveMerchantRule } from './ruleFlow.js';
import {
  EMPTY, SHOWS, SORTS, WHENS, WHOSE, described, fromSearch, narrowed, request, suggestName, suggestedViews, toSearch,
} from './activityFilters.js';
import {
  accountLine, byDay, dayHeading, serverToday, shortDate, txAmount, txBankText, txMeta, txName, txShop, usd, withShopName,
  saveCsv, viewerOwner,
} from './lib.js';
import { readPref, writePref } from '../../shared/prefs.js';
import { useBusy } from '../../shared/useBusy.js';
import Pending, { usePending } from '../../shared/Pending.jsx';
import Problem from './Problem.jsx';
import { isPartner } from '../../shared/viewer.js';

/**
 * Activity: every purchase, newest first, grouped by day, with what is new to
 * look over at the top.
 *
 * New purchases split in two (the Money doc, "Sorting and privacy"): those
 * that need you, because the category is a guess, and those Money sorted from
 * a firm source, which one tap accepts. Looking over is optional: Claude's
 * guesses left untouched for 14 days are accepted overnight (batch.py,
 * Settings' "Accept Claude's sorting after 14 days", on unless turned off),
 * and To look over says how many each night, with Undo.
 *
 * Search, filters and sort (2026-11-05: "There's no way to sort or
 * filter?"): words in the box; when, what, account, category and amount; four
 * orders; the whole filtered set added up; saved searches. The filters are in
 * the address and the words never are (activityFilters.js). While anything is
 * filtered the review card steps aside, so the list is only what was asked for.
 * Everything that appears or goes as filters change (the review, saved
 * searches, the chips) sits below the rows you tap, so a row never moves out
 * from under a finger.
 *
 * Looking over, fast (2026-11-06, with 2,748 waiting; Copilot's
 * morning review is the model): a dot marks each purchase still to look
 * over; "Mark all looked over" takes the whole list as filtered, with Undo;
 * on the phone a swipe left on a new one offers "Looked over" (the same
 * button is on its sheet); on the Mac J and K move through the rows, R marks
 * one looked over, C opens it at its category and Enter opens it. A row you
 * change stays where it is until you leave, so the list never jumps.
 *
 * In waves (2026-11-06, 237 needing him: "a huge section to scroll
 * through. Why can't I collapse it? Why can't I multi select for approval so
 * that I can do it in waves instead of everything at once?"): To look over
 * folds to its title and count, and remembers it (Fold.jsx). Need you shows
 * 25 at a time, "Show 25 more" for the next. Select turns each row into a
 * pick (Copilot's multi-select, with its running total): a bar keeps the
 * count, what they add up to and "Accept N" in reach as you scroll, and
 * Undo puts them back under Need you as guesses (POST /review/unaccept with
 * `guessed`).
 *
 * Every one in reach (the owner's backlog, 2026-11-07, with 237 needing him
 * and 2,745 new): Need you comes a page at a time with its count, and
 * "Show 25 more" reads the next page when the wave reaches its end. The
 * picks can be moved to a category, stop recurring, make a rule for the
 * shop they share or go private (PickBar.jsx), each with Undo where the
 * purchase sheet has one.
 *
 * A row's menu (roadmap X2): hold a purchase, right-click it or press the
 * context-menu key on it for Category, Looked over, Private, This repeats or
 * Not recurring, and Split, where they apply (shared/RowMenu.jsx). Each is
 * the purchase sheet's own, so the sheet opens at it, or the row's swipe;
 * Looked over and Not recurring happen at once, with Undo.
 *
 * "Show the bank's text" (roadmap X5; Monarch's users ask for it when its
 * renaming goes too far): on this device, each row says what the bank wrote
 * ("SQ *BLUE BOTTLE 0423 NEW YORK NY") in place of the cleaned or renamed
 * name. Never for a private purchase, whose label stays (P1). Purchases
 * synced before Money asked for the bank's description show Plaid's line.
 *
 * Everything from a vendor, at once (2026-11-09: "if I want to search for
 * everything from a vendor and create a rule or rename or tag"): once the
 * list is searched or filtered, Select turns its rows into picks too, and
 * "Select all N" takes every purchase the list finds, all its pages (the
 * filters and words go in the body: PickBar's `match`). The bar then moves
 * them to a category or makes the shop's rule, tags them or takes a tag off,
 * renames the shop they share, marks them looked over, makes them private
 * (just these, or every purchase from the shop), or makes a rule on the
 * search's words; each with Undo. A shop is a thing of its own: "Open shop"
 * (from the bar, a row's menu, a purchase's sheet, or Activity filtered to
 * one shop) opens its sheet (ShopSheet.jsx).
 */

const BANK_TEXT = 'super-app:money-bank-text';
const InlineCategory = lazy(() => import('./InlineCategory.jsx'));

const SEARCH_PAUSE_MS = 250;

// One page: GET /activity for filters alone, POST /search once there are words.
function fetchPage(filterKey, words, before = null) {
  const params = { ...request(fromSearch(filterKey), words), ...(before ? { before } : {}) };
  return params.q ? money.post('/search', params) : money.get('/activity', { params });
}

// What Accept with shops did, in a line: the picks, the earlier ones looked
// over with them, and the shops that sort themselves from now on.
function shopsSaid({ accepted, earlier = 0, shops = 0 }, tx) {
  const n = (x) => x.toLocaleString('en-US');
  const first = tx ? `Approved: ${txName(tx)}, ${tx.category_name || 'as guessed'}` : `${n(accepted)} looked over`;
  const more = earlier > 0 ? ` · ${n(earlier)} earlier from the same ${shops === 1 || accepted === 1 ? 'shop' : 'shops'}` : '';
  const rule = shops > 0 ? ` · ${shops === 1 ? 'that shop sorts itself' : `${n(shops)} shops sort themselves`} from now on` : '';
  return first + more + rule;
}

// A guess still to look over that has a category to approve.
const approvable = (tx) => Boolean(tx.guess && !tx.looked_at && tx.category);

const isNew = (tx) => !tx.looked_at && (tx.kind === 'spend' || tx.kind === 'refund');

// Need you, a wave at a time.
const WAVE = 25;

/* `onPick` makes the row a pick rather than a way in: tapping it selects
   it, `picked` says so (aria-pressed, a check in place of the letter). */
function Row({
  tx, onOpen, onLooked, onApprove, onCategorize, catOpen = false, showCatPill = false, looking = false,
  withDate, onPick, picked = false, selected = false, press, bankText = false,
}) {
  const name = bankText ? txBankText(tx) : txName(tx);
  const picking = Boolean(onPick);
  // Its menu (X2) while not picking: in Select a hold is still a tap.
  const held = !picking && press ? press(tx) : null;
  // The shop's logo from the bank's data, the first letter when there is
  // none or it won't load (roadmap N15). Never a private purchase's: the
  // server leaves its logo out, and the lock shows instead.
  const [noLogo, setNoLogo] = useState(false);
  const button = (
    <button type="button" data-tx={tx.id} {...held}
      className={`money-tx${tx.private ? ' is-private' : ''}${picked ? ' is-picked' : ''}${selected ? ' is-selected' : ''}${held ? ` ${PRESS_CLASS}` : ''}`}
      aria-pressed={picking ? picked : undefined}
      aria-current={!picking && selected ? 'true' : undefined}
      onClick={() => (picking ? onPick(tx) : onOpen(tx))}>
        <span className="money-tx-logo" aria-hidden="true">
          {picked ? <Icon name="check" /> : tx.private ? <Icon name="lock" />
            : tx.logo_url && !noLogo
              ? <img src={tx.logo_url} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer" draggable={false}
                  onError={() => setNoLogo(true)} />
              : txName(tx).slice(0, 1)}
        </span>
        <span className="money-row-main">
          <span className="money-row-name">
            {isNew(tx) && <span className="money-dot money-tx-new" aria-hidden="true" />}
            {name}
            {isNew(tx) && <span className="money-sr"> (new)</span>}
          </span>
          <span className="money-row-sub">
            {withDate ? `${shortDate(tx.date)} · ` : ''}
            {txMeta(tx)}
            {tx.guess && tx.category_source === 'claude' ? <span className="money-ai"> · Claude's guess</span> : null}
            {/* Linked to a planned night (roadmap N23); never said of a private purchase. */}
            {tx.date_night && !tx.private ? <span className="money-tag"> · Date Night</span> : null}
          </span>
        </span>
        <span className={`money-row-amount${Number(tx.amount) < 0 ? ' money-in' : ''}`}>{txAmount(tx.amount)}</span>
    </button>
  );
  const catLocked = Boolean(tx.category_hidden || (tx.private && isPartner()));
  const canCategorize = showCatPill && !picking && !catLocked && !tx.split && (!tx.kind || tx.kind === 'spend' || tx.kind === 'refund');
  const canLook = Boolean(isNew(tx) && onLooked && !picking && !catLocked);
  const inlineActions = !picking && ((showCatPill && catLocked) || (canCategorize && onCategorize) || canLook) ? (
    <div className="money-row-inline">
      {showCatPill && catLocked ? (
        <span className="money-cat-pill is-locked">Private</span>
      ) : canCategorize && onCategorize ? (
        <button
          type="button"
          className="money-cat-pill"
          aria-haspopup="dialog"
          aria-expanded={catOpen || undefined}
          onClick={(e) => onCategorize(tx, e.currentTarget)}
        >
          {tx.category_name || 'Categorize'}
        </button>
      ) : null}
      {canLook && (
        <button
          type="button"
          className="money-look-btn"
          aria-label={`Mark ${name} looked over`}
          aria-busy={looking || undefined}
          disabled={looking}
          onClick={() => onLooked(tx)}
        >
          {looking ? '…' : '✓'}
        </button>
      )}
    </div>
  ) : null;
  const row = (
    <div className="money-tx-wrap">
      {button}
      {inlineActions}
    </div>
  );
  return (
    <li className="money-tx-item">
      {canLook ? (
        // The sheet has the same "Mark looked over" (CLAUDE.md rule 6). A
        // swipe right approves Claude's guess (roadmap X3); One at a time's
        // Approve and Select's Accept do the same with a tap.
        <SwipeRow alsoInRow label={name} actions={[{ label: 'Looked over', onAct: () => onLooked(tx) }]}
          onSwipeRight={onApprove && approvable(tx) ? () => onApprove(tx) : undefined}>
          {row}
        </SwipeRow>
      ) : row}
    </li>
  );
}

/* The filtered list added up, and (roadmap X7) what each tag in it adds up
   to, each a tap to filter by it. */
function Summary({ summary, onTag }) {
  if (!summary) return null;
  const n = summary.count;
  return (
    <>
    <p className="money-filter-sum" role="status">
      <span>{n === 1 ? '1 purchase' : `${n.toLocaleString('en-US')} purchases`}</span>
      {summary.spent !== 0 && <span>{summary.spent < 0 ? `${usd(summary.spent)} back` : `${usd(summary.spent)} spent`}</span>}
      {summary.income > 0 && <span className="money-in">+{usd(summary.income)} in</span>}
      {summary.income > 0 && summary.spent !== 0 && summary.net != null && (
        <span>{summary.net < 0 ? `−${usd(summary.net)} net` : `+${usd(summary.net)} net`}</span>
      )}
    </p>
    {summary.tags?.length > 0 && (
      <div className="money-tag-totals" role="group" aria-label="By tag">
        {summary.tags.map((t) => (
          <button key={t.id} type="button" className="money-chip" onClick={() => onTag(t.id)}
            aria-label={`${t.name}: ${t.spent < 0 ? `${usd(t.spent)} back` : usd(t.spent)}, ${t.count} ${t.count === 1 ? 'purchase' : 'purchases'}; show them`}>
            {t.name} · {t.spent < 0 ? `${usd(t.spent)} back` : usd(t.spent)}
          </button>
        ))}
      </div>
    )}
    </>
  );
}

export default function Activity() {
  const location = useLocation();
  const navigate = useNavigate();
  const filters = fromSearch(location.search);
  // The address's filters as one string: what a fetch depends on.
  const filterKey = toSearch(fromSearch(location.search));
  const [q, setQ] = useState('');
  const [words, setWords] = useState('');     // `q`, once typing pauses
  // The bank's own words on every row, on this device (X5).
  const [bankText, setBankText] = useState(() => readPref(BANK_TEXT, ['on'], 'off') === 'on');
  const showBankText = (on) => { setBankText(on); writePref(BANK_TEXT, on ? 'on' : 'off', 'off'); };
  const [more, setMore] = useState(() => Boolean(filters.whose || filters.account || filters.category || filters.tag || filters.least
    || filters.most || filters.from || filters.to));
  const [items, setItems] = useState(null);
  // A wait shows after 200ms and stays 400ms once shown (Pending.jsx).
  const waiting = usePending(!items);
  const [next, setNext] = useState(null);
  const [summary, setSummary] = useState(null);
  const [review, setReview] = useState(null);
  const [names, setNames] = useState({ accounts: [], categories: [], tags: [] });
  const [open, setOpen] = useState(null);
  const [error, setError] = useState('');
  const [said, setSaid] = useState('');
  // Stack of { label, run } undo actions (newest last) so every mutation pushes
  // onto the stack and the button names what Undo will reverse.
  const [undoStack, setUndoStack] = useState([]);
  const pushUndo = (label, fn) => {
    if (typeof fn !== 'function') return;
    setUndoStack((s) => [...s, { label: label || '', run: fn }]);
  };
  const [catTarget, setCatTarget] = useState(null);
  const [alwaysRule, setAlwaysRule] = useState(null);
  const [rulePreview, setRulePreview] = useState(null);
  const lookingRef = useRef(new Set());
  const [lookingIds, setLookingIds] = useState(() => new Set());
  const [wave, setWave] = useState(WAVE);          // how many of Need you show
  const [picking, setPicking] = useState(false);   // Select is on
  const [picked, setPicked] = useState(() => new Set());
  // Select on a searched or filtered list: { key, ids, all } for the list
  // as it stands (its filters and words), so a new search starts clean.
  const initialPick = new URLSearchParams(location.search).get('pick') || '';
  const [choosing, setChoosing] = useState(() => Boolean(initialPick));
  const [choice, setChoice] = useState(() => {
    if (!initialPick) return { key: '', ids: new Set(), all: false };
    const initKey = `${toSearch(fromSearch(location.search))}|`;
    if (initialPick === 'all') return { key: initKey, ids: new Set(), all: true };
    const ids = new Set(initialPick.split(',').map((s) => s.trim()).filter(Boolean));
    return ids.size ? { key: initKey, ids, all: false } : { key: '', ids: new Set(), all: false };
  });
  // A shop's own sheet, open: { key, name }.
  const [shopOpen, setShopOpen] = useState(null);
  // Where its sheet opens: '' the top, 'category' (C, or the menu), or the
  // menu's 'private', 'repeats' or 'split' (TransactionSheet's `focus`).
  const [opening, setOpening] = useState('');
  // One at a time (roadmap X3): Need you as a card, with the ones skipped
  // this visit and the one to show first (after an Undo).
  const [cards, setCards] = useState(false);
  const [skipped, setSkipped] = useState(() => new Set());
  const [front, setFront] = useState(null);
  const asked = useRef(0);
  // A page of "Show older" being read: one at a time.
  const older = useRef(false);
  const [readingOlder, setReadingOlder] = useState(false);
  // Accept, Approve, Mark all looked over and the Undos wait on the server one at a time
  // (useBusy.js): a double tap sent two, and the second answer, which had changed nothing,
  // replaced the first one's Undo with an empty one (review Nov 20, M1, L6).
  const { busy, run, props: busyProps } = useBusy();
  // Need you's next page being read: one at a time, as Show older (review Nov 20, M3).
  const needMore = useRef(false);
  const [readingNeed, setReadingNeed] = useState(false);
  const listRef = useRef(null);
  // The row R marked, to give the keyboard back to once it is redrawn (below).
  const refocus = useRef(null);
  // The side panel's own check before another purchase replaces it (TransactionSheet `onLeaveReady`).
  const leave = useRef(null);
  const onLeaveReady = useCallback((fn) => { leave.current = fn; }, []);
  const fine = useMediaQuery(FINE);
  const wide = useMediaQuery(atLeast('medium'));
  const split = useListDetailSplit();
  // How many filters are set, for the phone's Filters button.
  const setCount = ['when', 'from', 'show', 'whose', 'account', 'category', 'tag', 'least', 'most', 'shop', 'worktrip']
    .filter((k) => filters[k]).length;

  const isNarrowed = narrowed(filters, words);
  const sort = filters.sort || 'newest';

  // Typing waits for a pause before it asks; each answer is kept only if it
  // is the latest question's.
  useEffect(() => {
    const t = setTimeout(() => setWords(q), SEARCH_PAUSE_MS);
    return () => clearTimeout(t);
  }, [q]);

  // The filters the list on screen is the answer to. "Mark all looked over" goes by these:
  // with new filters whose read failed, it marked purchases never shown (review, Dec 24 2026).
  const [listed, setListed] = useState({ filterKey, words });
  const load = useCallback(async () => {
    const mine = ++asked.current;
    try {
      const [page, todo] = await Promise.all([fetchPage(filterKey, words), money.get('/review')]);
      if (mine !== asked.current) return;
      setListed({ filterKey, words });
      setItems(page.items);
      setNext(page.next);
      setSummary(page.summary || null);
      setReview(todo);
      setError('');
    } catch (err) {
      if (mine === asked.current) setError(err.message || 'Could not read Activity.');
    }
  }, [filterKey, words]);
  useEffect(() => { load(); }, [load]);

  // Names for the account and category choices, read once, and again when the connection is back.
  const readNames = useCallback(() => {
    // Tags (X7) are only for the Tag filter: the list works without them.
    const tagList = Promise.resolve().then(() => money.get('/tags')).catch(() => null);
    Promise.all([money.get('/overview'), money.get('/categories'), tagList]).then(([overview, cats, tags]) => {
      setNames({ accounts: overview?.accounts || [], categories: cats?.items || [], tags: tags?.items || [] });
    }).catch(() => {});
  }, []);
  useEffect(() => { readNames(); }, [readNames]);

  const showOlder = async () => {
    // One page at a time: a double tap read the same page twice, and its rows (and each
    // day's spent) were counted twice (review Nov 15).
    if (older.current) return;
    older.current = true;
    setReadingOlder(true);
    // A filter changed while it was asked: the list is another's now.
    const mine = asked.current;
    try {
      const page = await fetchPage(filterKey, words, next);
      if (mine !== asked.current) return;
      setItems((prev) => [...prev, ...page.items]);
      setNext(page.next);
    } catch (err) {
      setError(err.message || 'Could not read more.');
    } finally {
      older.current = false;
      setReadingOlder(false);
    }
  };

  const setFilters = useCallback((patch) => {
    const merged = { ...fromSearch(location.search), ...patch };
    navigate({ search: toSearch(merged), hash: '#activity' }, { replace: true });
  }, [location.search, navigate]);

  const clearAll = () => {
    setQ('');
    setWords('');
    navigate({ search: toSearch({ ...EMPTY, sort: filters.sort }), hash: '#activity' }, { replace: true });
  };

  const showShop = (key, name) => {
    setOpen(null);
    setQ('');
    setWords('');
    setFilters({ ...EMPTY, sort: filters.sort, shop: key, shopname: name });
  };

  // Accept these as they're sorted: Sorted for you in one tap, or the ones
  // picked from Need you. Undo knows which were guesses.
  // A light tap you feel on what changes state (roadmap N22), inside the
  // gesture, before anything waits (haptic.js: Android only).
  //
  // With `shops` (the owner, 2026-11-10: "I don't want to approve that same
  // coffee shop another dozen times"): also the same shops' earlier
  // purchases in the same category, and a rule for what comes next. Undo
  // puts all of it back, the rules too.
  const accept = (ids, { shops = false, key = shops ? 'accept-shops' : 'accept' } = {}) => run(key, async () => {
    try {
      const done = await money.post('/review/accept', shops ? { ids, shops: true } : { ids });
      const { accepted, guessed } = done;
      // An answer that changed nothing keeps the Undo stack intact instead of pushing a no-op.
      if (accepted) {
        setAlwaysRule(null);
        setRulePreview(null);
        const msg = shops ? shopsSaid(done) : `${accepted.toLocaleString('en-US')} looked over`;
        setSaid(msg);
        const fn = () => money.post('/review/unaccept', shops
          ? { ids: done.ids || ids, guessed: guessed || [], rules: done.rules || [] }
          : { ids, guessed: guessed || [] });
        pushUndo(msg, fn);
      }
      setPicked(new Set());
      await load();
    } catch (err) {
      setError(err.message || 'Could not mark them.');
    }
  });
  // `review?.`: the React Compiler memoizes this handler on `review.sorted`
  // and reads that during render, before the review has loaded, which was a
  // blank screen in WebKit (found Nov 1).
  const acceptSorted = () => accept((review?.sorted || []).map((t) => t.id), { key: 'sorted' });
  const pick = (tx) => {
    haptic();
    setPicked((was) => {
      const now = new Set(was);
      if (now.has(tx.id)) now.delete(tx.id); else now.add(tx.id);
      return now;
    });
  };
  const stopPicking = () => { setPicking(false); setPicked(new Set()); };
  const listKey = `${filterKey}|${words.trim()}`;
  const pickParam = new URLSearchParams(location.search).get('pick') || '';
  const clearPickParam = useCallback(() => {
    const sp = new URLSearchParams(location.search);
    if (!sp.has('pick')) return;
    sp.delete('pick');
    const nextSearch = sp.toString();
    navigate({ search: nextSearch ? `?${nextSearch}` : '', hash: '#activity' }, { replace: true });
  }, [location.search, navigate]);
  const consumedInitialPick = useRef(Boolean(initialPick));
  useEffect(() => {
    if (!pickParam) return undefined;
    if (consumedInitialPick.current) {
      consumedInitialPick.current = false;
      clearPickParam();
      return undefined;
    }
    let cancelled = false;
    Promise.resolve().then(() => {
      if (cancelled) return;
      if (pickParam === 'all') {
        setChoosing(true);
        setChoice({ key: listKey, ids: new Set(), all: true });
      } else {
        const ids = new Set(pickParam.split(',').map((s) => s.trim()).filter(Boolean));
        if (ids.size) {
          setChoosing(true);
          setChoice({ key: listKey, ids, all: false });
        }
      }
      clearPickParam();
    });
    return () => { cancelled = true; };
  }, [pickParam, listKey, clearPickParam]);
  const mine = choice.key === listKey ? choice : { key: listKey, ids: new Set(), all: false };
  const pickResult = (tx) => {
    haptic();
    const ids = new Set(mine.ids);
    if (ids.has(tx.id)) ids.delete(tx.id); else ids.add(tx.id);
    setChoice({ key: listKey, ids, all: false });
  };
  const pickAll = () => {
    haptic();
    setChoice({ key: listKey, ids: new Set(), all: !mine.all });
  };
  const stopChoosing = () => {
    setChoosing(false);
    setChoice({ key: '', ids: new Set(), all: false });
    clearPickParam();
  };
  const openShop = (s) => { setOpen(null); setShopOpen(s); };

  // Back online: read again in place, never built again, which dropped the rows ticked and every
  // Undo (web review, Dec 28 2026). With rows ticked it waits for them: a reread goes back to the
  // first page, and one ticked further down would leave the count without a word.
  const ticked = picked.size > 0 || mine.ids.size > 0 || mine.all;
  const missed = useRef(false);
  useBackOnline(() => {
    readNames();
    if (ticked) missed.current = true; else load();
  });
  useEffect(() => {
    if (ticked || !missed.current) return;
    missed.current = false;
    load();
  }, [ticked, load]);

  // A plain function: the React Compiler memoizes it. The row changes where
  // it stands, in the list and in the review card alike; nothing is dropped
  // or reordered until you come back to the tab.
  const replace = (tx) => {
    const swap = (list) => list && list.map((t) => (t.id === tx.id ? tx : t));
    setItems(swap);
    setReview((r) => r && { ...r, need_you: swap(r.need_you), sorted: swap(r.sorted) });
  };
  // An answer that lands after the sheet closed (a note saved on the way out, an Undo still in
  // flight) updates its row but never opens the sheet again (review Nov 15).
  const stillOpen = (tx) => setOpen((now) => (now?.id === tx.id ? tx : now));
  const changed = (tx) => {
    replace(tx);
    stillOpen(tx);
  };
  // Renamed from its sheet (X5): a shop's new name reaches its other rows
  // here too, where they stand.
  const renamed = (tx) => {
    const swap = (list) => withShopName(list, tx);
    setItems(swap);
    setReview((r) => r && { ...r, need_you: swap(r.need_you), sorted: swap(r.sorted) });
    stillOpen(tx);
  };

  const markLooked = async (tx) => {
    if (!tx?.id || (tx.private && isPartner()) || lookingRef.current.has(tx.id)) return;
    lookingRef.current.add(tx.id);
    setLookingIds((was) => new Set(was).add(tx.id));
    haptic();
    // The row loses its swipe once it's looked over, which redraws its
    // button: keep the keyboard on it, so J goes on from here.
    const active = globalThis.document?.activeElement;
    const focused = active?.dataset?.tx === tx.id
      || active?.closest?.('.money-tx-wrap')?.querySelector('button.money-tx')?.dataset?.tx === tx.id;
    const prevTx = tx;
    const wasNew = !tx.looked_at;
    const wasGuess = Boolean(tx.guess);
    if (focused) refocus.current = tx.id;
    replace({ ...tx, looked_at: new Date().toISOString() });
    if (wasNew) {
      setSummary((sum) => sum && { ...sum, unreviewed: Math.max(0, (sum.unreviewed || 0) - 1) });
    }
    try {
      const answer = await money.patch(`/transactions/${encodeURIComponent(tx.id)}`, { looked: true });
      replace(answer.transaction);
      setAlwaysRule(null);
      setRulePreview(null);
      setSaid(`Looked over: ${txName(tx)}`);
      if (wasNew) {
        pushUndo(`Looked over → ${txName(tx)}`, () => money.post('/review/unaccept', {
          ids: [tx.id],
          guessed: wasGuess ? [tx.id] : [],
        }));
      }
    } catch (err) {
      replace(prevTx);
      if (wasNew) {
        setSummary((sum) => sum && { ...sum, unreviewed: (sum.unreviewed || 0) + 1 });
      }
      setError(err.message || 'Could not mark it.');
    } finally {
      lookingRef.current.delete(tx.id);
      setLookingIds((was) => {
        if (!was.has(tx.id)) return was;
        const next = new Set(was);
        next.delete(tx.id);
        return next;
      });
    }
  };

  const openCat = (tx, anchor) => setCatTarget({ tx, anchor });
  const closeCat = () => {
    const el = catTarget?.anchor;
    setCatTarget(null);
    if (el?.isConnected && typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(() => el.focus());
    }
  };
  const makeAlwaysRule = async (rule, only = null) => {
    if (!rule) return;
    setError('');
    setRulePreview(null);
    try {
      const { response: r, message } = await saveMerchantRule({
        transactionId: rule.tx.id,
        category: rule.category.id,
        only,
      });
      setAlwaysRule(null);
      setSaid(message);
      if (r.undo != null) {
        const catName = rule.category.label || rule.category.name;
        pushUndo(`Rule: ${catName} → ${txShop(rule.tx)}`, () => money.post('/transactions/batch/undo', { undo: r.undo }));
      }
      await load();
    } catch (err) {
      setError(err.message || 'Could not make the rule.');
    }
  };
  const applyAlwaysRule = (rule) => run('always-rule', async () => {
    if (!rule) return;
    setError('');
    const preview = await previewMerchantRule({ transactionId: rule.tx.id, category: rule.category.id });
    if (preview) {
      setRulePreview({ rule, preview });
      return;
    }
    await makeAlwaysRule(rule);
  });
  const categorySaved = ({ tx, updated, category, label, undo: undoCategory, offerRule }) => {
    // Opened with C: a row that Need you lets go of gets the keyboard back where it is now.
    if (catTarget?.anchor?.matches?.('button.money-tx')) refocus.current = tx.id;
    replace(updated);
    stillOpen(updated);
    if (!tx.looked_at && updated.looked_at) {
      setSummary((sum) => sum && { ...sum, unreviewed: Math.max(0, (sum.unreviewed || 0) - 1) });
    }
    setError('');
    setRulePreview(null);
    setSaid(`Moved to ${label}`);
    if (undoCategory) {
      pushUndo(`${label} → ${txName(tx)}`, undoCategory);
    }
    if (offerRule && tx.merchant_key && !tx.private && !tx.category_hidden) {
      setAlwaysRule({ tx, category, label: `Always for ${txShop(tx)}` });
    } else {
      setAlwaysRule(null);
    }
  };

  // Approve Claude's guess on one (roadmap X3): a swipe right on a Need you
  // row, or One at a time's Approve. It stays where it is, sorted, and Undo
  // makes it a guess under Need you again (as Accept's does).
  // `shops`: the card's "Approve this shop", which also looks over the shop's
  // earlier ones in that category and sorts its later ones the same way.
  const approve = (tx, { shops = false } = {}) => run('approve', async () => {
    setError('');
    try {
      const done = await money.post('/review/accept', shops ? { ids: [tx.id], shops: true } : { ids: [tx.id] });
      const { guessed } = done;
      replace({ ...tx, guess: 0, looked_at: new Date().toISOString() });
      setAlwaysRule(null);
      setRulePreview(null);
      const msg = shops ? shopsSaid(done, tx) : `Approved: ${txName(tx)}, ${tx.category_name || 'as guessed'}`;
      setSaid(msg);
      pushUndo(shops ? `Approve shop → ${txShop(tx)}` : `Approve ${txName(tx)}`, async () => {
        await money.post('/review/unaccept', shops
          ? { ids: done.ids || [tx.id], guessed: guessed || [], rules: done.rules || [] }
          : { ids: [tx.id], guessed: guessed || [] });
        setFront(tx.id);
      });
      // The shop's other purchases left Need you with it.
      if (shops && done.earlier > 0) await load();
    } catch (err) {
      setError(err.message || 'Could not approve it.');
    }
  });
  const skip = (tx) => {
    setSkipped((was) => new Set(was).add(tx.id));
    setFront(null);
  };
  // Change: the purchase's sheet, at its category.
  // Every way in goes through here. In the side panel (--large) the list stays live beside an
  // open purchase, so showing another one asks the panel first: an unsaved rename, private
  // label, repeat, split or tag gets "Discard changes?", as closing the Sheet does. `at` is
  // always set, so a plain click after C or a row menu does not reopen at that row.
  const openAt = (tx, at = '') => {
    const go = () => { setOpening(at); setOpen(tx); };
    if (leave.current && (open?.id !== tx.id || opening !== at)) leave.current(go);
    else go();
  };
  const openTx = (tx) => openAt(tx);
  const changeCategory = (tx) => openAt(tx, 'category');

  // A row's menu (X2). Whether an outgoing purchase recurs is asked as its
  // menu opens, so it can offer This repeats or Not recurring.
  const menu = useRowMenu();
  const held = menu.subject;
  const [heldRepeats, setHeldRepeats] = useState({ id: null, data: null });
  const heldAsks = held && held.kind === 'spend' && Number(held.amount) > 0 ? held.id : null;
  useEffect(() => {
    if (!heldAsks) return undefined;
    let live = true;
    money.get(`/transactions/${encodeURIComponent(heldAsks)}/repeats`)
      .then((r) => { if (live) setHeldRepeats({ id: heldAsks, data: r }); }).catch(() => {});
    return () => { live = false; };
  }, [heldAsks]);
  // Not recurring, from the menu: the sheet's own (DELETE …/repeats), with
  // its Undo (the stream's answer as it was).
  const notRecurring = async (tx, stream) => {
    haptic();
    setError('');
    try {
      await money.del(`/transactions/${encodeURIComponent(tx.id)}/repeats`);
      setAlwaysRule(null);
      setRulePreview(null);
      setSaid(`Not recurring: ${txName(tx)} leaves Recurring and the forecast`);
      pushUndo(`Not recurring → ${txName(tx)}`, () => money.patch(`/recurring/${stream.id}`, { answer: stream.answer }));
    } catch (err) {
      setError(err.message || 'Could not change that.');
    }
  };
  const menuItems = (tx) => {
    if (!tx) return [];
    const spending = tx.kind === 'spend' || tx.kind === 'refund';
    const out = Number(tx.amount) > 0;
    const repeats = heldRepeats.id === tx.id ? heldRepeats.data : null;
    const stream = repeats && recurs(repeats.stream) ? repeats.stream : null;
    const privateToPartner = Boolean(tx.category_hidden || (tx.private && isPartner()));
    return [
      spending && !tx.split && !privateToPartner && { label: 'Category…', onAct: () => openAt(tx, 'category') },
      isNew(tx) && !privateToPartner && { label: 'Looked over', onAct: () => markLooked(tx) },
      // Making one ordinary shows the shop again, so its sheet asks Face ID (P1).
      spending && out && !isPartner() && { label: tx.private ? 'Make it ordinary…' : 'Make it private…', onAct: () => openAt(tx, 'private') },
      tx.kind === 'spend' && out && (stream
        ? { label: 'Not recurring', onAct: () => notRecurring(tx, stream) }
        : { label: 'This repeats…', disabled: !repeats, onAct: () => openAt(tx, 'repeats') }),
      spending && { label: tx.split ? 'Change the split…' : 'Split…', onAct: () => openAt(tx, 'split') },
      // Never a private purchase's: its shop has no sheet (P1).
      !tx.private && tx.merchant_key && { label: 'Open shop', onAct: () => openShop({ key: tx.merchant_key, name: txShop(tx) }) },
    ].filter(Boolean);
  };

  // The list as filtered, every page of it, as a CSV file (roadmap X15).
  // By POST, words and all, as /search: nothing of it reaches an address.
  // A private purchase comes back as its label only (the server's gate).
  const [exporting, setExporting] = useState(false);
  const exportCsv = async () => {
    setExporting(true);
    setError('');
    try {
      const out = await money.post('/activity/export', request(fromSearch(filterKey), words));
      saveCsv(out.filename, out.csv);
      setAlwaysRule(null);
      setRulePreview(null);
      setSaid(`Saved ${out.count === 1 ? '1 purchase' : `${out.count.toLocaleString('en-US')} purchases`} as ${out.filename}`);
    } catch (err) {
      setError(err.message || 'Could not make the file.');
    } finally {
      setExporting(false);
    }
  };

  // Everything still to look over in the list as filtered, with Undo.
  const markAll = () => run('all', async () => {
    try {
      const body = request(fromSearch(listed.filterKey), listed.words);
      const { accepted, ids } = await money.post('/review/accept-all', body);
      // "0 looked over" never takes the place of an Undo still there (M1).
      if (accepted) {
        setAlwaysRule(null);
        setRulePreview(null);
        const msg = `${accepted.toLocaleString('en-US')} looked over`;
        setSaid(msg);
        if (ids?.length) {
          pushUndo(msg, () => money.post('/review/unaccept', { ids, guessed: [] }));
        }
      }
      await load();
    } catch (err) {
      setError(err.message || 'Could not mark them.');
    }
  });
  const undoLast = () => run('undo', async () => {
    const top = undoStack.at(-1);
    if (!top) return;
    try {
      const fn = typeof top === 'function' ? top : top.run;
      await fn();
      setAlwaysRule(null);
      setRulePreview(null);
      setSaid('Undone');
      // The one that ran, not the last: a change made while it ran lost its Undo instead.
      setUndoStack((s) => s.filter((x) => x !== top));
      await load();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    }
  });

  // An action on the picks is done: say so, push its Undo, clear the picks.
  const pickedDone = async (words, putBack) => {
    setError('');
    setAlwaysRule(null);
    setRulePreview(null);
    setSaid(words);
    if (putBack) pushUndo(words || 'Batch change', putBack);
    setPicked(new Set());
    setChoice({ key: '', ids: new Set(), all: false });
    clearPickParam();
    await load();
  };

  // Need you's next pages, as far as the next wave reaches: from the rows
  // drawn, not the wave, since after a change reads To look over again only
  // its first page is there while the wave may already be past it.
  // One read at a time, and kept only if To look over wasn't read again meanwhile (an Accept
  // that answered first): a double tap appended the same page twice, and a page from the old
  // cursor landed on the fresh first page (review Nov 20, M3).
  const showMoreNeed = async () => {
    if (needMore.current) return;
    needMore.current = true;
    setReadingNeed(true);
    const mine = asked.current;
    let after = review?.need_next;
    let have = (review?.need_you || []).length;
    const reach = Math.min(wave, have) + WAVE;
    const more = [];
    try {
      while (after && have < reach) {
        const page = await money.get('/review/need', { params: { before: after } });
        if (mine !== asked.current) return;
        more.push(...page.items);
        have += page.items.length;
        after = page.items.length ? page.next : null;
      }
      if (more.length) {
        setReview((r) => {
          if (!r) return r;
          const there = new Set(r.need_you.map((t) => t.id));
          return { ...r, need_you: [...r.need_you, ...more.filter((t) => !there.has(t.id))], need_next: after };
        });
      }
      setWave(reach);
    } catch (err) {
      if (mine === asked.current) setError(err.message || 'Could not read more.');
    } finally {
      needMore.current = false;
      setReadingNeed(false);
    }
  };

  // The night's quiet accept, put back: they need you again.
  const undoNight = () => run('night', async () => {
    const night = review?.auto;
    if (!night) return;
    try {
      const { restored } = await money.post('/review/auto/undo', { id: night.id });
      setAlwaysRule(null);
      setRulePreview(null);
      setSaid(`Undone: ${restored.toLocaleString('en-US')} need you again`);
      await load();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    }
  });

  // The Mac's keys (Copilot's R and C): J and K move between rows, R marks the
  // one you're on looked over, C opens it at its category; Enter opens it
  // because a row is a button. Single keys go through the shared registry,
  // which ignores them while you type and when they're switched off.
  const byId = useRef(new Map());
  // A layout effect, so the map is there before the rows can be seen: as a
  // plain effect, R pressed straight after the list drew found no purchase
  // (CI's slower machine, Nov 6), and so could a quick hand.
  useLayoutEffect(() => {
    byId.current = new Map([...(review?.need_you || []), ...(items || [])].map((t) => [t.id, t]));
  }, [review, items]);
  // The keys' handlers read this render's state (React 19's useEffectEvent), so the effect
  // registers them once per pointer kind instead of closing over the first render's.
  const lookedKey = useEffectEvent((tx) => markLooked(tx));
  // C opens the category box over the row, as a click on its category does: type to find one,
  // Enter saves, and the row keeps the keyboard for J. It opened the purchase at its menu, which
  // saved another category on the first letter typed (review, Dec 27 2026). One the box can't
  // change (split, private, not spending) still opens its sheet.
  const categoryKey = useEffectEvent((tx, row) => {
    const plain = ['spend', 'refund'].includes(tx.kind) && !tx.split
      && !(tx.category_hidden || (tx.private && isPartner()));
    if (plain) openCat(tx, row);
    else openAt(tx, 'category');
  });

  // The row R redrew gets the keyboard back in the commit that redrew it. A setTimeout(0) guessed at
  // when that would be, and on a busy machine it came first: the focus went to the page, and the
  // next J started again from the top (the late-effects run, Nov 20).
  useLayoutEffect(() => {
    const id = refocus.current;
    if (!id) return;
    const row = listRef.current?.querySelector(`button.money-tx[data-tx="${id}"]`);
    if (!row) return;
    refocus.current = null;
    if (globalThis.document?.activeElement !== row) row.focus();
  }, [review, items]);
  useEffect(() => {
    if (!fine) return undefined;
    const rows = () => [...(listRef.current?.querySelectorAll('button.money-tx') || [])];
    const current = () => {
      const el = globalThis.document?.activeElement;
      return el?.matches?.('button.money-tx') ? el : null;
    };
    const step = (by) => {
      const list = rows();
      if (!list.length) return;
      const at = list.indexOf(current());
      const next = list[at < 0 ? (by > 0 ? 0 : list.length - 1) : Math.min(list.length - 1, Math.max(0, at + by))];
      next.focus();
      next.scrollIntoView?.({ block: 'nearest' });
    };
    const txOf = (el) => (el ? byId.current.get(el.dataset.tx) : null);
    const off = [
      register({ id: 'money-next', keys: 'j', label: 'Next purchase', group: 'Money', run: () => step(1) }),
      register({ id: 'money-prev', keys: 'k', label: 'Previous purchase', group: 'Money', run: () => step(-1) }),
      register({ id: 'money-looked', keys: 'r', label: 'Mark it looked over', group: 'Money', run: () => {
        const tx = txOf(current());
        if (tx && isNew(tx)) lookedKey(tx);
      } }),
      register({ id: 'money-category', keys: 'c', label: 'Change its category', group: 'Money', run: () => {
        const row = current();
        const tx = txOf(row);
        if (tx) categoryKey(tx, row);
      } }),
    ];
    return () => off.forEach((fn) => fn());
  }, [fine]);

  const chips = described(filters, names);
  const savedValue = { ...filters, q: words.trim() };

  const controls = (
    // His own filter amounts ("$100 or more") stay readable while amounts are hidden.
    <div className="money-filters" data-amt-keep>
      <div className="money-search-row">
        <label className="money-search">
          <Icon name="search" />
          <span className="money-sr">Search purchases</span>
          <input type="search" className="money-input" value={q} placeholder="Shop, note, amount"
            enterKeyHint="search" autoComplete="off" onChange={(e) => setQ(e.target.value)} />
        </label>
        <label className="money-sort">
          <span className="money-sr">Order</span>
          <select className="money-select" value={sort}
            onChange={(e) => setFilters({ sort: e.target.value === 'newest' ? '' : e.target.value })}>
            {SORTS.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
        </label>
      </div>

      {/* On a phone the two chip rows sit behind Filters unless one is set:
          about 230px of chips stood above the first purchase (the Nov 6
          audit; roadmap N22). A wide screen keeps them out. */}
      {(wide || more || filters.when || filters.show) && (
        <>
          <FilterChips label="When" anyLabel="Any time" options={WHENS} value={filters.when}
            onChange={(when) => setFilters({ when, from: '', to: '' })} />
          <FilterChips label="Show" anyLabel="Everything" options={SHOWS} value={filters.show}
            onChange={(show) => setFilters({ show })} />
        </>
      )}

      <div className="money-filter-tools">
        <button type="button" className="money-more-toggle" aria-expanded={more} aria-controls="money-more-filters"
          onClick={() => setMore((m) => !m)}>
          {more ? 'Fewer filters' : wide ? 'More filters' : `Filters${setCount ? ` · ${setCount} on` : ''}`}
        </button>
        <label className="money-switch money-switch-small">
          <input type="checkbox" role="switch" checked={bankText} onChange={(e) => showBankText(e.target.checked)} />
          <span>Show the bank’s text</span>
        </label>
        {/* The list as filtered, as a file (roadmap X15). His alone: every purchase in one file. */}
        {!isPartner() && (
          <button type="button" className="btn money-quiet money-export" onClick={exportCsv} disabled={exporting}
            aria-label="Download this list as a spreadsheet (CSV)">
            <Icon name="download" /> CSV
          </button>
        )}
      </div>
      {more && (
        <div className="money-more-filters" id="money-more-filters">
          {/* Only once an account is the partner's or joint: until then every
              purchase is the owner's and the choice would say nothing. */}
          {(filters.whose || names.accounts.some((a) => a.owner && a.owner !== viewerOwner())) && (
            <label className="money-field">
              <span className="money-label">Whose</span>
              <select className="money-select" value={filters.whose} onChange={(e) => setFilters({ whose: e.target.value })}>
                <option value="">Anyone’s accounts</option>
                {WHOSE.map((w) => <option key={w.id} value={w.id}>{w.label}</option>)}
              </select>
            </label>
          )}
          <label className="money-field">
            <span className="money-label">Account</span>
            <select className="money-select" value={filters.account} onChange={(e) => setFilters({ account: e.target.value })}>
              <option value="">Every account</option>
              {names.accounts.map((a) => (
                <option key={a.id} value={a.id}>{accountLine(a.name, a.mask, a.owner)}</option>
              ))}
            </select>
          </label>
          <label className="money-field">
            <span className="money-label">Category</span>
            <select className="money-select" value={filters.category} onChange={(e) => setFilters({ category: e.target.value })}>
              <option value="">Every category</option>
              <option value="none">Not sorted yet</option>
              {/* Spending's categories and Bills, each type under its own: a
                  parent finds its types' purchases too (views.in_category). */}
              <CategoryOptions categories={names.categories} kinds={['spend', 'bills']} keep={filters.category} filter />
            </select>
          </label>
          {(filters.tag || names.tags.length > 0) && (
            <label className="money-field">
              <span className="money-label">Tag</span>
              <select className="money-select" value={filters.tag} onChange={(e) => setFilters({ tag: e.target.value })}>
                <option value="">Any tags or none</option>
                {names.tags.map((t) => <option key={t.id} value={String(t.id)}>{t.name}</option>)}
              </select>
            </label>
          )}
          <div className="money-field-pair">
            <label className="money-field">
              <span className="money-label">From</span>
              <input type="date" className="money-input" value={filters.from} max={filters.to || undefined}
                onChange={(e) => setFilters({ from: e.target.value, when: '' })} />
            </label>
            <label className="money-field">
              <span className="money-label">To</span>
              <input type="date" className="money-input" value={filters.to} min={filters.from || undefined}
                onChange={(e) => setFilters({ to: e.target.value, when: '' })} />
            </label>
          </div>
          <div className="money-field-pair">
            <label className="money-field">
              <span className="money-label">At least ($)</span>
              <input className="money-input" inputMode="decimal" defaultValue={filters.least} key={`l${filters.least}`}
                placeholder="0" onBlur={(e) => setFilters({ least: e.target.value.replace(/[$,\s]/g, '') })} />
            </label>
            <label className="money-field">
              <span className="money-label">At most ($)</span>
              <input className="money-input" inputMode="decimal" defaultValue={filters.most} key={`m${filters.most}`}
                placeholder="Any" onBlur={(e) => setFilters({ most: e.target.value.replace(/[$,\s]/g, '') })} />
            </label>
          </div>
        </div>
      )}

      {(chips.length > 0 || words.trim()) && (
        <div className="money-applied" role="group" aria-label="Filters on">
          {words.trim() && (
            <button type="button" className="filter-chip is-on" onClick={() => { setQ(''); setWords(''); }}
              aria-label={`Remove the search for ${words.trim()}`}>
              “{words.trim()}” <span aria-hidden="true">×</span>
            </button>
          )}
          {chips.map((c) => (
            <button key={c.key} type="button" className="filter-chip is-on" aria-label={`Remove ${c.label}`}
              onClick={() => setFilters(c.clear)}>
              {c.label} <span aria-hidden="true">×</span>
            </button>
          ))}
          <button type="button" className="filter-chip" onClick={clearAll}>Clear all</button>
        </div>
      )}
      <SavedSearches section="money" value={savedValue} canSave={isNarrowed}
        suggest={suggestName(filters, words, names)}
        /* On a phone, behind Filters with the chips (the Nov 6 audit's 230px). */
        suggestions={wide || more ? suggestedViews(names.categories) : []}
        onApply={(v) => {
          const { q: savedQ = '', ...rest } = v || {};
          setQ(savedQ);
          setWords(savedQ);
          navigate({ search: toSearch({ ...EMPTY, ...rest }), hash: '#activity' }, { replace: true });
        }} />
    </div>
  );

  if (error && !items) return <Problem error={error} onRetry={load} />;

  const today = serverToday();
  const byDate = sort === 'newest' || sort === 'oldest';
  // To look over: Need you a wave at a time, and what's picked from it.
  const need = review?.need_you || [];
  // How many in all: the server's count, past the page read so far.
  const needCount = Math.max(review?.need_count ?? 0, need.length);
  const sortedCount = Math.max(review?.sorted_count ?? 0, review?.sorted?.length || 0);
  // Picks that are still in the list: one marked looked over another way drops out.
  const chosen = need.filter((tx) => picked.has(tx.id));
  const shown = need.slice(0, wave);
  // One at a time: the guesses still waiting, skipped ones out, the one an
  // Undo brought back first.
  const stillGuess = (tx) => Boolean(tx.guess && !tx.looked_at);
  const pendingHere = need.filter((tx) => stillGuess(tx) && !skipped.has(tx.id));
  const queue = front ? [...pendingHere.filter((tx) => tx.id === front), ...pendingHere.filter((tx) => tx.id !== front)]
    : pendingHere;
  const toGo = Math.max(0, needCount - need.filter((tx) => !stillGuess(tx)).length);
  const allShown = shown.length > 0 && shown.every((tx) => picked.has(tx.id));
  // The latest night's quiet accept: "12 accepted on their own last night".
  const night = review?.auto;
  const nightDay = night ? serverToday(new Date(night.made_at)) : '';
  const nightWords = night ? `${night.count.toLocaleString('en-US')} accepted on their own ${
    nightDay === today ? 'last night' : `on ${shortDate(nightDay)}`}` : '';
  const folded = [
    needCount ? `${needCount.toLocaleString('en-US')} need you` : '',
    sortedCount ? `${sortedCount.toLocaleString('en-US')} sorted for you` : '',
    summary?.unreviewed ? `${summary.unreviewed.toLocaleString('en-US')} new in all` : '',
    night ? `${night.count.toLocaleString('en-US')} accepted on their own` : '',
  ].filter(Boolean).join(' · ');
  const nightLine = night && (
    <p className="money-said" role="status">
      {nightWords}
      <button type="button" className="btn" {...busyProps('night')} onClick={undoNight}>
        {busy === 'night' ? 'Undoing…' : 'Undo'}
      </button>
    </p>
  );
  const todo = !isNarrowed && review && (needCount > 0 || sortedCount > 0 || summary?.unreviewed > 0);
  const days = items && byDate ? byDay(items) : [];
  // Select on the list as searched or filtered (not To look over's own).
  const resultPicks = choosing && isNarrowed;

  const listPane = (
    <div className="money-stack" ref={listRef}>
      {controls}
      {!isNarrowed && !todo && nightLine}
      {todo && (
        <Fold id="money:activity-todo" title="To look over" count={needCount || null} summary={folded}
          className="money-card" titleClassName="money-h2" headingId="money-todo" region
          aside={need.length > 0 && (
            <button type="button" className="btn money-quiet"
              onClick={() => { setCards(false); if (picking) stopPicking(); else setPicking(true); }}>
              {picking ? 'Done' : 'Select'}
            </button>
          )}>
          {nightLine}
          {need.length > 0 && (
            <>
              <div className="money-card-head">
                <p className="money-label">Need you · {needCount.toLocaleString('en-US')}</p>
                {!picking && (
                  <button type="button" className="btn money-quiet"
                    onClick={() => { setCards((on) => !on); setFront(null); }}>
                    {cards ? 'Show the list' : 'One at a time'}
                  </button>
                )}
                {picking && (
                  <button type="button" className="btn money-quiet" onClick={() => setPicked((was) => {
                    const now = new Set(was);
                    for (const tx of shown) (allShown ? now.delete(tx.id) : now.add(tx.id));
                    return now;
                  })}>
                    {allShown ? 'Clear these' : `Select these ${shown.length}`}
                  </button>
                )}
              </div>
              {cards && (
                <ReviewCards queue={queue} toGo={toGo} more={Boolean(review?.need_next)} onMore={showMoreNeed} busy={busy}
                  onApprove={approve} onApproveShop={(tx) => approve(tx, { shops: true })}
                  onChange={changeCategory} onSkip={skip} onDone={() => setCards(false)} />
              )}
              {!cards && (
                <ul className="money-rows">
                  {shown.map((tx) => (
                    <Row key={tx.id} tx={tx} onOpen={openTx} onLooked={markLooked} onApprove={approve}
                      onCategorize={openCat} catOpen={catTarget?.tx?.id === tx.id} showCatPill={wide} looking={lookingIds.has(tx.id)}
                      onPick={picking ? pick : undefined} picked={picked.has(tx.id)} selected={split && open?.id === tx.id}
                      press={menu.bind} bankText={bankText} />
                  ))}
                </ul>
              )}
              {/* Whenever fewer are drawn than need you: after a reload the
                  wave can be past the one page read, and the rest were out
                  of reach. */}
              {!cards && shown.length < needCount && (
                <button type="button" className="btn money-more" disabled={readingNeed} aria-busy={readingNeed || undefined}
                  onClick={showMoreNeed}>
                  {readingNeed ? 'Reading…'
                    : `Show ${Math.min(WAVE, needCount - shown.length)} more of ${needCount.toLocaleString('en-US')}`}
                </button>
              )}
              {picking && (
                <PickBar chosen={chosen} categories={names.categories} onAccept={accept} accepting={busy}
                  onDone={pickedDone} />
              )}
            </>
          )}
          {review.sorted.length > 0 && (
            <div className="money-card-head">
              <span className="money-dim">Sorted for you · {sortedCount.toLocaleString('en-US')}</span>
              <button type="button" className="btn" {...busyProps('sorted')} onClick={acceptSorted}>
                {busy === 'sorted' ? 'Saving…' : `Accept ${review.sorted.length}`}
              </button>
            </div>
          )}
          {summary?.unreviewed > 0 && (
            <div className="money-card-head">
              <span className="money-dim">New in all · {summary.unreviewed.toLocaleString('en-US')}</span>
              <button type="button" className="btn" {...busyProps('all')} onClick={markAll}>
                {busy === 'all' ? 'Saving…' : 'Mark all looked over'}
              </button>
            </div>
          )}
        </Fold>
      )}
      {said && (
        <p className="money-said" role="status">
          <span>{said}</span>
          {alwaysRule && !rulePreview && (
            <button type="button" className="btn money-quiet" {...busyProps('always-rule')}
              onClick={() => applyAlwaysRule(alwaysRule)}>
              {busy === 'always-rule' ? 'Checking…' : alwaysRule.label}
            </button>
          )}
          {undoStack.length > 0 && (() => {
            const top = undoStack.at(-1);
            const countSuffix = undoStack.length > 1 ? ` (${undoStack.length})` : '';
            const label = top?.label ? `Undo: ${top.label}${countSuffix}` : `Undo${countSuffix}`;
            return (
              <button type="button" className="btn" {...busyProps('undo')} onClick={undoLast}>
                {busy === 'undo' ? 'Undoing…' : label}
              </button>
            );
          })()}
        </p>
      )}
      {rulePreview && (
        <RulePreview
          preview={rulePreview.preview}
          to={rulePreview.rule.category.label || rulePreview.rule.category.name}
          busy={busy === 'always-rule'}
          onSave={(only) => run('always-rule', () => makeAlwaysRule(rulePreview.rule, only))}
          onCancel={() => setRulePreview(null)}
        />
      )}

      {error && <p className="money-error" role="alert">{error}</p>}
      {isNarrowed && <Summary summary={summary} onTag={(tag) => setFilters({ tag: String(tag) })} />}
      {isNarrowed && items?.length > 0 && (
        <div className="money-results-tools">
          {choosing ? (
            <>
              <button type="button" className="btn money-quiet" aria-pressed={mine.all} onClick={pickAll}>
                {mine.all ? 'Clear the selection' : `Select all ${(summary?.count ?? items.length).toLocaleString('en-US')}`}
              </button>
              <button type="button" className="btn money-quiet" onClick={stopChoosing}>Done</button>
            </>
          ) : (
            <button type="button" className="btn money-quiet" onClick={() => setChoosing(true)}>Select</button>
          )}
          {/* Activity filtered to one shop: its own sheet, a tap away. */}
          {filters.shop && !choosing && (
            <button type="button" className="btn money-quiet"
              onClick={() => openShop({ key: filters.shop, name: filters.shopname })}>Open shop</button>
          )}
        </div>
      )}
      {isNarrowed && summary?.unreviewed > 0 && (
        <button type="button" className="btn money-quiet" {...busyProps('all')} onClick={markAll}>
          {busy === 'all' ? 'Saving…'
            : `Mark ${summary.unreviewed === 1 ? 'it' : `all ${summary.unreviewed.toLocaleString('en-US')}`} looked over`}
        </button>
      )}

      {!items && waiting && <Pending label="Reading your purchases" />}
      {items && items.length === 0 && (
        isNarrowed
          ? <p className="money-dim">Nothing matches. <button type="button" className="money-link" onClick={clearAll}>Clear the filters</button></p>
          : <p className="money-dim">No purchases yet. The first sync can take a few minutes.</p>
      )}
      {byDate && days.map((day) => (
        <section key={day.date} className="money-day" aria-label={dayHeading(day.date, today)}>
          <h2 className="money-day-head">
            <span>{dayHeading(day.date, today)}</span>
            {day.spent > 0 && <span className="money-dim">{usd(day.spent)}</span>}
          </h2>
          <ul className="money-rows">
            {day.items.map((tx) => (
              <Row key={tx.id} tx={tx} onOpen={openTx} onLooked={markLooked} onApprove={approve} press={menu.bind}
                onCategorize={openCat} catOpen={catTarget?.tx?.id === tx.id} showCatPill={wide} looking={lookingIds.has(tx.id)}
                bankText={bankText} selected={split && open?.id === tx.id}
                onPick={resultPicks ? pickResult : undefined} picked={resultPicks && (mine.all || mine.ids.has(tx.id))} />
            ))}
          </ul>
        </section>
      ))}
      {!byDate && items && items.length > 0 && (
        <ul className="money-rows" aria-label={SORTS.find((s) => s.id === sort)?.label}>
          {items.map((tx) => (
            <Row key={tx.id} tx={tx} onOpen={openTx} onLooked={markLooked} onApprove={approve} withDate press={menu.bind}
              onCategorize={openCat} catOpen={catTarget?.tx?.id === tx.id} showCatPill={wide} looking={lookingIds.has(tx.id)}
              bankText={bankText} selected={split && open?.id === tx.id}
              onPick={resultPicks ? pickResult : undefined} picked={resultPicks && (mine.all || mine.ids.has(tx.id))} />
          ))}
        </ul>
      )}
      {next && (
        <button type="button" className="btn money-more" onClick={showOlder} disabled={readingOlder}
          aria-busy={readingOlder || undefined}>
          {byDate && sort === 'newest' ? 'Show older' : 'Show more'}
        </button>
      )}
      {resultPicks && (
        <PickBar chosen={mine.all ? [] : (items || []).filter((tx) => mine.ids.has(tx.id))}
          match={mine.all ? request(fromSearch(filterKey), words) : null} count={summary?.count ?? null}
          total={summary?.spent ?? 0} words={words}
          // The row the bar names the shop by: the first pick, or the list's first when all are.
          sample={mine.all ? (items || [])[0] || null : (items || []).find((tx) => mine.ids.has(tx.id)) || null}
          categories={names.categories} onDone={pickedDone} onOpenShop={openShop} />
      )}
    </div>
  );

  return (
    <>
      <ListDetail
        split={split}
        detailLabel="Purchase details"
        hasDetail={Boolean(open)}
        empty={<p className="ld-empty">Select a purchase to inspect or edit it here.</p>}
        list={listPane}
        detail={open && (
          <TransactionSheet inline key={`${open.id}|${opening}`} onLeaveReady={onLeaveReady} tx={open} onClose={() => { setOpen(null); setOpening(''); }}
            onChanged={changed} onRenamed={renamed} onShowShop={showShop} onOpenShop={openShop} onMerged={load} focus={opening} />
        )}
      />
      {!split && (
        <TransactionSheet key={open?.id || 'none'} tx={open} onClose={() => { setOpen(null); setOpening(''); }}
          onChanged={changed} onRenamed={renamed} onShowShop={showShop} onOpenShop={openShop} onMerged={load} focus={opening} />
      )}
      <ShopSheet shop={shopOpen} month={today.slice(0, 7)} onClose={() => setShopOpen(null)} onChanged={load}
        onSwitch={setShopOpen} />
      <RowMenu menu={menu} label={held ? `${txName(held)}: actions` : ''} items={() => menuItems(held)} />
      {catTarget && (
        <Suspense fallback={null}>
          <InlineCategory
            tx={catTarget.tx}
            categories={names.categories}
            anchor={catTarget.anchor}
            onClose={closeCat}
            onSaved={categorySaved}
            onApplyRule={applyAlwaysRule}
          />
        </Suspense>
      )}
    </>
  );
}
