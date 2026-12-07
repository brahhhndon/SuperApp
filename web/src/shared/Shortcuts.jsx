import { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import { SECTIONS } from './sections.js';
import { installShortcuts, register } from './shortcuts.js';

/**
 * The app's own shortcuts, and the sheet that lists them (phase 2.6;
 * capture-and-search.md).
 *
 * G then a letter goes to a section, `?` (or Cmd-/ with single keys off)
 * opens this list. The registry (shortcuts.js) holds the rules: never while
 * typing, and single keys can be switched off in the Display menu. A screen
 * that adds its own registers it there and it shows up here.
 *
 * The keys work from launch; the list (ShortcutsPanel.jsx) loads the first
 * time it opens, out of every screen's first download.
 */

const ShortcutsPanel = lazy(() => import('./ShortcutsPanel.jsx'));

const GO = [
  { id: 'go-today', keys: 'g t', label: 'Today', path: '/today' },
  ...SECTIONS.filter((s) => s.key).map((s) => ({ id: `go-${s.id}`, keys: `g ${s.key}`, label: s.name, path: s.path })),
  { id: 'go-search', keys: 'g s', label: 'Search', path: '/search' },
];

export default function Shortcuts() {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  // Stable, because the panel's effect (focus in, and back out on close)
  // runs again whenever it changes.
  const close = useCallback(() => setOpen(false), []);

  useEffect(() => installShortcuts(), []);

  useEffect(() => {
    const toggle = () => setOpen((v) => !v);
    const offs = [
      ...GO.map(({ path, ...s }) => register({ ...s, group: 'Go to', run: () => navigate(path) })),
      register({ id: 'keys', keys: '?', label: 'Show these shortcuts', run: toggle }),
      register({ id: 'keys-chord', keys: 'mod+/', label: 'Show these shortcuts', run: toggle }),
    ];
    return () => offs.forEach((off) => off());
  }, [navigate]);

  if (!open) return null;
  return <Suspense fallback={null}><ShortcutsPanel onClose={close} /></Suspense>;
}
