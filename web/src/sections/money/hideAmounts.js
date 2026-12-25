import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { PRIVACY_EVENT } from '../../shared/moneyPrivacy.js';
import { viewerStorage } from '../../shared/viewer.js';

/**
 * Hide amounts (roadmap X16; YNAB added the same in Jun 2026): one tap on
 * the eye in Money's header blurs every amount, on this device only, and
 * Money blurs on its own whenever the app goes to the background, until it
 * is in front again, so the app switcher's picture and a glance over the
 * shoulder show no figures.
 *
 * One mechanism for every screen rather than a change in each component
 * (195 places write an amount, many inside sentences): while hidden, every
 * element inside Money (its page and its sheets, `.section-money`) whose
 * own text holds a dollar amount is marked `data-amt`, and the stylesheet
 * blurs what is marked. A MutationObserver marks what draws later.
 *
 * Screen readers: a blurred amount must not be read out. A marked element
 * with nothing to focus inside is `aria-hidden`; a button or link whose
 * words hold an amount gets those words as its label with "hidden amount"
 * in place of each figure. Both are put back exactly when amounts show.
 * Only attributes this file set are ever removed.
 *
 * The background blur is coarser and faster: one attribute on <html>
 * (`data-money-away`) that the stylesheet uses to blur Money whole, since
 * the snapshot may be taken before anything else could run.
 */

const KEY = 'super-app:money-hide-amounts';
const listeners = new Set();
let hidden = null;

// "$12", "−$1,204.50", "+$3": a dollar sign and a digit. And what a holding is counted in
// (review Nov 15): "5 shares", "0.25 BTC" (a coin's ticker, where its words end).
const COUNT = String.raw`\d[\d,]*(?:\.\d+)?\s(?:shares?\b|[A-Z]{2,6}(?=\s*(?:$|[·,)])))`;
const AMOUNT = new RegExp(String.raw`[−-]?\+?\$\s?\d(?:[\d,]*\d)?(?:\.\d+)?|` + COUNT, 'g');
const HAS_AMOUNT = new RegExp(String.raw`\$\s?\d|` + COUNT);
// Fields that hold a figure (a cushion, a target) and menus that list one (Funded by's
// balances): their value is no text node, so they are marked as fields (review Nov 15).
const AMOUNT_FIELD = 'input[inputmode="decimal"], input[type="number"]';
const FOCUSABLE = 'a[href], button, input, select, textarea, [tabindex]';
const SKIP = new Set(['SCRIPT', 'STYLE', 'TITLE', 'OPTION', 'TEXTAREA']);

function storage() {
  try {
    return viewerStorage() || null;
  } catch {
    return null;
  }
}

function read() {
  if (hidden === null) {
    try {
      hidden = storage()?.getItem(KEY) === 'on';
    } catch {
      hidden = false;
    }
  }
  return hidden;
}

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Hide or show amounts on this device. */
export function setHidden(on) {
  hidden = Boolean(on);
  try {
    if (hidden) storage()?.setItem(KEY, 'on'); else storage()?.removeItem(KEY);
  } catch {
    /* Private browsing or storage full: still hidden for this visit. */
  }
  for (const fn of listeners) fn();
  globalThis.dispatchEvent?.(new Event(PRIVACY_EVENT));
}

/** For tests: forget the choice. */
export function resetHidden() {
  hidden = null;
  try {
    storage()?.removeItem(KEY);
  } catch {
    /* Nothing stored. */
  }
  for (const fn of listeners) fn();
  globalThis.dispatchEvent?.(new Event(PRIVACY_EVENT));
}

/** Words with each amount said as "hidden amount". */
export const scrub = (text) => String(text || '').replace(AMOUNT, 'hidden amount');

function ownText(el) {
  let out = '';
  for (const node of el.childNodes) if (node.nodeType === 3) out += node.nodeValue;
  return out;
}

function mark(el) {
  if (el.hasAttribute('data-amt')) {
    // A control whose words React changed since it was marked ("Show 25 more of $1,204" to
    // "…of $980") is named from its words as they are now: the label kept the old words until
    // amounts showed again (review Nov 20). Equal, nothing is set, so the observer settles.
    if (el.hasAttribute('data-amt-label')) {
      const now = scrub(el.textContent).trim();
      if (el.getAttribute('aria-label') !== now) el.setAttribute('aria-label', now);
    }
    return;
  }
  el.setAttribute('data-amt', '');
  const focusable = el.matches(FOCUSABLE);
  if (focusable) {
    // A control keeps its place in the order; only its name changes.
    if (!el.hasAttribute('aria-label')) {
      el.setAttribute('aria-label', scrub(el.textContent).trim());
      el.setAttribute('data-amt-label', '');
    }
  } else if (!el.hasAttribute('aria-hidden') && !el.querySelector(FOCUSABLE)) {
    el.setAttribute('aria-hidden', 'true');
    el.setAttribute('data-amt-aria', '');
  }
}

