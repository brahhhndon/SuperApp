import Board from './Board.jsx';
import { ConnectionBannerView } from './ConnectionBanner.jsx';
import { NowBannerView } from './Bell.jsx';
import { NeedsList } from './NeedsList.jsx';
import { ShortcutList } from './ShortcutsPanel.jsx';
import { AlertKinds } from './AlertSettings.jsx';
import { AlertsOffView } from './AlertsOff.jsx';
import { DinnerCardView } from './DinnerCard.jsx';
import Icon, { ICON_NAMES } from './Icon.jsx';
import { VitalsView } from './Vitals.jsx';
import { CaptureCardView, CaptureTray } from './Capture.jsx';
import SectionTabs from './SectionTabs.jsx';
import { SidebarView } from './Sidebar.jsx';
import { BottomNavView } from './BottomNav.jsx';
import InfoHint from './InfoHint.jsx';
import ListDetail from './ListDetail.jsx';
import { LivePillView } from './LivePill.jsx';
import { HandoffToastView } from './Handoff.jsx';
import { DayTimeline, GlanceGrid, HeroCard } from './TodayCommand.jsx';
import WeekStrip from './WeekStrip.jsx';
import { PantryRing, SpendSparkline, TempRangeBar } from './MicroCharts.jsx';
import FilterChips from './FilterChips.jsx';
import WordsHint from './WordsHint.jsx';
import { SavedSearchesView } from './SavedSearches.jsx';
import ArrangeList from './ArrangeList.jsx';
import { GoalsStrip } from './Goals.jsx';
import { TimerChip } from './TimerChip.jsx';
import SwipeRow from './SwipeRow.jsx';
import RowMenu, { PRESS_CLASS, useRowMenu } from './RowMenu.jsx';
import Fold from './Fold.jsx';
import { InsetChoice, InsetGroup, InsetRow, InsetSwitch } from './InsetList.jsx';
import StatusPill from './StatusPill.jsx';
import Pending from './Pending.jsx';
import { BoundaryView } from './Boundary.jsx';
import Sheet from './Sheet.jsx';
import { SectionColorsPicker } from './SectionColors.jsx';
import { Suspense, lazy, useState } from 'react';
import './timer-chip.css';
import './states.css';

const TodayPeekSheet = lazy(() => import('./TodayPeekSheet.jsx'));

/**
 * /__states: every shared component in the states it can be in (docs/QUALITY.md
 * §5), on one page, so a change to a shared piece is seen everywhere it shows
 * at once, and Playwright screenshots it like any route. Not linked from the
 * app. Each new shared component adds itself here: empty, sparse, dense,
 * error, loading and offline, as far as it has them.
 */

const SCALES = ['neutral', 'dining', 'kitchen', 'city', 'career', 'trip', 'good', 'warning', 'critical', 'info'];
const ROLES = ['App background', 'Surface', 'Component', 'Hover', 'Pressed', 'Subtle border', 'Border',
  'Strong border', 'Solid accent', 'Accent hover', 'Secondary text', 'Primary text'];
const LADDER = ['2xs', 'xs', 'sm', 'md', 'lg', 'xl', '2xl', '3xl'];

const BUDGETS = {
  LCP: { good: 2500, target: 1200, unit: 'ms' }, INP: { good: 200, target: 100, unit: 'ms' },
  CLS: { good: 0.1, target: 0.02, unit: '' }, FCP: { good: 1800, target: 1000, unit: 'ms' },
  TTFB: { good: 800, target: 400, unit: 'ms' }, 'today-ready': { good: 2000, target: 1000, unit: 'ms' },
};
const m = (name, device, p75, route = 'all') => ({
  name, device, route, p75, count: 40,
  within: p75 <= BUDGETS[name].good, on_target: p75 <= BUDGETS[name].target,
});
const VITALS = {
  sparse: { days: 7, budgets: BUDGETS, friction: [], metrics: [m('LCP', 'phone', 1900), m('INP', 'phone', 90)] },
  dense: {
    days: 7, budgets: BUDGETS,
    metrics: [
      m('today-ready', 'phone', 1350), m('today-ready', 'computer', 760), m('LCP', 'phone', 2900),
      m('LCP', 'computer', 1070), m('INP', 'phone', 140), m('INP', 'computer', 75), m('CLS', 'phone', 0.013),
      m('CLS', 'computer', 0.006), m('FCP', 'phone', 1170), m('FCP', 'computer', 640), m('TTFB', 'phone', 330),
      m('TTFB', 'computer', 150), m('LCP', 'phone', 3300, '/trip'), m('LCP', 'phone', 1500, '/dining'),
      m('LCP', 'computer', 900, '/dining'),
    ],
    friction: [{ at: '2026-10-21T18:00:00Z', kind: 'friction', route: '/trip', device: 'phone', detail: 'Explore lagged while typing' }],
  },
  empty: { days: 7, budgets: BUDGETS, friction: [], metrics: [] },
};

/** Board layouts are kept per device; here they live in memory and reset on reload. */
const memory = () => { const d = new Map(); return { getItem: (k) => d.get(k) ?? null, setItem: (k, v) => d.set(k, v), removeItem: (k) => d.delete(k) }; };
const panel = (id, title, size = 'third') => ({
  id, title, size, node: <p className="states-filler">{title}: a panel's content sits here.</p>,
});

/* Rows that open a menu of their own (RowMenu.jsx): closed until held,
   right-clicked or opened with the context-menu key, so the page shows the
   rows; a press shows the menu. */
function RowMenuSample({ names }) {
  const menu = useRowMenu();
  const [said, setSaid] = useState('');
  return (
    <>
      <ul className="states-row states-list">
        {names.map((name) => (
          <li key={name}>
            <button type="button" className={`btn ${PRESS_CLASS}`} {...menu.bind(name)}
              onClick={() => setSaid(`Opened ${name}`)}>{name}</button>
          </li>
        ))}
      </ul>
      {said && <p role="status">{said}</p>}
      <RowMenu menu={menu} label={menu.subject ? `${menu.subject}: actions` : ''} items={menu.subject ? [
        { label: 'Category…', onAct: () => setSaid(`Category for ${menu.subject}`) },
        { label: 'Looked over', onAct: () => setSaid(`${menu.subject} looked over`) },
        { label: 'Checking Recurring…', disabled: true, onAct: () => {} },
      ] : []} />
    </>
  );
}

