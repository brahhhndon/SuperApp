import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes } from 'react-router';
import Shell from './shared/Shell.jsx';
import { CLOSED_SECTIONS, DEFAULT_SECTION, SECTIONS } from './shared/sections.js';
import NotAvailable from './shared/NotAvailable.jsx';
import { isPartner } from './shared/viewer.js';
import SectionPending from './shared/SectionPending.jsx';
import Today from './shared/Today.jsx';

/**
 * Four sections under one shell.
 *
 * Real routes, not the hash routing dining used or the `useState('box')` tabs
 * kitchen used. Both worked for one app; four sections with deep links is
 * where a router earns its dependency.
 *
 * Sections are lazy: each is a separate chunk, so opening Date Night does not
 * download the recipe box. It also keeps one section's runtime error off the
 * other two — a section that fails to load fails alone.
 *
 * Their stylesheets are imported by the section modules, so a section's CSS
 * arrives with its code rather than in the initial bundle. Each is scoped to
 * `.section-<id>` (see scripts/scope-section-css.mjs), which is what lets three
 * stylesheets that were never written to coexist share one document.
 */
const Dining = lazy(() => import('./sections/dining/index.jsx'));
const Kitchen = lazy(() => import('./sections/kitchen/index.jsx'));
const City = lazy(() => import('./sections/city/index.jsx'));
const Career = lazy(() => import('./sections/career/index.jsx'));
const Trip = lazy(() => import('./sections/trip/index.jsx'));
const Money = lazy(() => import('./sections/money/index.jsx'));
// Rarely opened and never first: a chunk of its own.
// Opened now and then, not on launch: out of the shell every screen downloads.
const Schedules = lazy(() => import('./shared/Schedules.jsx'));
const Review = lazy(() => import('./shared/Review.jsx'));
const Vitals = lazy(() => import('./shared/Vitals.jsx'));
const AiLog = lazy(() => import('./shared/AiLog.jsx'));
const Widgets = lazy(() => import('./shared/Widgets.jsx'));
// Search and its Add (Capture.jsx): most launches never open it, and eager
// it was about 6 kB gzip of every screen's first download, where Lighthouse's
// LCP on Date Night and Trip sat over its 3 s gate (Nov 2).
const Search = lazy(() => import('./shared/Search.jsx'));
// Every shared component in its states, for review and screenshots; unlinked.
const States = lazy(() => import('./shared/States.jsx'));

const LOADED = {
  dining: Dining,
  kitchen: Kitchen,
  city: City,
  career: Career,
  trip: Trip,
  money: Money,
};

/** Where "/" goes: Unified Today on both phone and desktop (Wave 2 UX). */
export function startTarget() {
  return { path: '/today', state: null };
}

function Start() {
  const target = startTarget();
  return <Navigate to={target.path} replace state={target.state} />;
}

/**
 * The installed app opens at "/" (the manifest's start_url). Resolved before
 * the first render, the first frame is already Unified Today with no blank
 * redirect flash.
 */
export function resolveStartBeforeRender(win = globalThis.window) {
  if (!win || win.location.pathname !== '/') return;
  const { path, state } = startTarget();
  win.history.replaceState({ usr: state, key: 'start', idx: 0 }, '', `${path}${win.location.search}${win.location.hash}`);
}

function Loading() {
  return <div className="shell-placeholder" data-fallback=""><p>Loading&hellip;</p></div>;
}

export default function App() {
  return (
    <Routes>
      <Route element={<Shell />}>
        {/* "/" is where the installed app starts: back to where you were if
            that was recent, otherwise the default section. */}
        <Route index element={<Start />} />
        {/* Eagerly loaded: Unified Today is the launch screen on phone and desktop. */}
        <Route path="/today" element={<Today />} />
        {/* Old bookmarks / shortcuts to /home land cleanly on Unified Today. */}
        <Route path="/home" element={<Navigate to="/today" replace />} />
        {/* Not a section either, and for the same reason as Today: there are
            four schedulers in the process and this reads across all of them.
            Lazy: it was eager while small, but at 9 kB minified it was
            weighing on every screen's first paint for a page visited rarely. */}
        <Route path="/schedules" element={isPartner() ? <NotAvailable /> : <Suspense fallback={<Loading />}><Schedules /></Suspense>} />
        {/* The weekly check-in (Review.jsx); Today and Home link to it when it is due. */}
        <Route path="/review" element={isPartner() ? <NotAvailable /> : <Suspense fallback={<Loading />}><Review /></Suspense>} />
        <Route path="/search" element={<Suspense fallback={<Loading />}><Search /></Suspense>} />
        <Route path="/vitals" element={isPartner() ? <NotAvailable /> : <Suspense fallback={<Loading />}><Vitals /></Suspense>} />
        <Route path="/ai-log" element={isPartner() ? <NotAvailable /> : <Suspense fallback={<Loading />}><AiLog /></Suspense>} />
        <Route path="/widgets" element={isPartner() ? <NotAvailable /> : <Suspense fallback={<Loading />}><Widgets /></Suspense>} />
        <Route path="/__states" element={<Suspense fallback={<Loading />}><States /></Suspense>} />
        {/* A part of the app this person may not open, at its own address: said, not redirected,
            and never loaded (sections.js). */}
        {CLOSED_SECTIONS.map((section) => (
          <Route key={section.id} path={`${section.path}/*`} element={<NotAvailable name={section.name} />} />
        ))}
        {SECTIONS.map((section) => {
          const Section = LOADED[section.id];
          return (
            <Route
              key={section.id}
              path={`${section.path}/*`}
              element={
                Section ? (
                  // The wrapper class is what the section's stylesheet is
                  // scoped to. It is not [data-section] — that lives on <html>
                  // for the palette, and scoping rules there would let one
                  // section's bare element styles reach the shell's chrome.
                  <div className={`section-${section.id}`}>
                    <Suspense fallback={<Loading />}>
                      <Section />
                    </Suspense>
                  </div>
                ) : (
                  <SectionPending section={section} />
                )
              }
            />
          );
        })}
        {/* An unknown path lands on the default section rather than a dead end —
            there is one user and no deep-link history worth preserving. */}
        <Route path="*" element={<Navigate to={DEFAULT_SECTION.path} replace />} />
      </Route>
    </Routes>
  );
}
