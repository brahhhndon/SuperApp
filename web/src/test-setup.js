import '@testing-library/jest-dom/vitest';
import { configure } from '@testing-library/react';
import { afterEach, beforeEach, vi } from 'vitest';
import { queryClient } from './shared/store/client.js';
import { __testing as clock } from './shared/store/clock.js';
import { __testing as status } from './shared/store/status.js';
import { __testing as attention } from './shared/store/attention.js';
import { __testing as copies } from './shared/store/copies.js';
import { resetFolds } from './shared/folds.js';

// A screen that updates after a fetch is waited for up to 5 seconds, not the
// library's 1. Several hooks and agents run this suite at once on one machine
// (2026-11-11), and a different test missed its one-second wait on each run
// (a fold, a card sheet, an investment's activity): they all passed alone. A test
// that passes returns the moment its screen has updated, so only a slow machine
// ever waits longer.
configure({ asyncUtilTimeout: 5000 });

// The device copy of the app's data lives in memory under test. Cleared after
// each one, so a test that goes offline meets only what it saved itself.
afterEach(() => {
  queryClient.clear();
  status.reset();
  clock.reset();
  attention.reset();
  copies.reset();
  resetFolds();
});

// No matchMedia unless a test sets one, so a screen a test says nothing about is a
// phone's. jsdom 31.1 added its own, which answers for a 1024 x 768 computer: Money's
// Activity then showed its filters without the Filters button, and other tests kept
// passing while they looked at a different layout (Dec 28).
delete globalThis.matchMedia;

// Time travel, on request: SUPERAPP_TEST_NOW=2026-11-02T20:00 runs every test
// as if it were then. Off by default. Twice in two nights a test written
// before the trip broke when the real date walked into its fixture's trip
// (Oct 27, Oct 28); `bash scripts/time-travel-tests.sh` runs the suite at the
// dates that matter, so the next one is found before the day arrives.
const NOW = globalThis.process?.env?.SUPERAPP_TEST_NOW;
if (NOW) {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date(NOW));
  });
}
