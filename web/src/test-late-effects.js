/**
 * A busy machine, on purpose (vitest.late.config.js). Runs before React loads, so React's scheduler
 * picks these up: every turn it hands back to the event loop comes back 30ms late, the way a starved
 * loop brings it back when many test workers share one Mac. Effects after a commit then run after
 * Testing Library has found the screen, which is when a tap that depends on them is lost.
 *
 * Under normal load this ordering happens only now and then; here it happens every time, so a fix
 * for it stays fixed. Nov 19: a fold stayed shut after a tap (shared/folds.js, useFold).
 *
 * The delay uses the setTimeout captured here, when the shim loads, not whatever setTimeout is global
 * when React asks. A test's fake timers then can't take the delay over and park React's work on the
 * test's clock, so files that fake setTimeout run late too (second review, Nov 20: 25 files, about 375
 * tests, were left out of the run for that alone, and two of them really failed late).
 */
const LATE_MS = 30;
const realTimeout = globalThis.setTimeout;
// Read by the few tests vitest.late.config.js lists in LATE_SKIPS, through `it.skipIf(globalThis.__LATE_EFFECTS__)`.
globalThis.__LATE_EFFECTS__ = true;
// Work held back past the end of a test file finds its jsdom window gone ("window is not defined" from
// React's scheduler, an unhandled error that fails the whole run: Nov 21, reviewCards.test.jsx). A real
// page never outlives its window, so work that arrives after teardown is dropped, not run.
const alive = () => typeof globalThis.window !== 'undefined';
const realImmediate = globalThis.setImmediate;
if (realImmediate) {
  globalThis.setImmediate = (fn, ...args) => realImmediate(() => realTimeout(() => { if (alive()) fn(...args); }, LATE_MS));
}
const RealChannel = globalThis.MessageChannel;
if (RealChannel) {
  globalThis.MessageChannel = class LateChannel extends RealChannel {
    constructor() {
      super();
      const send = this.port2.postMessage.bind(this.port2);
      this.port2.postMessage = (message) => realTimeout(() => { if (alive()) send(message); }, LATE_MS);
    }
  };
}
