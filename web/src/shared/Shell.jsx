import { ViewTransition, useEffect, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate, useNavigationType } from 'react-router';
import Boundary from './Boundary.jsx';
import { SECTIONS, sectionForPath } from './sections.js';
import Icon from './Icon.jsx';
import DisplayMenu from './DisplayMenu.jsx';
import ConnectionBanner from './ConnectionBanner.jsx';
import { watchOpens } from './opens.js';
import { notePageLeft } from './store/status.js';
import { saysMore, usePageTitle } from './pageTitle.js';
import Bell, { NowBanner } from './Bell.jsx';
import HandoffHost, { sendHandoff } from './Handoff.jsx';
import LivePill from './LivePill.jsx';
import Shortcuts from './Shortcuts.jsx';
import PaletteHost, { OPEN_PALETTE } from './PaletteHost.jsx';
import CaptureHost, { OPEN_CAPTURE } from './CaptureHost.jsx';
import BottomNav from './BottomNav.jsx';
import { ShellArrangeContext } from './arrangeRegistry.js';
import { listShortcuts } from './shortcuts.js';
import { useLinkHold, usePointerNavigation } from './pointerNav.js';
import { watchDisclosures } from './reveal.js';
import { watchScrollHints } from './scrollHint.js';
import { installEdgeBack } from './edgeBack.js';
import { useTabsAway } from './tabsAway.js';
import { useRouteArrival } from './routeArrival.js';
import { useSkipClosedSheets } from './useBackCloses.js';
import { applyTheme, nextTheme, readTheme, resolveTheme, writeTheme } from './theme.js';
import Sidebar, { SidebarToggle } from './Sidebar.jsx';
import { applySidebar, readSidebar } from './sidebar.js';
import './shell.css';
import { isPartner } from './viewer.js';

/**
 * The chrome around all three sections.
 *
 * Its one real job beyond navigation: stamping `data-section` on the document
 * element. Every palette in tokens.css hangs off that attribute, so this is
 * what makes a section look like itself. Set on `document.documentElement`
 * rather than on a wrapper div because `html` and `body` both paint the ground,
 * and a wrapper would leave the page behind them the wrong color when the
 * content is shorter than the viewport or when iOS rubber-bands past it.
 */
// What the phone's top bar calls the screens that are not sections.
const TITLES = {
  '/today': 'Today', '/search': 'Search', '/schedules': 'Schedules',
  '/review': 'Weekly check-in', '/vitals': 'Speed', '/ai-log': 'AI log',
};

