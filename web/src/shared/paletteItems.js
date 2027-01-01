/**
 * What the command palette offers (phase 4.2; docs/specs/capture-and-search.md),
 * as plain data, so it can be tested without the dialog:
 *
 *   Go to  screens, sections and their tabs, with the G shortcuts beside them
 *   Find   things across every section, from /api/search
 *   Do     verbs: switch theme, add something, the shortcut sheet, …
 *
 * Empty, it shows what was picked recently, then the sections and Do. Typing narrows
 * Go to and Do by words (every word must start a word in the label, or appear
 * in it), and Find fills in from the server.
 */
import { SECTIONS } from './sections.js';
import { viewerStorage } from './viewer.js';
import { isPartner } from './viewer.js';

const RECENT_KEY = 'palette.recent';
const RECENT_MAX = 5;

// Words people type for a place that its label does not have.
const ALSO = {
  'go-kitchen-list': 'shopping list groceries',
  'go-kitchen-week': 'meal plan dinners',
  'go-dining': 'reservations tables',
  'go-dining-launchpad': 'release alarms',
  'go-city': 'events tonight concerts',
  'go-trip-book': 'reservations tickets',
  'go-career-tailor': 'resume cv',
  'go-money-recurring': 'bills subscriptions',
  'go-money-activity': 'transactions purchases',
  'go-money-spending': 'budget categories',
};

/** Every screen and tab the app has, each a Go to item. */
export function goItems() {
  const out = [
    { id: 'go-today', label: 'Today', href: '/today', keys: 'g t' },
    { id: 'go-search', label: 'Search', hint: 'and Add', href: '/search', keys: 'g s' },
    // The owner's own pages: closed to his partner (viewer.js).
    !isPartner() && { id: 'go-schedules', label: 'Schedules', href: '/schedules' },
    !isPartner() && { id: 'go-review', label: 'Weekly review', hint: 'Sunday, about ten minutes', href: '/review' },
    !isPartner() && { id: 'go-ai-log', label: 'AI log', hint: 'every model call', href: '/ai-log' },
    !isPartner() && { id: 'go-vitals', label: 'Speed', hint: 'how fast each screen opens', href: '/vitals' },
    !isPartner() && { id: 'go-widgets', label: 'Home Screen widgets', hint: 'SuperApp on the iPhone’s Home Screen', href: '/widgets' },
  ].filter(Boolean);
  for (const s of SECTIONS) {
    out.push({ id: `go-${s.id}`, label: s.name, href: s.path, keys: s.key ? `g ${s.key}` : '' });
    // The section's own tab row (sections.js), a holder like More by its
    // pages, and not the tab that is the section's own address.
    for (const tab of (s.tabs || []).flatMap((t) => t.pages || [t])) {
      const hash = tab.hash ?? `#${tab.id}`;
      if (!hash) continue;
      out.push({ id: `go-${s.id}-${tab.id}`, label: `${s.name}: ${tab.label}`, href: `${s.path}${hash}`, tab: true });
    }
  }
  return out.map((item) => ({ ...item, also: ALSO[item.id], group: 'Go to' }));
}

/** Verbs. `actions` comes from the shell, which owns the theme and the sheet. */
export function doItems(actions = {}) {
  return [
    !isPartner() && {
      id: 'do-add',
      label: 'Add something',
      hint: 'a link, a note, or say it',
      keys: 'n',
      href: '/search#add',
      ...(actions.openCapture ? { run: actions.openCapture } : {}),
    },
    !isPartner() && actions.sendHandoff && {
      id: 'do-handoff',
      label: 'Send this screen to other device',
      hint: 'Open this view on your Mac or iPhone',
      run: actions.sendHandoff,
    },
    actions.cycleTheme && { id: 'do-theme', label: 'Switch theme', hint: 'Auto, light, dark', also: 'display appearance colors', run: actions.cycleTheme },
    actions.showShortcuts && { id: 'do-keys', label: 'Show keyboard shortcuts', keys: '?', run: actions.showShortcuts },
  ].filter(Boolean).map((item) => ({ ...item, group: 'Do' }));
}