/** The inset grouped list, a row open and an error under another. */
function InsetSample() {
  const [open, setOpen] = useState('name');
  const [scope, setScope] = useState('this');
  const [on, setOn] = useState(true);
  const toggle = (row) => () => setOpen((was) => (was === row ? '' : row));
  return (
    <InsetGroup title="About it">
      <InsetRow label="Name" value="Blue Bottle" open={open === 'name'} onToggle={toggle('name')}>
        <InsetChoice label="Rename which" value={scope} options={[['this', 'Just this one'], ['shop', 'Every purchase from Blue Bottle']]}
          onChange={setScope} />
      </InsetRow>
      <InsetRow label="Category" value="Eating out › Coffee" tag="Guess" open={open === 'category'} onToggle={toggle('category')}
        error="Could not save that." />
      <InsetSwitch label="Looked over" checked={on} onChange={setOn} />
      <InsetRow label="Every purchase from Blue Bottle" onClick={() => {}} />
      <InsetRow label="Bank’s text" value="SQ *BLUE BOTTLE 0423 NEW YORK NY" wrap />
    </InsetGroup>
  );
}

// [word, tone, look, icon] for Date Night's board statuses, as the board draws them.
export const BOARD_STATUSES = [
  ['Planned', 'neutral', 'tint', null],
  ['Upcoming', 'neutral', 'outline', null],
  ['Be ready', 'accent', 'fill', 'clock'],
  ['Live', 'accent', 'tint', 'spark'],
  ['Booked', 'good', 'tint', 'check'],
  ['Missed', 'warning', 'tint', null],
  ['Notify on', 'info', 'outline', 'bell'],
  ['Check rule', 'neutral', 'dashed', null],
];

function State({ name, children }) {
  return (
    <div className="states-state" data-state={name}>
      <p className="states-state-name">{name}</p>
      {children}
    </div>
  );
}

// The shortcut list as the shell registers it.
const KEYS = [
  { keys: 'g t', label: 'Today', group: 'Go to' },
  { keys: 'g d', label: 'Date Night', group: 'Go to' },
  { keys: 'g r', label: 'Recipe Box', group: 'Go to' },
  { keys: 'g s', label: 'Search', group: 'Go to' },
  { keys: '?', label: 'Show these shortcuts', group: 'General' },
  { keys: 'mod+/', label: 'Show these shortcuts', group: 'General' },
];

// Fictional items in every level, for the Needs-you states.
const NEEDS = [
  { id: 'n1', level: 'now', section: 'dining', title: 'Lilia releases tables at 10:00am',
    detail: 'Fri Nov 13, Sat Nov 14', actions: [{ label: 'Book', href: '/dining' }] },
  { id: 'n2', level: 'now', section: 'kitchen', title: 'Timer done', detail: 'Rest the steak 5 minutes', actions: [] },
  { id: 't1', level: 'today', section: 'sync', title: 'Status changed in the app and in Notion',
    detail: 'In the app: Been. In Notion: Booked.',
    actions: [{ label: 'Keep mine', op: 'conflict', id: 'c1', keep: 'ours' },
      { label: 'Keep Notion\u2019s', op: 'conflict', id: 'c1', keep: 'theirs' }] },
  { id: 'f1', level: 'fyi', section: 'sync', title: 'An edit did not reach Notion',
    detail: 'Notion did not accept it after five tries.',
    actions: [{ label: 'Retry', op: 'retry', id: 'e1' }, { label: 'Drop it', op: 'drop', id: 'e1' }] },
];

/** The shared sheet, opened by a button so the page is not covered. */
function SheetSample() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="btn" onClick={() => setOpen(true)}>Open a sample sheet</button>
      <Sheet open={open} onClose={() => setOpen(false)} title="Contramar" titleId="states-sheet-title"
        head={<p className="states-sheet-meta">Seafood · Roma Norte · 900 m from home</p>}>
        <p>Tuna tostadas and the red-and-green fish. Book three weeks out for a weekend lunch.</p>
        <p>Drag the handle up for the full height, down to close, or use Close.</p>
      </Sheet>
    </>
  );
}

const WEEK_DATES = [
  ['2026-11-16', 'Mon', 16],
  ['2026-11-17', 'Tue', 17],
  ['2026-11-18', 'Wed', 18],
  ['2026-11-19', 'Thu', 19],
  ['2026-11-20', 'Fri', 20],
  ['2026-11-21', 'Sat', 21],
  ['2026-11-22', 'Sun', 22],
];

const weekFixture = (byDate = {}) => ({
  start: '2026-11-16',
  end: '2026-11-22',
  days: WEEK_DATES.map(([date]) => {
    const counts = Object.fromEntries((byDate[date] || []).map((p) => [p.kind, p.count ?? 1]));
    return {
      date,
      has_meal: Boolean(counts.meal),
      meal_count: counts.meal || 0,
      has_dining: Boolean(counts.dining),
      dining_label: counts.dining ? 'Dinner' : '',
      dining_time: null,
      dining_locked: false,
      has_block: false,
      has_event: Boolean(counts.event),
      event_count: counts.event || 0,
      has_trip: Boolean(counts.trip),
      trip_stops: counts.trip || 0,
      has_drop: Boolean(counts.drop),
    };
  }),
});

