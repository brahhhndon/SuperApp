import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router';
import { sectionForPath } from './sections.js';
import { publishTabs } from './sidebar.js';
import { viewerStorage } from './viewer.js';

/**
 * A section's own tabs (docs/specs/navigation-and-objects.md, "Local
 * navigation: SectionTabs"): one look in every section — sentence case, the
 * chosen one underlined and heavier — and the chosen tab in the address, so a
 * refresh, Back or a link lands on it (CLAUDE.md rule 7). Five at most, and
 * no overflow carousel (DESIGN.md §6): every section's set fits a 393pt phone
 * at the iPhone's default text size, and a larger one wraps rather than
 * hiding a tab off the edge.
 *
 * - `tabs`: `{ id, label, count?, href? }`. With `href` a tab is a link (it
 *   can open in a new browser tab), and a plain press still goes through
 *   `onChoose`: Date Night's screens.
 * - `className`: the section's layout only (Trip pins its row under the bar).
 *
 * In a section it also hands the same tabs to the desktop sidebar's second
 * level (sidebar.js), which shows them in its place from --large while the
 * sidebar is open (shell.css).
 *
 * Below --large the row sticks under the app's bar in every section, as Trip's
 * always did, and tucks behind the bar while the page scrolls down (Shell's
 * useTabsAway; shell.css): with the row at the top of the page only, moving
 * between a section's tabs meant scrolling all the way back up first (the owner,
 * Nov 24). Its height is published as `--section-tabs-h`, so a section's own
 * sticky bar can sit under it.
 */
export default function SectionTabs({ label, tabs, current, onChoose, className = '' }) {
  usePublish(label, tabs, current, onChoose);
  const ref = useTabsHeight();
  return (
    <nav ref={ref} className={`section-tabs${className ? ` ${className}` : ''}`} aria-label={label} data-scroll-hint>
      {tabs.map((t) => {
        const on = current === t.id;
        const body = (
          <>
            {t.label}
            {t.count > 0 && <span className="section-tab-count">{t.count}</span>}
          </>
        );
        return t.href ? (
          <a key={t.id} href={t.href} className={`section-tab${on ? ' is-on' : ''}`}
            aria-current={on ? 'page' : undefined}
            onClick={(event) => {
              if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button === 1) return;
              event.preventDefault();
              onChoose(t.id);
            }}>
            {body}
          </a>
        ) : (
          <button key={t.id} type="button" className={`section-tab${on ? ' is-on' : ''}`}
            aria-current={on ? 'page' : undefined} onClick={() => onChoose(t.id)}>
            {body}
          </button>
        );
      })}
    </nav>
  );
}

/** The row's height as `--section-tabs-h` on the root while it is drawn. */
function useTabsHeight() {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const el = ref.current;
    const root = globalThis.document?.documentElement;
    if (!el || !root) return undefined;
    const publish = () => root.style.setProperty('--section-tabs-h', `${Math.round(el.getBoundingClientRect().height)}px`);
    publish();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(publish);
    observer?.observe(el);
    return () => {
      observer?.disconnect();
      root.style.removeProperty('--section-tabs-h');
    };
  }, []);
  return ref;
}

/**
 * Publish this set to the sidebar while it is drawn, when it belongs to the
 * section the address is in (not a specimen on /__states). Re-published only
 * when what it shows changes; the handler is read through a ref so the
 * sidebar always calls the current one.
 */
function usePublish(label, tabs, current, onChoose) {
  const choose = useRef(onChoose);
  useEffect(() => { choose.current = onChoose; });
  const shown = JSON.stringify(tabs.map((t) => [t.id, t.label, t.count || 0, t.href || '']));
  useEffect(() => {
    const section = sectionForPath(globalThis.location?.pathname || '');
    if (!section) return undefined;
    return publishTabs({
      section: section.id,
      label,
      current,
      tabs: JSON.parse(shown).map(([id, text, count, href]) => ({ id, label: text, count, href })),
      choose: (id) => choose.current?.(id),
    });
  }, [label, current, shown]);
}

function fromHash(hash, ids) {
  const id = String(hash || '').replace(/^#/, '');
  return ids.includes(id) ? id : null;
}

/**
 * The chosen tab, kept in the address as `#id`.
 *
 * Read from the hash on arrival, else the last one chosen on this device
 * (`storageKey`, optional), else the first. Followed again whenever the
 * router moves — a link from Needs-you to `/kitchen#week` while the Recipe
 * Box is already open — which a `hashchange` listener alone misses, because
 * the router moves with pushState (the trip's "Open the trip", Oct 25).
 * Choosing replaces the address rather than adding an entry: tabs are not
 * places to go Back through.
 */
export function useHashTab(ids, { storageKey = '', fallback = ids[0] } = {}) {
  const location = useLocation();
  const [tab, setTab] = useState(() => {
    const hashed = fromHash(globalThis.location?.hash, ids);
    if (hashed) return hashed;
    try {
      const kept = storageKey ? viewerStorage()?.getItem(storageKey) : null;
      if (ids.includes(kept)) return kept;
    } catch { /* a remembered tab is a convenience */ }
    return fallback;
  });
  const key = ids.join(',');

  useEffect(() => {
    const hashed = fromHash(location.hash, key.split(','));
    if (hashed) setTab(hashed);
  }, [location.key, location.hash, key]);

  const choose = useCallback((id) => {
    setTab(id);
    try { if (storageKey) viewerStorage()?.setItem(storageKey, id); } catch { /* convenience only */ }
    try {
      const { pathname, search } = globalThis.location;
      globalThis.history?.replaceState(globalThis.history.state, '', `${pathname}${search}#${id}`);
    } catch { /* the tab still changes */ }
  }, [storageKey]);

  return [tab, choose];
}
