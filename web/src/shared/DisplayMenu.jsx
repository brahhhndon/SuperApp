import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { clientFor } from './api.js';
import Icon from './Icon.jsx';
import { deviceClass, routeOf } from './device.js';
import { applyDensity, readDensity, writeDensity } from './density.js';
import {
  applyTextSize, applyWidth, followsSystemTextSize, readTextSize, readWidth, writeTextSize, writeWidth,
} from './display.js';
import { setSingleKey, singleKeyEnabled } from './shortcuts.js';
import { atLeast, useMediaQuery } from './breakpoints.js';
import { menuGroups, useRegisteredArranges } from './arrangeRegistry.js';
import { isPartner } from './viewer.js';

/* On the iPhone the text size is the phone's own setting, so the group shows
   where to change it instead of three buttons that would do nothing. */
const SYSTEM_TEXT = {
  id: 'text', label: 'Text size', options: [],
  note: 'Follows your iPhone: Settings › Display & Brightness › Text Size.',
};

const GROUPS = [
  {
    id: 'text', label: 'Text size',
    options: [['small', 'Small'], ['normal', 'Normal'], ['large', 'Large']],
  },
  {
    id: 'density', label: 'Spacing',
    options: [['comfortable', 'Roomy'], ['compact', 'Compact']],
  },
  {
    id: 'width', label: 'Page width',
    options: [['standard', 'Standard'], ['wide', 'Wide']],
    note: 'Wide uses the whole screen on a computer.',
  },
];

/* Only where there is a keyboard to press them on: a phone has none. Off
   leaves the ⌘ and Ctrl shortcuts working (WCAG 2.1.4). */
const KEYS = {
  id: 'keys', label: 'Single-key shortcuts',
  options: [['on', 'On'], ['off', 'Off']],
  note: 'G then a letter goes to a section; ? lists them all.',
};
// Alerts load when the menu opens: they and the push helpers were in the
// first download, and Lighthouse's blocking time on /trip and /city went over
// its budget in CI (2026-10-22) for a part of the menu most opens never use.
const AlertSettings = lazy(() => import('./AlertSettings.jsx'));
// Gmail's status and Connect: the owner's only, and loaded with the menu.
const MailSettings = lazy(() => import('./MailSettings.jsx'));
// The same for the color picker: a sheet most visits never open.
const SectionColors = lazy(() => import('./SectionColors.jsx'));
// And the phone's Sheet, which brings Base UI's Drawer: imported here
// directly, it put about 33 kB (gzip) in every screen's first download, and
// Date Night's and Trip's LCP went over 3 s in CI (Oct 30). Loaded on the
// first press, or as the finger lands, like the Arrange sheet.
const loadSheet = () => import('./Sheet.jsx');
const Sheet = lazy(loadSheet);

const hasKeyboard = () => globalThis.matchMedia?.('(any-pointer: fine)').matches ?? true;

/**
 * How the app is drawn on this device: text size, spacing and page width.
 *
 * One button in the top bar rather than three — density had a button of its
 * own, and two more beside it would crowd a phone's bar. Each choice is kept
 * on this device only (prefs.js), because the right text size for a phone in
 * the hand is not the right one for a monitor across a desk.
 */
