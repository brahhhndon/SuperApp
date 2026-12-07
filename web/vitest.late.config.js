// The late-effects run (src/test-late-effects.js): React's scheduler comes back late, as it does on a
// busy machine. `npm test` runs it after the main suite. Nov 19: folds stayed shut after a tap, only
// under load. Nov 20: it ran a hand-picked list of three files, and ten tests in eight other files lost
// their taps the same way. So it runs every test file now; LATE_SKIPS below names the tests it skips.
import base from './vite.config.js';

const config = typeof base === 'function' ? base({ mode: 'test', command: 'serve' }) : base;

// Tests that can't run late, each with why. Since the second review (Nov 20) the shim delays React through
// the setTimeout it captured at load, so a file that fakes setTimeout runs here like any other; whole files
// were left out for that before (25 of them). What is left is a test that drives React through its own
// fake clock for many minutes: every turn of React's then waits the shim's real 30ms. Each test listed
// here is written `it.skipIf(globalThis.__LATE_EFFECTS__)(...)`, and src/lateRun.test.js checks the two
// match exactly.
export const LATE_SKIPS = [
  {
    file: 'src/sections/dining/components/DiscoveriesScreen.test.jsx',
    test: 'stops polling rather than following a lost run for ever',
    why: 'advances 20 minutes of fake time, 1,200 one-second polls; each redraw waits the real 30ms, past the 20s limit',
  },
];

export default {
  ...config,
  test: {
    ...config.test,
    // The delay must be in place before test-setup.js loads React.
    setupFiles: ['./src/test-late-effects.js', './src/test-setup.js'],
    include: ['src/**/*.test.{js,jsx}'],
    exclude: (config.test.exclude || []).filter((p) => !p.includes('.late.')),
  },
};