const WEEK_EMPTY = weekFixture();
const WEEK_SPARSE = weekFixture({
  '2026-11-18': [{ kind: 'meal', count: 1 }],
  '2026-11-20': [{ kind: 'dining', count: 1 }],
});
const WEEK_DENSE = weekFixture({
  '2026-11-16': [{ kind: 'meal', count: 1 }, { kind: 'drop', count: 1 }],
  '2026-11-17': [{ kind: 'meal', count: 1 }, { kind: 'event', count: 2 }],
  '2026-11-18': [{ kind: 'dining', count: 1 }, { kind: 'event', count: 1 }, { kind: 'drop', count: 1 }],
  '2026-11-19': [{ kind: 'meal', count: 2 }],
  '2026-11-20': [{ kind: 'trip', count: 4 }, { kind: 'dining', count: 1 }],
  '2026-11-21': [{ kind: 'trip', count: 5 }, { kind: 'event', count: 1 }],
  '2026-11-22': [{ kind: 'trip', count: 2 }, { kind: 'meal', count: 1 }],
});

const PEEK_SAMPLES = [
  {
    key: 'kitchen',
    button: 'Peek kitchen meal',
    item: {
      id: 'states:kitchen',
      section: 'kitchen',
      title: 'Miso-honey salmon',
      href: '/kitchen?open=1',
      meal: { id: 'm1', title: 'Miso-honey salmon', recipeId: null },
    },
  },
  {
    key: 'dining',
    button: 'Peek dining night',
    item: {
      id: 'states:dining',
      section: 'dining',
      title: 'Don Angie',
      href: '/dining',
      planned: { id: 1, name: 'Don Angie', status: 'planned', time: '7:30 PM', notes: 'Request corner booth.' },
    },
  },
  {
    key: 'dining-locked',
    button: 'Peek partner surprise',
    item: {
      id: 'states:dining-locked',
      section: 'dining',
      title: 'Busy',
      href: '/dining',
      planned: { id: 2, name: 'Busy', status: 'planned', time: null, locked: true },
    },
  },
  {
    key: 'city',
    button: 'Peek NYC event',
    item: {
      id: 'states:city',
      section: 'city',
      title: 'Jazz on the Roof',
      href: '/city',
      event: { title: 'Jazz on the Roof', time: '9:30 PM', venue: 'Public Records', event_key: 'jazz-1' },
    },
  },
  {
    key: 'trip',
    button: 'Peek trip stop',
    item: {
      id: 'states:trip',
      section: 'trip',
      title: 'Dinner at Pujol',
      href: '/trip#plan',
      when: '7:30pm',
      stop: { id: 's1', name: 'Dinner at Pujol', place: 'Pujol', area: 'Polanco', address: 'Tennyson 133, Polanco', booking: 'booked' },
    },
  },
];

/** Trigger-opened TodayPeekSheet specimens so no modal covers /__states on load. */
function TodayPeekSample() {
  const [active, setActive] = useState(null);
  const [loaded, setLoaded] = useState(false);
  return (
    <>
      <div className="states-row">
        {PEEK_SAMPLES.map((sample) => (
          <button
            key={sample.key}
            type="button"
            className="btn"
            onClick={() => { setLoaded(true); setActive(sample.item); }}
          >
            {sample.button}
          </button>
        ))}
      </div>
      {loaded && (
        <Suspense fallback={null}>
          <TodayPeekSheet
            item={active}
            date="2026-11-18"
            open={Boolean(active)}
            onClose={() => setActive(null)}
            onConfirmNight={() => Promise.resolve()}
          />
        </Suspense>
      )}
    </>
  );
}

