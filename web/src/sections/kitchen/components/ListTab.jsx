import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api.js';
import { useLocalDay } from '../../../shared/store/clock.js';
import { personLabel } from '../people.js';
import { weekWindow } from '../week.js';
import SwipeRow from '../../../shared/SwipeRow.jsx';

/**
 * The List: one shopping list, shared by the two cooks (docs/specs/recipe-box.md, List).
 *
 * Built from the week's planned meals on the server, each scaled by its
 * servings and added up across meals where the units agree, less the pantry;
 * plus anything typed in ("paper towels"). Grouped by aisle in store order.
 * A check is item by item, so two phones in one shop both land. A checked
 * line fades and sinks to the bottom of its aisle.
 *
 * Both phones see the other's checks: the list reads again every few seconds
 * while it is on screen, and whenever the app comes back to the front.
 *
 * Looking never builds (review, Nov 15 2026). The list is shared, so opening
 * it for another week on one phone used to rebuild it under the other phone in
 * the shop and take its checked lines away. Only a list never built is built
 * without asking; another week is offered, and replaces the list only when the
 * person says so (the server refuses it otherwise).
 *
 * The weeks start today, so a list made on Sunday soon stops short of the week
 * it was for. "Open the list" on a week adds the days a list that overlaps it
 * lacks: the same list, its checks kept unless an added day needs the thing too.
 */

export const POLL_MS = 8000;
const KEEP = 'keep';                                // "Keep this list": stop offering another week

// Writes in flight, so a poll that answers mid-write does not undo them on
// screen. Module-level rather than a ref: there is one List on screen at a
// time, and the row handlers that touch it are passed down as props, which
// the hooks lint reads as a ref used during render.
// `writes` counts every write begun: a poll that left before one started and
// answers after it finished carries the list from before it (review, Nov 15).
let inFlight = 0;
let writes = 0;
const startWrite = () => { inFlight += 1; writes += 1; };
const endWrite = () => { inFlight = Math.max(0, inFlight - 1); };
const writingNow = () => inFlight > 0;

function sortItems(items, aisles) {
  const order = new Map((aisles || []).map((a, i) => [a, i]));
  return [...items].sort((a, b) => (order.get(a.aisle) ?? 99) - (order.get(b.aisle) ?? 99)
    || Number(a.checked) - Number(b.checked)
    || a.name.localeCompare(b.name));
}

/** 0 when the list covers today, 1 when it starts later, else null: which chip it is. */
function whichWeek(win, today) {
  if (!win || win.end < today) return null;
  return win.start <= today ? 0 : 1;
}

const covers = (win, week) => win.start <= week.start && win.end >= week.end;

/** The list with the days it lacks of a week it overlaps, less those that are over; else null. */
function carriedOn(win, offset, now = new Date()) {
  const week = weekWindow(offset, now);
  const today = weekWindow(0, now).start;
  if (offset < 0 || covers(win, week) || win.start > week.end || win.end < week.start) return null;
  const first = win.start < week.start ? win.start : week.start;
  return { start: first > today ? first : today, end: win.end > week.end ? win.end : week.end };
}

/** What opening the list for a week adds to it, or null; no week named adds nothing. */
const lacking = (win, offset) => (offset == null ? null : carriedOn(win, offset));

