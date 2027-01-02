import { canSee } from './viewer.js';

// The sections, in the order they appear in the nav.
//
// One list, read by the router, the nav and the shell's theming. Adding a
// section should mean adding a row here, not touching three files.
//
// `tabs` is each section's tab row, in its order: what its SectionTabs draw
// (and so the sidebar's second level) and what the command palette offers as
// "Section: Tab". One list for both, so the palette cannot fall out of step
// again as it did when Date Night and Career reordered theirs (Nov 6). A tab's
// address is `#id`, except where `hash` says otherwise; a tab with `pages`
// holds those pages (Career's More, Date Night's Restaurants), which the
// palette lists in its place.

const EVERY_SECTION = [
  {
    id: 'dining',
    key: 'd',            // G then this letter goes here (Shortcuts.jsx)
    path: '/dining',
    name: 'Date Night',
    tagline: 'Which evenings are free, and what you can still get.',
    icon: 'dining',
    tabs: [
      { id: 'tracker', hash: '', label: 'Tracker' },
      // The airport board (2026-11-14): Drops | Nights, Drop mode, the Missed flow.
      // Launch opens from a button beside a release, and Discoveries from a switch
      // inside Restaurants; both were tabs until 2027-01-01. Their addresses stay.
      { id: 'board', label: 'Board', pages: [{ id: 'board', label: 'Board' }, { id: 'launchpad', label: 'Launch' }] },
      { id: 'admin', label: 'Restaurants', pages: [{ id: 'admin', label: 'Restaurants' }, { id: 'discoveries', label: 'Discoveries' }] },
    ],
  },
  {
    id: 'kitchen',
    key: 'r',            // G then this letter goes here (Shortcuts.jsx)
    path: '/kitchen',
    name: 'Recipe Box',
    short: 'Recipes',
    tagline: 'One box, two cooks, one kitchen.',
    icon: 'food',
    tabs: [
      { id: 'box', label: 'Box' },
      { id: 'make', label: 'Make something' },
      { id: 'week', label: 'This week' },
      { id: 'list', label: 'List' },
    ],
  },
  {
    id: 'city',
    key: 'n',            // G then this letter goes here (Shortcuts.jsx)
    path: '/city',
    name: 'NYC Today',
    short: 'NYC',
    tagline: "What's actually happening in the neighborhood.",
    icon: 'city',
  },
  {
    id: 'career',
    key: 'c',            // G then this letter goes here (Shortcuts.jsx)
    path: '/career',
    name: 'Career',
    tagline: 'One record of what you actually did.',
    icon: 'career',
    // The record, then Tailor and Coach (docs/specs/career.md), then Talks;
    // Compare and Identity share More (2026-11-06).
    tabs: [
      { id: 'history', label: 'History' },
      { id: 'tailor', label: 'Tailor' },
      { id: 'coach', label: 'Coach' },
      { id: 'talks', label: 'Talks' },
      { id: 'more', label: 'More', pages: [{ id: 'compare', label: 'Compare' }, { id: 'identity', label: 'Identity' }] },
    ],
  },
  {
    id: 'trip',
    path: '/trip',
    name: 'Trip',
    tagline: 'The plan from Notion, checked against the places in it.',
    icon: 'trip',
    tabs: [
      { id: 'plan', label: 'Plan' },
      { id: 'explore', label: 'Explore' },
      { id: 'book', label: 'Book' },
      { id: 'muertos', label: 'Muertos' },
      { id: 'more', label: 'More' },
    ],
  },
  {
    id: 'money',
    key: 'm',            // G then this letter goes here (Shortcuts.jsx)
    path: '/money',
    name: 'Money',
    tagline: 'What is safe to spend, and where it went.',
    icon: 'money',
    tabs: [
      { id: 'overview', label: 'Overview' },
      { id: 'activity', label: 'Activity' },
      { id: 'spending', label: 'Spending' },
      { id: 'recurring', label: 'Recurring' },
      { id: 'settings', label: 'Settings' },
    ],
  },
];

// What the person looking may open (viewer.js, from GET /api/me): the owner has every
// section; his partner has all but Career. Read once, as this module loads, from the
// person and list this device last had (viewer.js); main.jsx reloads the page when the
// server's answer changes either before anything is drawn, so a section she may not open is
// never in her dock, sidebar, palette, search, shortcuts or routes, and its code is
// never fetched. The server refuses her anyway; this is so she is not shown a door.
export const SECTIONS = EVERY_SECTION.filter((s) => canSee(s.id));
/** The sections this person may not open (for a "not available" screen at their address). */
export const CLOSED_SECTIONS = EVERY_SECTION.filter((s) => !canSee(s.id));

export const DEFAULT_SECTION = SECTIONS[0];

/** A section's tabs, in order (empty for a section without them). */
export function tabsOf(id) {
  // Static data, not an access matter: a section's tab row is the same for whoever may open it.
  return EVERY_SECTION.find((s) => s.id === id)?.tabs || [];
}

export function sectionForPath(pathname) {
  return SECTIONS.find((s) => pathname === s.path || pathname.startsWith(`${s.path}/`)) || null;
}