const SECTION_PATH = Object.fromEntries(SECTIONS.map((s) => [s.id, s.path]));
const SECTION_NAME = Object.fromEntries(SECTIONS.map((s) => [s.id, s.name]));

/** /api/search's answer as Find items, word matches before meaning. */
export function findItems(answer, limit = 8) {
  const out = [];
  for (const [section, rows] of Object.entries(answer?.results || {})) {
    for (const row of rows || []) {
      out.push({
        id: `find-${section}-${row.kind}-${row.title}`,
        label: row.title,
        hint: [SECTION_NAME[section] || section, row.subtitle].filter(Boolean).join(' · '),
        href: row.href || SECTION_PATH[section] || '/search',
        similar: row.how === 'meaning',
        group: 'Find',
      });
    }
  }
  out.sort((a, b) => Number(a.similar) - Number(b.similar));
  return out.slice(0, limit);
}

/** What to say when the search, or a part of it, could not be read; '' when all of it was. */
export function searchTrouble(answer) {
  if (!answer) return 'The search didn’t work, so only pages and actions are listed.';
  const names = Object.keys(answer.errors || {}).map((id) => SECTION_NAME[id] || id);
  return names.length ? `${new Intl.ListFormat('en-US').format(names)} could not be searched.` : '';
}

const fold = (text) => String(text || '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

/** Whether an item answers a query, and how well (lower is better), or null. */
export function score(item, query) {
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (!words.length) return 0;
  const label = fold(item.label);
  const hint = fold(`${item.hint || ''} ${item.also || ''}`);
  let total = 0;
  for (const w of words) {
    if (new RegExp(`(^|[^a-z0-9])${w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`).test(label)) total += 0;
    else if (label.includes(w)) total += 1;
    else if (hint.includes(w)) total += 2;
    else return null;
  }
  return total + (label.startsWith(words[0]) ? 0 : 0.5);
}

export function narrow(items, query) {
  return items
    .map((item, i) => ({ item, s: score(item, query), i }))
    .filter((x) => x.s != null)
    .sort((a, b) => a.s - b.s || a.i - b.i)
    .map((x) => x.item);
}

export function readRecent(storage = viewerStorage()) {
  try { return JSON.parse(storage?.getItem(RECENT_KEY) || '[]').filter((x) => typeof x === 'string'); } catch { return []; }
}

export function remember(id, storage = viewerStorage()) {
  if (!id || id.startsWith('find-')) return;
  try {
    storage?.setItem(RECENT_KEY, JSON.stringify([id, ...readRecent(storage).filter((x) => x !== id)].slice(0, RECENT_MAX)));
  } catch { /* recents are a convenience */ }
}

// Found by typing, and not in the empty list: they took the room of half the sections.
const OWN_PAGES = new Set(['go-schedules', 'go-review', 'go-ai-log', 'go-vitals', 'go-widgets']);

/** The palette's groups for a query: what the Combobox renders, in order. */
export function paletteGroups({ query = '', actions = {}, found = [], recent = readRecent() } = {}) {
  const go = goItems();
  const verbs = doItems(actions);
  if (!query.trim()) {
    const all = [...go, ...verbs];
    const recents = recent.map((id) => all.find((x) => x.id === id)).filter(Boolean)
      .map((x) => ({ ...x, group: 'Recent', id: `recent-${x.id}`, of: x.id }));
    return [
      { value: 'Recent', items: recents },
      { value: 'Go to', items: go.filter((x) => !OWN_PAGES.has(x.id) && !x.tab && !recent.includes(x.id)) },
      { value: 'Do', items: verbs.filter((x) => !recent.includes(x.id)) },
    ].filter((g) => g.items.length);
  }
  return [
    { value: 'Go to', items: narrow(go, query).slice(0, 6) },
    { value: 'Find', items: found },
    { value: 'Do', items: narrow(verbs, query) },
  ].filter((g) => g.items.length);
}