function shortDate(isoDate) {
  return new Date(`${isoDate}T12:00:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
}

/** The list as text to paste or share: what is left, by aisle. */
export function listAsText(listing) {
  const out = [];
  let aisle = null;
  for (const item of sortItems(listing.items, listing.aisles)) {
    if (item.checked) continue;
    if (item.aisle !== aisle) {
      aisle = item.aisle;
      if (out.length) out.push('');
      out.push(aisle);
    }
    out.push(`- ${item.text}`);
  }
  const head = listing.window
    ? `Shopping list, ${shortDate(listing.window.start)} to ${shortDate(listing.window.end)}`
    : 'Shopping list';
  return `${head}\n\n${out.join('\n')}`;
}

export default function ListTab({ toast, weekOffset = null }) {
  const [listing, setListing] = useState(null);
  const [error, setError] = useState(null);
  const [adding, setAdding] = useState('');
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(null);           // the id whose details are showing
  const [copied, setCopied] = useState(false);
  const [asked, setAsked] = useState(null);         // a week offset chosen and waiting for Replace, or KEEP
  const built = useRef(false);
  const [settled, setSettled] = useState(false);    // the build that opening it asks for is over, or none was needed
  const today = useLocalDay();

  const take = useCallback((body) => {
    const next = body?.list || body;
    if (next?.items) setListing(next);
  }, []);

  const read = useCallback(async () => {
    if (writingNow()) return;
    const before = writes;
    try {
      const got = await api.getShopping();
      if (!writingNow() && writes === before) {
        setListing(got);
        setError(null);
        if (got.window && !lacking(got.window, weekOffset)) setSettled(true);
      }
    } catch (err) {
      setError(err.message || 'Could not read the list');
    }
  }, [weekOffset]);

  // `{ start, end }`: the list's own week to bring up to date, or, with
  // `replace`, another week to make it for instead.
  const build = useCallback(async ({ start, end }, { replace = false } = {}) => {
    setBusy(true);
    startWrite();
    try {
      take(await api.buildShopping(start, end, { replace }));
      setAsked(null);
    } catch (err) {
      if (err.status === 409) {
        take(err.body);                       // the other phone made it for another week
        toast?.('The list was changed to another week on the other phone. Showing it as it is now.');
      } else {
        toast?.(err.message || 'Could not build the list');
      }
    } finally {
      endWrite();
      setBusy(false);
      setSettled(true);
    }
  }, [take, toast]);

  useEffect(() => { read(); }, [read]);

  // A list never built is built, once, without asking: there is nothing on it
  // to lose. It is for the week the Week tab was showing ("Open the list"), or
  // this one. A list already built is never rebuilt by looking at it.
  useEffect(() => {
    if (!listing || settled || built.current) return;
    built.current = true;
    build((listing.window && lacking(listing.window, weekOffset)) || weekWindow(weekOffset ?? 0));
  }, [listing, settled, build, weekOffset]);

  // The other phone's checks: every few seconds while visible, and on return.
  useEffect(() => {
    const visible = () => typeof document === 'undefined' || document.visibilityState !== 'hidden';
    const timer = setInterval(() => { if (visible()) read(); }, POLL_MS);
    const back = () => { if (visible()) read(); };
    document.addEventListener('visibilitychange', back);
    window.addEventListener('focus', back);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', back);
      window.removeEventListener('focus', back);
    };
  }, [read]);

  // `again`: an Undo, whose failure goes to the toast, which offers it again.
  const write = async (call, { optimistic, failed, again = false } = {}) => {
    startWrite();
    let reread = false;
    if (optimistic) setListing((l) => (l ? optimistic(l) : l));
    try {
      const body = await call();
      take(body);
      return body;
    } catch (err) {
      if (err.status === 404 || err.status === 409) {
        take(err.body);                       // the list as it is now
        toast?.(err.status === 404 ? 'That was already taken off the list.' : 'Changed on the other phone. Showing it as it is now.');
      } else {
        reread = true;
        if (again) throw err;
        toast?.(err.message || failed || 'Could not save that');
      }
      return null;
    } finally {
      endWrite();
      // Once the write is over: a read asked for during it did nothing, so the tick that
      // failed stayed on screen until the next poll (review, Dec 24 2026).
      if (reread) read();
    }
  };

  const setItem = (id, changes) => (l) => ({ ...l, items: l.items.map((i) => (i.id === id ? { ...i, ...changes } : i)) });

  const toggle = (item) => write(
    () => api.patchShoppingItem(item.id, { checked: !item.checked, was: { checked: item.checked } }),
    { optimistic: setItem(item.id, { checked: !item.checked, checkedBy: item.checked ? null : 'self' }), failed: 'Could not check that off' },
  );

  const takeOff = async (item, words) => {
    const done = await write(() => api.removeShoppingItem(item.id), {
      optimistic: (l) => ({ ...l, items: l.items.filter((i) => i.id !== item.id) }),
    });
    if (done) toast?.(words, { label: 'Undo', run: () => write(() => api.restoreShopping([item.id]), { again: true }) });
  };

  const moveAisle = (item, aisle) => write(
    () => api.patchShoppingItem(item.id, { aisle, was: { aisle: item.aisle } }),
    { optimistic: setItem(item.id, { aisle }), failed: 'Could not move that' },
  );

  const add = async (e) => {
    e.preventDefault();
    const text = adding.trim();
    if (!text) return;
    setAdding('');
    const done = await write(() => api.addShoppingItem(text), { failed: 'Could not add that' });
    if (!done) setAdding(text);
  };

  const items = useMemo(() => (listing ? sortItems(listing.items, listing.aisles) : []), [listing]);
  const checked = items.filter((i) => i.checked);
  const left = items.length - checked.length;

  const clearChecked = async () => {
    const ids = checked.map((i) => i.id);
    const done = await write(() => api.clearCheckedShopping(ids), {
      optimistic: (l) => ({ ...l, items: l.items.filter((i) => !ids.includes(i.id)) }),
    });
    if (done) {
      const n = done.cleared ?? ids.length;
      toast?.(`Cleared ${n} checked item${n === 1 ? '' : 's'}`, { label: 'Undo', run: () => write(() => api.restoreShopping(ids), { again: true }) });
    }
  };

  const share = async () => {
    const text = listAsText({ ...listing, items });
    if (navigator.share) {
      try { await navigator.share({ title: 'Shopping list', text }); return; } catch (err) {
        if (err?.name === 'AbortError') return;              // closed the share sheet: nothing to do
      }
    }
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard access is refused outside a secure context (a plain-http LAN
      // address); a prompt keeps the list reachable rather than failing silently.
      window.prompt('Copy the list:', text);
    }
  };

  if (!listing) {
    return <div className="listtab"><p className="emptyhint">{error || 'Reading the list…'}</p></div>;
  }

  const win = listing.window;
  const which = whichWeek(win, today);
  // Another week, chosen on the chips or opened from the Week tab: offered,
  // never built until the person says to replace the list.
  const offset = asked === KEEP ? null : asked ?? weekOffset;
  const lacks = Boolean(win && settled && offset != null && !covers(win, weekWindow(offset)));
  // Left open past midnight, or the build failed: days to add, with nothing to replace.
  const longer = lacks ? carriedOn(win, offset) : null;
  const other = lacks && !longer ? weekWindow(offset) : null;
  const choose = (picked) => {
    const more = carriedOn(win, picked);
    if (more) build(more);
    else setAsked(picked);
  };
  const groups = [];
  for (const item of items) {
    const last = groups[groups.length - 1];
    if (last && last.aisle === item.aisle) last.items.push(item);
    else groups.push({ aisle: item.aisle, items: [item] });
  }

  return (
    <div className="listtab">
      <div className="listhead">
        <div className="listweek" role="group" aria-label="Which week the list is for">
          {[['This week', 0], ['Next week', 1]].map(([label, offset]) => (
            <button key={offset} type="button" className="chip" aria-pressed={which === offset || Boolean(win && covers(win, weekWindow(offset)))}
              disabled={busy} onClick={() => choose(offset)}>{label}</button>
          ))}
        </div>
        <p className="listcount" aria-live="polite">
          {win ? `${shortDate(win.start)} – ${shortDate(win.end)} · ` : ''}
          {left} to get{checked.length ? `, ${checked.length} checked` : ''}
        </p>
      </div>

      {other && (
        <div className="liststale" role="status">
          <span>
            This list is for {shortDate(win.start)} – {shortDate(win.end)}. Making it
            for {shortDate(other.start)} – {shortDate(other.end)} replaces it on both phones,
            checked lines too.
          </span>
          <button type="button" className="btn" disabled={busy} onClick={() => build(other, { replace: true })}>
            {busy ? 'Making it…' : 'Replace the list'}
          </button>
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setAsked(KEEP)}>
            Keep this list
          </button>
        </div>
      )}

      {longer && !busy && (
        <div className="liststale" role="status">
          <span>This list stops at {shortDate(win.end)}.</span>
          <button type="button" className="btn" onClick={() => build(longer)}>Add the missing days</button>
        </div>
      )}

      {listing.stale && win && (
        <div className="liststale" role="status">
          <span>The week&rsquo;s meals or the pantry changed since this list was made.</span>
          <button type="button" className="btn" disabled={busy} onClick={() => build(win)}>
            {busy ? 'Updating…' : 'Update the list'}
          </button>
        </div>
      )}

      <form className="listadd" onSubmit={add}>
        <label>
          <span className="visually-hidden">Add to the list</span>
          <input value={adding} placeholder="Add something: paper towels, 2 lemons…" autoComplete="off"
            enterKeyHint="done" onChange={(e) => setAdding(e.target.value)} />
        </label>
        <button type="submit" className="btn" disabled={!adding.trim()}>Add</button>
      </form>

      {items.length === 0 ? (
        <p className="emptyhint">
          {listing.meals === 0
            ? 'Nothing planned for this week yet. Plan a meal on This week and its ingredients land here, or add something above.'
            : 'Nothing to get: the pantry has everything these meals need.'}
        </p>
      ) : (
        groups.map((group) => (
          <section key={group.aisle} className="listaisle" aria-label={group.aisle}>
            <h2 className="listaisle-title">{group.aisle}</h2>
            <ul>
              {group.items.map((item) => (
                <ListRow key={item.id} item={item} aisles={listing.aisles}
                  open={open === item.id} onOpen={() => setOpen((o) => (o === item.id ? null : item.id))}
                  onToggle={() => toggle(item)} onMove={(aisle) => moveAisle(item, aisle)}
                  onTakeOff={() => takeOff(item, item.source === 'plan' ? `${item.name}: you have it` : `Removed ${item.name}`)} />
              ))}
            </ul>
          </section>
        ))
      )}

      {listing.alreadyHave > 0 && items.length > 0 && (
        <p className="emptyhint">{listing.alreadyHave} more ingredient{listing.alreadyHave === 1 ? '' : 's'} already in the pantry.</p>
      )}
      {listing.withoutRecipe?.length > 0 && (
        <p className="emptyhint">
          No ingredients for {listing.withoutRecipe.join(', ')}: planned as an idea rather than a recipe.
        </p>
      )}

      {items.length > 0 && (
        <div className="listfoot">
          <button type="button" className="btn" onClick={share}>
            {copied ? 'Copied' : navigator.share ? 'Share' : 'Copy'}
          </button>
          {checked.length > 0 && (
            <button type="button" className="btn btn-ghost" onClick={clearChecked}>
              Clear checked ({checked.length})
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function ListRow({ item, aisles, open, onOpen, onToggle, onMove, onTakeOff }) {
  const who = item.checked && item.checkedBy && item.checkedBy !== 'self' ? personLabel(item.checkedBy) : null;
  const takeOffLabel = item.source === 'plan' ? 'Have it' : 'Remove';
  return (
    <li className={`listrow${item.checked ? ' done' : ''}`}>
      <SwipeRow label={item.text} alsoInRow onSwipeRight={onToggle}
        actions={[{ label: takeOffLabel, onAct: onTakeOff, tone: item.source === 'plan' ? undefined : 'critical' }]}>
        <div className="listline">
          <button type="button" role="checkbox" aria-checked={item.checked} className="listcheck" onClick={onToggle}>
            <span className="listbox" aria-hidden="true">{item.checked ? '✓' : ''}</span>
            <span className="listtext">
              <span className="listname">{item.text}</span>
              {item.forMeals.length > 0 && <span className="listfor">For {item.forMeals.join(' · ')}</span>}
              {who && who !== 'You' && <span className="listfor">Checked by {who}</span>}
            </span>
          </button>
          <button type="button" className="listmore" aria-expanded={open}
            aria-label={`${open ? 'Hide' : 'Show'} details for ${item.text}`} onClick={onOpen}>⋯</button>
        </div>
        {open && (
          <div className="listdetail">
            {item.lines.length > 0 && (
              <ul className="listlines">
                {item.lines.map((l, n) => (
                  <li key={n}><span>{l.line}</span>{l.meal && <span className="listfor"> · {l.meal}</span>}</li>
                ))}
              </ul>
            )}
            <label className="listaislepick">
              <span>Aisle</span>
              <select value={item.aisle} onChange={(e) => onMove(e.target.value)}>
                {aisles.map((a) => <option key={a} value={a}>{a}</option>)}
              </select>
            </label>
            <button type="button" className="btn btn-ghost" onClick={onTakeOff}>{takeOffLabel}</button>
          </div>
        )}
      </SwipeRow>
    </li>
  );
}