export default function Shell() {
  // His partner has no Add (capture is the owner's) and no Schedules (viewer.js).
  const partner = isPartner();
  const location = useLocation();
  // What the last page drew from this device's copy says nothing about this one (status.js).
  const lastPath = useRef(location.pathname);
  useEffect(() => {
    if (lastPath.current !== location.pathname) notePageLeft();
    lastPath.current = location.pathname;
  }, [location.pathname]);
  // Which sections get opened, as numbers on his own server (opens.js).
  const opens = useRef(null);
  useEffect(() => {
    if (partner || !import.meta.env.PROD) return undefined;
    opens.current = watchOpens();
    return () => { opens.current.stop(); opens.current = null; };
  }, [partner]);
  useEffect(() => { opens.current?.arrive(location.pathname); }, [location.pathname]);
  // A section's tab row tucks away while the page scrolls down (tabsAway.js).
  useTabsAway(location.pathname);
  // Another page opens at its top, with focus on its heading (routeArrival.js).
  const navigationType = useNavigationType();
  useRouteArrival(location.pathname, navigationType);
  useSkipClosedSheets(location, navigationType);
  const pointerNav = usePointerNavigation();
  // A link pressed as a page transition starts stays in the app (pointerNav.js).
  useLinkHold();
  const section = sectionForPath(location.pathname);
  const barRef = useRef(null);
  const navRef = useRef(null);

  // The stored choice, read once. `index.html` has already stamped it before
  // first paint; this is the same value, held so the button can label itself.
  const [theme, setTheme] = useState(() => readTheme());

  // `system` is not a fixed appearance, so the label has to track the OS while
  // that is what is chosen — otherwise the button reads "Auto" and says nothing
  // about what the reader is actually looking at.
  const [prefersLight, setPrefersLight] = useState(
    () => globalThis.matchMedia?.('(prefers-color-scheme: light)').matches ?? false,
  );
  useEffect(() => {
    const query = globalThis.matchMedia?.('(prefers-color-scheme: light)');
    if (!query?.addEventListener) return undefined;
    const onChange = (event) => setPrefersLight(event.matches);
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, []);

  useEffect(() => { applyTheme(theme); }, [theme]);
  // Open or collapsed, as this device left it; index.html stamps it first.
  useEffect(() => { applySidebar(readSidebar()); }, []);

  // One listener for every disclosure in the app — see reveal.js. It lives in
  // the shell because it is a property of the whole document, not of any
  // section, and because a section mounting later still gets it.
  useEffect(() => watchDisclosures(), []);
  // And every row that scrolls sideways says so (scrollHint.js).
  useEffect(() => watchScrollHints(), []);
  // A swipe in from the left edge goes back, in the installed app, which has
  // no browser to do it (edgeBack.js): an open sheet closes, else to the page
  // before, or Today. A sheet's own history entry has the page's `idx`, so on
  // the first page of a visit the swipe left the page with the sheet open. So
  // has a pushed detail's (`detail`: a night or a restaurant in Date Night).
  const navigate = useNavigate();
  useEffect(() => installEdgeBack(() => {
    const { sheet, detail } = globalThis.history?.state || {};
    if (sheet || detail) globalThis.history.back();
    else if ((globalThis.history?.state?.idx ?? 0) > 0) navigate(-1);
    else if (globalThis.location?.pathname !== '/today') navigate('/today');
  }), [navigate]);

  const cycleTheme = () => {
    const next = nextTheme(theme);
    writeTheme(next);
    setTheme(next);
  };

  useEffect(() => {
    const root = document.documentElement;
    if (section) {
      root.setAttribute('data-section', section.id);
      document.title = `${section.name} · Super App`;
    } else {
      root.removeAttribute('data-section');
      document.title = TITLES[location.pathname] ? `${TITLES[location.pathname]} · Super App` : 'Super App';
    }
  }, [section, location.pathname]);

  // Keep the current tab on screen. With six tabs the nav scrolls on anything
  // narrower than a laptop, and it did not follow the route: opening Trip from
  // a link showed Date Night through Career and no sign of where you were.
  // Only the nav moves — never the page — and only when the tab is out of view.
  //
  // Again whenever a tab changes width, until the reader moves the nav: once
  // was not enough. The bar settles after first paint (the webfont arrives,
  // the bell gains its count), and at 834px Trip's own tab ended up scrolled
  // back out of view (the baselines of 2026-10-28).
  //
  // Each pass decides from where the nav stood when the route changed, never
  // from where an earlier pass left it. Geist swaps in after first paint, so a
  // pass on the fallback font's widths found Career out of view and centered
  // it; the font arrived, Career fit, and the nav stayed centered. A load with
  // the font already there left it at the start. Same page, two bars (the
  // 834px and 1024px screenshots of 2026-10-29). Now the last layout decides.
  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return undefined;
    let following = true;
    const start = nav.scrollLeft;
    const keep = () => {
      const tab = following && nav.querySelector('.is-active');
      if (!tab) return;
      const outer = nav.getBoundingClientRect();
      const inner = tab.getBoundingClientRect();
      const left = inner.left - outer.left + nav.scrollLeft;
      const from = Math.min(start, Math.max(0, nav.scrollWidth - nav.clientWidth));
      const fits = left >= from && left + inner.width <= from + outer.width;
      nav.scrollLeft = fits ? from : left - (outer.width - inner.width) / 2;
    };
    keep();
    const sizes = typeof ResizeObserver === 'function' ? new ResizeObserver(keep) : null;
    const watch = () => {
      if (!sizes) return;
      sizes.observe(nav);
      for (const tab of nav.children) sizes.observe(tab);
    };
    watch();
    // A tab that arrives later is watched too, and moves the others.
    const added = typeof MutationObserver === 'function'
      ? new MutationObserver(() => { watch(); keep(); }) : null;
    added?.observe(nav, { childList: true });
    globalThis.document?.fonts?.ready?.then(keep);
    const leave = () => { following = false; sizes?.disconnect(); added?.disconnect(); };
    nav.addEventListener('pointerdown', leave, { once: true });
    nav.addEventListener('wheel', leave, { once: true, passive: true });
    return () => {
      leave();
      nav.removeEventListener('pointerdown', leave);
      nav.removeEventListener('wheel', leave);
    };
  }, [location.pathname]);

  // Publish the nav's height so a section can stick its own bar *below* it.
  //
  // Measured rather than hardcoded: the bar's height comes from its content
  // plus `env(safe-area-inset-top)`, which is zero on a laptop and not on a
  // notched phone. A section that guesses gets it wrong on one of the two.
  //
  // This exists because Discoveries' filter bar also pinned to `top: 0`, with a
  // higher z-index, and covered these tabs completely as soon as you scrolled.
  useEffect(() => {
    const bar = barRef.current;
    if (!bar) return undefined;
    const publish = () => {
      const rect = bar.getBoundingClientRect();
      document.documentElement.style.setProperty(
        '--shell-bar-h', `${Math.round(Math.max(rect.height, rect.bottom))}px`,
      );
    };
    publish();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(publish);
    observer.observe(bar);
    return () => observer.disconnect();
  }, []);

  const barTitle = section ? section.name : TITLES[location.pathname] || 'Super App';
  const page = usePageTitle(location.pathname);
  const showPage = page.past && saysMore(page.title, barTitle);

  const themeLabel = theme === 'system'
    ? `Auto (${resolveTheme(theme, prefersLight)})`
    : theme === 'light' ? 'Light' : 'Dark';

  return (
    <ShellArrangeContext.Provider value>
    <div className="shell">
      <div className="shell-ambient" aria-hidden="true" />
      <div className="shell-status-cap" aria-hidden="true" />
      <a className="shell-skip" href="#main">Skip to content</a>
      <header className="shell-bar" ref={barRef}>
        <div className="shell-bar-row">
        {/* From --large the sections are in the sidebar; this opens and
            collapses it (Sidebar.jsx). Not drawn below. */}
        <SidebarToggle />
        <nav className="shell-nav" aria-label="Sections" ref={navRef}>
          {/* Not in SECTIONS: it is not a section. It has no palette, no
              stylesheet of its own and no lazy chunk — it reads from all three
              and belongs to none, which is exactly why it sits in the shell. */}
          <NavLink
            to="/today"
            onClick={pointerNav}
            className={({ isActive }) => `shell-tab shell-tab-today${isActive ? ' is-active' : ''}`}
          >
            <span className="shell-tab-name">Today</span>
          </NavLink>
          {SECTIONS.map((s) => (
            <NavLink
              key={s.id}
              to={s.path}
              onClick={pointerNav}
              className={({ isActive }) => `shell-tab${isActive ? ' is-active' : ''}`}
              data-for={s.id}
            >
              <span className="shell-tab-name">{s.name}</span>
            </NavLink>
          ))}

        </nav>

          {/* On a phone the top tabs are hidden (BottomNav handles switching);
              the bar names where you are, stepping up to the page's scrolled
              title when it says more than the section name. */}
          <p className={`shell-brand${showPage ? ' is-page' : ''}`} aria-hidden="true">
            <span className="shell-brand-name" key={showPage ? 'page' : 'bar'}>{showPage ? page.title : barTitle}</span>
          </p>

          {/* Ambient Live Pill: cook timers, imminent drops, active trip leg. */}
          <LivePill />
          {/* Needs-you (phase 2.7): part of the frame on every screen. */}
          <Bell />
          {/* In-place Quick Capture (owner only): opens Capture sheet/dialog
              without navigating away from the current screen. */}
          {!partner && (
            <button
              type="button"
              className="shell-settings shell-action shell-add"
              onClick={() => globalThis.dispatchEvent(new Event(OPEN_CAPTURE))}
              aria-label="Add"
              title="Add a link, a note, or say it"
            >
              <Icon name="plus" />
              <span className="shell-settings-name">Add</span>
            </button>
          )}
          {/* In-place Command Palette (`⌘K`): instant Go to, Find, and Do. */}
          <button
            type="button"
            className="shell-settings shell-action"
            onClick={() => globalThis.dispatchEvent(new Event(OPEN_PALETTE))}
            aria-label="Search"
            title="Search every section"
          >
            <Icon name="search" />
            <span className="shell-settings-name">Search</span>
          </button>
          {/* Layout (Arrange), text size, spacing, page width and colors. */}
          <DisplayMenu />
          {/* Appearance toggle: in the top bar on computer/tablet, and inside
              the More sheet on phone so the phone bar stays uncluttered. */}
          <button
            type="button"
            className="shell-settings shell-theme shell-tool"
            onClick={cycleTheme}
            data-theme-choice={theme}
            title={
              theme === 'system'
                ? `Following your system (${resolveTheme(theme, prefersLight)})`
                : `Always ${theme}`
            }
            // The name starts with the word on the button (WCAG 2.5.3, Label
            // in Name): someone using Voice Control says "Auto", and a name
            // beginning "Appearance" would not match it.
            aria-label={
              theme === 'system'
                ? `Auto appearance: following your system, currently ${resolveTheme(theme, prefersLight)}. Change.`
                : `${theme === 'light' ? 'Light' : 'Dark'} appearance: always ${theme}. Change.`
            }
          >
            <span aria-hidden="true">
              {theme === 'system' ? '\u25D0' : theme === 'light' ? '\u2600' : '\u263E'}
            </span>
            <span className="shell-settings-name">
              {theme === 'system' ? 'Auto' : theme === 'light' ? 'Light' : 'Dark'}
            </span>
          </button>
          {/* Schedules are the owner's alone: his partner's account cannot change or see them. */}
          {!partner && (
            <NavLink
              to="/schedules"
              onClick={pointerNav}
              className={({ isActive }) => `shell-settings shell-tool${isActive ? ' is-active' : ''}`}
              aria-label="Schedules"
              title="When everything runs"
            >
              <Icon name="schedule" />
              <span className="shell-settings-name">Schedules</span>
            </NavLink>
          )}
        </div>
      </header>

      {/* A row from --large: the sidebar, then the page. Below, a box that
          draws nothing of its own (shell.css), so the phone is as it was. */}
      <div className="shell-body">
      <Sidebar />
      <main id="main" className="shell-main" tabIndex={-1}>
        <ConnectionBanner />
        <NowBanner />
        {/* Animates only for navigations tagged `pointer` (usePointerNavigation);
            every other route change, and every update inside a page, cuts. */}
        <ViewTransition default="none" update={{ pointer: 'shell-page', default: 'none' }}>
          {/* A screen that throws shows its own card; the frame stays, and the
              card clears when you go somewhere else (Boundary.jsx). */}
          <Boundary resetKey={`${location.pathname}${location.hash}`}>
            <Outlet />
          </Boundary>
        </ViewTransition>
      </main>
      </div>

      {/* 5-slot phone bottom tab bar (BottomNav.jsx): Today, Money, Date Night,
          Recipes, and More. Hidden at --medium and up. */}
      <BottomNav themeLabel={themeLabel} onCycleTheme={cycleTheme} />

      {/* G then a letter, and `?` for the list (Shortcuts.jsx). */}
      <Shortcuts />
      {/* ⌘K: go to, find or do (Palette.jsx). */}
      <PaletteHost actions={{
        cycleTheme,
        openCapture: partner ? undefined : () => globalThis.dispatchEvent(new Event(OPEN_CAPTURE)),
        sendHandoff: partner ? undefined : () => {
          sendHandoff({
            path: `${location.pathname}${location.search}${location.hash}`,
            title: barTitle,
            section: section?.id || '',
          });
        },
        showShortcuts: () => listShortcuts().find((s) => s.id === 'keys')?.run(),
      }} />
      {/* N / + button: in-place Quick Capture (CaptureHost.jsx). */}
      <CaptureHost />
      {/* Owner-only SSE device handoff listener + Liquid Glass toast. */}
      <HandoffHost />

    </div>
    </ShellArrangeContext.Provider>
  );
}
