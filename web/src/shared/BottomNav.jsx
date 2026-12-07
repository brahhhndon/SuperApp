import { Suspense, lazy, useState } from 'react';
import { Link, useLocation } from 'react-router';
import Icon from './Icon.jsx';
import { SECTIONS, sectionForPath } from './sections.js';
import { usePointerNavigation } from './pointerNav.js';
import { isPartner } from './viewer.js';
import { scrollToTop } from './tabsAway.js';

const loadSheet = () => import('./Sheet.jsx');
const Sheet = lazy(loadSheet);

/**
 * The four sections pinned under a thumb on iPhone, plus More (Wave 1 UX).
 * Today is always first; Money, Date Night and Recipes are the daily sections;
 * Trip, NYC Today and Career (owner only) live one tap away in the More sheet,
 * with active/upcoming Trip also surfaced directly on Today's hero & glance strip.
 */
export const PINNED_IDS = ['money', 'dining', 'kitchen'];

export function pinnedTabs() {
  return [
    { id: 'today', path: '/today', label: 'Today', icon: 'today' },
    ...PINNED_IDS.flatMap((id) => {
      const s = SECTIONS.find((x) => x.id === id);
      return s ? [{ id: s.id, path: s.path, label: s.short || s.name, icon: s.icon }] : [];
    }),
  ];
}

export function moreSections() {
  const pinned = new Set(PINNED_IDS);
  return SECTIONS.filter((s) => !pinned.has(s.id));
}

/** Pure view for `/__states` and tests. */
export function BottomNavView({
  tabs = pinnedTabs(),
  current = 'today',
  moreActive = false,
  moreOpen = false,
  onNavigate,
  onMore,
  onPreload,
  label = 'Primary',
  className = '',
}) {
  return (
    <nav className={`shell-dock${className ? ` ${className}` : ''}`} aria-label={label}>
      {tabs.map((tab) => {
        const active = tab.id === current;
        return (
          <Link
            key={tab.id}
            to={tab.path}
            onClick={(event) => {
              // The tab you are on, tapped again: back to the top of the page,
              // as an iPhone app's tab bar does, rather than a reload of it.
              if (active && !(event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)) {
                event.preventDefault();
                scrollToTop();
                return;
              }
              onNavigate?.(event);
            }}
            className={`shell-dock-item${active ? ' is-active' : ''}`}
            aria-current={active ? 'page' : undefined}
            data-for={tab.id}
          >
            <Icon name={tab.icon} size={1.25} />
            <span className="shell-dock-label">{tab.label}</span>
          </Link>
        );
      })}
      <button
        type="button"
        className={`shell-dock-item shell-dock-more${moreActive || moreOpen ? ' is-active' : ''}`}
        aria-expanded={moreOpen}
        aria-haspopup="dialog"
        onClick={onMore}
        onPointerDown={onPreload}
        onFocus={onPreload}
      >
        <Icon name="other" size={1.25} />
        <span className="shell-dock-label">More</span>
      </button>
    </nav>
  );
}

/** Live iPhone bottom tab bar + More sheet. Hidden at `--medium` and up. */
export default function BottomNav({ themeLabel = 'Auto', onCycleTheme }) {
  const location = useLocation();
  const pointerNav = usePointerNavigation();
  const partner = isPartner();
  const [open, setOpen] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const tabs = pinnedTabs();
  const extras = moreSections();
  const section = sectionForPath(location.pathname);
  const activeId = location.pathname === '/today'
    ? 'today'
    : section?.id || null;
  const pinnedSet = new Set(tabs.map((t) => t.id));
  const current = activeId && pinnedSet.has(activeId) ? activeId : null;
  const moreActive = !current;

  const openMore = () => {
    setLoaded(true);
    setOpen((v) => !v);
  };
  const close = () => setOpen(false);

  return (
    <>
      <BottomNavView
        tabs={tabs}
        current={current}
        moreActive={moreActive}
        moreOpen={open}
        onNavigate={pointerNav}
        onMore={openMore}
        onPreload={loadSheet}
      />
      {loaded && (
        <Suspense fallback={null}>
          <Sheet open={open} onClose={close} title="More" label="More sections and tools">
            <div className="shell-more-sheet">
              <div className="shell-more-group">
                <p className="shell-display-label">Sections</p>
                <ul className="shell-more-list">
                  {extras.map((s) => {
                    const active = section?.id === s.id;
                    return (
                      <li key={s.id}>
                        <Link
                          to={s.path}
                          onClick={(e) => { pointerNav(e); close(); }}
                          className={`shell-more-row${active ? ' is-active' : ''}`}
                          aria-current={active ? 'page' : undefined}
                          data-for={s.id}
                        >
                          <Icon name={s.icon} size={1.25} />
                          <span className="shell-more-text">
                            <span className="shell-more-name">{s.name}</span>
                            {s.tagline && <span className="shell-more-sub">{s.tagline}</span>}
                          </span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
              <div className="shell-more-group">
                <p className="shell-display-label">Tools</p>
                <ul className="shell-more-list">
                  {!partner && (
                    <li>
                      <Link
                        to="/review"
                        onClick={(e) => { pointerNav(e); close(); }}
                        className={`shell-more-row${location.pathname === '/review' ? ' is-active' : ''}`}
                      >
                        <Icon name="check" size={1.2} />
                        <span className="shell-more-text">
                          <span className="shell-more-name">Weekly review</span>
                        </span>
                      </Link>
                    </li>
                  )}
                  {!partner && (
                    <li>
                      <Link
                        to="/schedules"
                        onClick={(e) => { pointerNav(e); close(); }}
                        className={`shell-more-row${location.pathname === '/schedules' ? ' is-active' : ''}`}
                      >
                        <Icon name="schedule" size={1.2} />
                        <span className="shell-more-text">
                          <span className="shell-more-name">Schedules</span>
                        </span>
                      </Link>
                    </li>
                  )}
                  {onCycleTheme && (
                    <li>
                      <button
                        type="button"
                        className="shell-more-row"
                        onClick={onCycleTheme}
                      >
                        <Icon name="afternoon" size={1.2} />
                        <span className="shell-more-text">
                          <span className="shell-more-name">Appearance</span>
                          <span className="shell-more-sub">{themeLabel}</span>
                        </span>
                      </button>
                    </li>
                  )}
                </ul>
              </div>
            </div>
          </Sheet>
        </Suspense>
      )}
    </>
  );
}