export default function States() {
  return (
    <div className="states">
      <h1>States</h1>
      <p className="states-sub">Every shared component, in each state it can be in. Not linked from the app.</p>

      <section aria-labelledby="states-boundary">
        <h2 id="states-boundary">A screen that stopped working</h2>
        <State name="a screen, the frame still works">
          <BoundaryView message="Cannot read properties of null (reading 'sorted')" />
        </State>
        <State name="the whole app, no message">
          <BoundaryView whole />
        </State>
      </section>

      <section aria-labelledby="states-colour">
        <h2 id="states-colour">Color</h2>
        <p className="states-sub">The generated scales (web/scripts/palette.mjs), in the current theme.</p>
        <div className="states-scales">
          {SCALES.map((scale) => (
            <div key={scale} className="states-scale">
              <p className="states-scale-name">{scale}</p>
              <ol className="states-swatches">
                {ROLES.map((role, i) => (
                  <li key={role} className="states-swatch" title={`${scale} ${i + 1}: ${role}`}
                    style={{ background: `var(--${scale}-${i + 1})` }}>
                    <span className="visually-hidden">{`${scale} step ${i + 1}, ${role}`}</span>
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </div>
      </section>

      <section aria-labelledby="states-type">
        <h2 id="states-type">Type</h2>
        {LADDER.map((step) => (
          <p key={step} className="states-type" style={{ fontSize: `var(--text-${step})` }}>
            <span className="states-type-step">{step}</span> Rezdôra at 7:30 · 1,234.56 · Día de Muertos
          </p>
        ))}
      </section>

      <section aria-labelledby="states-icons">
        <h2 id="states-icons">Icons</h2>
        <ul className="states-icons">
          {ICON_NAMES.map((name) => (
            <li key={name}><Icon name={name} /><span>{name}</span></li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="states-vitals">
        <h2 id="states-vitals">Speed page</h2>
        <State name="loading"><VitalsView data={null} /></State>
        <State name="error"><VitalsView data={null} error="Could not reach the server." /></State>
        <State name="empty"><VitalsView data={VITALS.empty} /></State>
        <State name="sparse"><VitalsView data={VITALS.sparse} /></State>
        <State name="dense"><VitalsView data={VITALS.dense} /></State>
      </section>

      <section aria-labelledby="states-connection">
        <h2 id="states-connection">Connection banner</h2>
        {/* A fixed clock, so the shot does not change from minute to minute. */}
        <State name="online (shows nothing)"><ConnectionBannerView /></State>
        <State name="offline">
          <ConnectionBannerView savedAt={Date.parse('2026-10-22T18:00:00Z')} now={Date.parse('2026-10-22T20:05:00Z')} />
        </State>
        <State name="error (signed out)"><ConnectionBannerView signedOut onSignIn={() => {}} /></State>
        <State name="offline, nothing read from the copy yet"><ConnectionBannerView network="offline" /></State>
        <State name="back online"><ConnectionBannerView network="back" /></State>
        <State name="back online, part of the screen still saved">
          <ConnectionBannerView savedAt={Date.parse('2026-10-22T18:00:00Z')} now={Date.parse('2026-10-22T20:05:00Z')} reached onRefresh={() => {}} />
        </State>
        <State name="a new version is ready"><ConnectionBannerView update onRefresh={() => {}} /></State>
      </section>

      <section aria-labelledby="states-needs">
        <h2 id="states-needs">Needs you</h2>
        <State name="empty"><NeedsList items={[]} /></State>
        <State name="loading"><NeedsList items={[]} loaded={false} /></State>
        <State name="error"><NeedsList items={[]} loaded={false} failed /></State>
        <State name="sparse"><NeedsList items={NEEDS.slice(2, 3)} /></State>
        <State name="dense"><NeedsList items={NEEDS} /></State>
        <State name="Now banner"><NowBannerView item={NEEDS[0]} more={1} /></State>
      </section>

      <section aria-labelledby="states-pending">
        <h2 id="states-pending">Pending</h2>
        <State name="a read (shown after 200ms, at least 400ms)"><Pending label="Reading Money" /></State>
        <State name="Claude at work, naming its step"><Pending variant="ai" steps={['Reading the menu', 'Matching Notion']} /></State>
      </section>

      <section aria-labelledby="states-tabs">
        <h2 id="states-tabs">Section tabs</h2>
        <State name="three, one with a count">
          <SectionTabs label="Recipe Box tabs (states)" current="week" onChoose={() => {}}
            tabs={[{ id: 'box', label: 'Box' }, { id: 'make', label: 'Make something' }, { id: 'week', label: 'This week', count: 3 }]} />
        </State>
        <State name="five, the widest set (Money): one row on a 393pt phone">
          <SectionTabs label="Money tabs (states)" current="spending" onChoose={() => {}}
            tabs={['Overview', 'Activity', 'Spending', 'Recurring', 'Settings'].map((l) => ({ id: l.toLowerCase(), label: l }))} />
        </State>
        <State name="links (Date Night's screens)">
          <SectionTabs label="Date Night tabs (states)" current="#admin" onChoose={() => {}}
            tabs={[['', 'Tracker'], ['#admin', 'Restaurants'], ['#discoveries', 'Discoveries'], ['#launchpad', 'Launch pad']]
              .map(([hash, l]) => ({ id: hash || 'tracker', label: l, href: `/dining${hash}` }))} />
        </State>
      </section>

      <section aria-labelledby="states-side">
        <h2 id="states-side">Sidebar</h2>
        <p className="states-sub">The desktop's navigation from 1200px. It has no error, loading or offline look of its own: a section that has not drawn its tabs yet (or failed to) simply has no second level.</p>
        <div className="states-side">
          <State name="open, a section with tabs and a count">
            <SidebarView id="states-side-dense" label="Sections (states, open)" current="trip"
              tabs={{ label: 'Trip', current: 'book', tabs: [
                { id: 'plan', label: 'Plan' }, { id: 'explore', label: 'Explore' }, { id: 'book', label: 'Book', count: 4 },
                { id: 'muertos', label: 'Muertos' }, { id: 'more', label: 'More' }] }} />
          </State>
          <State name="open, a section with no tabs (or still loading)">
            <SidebarView id="states-side-sparse" label="Sections (states, no tabs)" current="today" />
          </State>
          <State name="collapsed to its rail">
            <SidebarView id="states-side-rail" label="Sections (states, collapsed)" current="career" collapsed />
          </State>
        </div>
      </section>

      <section aria-labelledby="states-status">
        <h2 id="states-status">Status pill</h2>
        <State name="every tone, each with its word">
          <p className="states-row">
            <StatusPill tone="good">Free</StatusPill>
            <StatusPill tone="info" icon="check">Booked</StatusPill>
            <StatusPill tone="warning">Drop soon</StatusPill>
            <StatusPill tone="critical">Couldn&apos;t check</StatusPill>
            <StatusPill>Busy</StatusPill>
          </p>
        </State>
        <State name="long word in a narrow row">
          <p className="states-row"><StatusPill tone="info" icon="check">Booked · 7:30pm</StatusPill></p>
        </State>
        {/* Date Night's airport board: its eight statuses, each a word, a tone and a look
            (sections/dining/board.js STATUS_LOOK; sections/dining/components/DropMode.test.jsx holds the two together). */}
        <State name="the board's eight statuses">
          <p className="states-row" data-states="board-statuses">
            {BOARD_STATUSES.map(([label, tone, look, icon]) => (
              <StatusPill key={label} tone={tone} look={look} icon={icon || undefined}>{label}</StatusPill>
            ))}
          </p>
        </State>
      </section>

      <section aria-labelledby="states-filters">
        <h2 id="states-filters">Filter chips</h2>
        <State name="nothing chosen">
          <FilterChips label="Occasion" anyLabel="Any" value="" onChange={() => {}}
            options={[{ id: 'casual', label: 'Casual' }, { id: 'date', label: 'Date night' }, { id: 'special', label: 'Special occasion' }]} />
        </State>
        <State name="one chosen, with counts">
          <FilterChips label="Cuisine" anyLabel="Any" value="Thai" onChange={() => {}}
            options={[{ id: 'Italian', label: 'Italian', count: 11 }, { id: 'French', label: 'French', count: 6 },
              { id: 'Thai', label: 'Thai', count: 1 }]} />
        </State>
        <State name="several chosen">
          <FilterChips label="Price" anyLabel="Any" multiple value={['$', '$$']} onChange={() => {}}
            options={['$', '$$', '$$$', '$$$$'].map((p) => ({ id: p, label: p }))} />
        </State>
        <State name="dense, swiping on a phone">
          <FilterChips label="Open on" anyLabel="Any day" value="3" onChange={() => {}}
            options={['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map((d, i) => ({ id: String(i), label: d }))} />
        </State>
      </section>

      <section aria-labelledby="states-saved">
        <h2 id="states-saved">Saved searches</h2>
        <State name="a search to save, none saved yet">
          <SavedSearchesView value={{ cuisine: 'Thai' }} canSave list={[]} onApply={() => {}}
            add={async () => {}} remove={async () => {}} restore={async () => {}} />
        </State>
        <State name="several saved, one chosen">
          <SavedSearchesView value={{ occasion: 'casual' }} canSave list={[
            { id: 'a', name: 'Weeknight casual', value: { occasion: 'casual' } },
            { id: 'b', name: 'Anniversary', value: { occasion: 'special' } },
            { id: 'c', name: 'Sushi, Friday', value: { cuisine: 'Japanese', day: '5' } },
          ]} onApply={() => {}} add={async () => {}} remove={async () => {}} restore={async () => {}} />
        </State>
        <State name="nothing saved and nothing to save (draws nothing)">
          <SavedSearchesView value={{}} canSave={false} list={[]} onApply={() => {}}
            add={async () => {}} remove={async () => {}} restore={async () => {}} />
        </State>
      </section>

      <section aria-labelledby="states-words">
        <h2 id="states-words">Search in words</h2>
        <State name="understood">
          <WordsHint heard={{ set: {}, said: ['Casual', 'Thai', '$ or $$', 'Wednesday'] }} onApply={() => {}} />
        </State>
        <State name="understood, with words kept as search text">
          <WordsHint heard={{ set: {}, said: ['Date night', 'Italian', '“west village”'] }} onApply={() => {}} />
        </State>
        <State name="nothing understood (draws nothing)">
          <WordsHint heard={null} onApply={() => {}} />
        </State>
      </section>

      <section aria-labelledby="states-arrange">
        <h2 id="states-arrange">Arrange</h2>
        <State name="the usual order, all shown">
          <ArrangeList label="Home's tiles (states, usual)" onMove={() => {}} onHide={() => {}} onReset={() => {}}
            changed={false} all={[['today', 'Today', 'today'], ['trip', 'Trip', 'trip'], ['dining', 'Date Night', 'dining']]
              .map(([id, name, icon]) => ({ id, name, icon, hidden: false }))} />
        </State>
        <State name="moved, two hidden">
          <ArrangeList label="Home's tiles (states, arranged)" onMove={() => {}} onHide={() => {}} onReset={() => {}}
            changed all={[['kitchen', 'Recipes', 'food', false], ['today', 'Today', 'today', false],
              ['career', 'Career', 'career', true], ['city', 'NYC', 'city', true]]
              .map(([id, name, icon, hidden]) => ({ id, name, icon, hidden }))} />
        </State>
        <State name="one left, which cannot be hidden">
          <ArrangeList label="Home's tiles (states, one)" onMove={() => {}} onHide={() => {}} onReset={() => {}}
            changed all={[{ id: 'today', name: 'Today', icon: 'today', hidden: false },
              { id: 'trip', name: 'Trip', icon: 'trip', hidden: true }]} />
        </State>
        <State name="order only: no switches and no reset (Money's categories)">
          <ArrangeList label="Categories (states, order only)" onMove={() => {}}
            all={[['eating_out', 'Eating out'], ['groceries', 'Groceries'], ['bills', 'Bills']]
              .map(([id, name]) => ({ id, name, hidden: false }))} />
        </State>
      </section>

      <section aria-labelledby="states-row-menu">
        <h2 id="states-row-menu">Row menu</h2>
        <State name="rows that open a menu: hold one, right-click it or press the context-menu key">
          <RowMenuSample names={['Netflix', 'Whole Foods']} />
        </State>
        <State name="no rows (draws nothing)">
          <RowMenuSample names={[]} />
        </State>
      </section>

      <section aria-labelledby="states-sheet">
        <h2 id="states-sheet">Sheet</h2>
        <State name="from the bottom on a phone at two heights, at the side when wide">
          <SheetSample />
        </State>
      </section>

      <section aria-labelledby="states-section-colors">
        <h2 id="states-section-colors">Section colors</h2>
        <State name="every section on its own color (Display › Section colors, in a sheet)">
          {/* Saves nowhere and paints nothing: a pick here is only the picker's own state. */}
          <SectionColorsPicker initial={{}} save={() => Promise.resolve()} />
        </State>
        <State name="two sections given another">
          <SectionColorsPicker initial={{ dining: 'teal', trip: 'amber' }} save={() => Promise.resolve()} />
        </State>
      </section>

      <section aria-labelledby="states-swipe">
        <h2 id="states-swipe">Swipe row</h2>
        <State name="actions behind a swipe, and the More button that reaches them without one">
          <SwipeRow label="Lilia, Saturday" actions={[{ label: 'Booked', onAct: () => {} },
            { label: 'Remove', tone: 'critical', onAct: () => {} }]}>
            <span>Sat Oct 24 · Lilia</span>
          </SwipeRow>
        </State>
      </section>

      <section aria-labelledby="states-buttons">
        <h2 id="states-buttons">Buttons</h2>
        <State name="every kind, 44px under a finger">
          <div className="states-row">
            <button type="button" className="btn">Export JSON</button>
            <button type="button" className="btn btn-primary">Save</button>
            <button type="button" className="btn btn-accent">Reserve on Resy ↗</button>
            <button type="button" className="btn btn-ghost">Cancel</button>
            <button type="button" className="btn btn-danger">Delete</button>
          </div>
        </State>
        <State name="switched on, and waiting">
          <div className="states-row">
            <button type="button" className="btn" aria-pressed="true">♥ Saved</button>
            <button type="button" className="btn" aria-pressed="false">Been</button>
            <button type="button" className="btn btn-primary" disabled>Saving…</button>
          </div>
        </State>
      </section>

      <section aria-labelledby="states-fold">
        <h2 id="states-fold">Folding card</h2>
        <State name="open, with a count beside the heading">
          <Fold id="states:open" title="Drop alarms" className="states-card" aside={<span>3</span>}>
            <p>Lilia, Thursday at 10:00am.</p>
          </Fold>
        </State>
        <State name="folded, still saying what it holds">
          <Fold id="states:folded" defaultOpen={false} eyebrow="Now" title="Noche de Museos" className="states-card"
            summary="Evening · Centro · Then Em: kitchen counter in 1 h 43 min">
            <p>Museums open late.</p>
          </Fold>
        </State>
      </section>

      <section aria-labelledby="states-inset">
        <h2 id="states-inset">Inset list</h2>
        <State name="a row open, a guess, an error under its row, a switch, a way on and a long value">
          <InsetSample />
        </State>
      </section>

      <section aria-labelledby="states-timers">
        <h2 id="states-timers">Timers</h2>
        <State name="running, paused, a long name, and done">
          <ul className="timer-list" data-scroll-hint="" style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
            <TimerChip nowMs={0} timer={{ id: 's1', name: 'Simmer the pork', endsAt: 754000, left: 0, done: false }} />
            <TimerChip nowMs={0} timer={{ id: 's2', name: 'Rest', endsAt: null, left: 95, done: false }} />
            <TimerChip nowMs={0} timer={{ id: 's3', name: 'Bake the sourdough until deeply golden', endsAt: 3_725_000, left: 0, done: false }} />
            <TimerChip nowMs={0} timer={{ id: 's4', name: 'Bread crust', endsAt: null, left: 0, done: true }} />
          </ul>
        </State>
      </section>

      <section aria-labelledby="states-goals">
        <h2 id="states-goals">Goals</h2>
        <State name="one met, one under way">
          <GoalsStrip goals={[
            { id: 'cooked', label: 'Cooked at home', period: 'this week', count: 3, target: 3, met: true },
            { id: 'dates', label: 'Date nights', period: 'this month', count: 1, target: 2, met: false }]} />
        </State>
        <State name="a fresh week, with the targets to change">
          <GoalsStrip onTarget={() => {}} goals={[
            { id: 'cooked', label: 'Cooked at home', period: 'this week', count: 0, target: 1, met: false },
            { id: 'dates', label: 'Date nights', period: 'this month', count: 0, target: 10, met: false }]} />
        </State>
      </section>

      <section aria-labelledby="states-capture">
        <h2 id="states-capture">Add (capture)</h2>
        <State name="filed by Claude">
          <CaptureCardView kind="restaurant" fields={{ name: 'Dhamaka', neighborhood: 'Lower East Side', cuisine: 'Indian', note: 'Blake: get the goat.' }}
            filed={{ kind: 'restaurant', how: 'model', why: 'A restaurant to try, with a friend\u2019s tip.', ask: false }} />
        </State>
        <State name="from the page, matching one already saved">
          <CaptureCardView kind="recipe" fields={{ title: 'Miso-butter salmon', cuisine: 'Japanese', protein: 'Salmon', url: 'https://example.test/salmon', notes: '', ingredients: '2 salmon fillets\n2 tbsp white miso', instructions: 'Whisk in a bowl.\nRoast on a sheet pan to 125\u00b0F.' }}
            filed={{ kind: 'recipe', how: 'schema.org', why: 'The page describes itself as a recipe.', match: { section: 'kitchen', name: 'Miso-butter salmon' } }} />
        </State>
        <State name="a page for a restaurant already saved: only its blanks">
          <CaptureCardView kind="restaurant" fields={{ name: 'Dhamaka', cuisine: 'Indian', price: '$$', michelin: 'Bib Gourmand', openDays: 'Tue, Wed, Thu, Fri, Sat', bookingUrl: '' }}
            filed={{ kind: 'restaurant', how: 'schema.org', why: 'The page describes itself as a restaurant.', note: 'No booking page was found on this link.',
              match: { section: 'dining', name: 'Dhamaka', blanks: ['michelin', 'openDays', 'bookingUrl'], note: '' } }} />
        </State>
        <State name="unsure: asks">
          <CaptureCardView kind="unknown" fields={{ text: 'that place a friend liked near the park' }}
            filed={{ kind: 'unknown', how: 'model', ask: true, why: '' }} />
        </State>
        <State name="Claude unavailable">
          <CaptureCardView kind="unknown" fields={{ text: 'remember the mezcal bar' }}
            filed={{ kind: 'unknown', how: 'model', ask: true, note: 'Claude did not answer (no key). Pick where it goes.' }} />
        </State>
        <State name="saving, with an error">
          <CaptureCardView kind="event" fields={{ title: 'Jazz at the Vanguard', date: '', time: '8:30pm', venue: 'Village Vanguard', url: '' }}
            filed={{ kind: 'event', how: 'model', why: 'A show on a date.' }} busy="save" error="An event needs its date (YYYY-MM-DD) to be saved." />
        </State>
        <State name="tray: empty"><CaptureTray items={[]} /></State>
        <State name="tray: dense">
          <CaptureTray items={[
            { id: 'a', status: 'draft', text: 'the taco place near the museum', filed: { kind_name: 'Something else', title: '' } },
            { id: 'b', status: 'kept', text: 'Shipped the retention launch', filed: { kind_name: 'Career win', title: 'Retention launch' }, saved: { href: '/career' } },
            { id: 'c', status: 'kept', text: 'Ask Em about the mole', filed: { kind_name: 'Trip note', title: 'Ask Em about the mole' }, saved: { href: '/trip' } },
          ]} />
        </State>
      </section>

      <section aria-labelledby="states-keys">
        <h2 id="states-keys">Keyboard shortcuts</h2>
        <State name="sparse"><ShortcutList shortcuts={KEYS.slice(4)} /></State>
        <State name="dense"><ShortcutList shortcuts={KEYS} /></State>
        <State name="single keys off"><ShortcutList shortcuts={KEYS} singleKey={false} /></State>
      </section>

      <section aria-labelledby="states-alerts">
        <h2 id="states-alerts">Alert choices</h2>
        <State name="every kind on"><AlertKinds values={{ trip: 'on', releases: 'both' }} onChoose={() => {}} /></State>
        <State name="some off"><AlertKinds values={{ trip: 'off', releases: 'off' }} onChoose={() => {}} /></State>
        <State name="saving"><AlertKinds values={{ trip: 'on', releases: 'both' }} onChoose={() => {}} busy /></State>
      </section>

      <section aria-labelledby="states-dinner-card">
        <h2 id="states-dinner-card">Dinner tonight? (Today)</h2>
        <State name="sparse"><DinnerCardView recipe={{ id: '1', title: 'Miso soup' }} /></State>
        <State name="dense"><DinnerCardView recipe={{ id: '1', title: 'Sheet-pan chicken shawarma with herby yogurt, pickled onions and warm flatbread', prepTime: 15, cookTime: 25 }} toBuy={7} more /></State>
        <State name="planning"><DinnerCardView recipe={{ id: '1', title: 'Miso-honey salmon', prepTime: 10, cookTime: 15 }} toBuy={0} more busy="cook" /></State>
        <State name="error"><DinnerCardView recipe={{ id: '1', title: 'Miso-honey salmon', prepTime: 10, cookTime: 15 }} toBuy={1} more error="Could not plan that" /></State>
      </section>

      <section aria-labelledby="states-alerts-off">
        <h2 id="states-alerts-off">No phone gets alerts (Today)</h2>
        <State name="off"><AlertsOffView /></State>
        <State name="blocked in Settings"><AlertsOffView how="Notifications are blocked for this app. Allow them in Settings → Notifications → Super App." /></State>
        <State name="turning on"><AlertsOffView busy /></State>
        <State name="error"><AlertsOffView message="Notifications were not allowed." /></State>
        <State name="on"><AlertsOffView state="on" message="Sent. It should arrive in a moment." /></State>
      </section>

      <section aria-labelledby="states-dock">
        <h2 id="states-dock">Bottom tab bar (phone)</h2>
        <State name="Today active">
          <div className="states-dock">
            <BottomNavView current="today" label="Sample phone dock: Today" />
          </div>
        </State>
        <State name="Date Night active">
          <div className="states-dock">
            <BottomNavView current="dining" label="Sample phone dock: Date Night" />
          </div>
        </State>
        <State name="More active (Trip / NYC / Career)">
          <div className="states-dock">
            <BottomNavView current={null} moreActive label="Sample phone dock: More" />
          </div>
        </State>
      </section>

      <section aria-labelledby="states-today-command">
        <h2 id="states-today-command">Unified Today (Command Center)</h2>
        <State name="hero card: active trip stop with timer">
          <HeroCard
            hero={{
              kind: 'trip',
              label: 'Next',
              title: 'Dinner at Pujol',
              time: '7:30pm',
              detail: 'Polanco · confirmed',
              soon: 'in 42 min',
              then: 'Handshake Speakeasy · 10:00pm',
              href: '/trip#plan',
              section: 'trip',
            }}
          />
        </State>
        <State name="chronological timeline: dense day">
          <DayTimeline
            tripMeta={{ name: 'Mexico City', title: 'Roma + Condesa', warnings: ['Early start tomorrow: 5:00am'] }}
            overlap={{ kind: 'fits', text: 'Jazz on the Roof at 9:30pm — after dinner at Don Angie.' }}
            items={[
              { id: 't1', section: 'trip', sectionLabel: 'Mexico City', title: 'Coffee at Almanegra', when: '9:30am', meta: 'Roma Norte', tag: 'Booked', href: '/trip#plan', actionLabel: 'Open' },
              { id: 'd1', section: 'dining', sectionLabel: 'Date Night', title: 'Don Angie', when: '7:30pm', meta: '', tag: 'Planned', href: '/dining', actionLabel: 'Open', planned: { id: 1, name: 'Don Angie', status: 'planned' } },
              { id: 'c1', section: 'city', sectionLabel: 'NYC Today', title: 'Jazz on the Roof', when: '9:30pm', meta: 'Public Records', tag: '', href: '/city', actionLabel: 'Open' },
              { id: 'k1', section: 'kitchen', sectionLabel: 'Recipe Box', title: 'Miso-honey salmon', when: '', meta: 'Cooking at home', tag: '', href: '/kitchen?open=1', actionLabel: 'Cook' },
            ]}
            onConfirmNight={() => {}}
          />
        </State>
        <State name="glance grid: normal pacing">
          <GlanceGrid
            label="Sample glance: normal pacing"
            tiles={{
              money: { line: '$2,420 safe to spend', more: 'Rent Mon', href: '/money', pacing: { ratio: 0.72, days_left: 9, per_day: 268, short: false } },
              trip: { line: 'Mexico City tomorrow', more: '5 stops to book', href: '/trip#plan' },
              dining: { line: 'Sun · Don Angie', more: '7:30pm · confirmed', href: '/dining' },
              kitchen: { line: 'Tomorrow · Chicken shawarma', more: '3 this week', href: '/kitchen#week' },
              city: { line: 'Today · Jazz on the Roof', more: '8:00pm · Public Records', href: '/city' },
              career: { line: '6 achievements · 2 talks', more: 'Up to date', href: '/career', quiet: true },
            }}
          />
        </State>
        <State name="glance grid: tight before payday + amounts hidden">
          <GlanceGrid
            label="Sample glance: tight and hidden"
            moneyHidden
            tiles={{
              money: { line: '$180 safe to spend', more: '$120 short on Fri', href: '/money', pacing: { ratio: 0.14, days_left: 6, per_day: 30, short: true } },
              trip: { line: 'No trip planned', more: 'Trips live in Notion', href: '/trip', quiet: true },
            }}
          />
        </State>
      </section>

      <section aria-labelledby="states-week-strip">
        <h2 id="states-week-strip">Week strip</h2>
        <State name="empty">
          <WeekStrip
            label="Week strip: empty"
            week={WEEK_EMPTY}
            selectedDate="2026-11-18"
            todayDate="2026-11-18"
            onSelectDate={() => {}}
            onPrevWeek={() => {}}
            onNextWeek={() => {}}
          />
        </State>
        <State name="sparse">
          <WeekStrip
            label="Week strip: sparse"
            week={WEEK_SPARSE}
            selectedDate="2026-11-18"
            todayDate="2026-11-18"
            onSelectDate={() => {}}
            onPrevWeek={() => {}}
            onNextWeek={() => {}}
          />
        </State>
        <State name="dense">
          <WeekStrip
            label="Week strip: dense"
            week={WEEK_DENSE}
            selectedDate="2026-11-20"
            todayDate="2026-11-18"
            onSelectDate={() => {}}
            onPrevWeek={() => {}}
            onNextWeek={() => {}}
          />
        </State>
        <State name="loading">
          <WeekStrip
            label="Week strip: loading"
            week={WEEK_EMPTY}
            selectedDate="2026-11-18"
            todayDate="2026-11-18"
            loading
            onSelectDate={() => {}}
            onPrevWeek={() => {}}
            onNextWeek={() => {}}
          />
        </State>
        <State name="error">
          <WeekStrip
            label="Week strip: error"
            week={WEEK_EMPTY}
            selectedDate="2026-11-18"
            todayDate="2026-11-18"
            error="Could not load week summary."
            onSelectDate={() => {}}
            onPrevWeek={() => {}}
            onNextWeek={() => {}}
          />
        </State>
        <State name="offline">
          <WeekStrip
            label="Week strip: offline"
            week={WEEK_SPARSE}
            selectedDate="2026-11-18"
            todayDate="2026-11-18"
            error="Offline — showing saved week."
            onSelectDate={() => {}}
            onPrevWeek={() => {}}
            onNextWeek={() => {}}
          />
        </State>
      </section>

      <section aria-labelledby="states-micro-peek">
        <h2 id="states-micro-peek">Micro charts &amp; Quick peek</h2>
        <State name="spend sparkline: normal and amounts hidden">
          <div className="states-row">
            <SpendSparkline points={[42, 65, 28, 90, 54, 38, 72, 60, 48, 84, 52, 40, 68, 55]} />
            <SpendSparkline points={[42, 65, 28, 90]} hidden />
          </div>
        </State>
        <State name="pantry ring: empty (0/0), partial (7/10), full (10/10)">
          <div className="states-row">
            <PantryRing matched={0} total={0} label="Empty" />
            <PantryRing matched={7} total={10} label="In pantry" />
            <PantryRing matched={10} total={10} label="Ready" />
          </div>
        </State>
        <State name="temperature range bar">
          <div className="states-row">
            <TempRangeBar low={54} high={72} label="CDMX" />
            <TempRangeBar low={34} high={46} label="NYC" />
          </div>
        </State>
        <State name="quick peek sheet triggers (opens on demand: kitchen, dining, locked surprise, city, trip)">
          <TodayPeekSample />
        </State>
      </section>

      <section aria-labelledby="states-info-hint">
        <h2 id="states-info-hint">Info hint</h2>
        <State name="closed trigger">
          <div className="states-row">
            <span>Sell-out speeds</span>
            <InfoHint label="How sell-out speeds work" title="Sell-out speeds" align="start">
              <p>Patterns from reservation monitoring and interviews, not guarantees.</p>
            </InfoHint>
          </div>
        </State>
      </section>

      <section aria-labelledby="states-live-pill">
        <h2 id="states-live-pill">Ambient Live Pill &amp; Handoff</h2>
        <State name="idle (renders nothing)">
          <LivePillView mode="idle" />
        </State>
        <State name="cook timer running">
          <LivePillView mode="timer" label="Simmer sauce" clock="12:34" />
        </State>
        <State name="imminent Date Night drop">
          <LivePillView mode="drop" label="Don Angie" clock="03:42" />
        </State>
        <State name="active Trip stop">
          <LivePillView mode="trip" label="Pujol" clock="in 40 min" />
        </State>
        <State name="handoff toast (1-tap Open)">
          <HandoffToastView
            pending={{ path: '/dining#board', title: 'Date Night · Board', device: 'Mac' }}
            onOpen={() => {}}
            onDismiss={() => {}}
          />
        </State>
      </section>

      <section aria-labelledby="states-list-detail">
        <h2 id="states-list-detail">ListDetail</h2>
        <State name="empty">
          <ListDetail
            split
            detailLabel="Sample list-detail empty"
            list={<p>No items match.</p>}
            hasDetail={false}
          />
        </State>
        <State name="sparse (selected)">
          <ListDetail
            split
            detailLabel="Sample list-detail selected"
            list={<p>Blue Bottle Coffee · $6.50</p>}
            hasDetail
            detail={<p>Dining · Chase Sapphire · Nov 22</p>}
          />
        </State>
        <State name="dense">
          <ListDetail
            split
            detailLabel="Sample list-detail dense"
            list={<p>Trader Joe&apos;s · $84.20 · Blue Bottle · $6.50 · Subway · $2.90</p>}
            hasDetail
            detail={<p>Groceries · Looked over · 4 visits this month</p>}
          />
        </State>
        <State name="loading">
          <ListDetail
            split
            detailLabel="Sample list-detail loading"
            list={<Pending show label="Loading items" />}
            hasDetail={false}
            empty={<Pending show label="Loading details" />}
          />
        </State>
        <State name="error">
          <ListDetail
            split
            detailLabel="Sample list-detail error"
            list={<p>Could not load items.</p>}
            hasDetail
            detail={<p>Could not load item details. Try again.</p>}
          />
        </State>
        <State name="offline">
          <ListDetail
            split
            detailLabel="Sample list-detail offline"
            list={<p>Saved copy from 2h ago.</p>}
            hasDetail
            detail={<p>Read-only while offline.</p>}
          />
        </State>
      </section>

      <section aria-labelledby="states-board">
        <h2 id="states-board">Board</h2>
        <State name="sparse">
          <Board id="states-sparse" label="Sparse board" storage={memory()}
            panels={[panel('a', 'Calendar', 'half'), panel('b', 'The night', 'half')]} />
        </State>
        <State name="dense">
          <Board id="states-dense" label="Dense board" storage={memory()}
            panels={['Month', 'Tonight', 'Next up', 'Planned', 'Live scan', 'Alarms', 'Drops', 'Lessons']
              .map((t, i) => panel(`d${i}`, t, i < 2 ? 'half' : 'third'))} />
        </State>
      </section>
    </div>
  );
}