// A chart's own words (an SVG's <title>, its name and its tooltip): hidden from neither by a blur or
// aria-hidden, since the chart is named by them. So the words themselves change, and are put back.
const CHART_WORDS = 'svg title, svg desc';

function markChart(el) {
  const words = el.textContent;
  el.setAttribute('data-amt-words', words);
  el.firstChild.nodeValue = scrub(words);
}

function unmarkChart(el) {
  const words = el.getAttribute('data-amt-words');
  // Not if the chart has other words by now.
  if (el.firstChild && el.textContent === scrub(words)) el.firstChild.nodeValue = words;
  el.removeAttribute('data-amt-words');
}

// A field is blurred only: its label is its own, and nothing inside it to hide from a reader.
function markField(el) {
  if (el.hasAttribute('data-amt')) return;
  el.setAttribute('data-amt', '');
}

function unmark(el) {
  if (el.hasAttribute('data-amt-label')) el.removeAttribute('aria-label');
  if (el.hasAttribute('data-amt-aria')) el.removeAttribute('aria-hidden');
  el.removeAttribute('data-amt');
  el.removeAttribute('data-amt-label');
  el.removeAttribute('data-amt-aria');
}

function roots(doc) {
  return [...doc.querySelectorAll('.section-money')];
}

/** Mark every element in Money whose own text holds an amount; returns how many. */
export function markAll(doc = globalThis.document) {
  if (!doc) return 0;
  let n = 0;
  for (const root of roots(doc)) {
    for (const el of root.querySelectorAll('*')) {
      if (SKIP.has(el.tagName) || el.closest('[data-amt-keep]')) continue;
      if (el.matches(CHART_WORDS)) {
        if (el.childNodes.length === 1 && HAS_AMOUNT.test(el.textContent)) {
          markChart(el);
          n += 1;
        }
      } else if (el.matches(AMOUNT_FIELD)
        || (el.tagName === 'SELECT' && [...el.options].some((o) => HAS_AMOUNT.test(o.textContent)))) {
        markField(el);
        n += 1;
      } else if (HAS_AMOUNT.test(ownText(el))) {
        mark(el);
        n += 1;
      } else if (el.hasAttribute('aria-label') && !el.hasAttribute('data-amt-label')
        && HAS_AMOUNT.test(el.getAttribute('aria-label'))) {
        // "Groceries: $420, see its year": a label that says the figure.
        el.setAttribute('data-amt-was', el.getAttribute('aria-label'));
        el.setAttribute('aria-label', scrub(el.getAttribute('aria-label')));
        n += 1;
      }
    }
  }
  return n;
}

/** Put back everything markAll changed. */
export function unmarkAll(doc = globalThis.document) {
  if (!doc) return;
  for (const el of doc.querySelectorAll('[data-amt]')) unmark(el);
  for (const el of doc.querySelectorAll('[data-amt-words]')) unmarkChart(el);
  for (const el of doc.querySelectorAll('[data-amt-was]')) {
    el.setAttribute('aria-label', el.getAttribute('data-amt-was'));
    el.removeAttribute('data-amt-was');
  }
}

/**
 * [hidden, toggle] for this device; while Money is open, keeps the marks in
 * step with the screen and blurs Money whenever the app is in the background.
 */
export function useHideAmounts() {
  const on = useSyncExternalStore(subscribe, read, read);

  useEffect(() => {
    const doc = globalThis.document;
    if (!doc) return undefined;
    const root = doc.documentElement;
    const away = () => {
      if (doc.visibilityState === 'hidden') root.setAttribute('data-money-away', '');
      else root.removeAttribute('data-money-away');
    };
    doc.addEventListener('visibilitychange', away);
    // pagehide too: Safari can skip visibilitychange when a Home Screen app is swiped away.
    globalThis.addEventListener?.('pagehide', away);
    return () => {
      doc.removeEventListener('visibilitychange', away);
      globalThis.removeEventListener?.('pagehide', away);
      root.removeAttribute('data-money-away');
    };
  }, []);

  useEffect(() => {
    const doc = globalThis.document;
    if (!doc) return undefined;
    const root = doc.documentElement;
    if (!on) {
      root.removeAttribute('data-money-hide');
      unmarkAll(doc);
      return undefined;
    }
    root.setAttribute('data-money-hide', '');
    markAll(doc);
    let frame = 0;
    const later = globalThis.requestAnimationFrame || ((fn) => setTimeout(fn, 16));
    const cancel = globalThis.cancelAnimationFrame || clearTimeout;
    const observer = typeof MutationObserver === 'function' ? new MutationObserver(() => {
      if (frame) return;
      frame = later(() => { frame = 0; markAll(doc); });
    }) : null;
    // aria-label too: a label React rewrites with a new figure is scrubbed again.
    observer?.observe(doc.body, {
      subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['aria-label'],
    });
    return () => {
      observer?.disconnect();
      if (frame) cancel(frame);
      root.removeAttribute('data-money-hide');
      unmarkAll(doc);
    };
  }, [on]);

  const toggle = useCallback(() => setHidden(!read()), []);
  return [on, toggle];
}