export default function DisplayMenu() {
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState(() => ({
    text: readTextSize(), density: readDensity(), width: readWidth(), keys: singleKeyEnabled() ? 'on' : 'off',
  }));
  const [systemText] = useState(() => followsSystemTextSize());
  const [flagged, setFlagged] = useState('');
  const location = useLocation();
  const { pathname } = location;
  const navigate = useNavigate();
  // "2 booking emails to check" in Needs you (server/attention.py) opens this menu at its Gmail
  // part, which has no screen of its own. The address drops the flag first: dropped after, it was
  // the sheet's own history entry that lost it, and Back came to the flag again (Dec 28 2026).
  const [reveal, setReveal] = useState('');
  const asked = new URLSearchParams(location.search).get('display');
  const [keyboard] = useState(hasKeyboard);
  const groups = [...(systemText ? [SYSTEM_TEXT, ...GROUPS.slice(1)] : GROUPS), ...(keyboard ? [KEYS] : [])];
  const wrapRef = useRef(null);
  const phone = !useMediaQuery(atLeast('medium'));
  const buttonRef = useRef(null);
  const [colors, setColors] = useState(false);
  const [sheetLoaded, setSheetLoaded] = useState(false);
  const arranges = useRegisteredArranges();
  const [waiting, setWaiting] = useState('');
  if (asked && waiting !== asked) setWaiting(asked);
  if (!asked && waiting) { setWaiting(''); setSheetLoaded(true); setReveal(waiting); setOpen(true); }
  useEffect(() => {
    if (!asked) return;
    const params = new URLSearchParams(location.search);
    params.delete('display');
    const search = params.toString();
    navigate({ pathname: location.pathname, search: search ? `?${search}` : '', hash: location.hash },
      { replace: true, state: location.state });
  }, [asked, location, navigate]);

  useEffect(() => { applyTextSize(values.text); }, [values.text]);
  useEffect(() => { applyDensity(values.density); }, [values.density]);
  useEffect(() => { applyWidth(values.width); }, [values.width]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => { if (event.key === 'Escape') setOpen(false); };
    const onPointer = (event) => {
      if (phone) return;   // the sheet has its own ways out
      if (wrapRef.current && !wrapRef.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointer);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onPointer);
    };
  }, [open, phone]);

  // "That felt slow": the moment, kept with the screen it happened on, for
  // the /vitals page. The number says how slow; this says when it mattered.
  const flagSlow = () => {
    setFlagged('Sending…');
    clientFor('usage').post('', { kind: 'friction', route: routeOf(pathname), device: deviceClass() })
      .then(() => setFlagged('Noted. It is on the Speed page.'))
      .catch(() => setFlagged('Could not send that.'));
  };

  const choose = (group, value) => {
    if (group === 'text') writeTextSize(value);
    if (group === 'density') writeDensity(value);
    if (group === 'width') writeWidth(value);
    if (group === 'keys') setSingleKey(value === 'on');
    setValues((prev) => ({ ...prev, [group]: value }));
  };

  const menu = (
    <>
      {menuGroups(arranges).map(([name, entries]) => (
        <div key={name} className="shell-display-group" role="group" aria-label={name}>
          <p className="shell-display-label">{name}</p>
          <div className="shell-display-options">
            {entries.map((entry) => (
              <button
                key={entry.id}
                type="button"
                className={`shell-display-option${entry.active ? ' is-on' : ''}`}
                onPointerDown={entry.preload}
                onFocus={entry.preload}
                onClick={() => { setOpen(false); entry.open(); }}
              >
                {entry.icon && <Icon name={entry.icon} />}
                {entry.title}{entry.hidden > 0 ? ` · ${entry.hidden} hidden` : ''}
              </button>
            ))}
          </div>
        </div>
      ))}
      {groups.map((group) => (
        <div
          key={group.id}
          className="shell-display-group"
          role={group.options.length ? 'radiogroup' : 'group'}
          aria-label={group.label}
        >
          <p className="shell-display-label">{group.label}</p>
          {group.options.length > 0 && <div className="shell-display-options">
            {group.options.map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={values[group.id] === value}
                className={`shell-display-option${values[group.id] === value ? ' is-on' : ''}`}
                onClick={() => choose(group.id, value)}
              >
                {label}
              </button>
            ))}
          </div>}
          {group.note && <p className="shell-display-note">{group.note}</p>}
        </div>
      ))}
      <Suspense fallback={<p className="shell-display-note" data-fallback="">Alerts…</p>}><AlertSettings /></Suspense>
      {/* Gmail is the owner's (core/mail.py); his partner is never shown it or asks for it. */}
      {!isPartner() && <Suspense fallback={null}><MailSettings reveal={reveal === 'mail'} /></Suspense>}
      <div className="shell-display-group">
        <p className="shell-display-label">Colors</p>
        <div className="shell-display-options">
          <button type="button" className="shell-display-option" onClick={() => { setOpen(false); setColors(true); }}>
            Section colors
          </button>
        </div>
      </div>
      {/* Speed is the owner's: the speed page, the widgets and "That felt slow" (/api/usage writes his
          speed log and is refused to his partner, core/access.py), so the group isn't drawn for her. */}
      {!isPartner() && (
        <div className="shell-display-group">
          <p className="shell-display-label">Speed</p>
          <div className="shell-display-options">
            <button type="button" className="shell-display-option" onClick={flagSlow}>That felt slow</button>
            <Link className="shell-display-option" to="/vitals" onClick={() => setOpen(false)}>Speed on your devices</Link>
            <Link className="shell-display-option" to="/widgets" onClick={() => setOpen(false)}>Home Screen widgets</Link>
          </div>
          {flagged && <p className="shell-display-note" role="status">{flagged}</p>}
        </div>
      )}
    </>
  );

  return (
    <div className="shell-display" ref={wrapRef}>
      <button
        ref={buttonRef}
        type="button"
        className={`shell-settings shell-display-btn${open ? ' is-active' : ''}`}
        aria-expanded={open}
        aria-controls="shell-display-panel"
        onClick={() => { if (phone) setSheetLoaded(true); setReveal(''); setOpen((v) => !v); }}
        onPointerDown={phone ? loadSheet : undefined}
        onFocus={phone ? loadSheet : undefined}
        // One name everywhere: on a phone the word "Display" is hidden and
        // the button was announced by its tooltip instead.
        aria-label="Display"
        title="Text size, spacing, page width, colors and shortcuts"
      >
        <Icon name={values.density === 'compact' ? 'compact' : 'comfortable'} />
        <span className="shell-settings-name">Display</span>
      </button>
      {open && !phone && (
        <div className="shell-display-panel" id="shell-display-panel" role="group" aria-label="Display">
          {menu}
        </div>
      )}
      {/* A phone gets the shared Sheet: the panel hung from the bar ran the
          height of the screen and scrolled inside itself (Oct 29). */}
      {phone && sheetLoaded && (
        <Suspense fallback={null}>
          <Sheet open={open} onClose={() => setOpen(false)} title="Display" titleId="display-sheet-title">
            <div className="shell-display-sheet" id="shell-display-panel" role="group" aria-label="Display">
              {menu}
            </div>
          </Sheet>
        </Suspense>
      )}
      {colors && (
        <Suspense fallback={null}>
          {/* The menu closed to open this, so focus goes back to its button. */}
          <SectionColors open onClose={() => { setColors(false); buttonRef.current?.focus(); }} />
        </Suspense>
      )}
    </div>
  );
}
