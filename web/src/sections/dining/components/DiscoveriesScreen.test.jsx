/**
 * The Discoveries triage layout.
 *
 * The screen is a queue you work through, not a page you read. On a real box it
 * held 39 rows across three areas and 14 of Greenpoint's 19 sat in the bucket
 * least likely to need a decision — so the design is about getting to the rows
 * that matter, and these tests are about that rather than about appearance.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import DiscoveriesScreen from './DiscoveriesScreen.jsx';
import api from '../api.js';

vi.mock('../api.js', () => ({
  default: {
    discoveries: vi.fn(),
    discoveryStatus: vi.fn(),
    approveDiscovery: vi.fn(),
    dismissDiscovery: vi.fn(),
    snoozeDiscovery: vi.fn(),
    researchDiscovery: vi.fn(),
    restoreDiscovery: vi.fn(),
    runDiscovery: vi.fn(),
    runDiscoveries: vi.fn(),
    discoveryProgress: vi.fn(),
  },
}));

let nextId = 0;
const row = (name, tier, over = {}) => ({
  id: ++nextId,
  name,
  priority_tier: tier,
  neighborhood: tier === 'greenpoint' ? 'Greenpoint' : 'Elsewhere',
  borough: tier === 'manhattan' ? 'Manhattan' : 'Brooklyn',
  cuisine: 'Italian',
  summary: `Why ${name} is interesting.`,
  buzz_note: '',
  source_name: 'Eater New York',
  source_url: 'https://example.test/a',
  // Long past, so it lands in "Opened a while ago" unless overridden.
  opening_date: '2020-03-01',
  opening_status: 'already_open',
  opening_date_precision: 'stated',
  times_seen: 2,
  status: 'new',
  is_active: true,
  research_attempts: 0,
  ...over,
});

const SOON = { opening_status: 'opening_soon', opening_date: null, opening_date_precision: null };

function dataset() {
  nextId = 0;
  return [
    row('Chipotle', 'greenpoint', SOON),
    ...Array.from({ length: 6 }, (_, i) => row(`Old Greenpoint ${i}`, 'greenpoint')),
    row('Soon In Brooklyn', 'brooklyn', SOON),
    ...Array.from({ length: 4 }, (_, i) => row(`Old Brooklyn ${i}`, 'brooklyn')),
    ...Array.from({ length: 3 }, (_, i) => row(`Old Manhattan ${i}`, 'manhattan')),
  ];
}

beforeEach(() => {
  api.discoveries.mockResolvedValue(dataset());
  api.discoveryStatus.mockResolvedValue({
    enabled: true, scheduled_hour: 6, last_run_message: 'Checked.', last_run_at: null,
  });
});

const say = () => {};
const paint = async () => {
  render(<DiscoveriesScreen onClose={() => {}} say={say} />);
  await waitFor(() => expect(api.discoveries).toHaveBeenCalled());
  await screen.findByRole('tab', { name: /Greenpoint/ });
};

// The name only — `.dn-drow-name` also holds the timing badge, and folding
// that into the string makes every assertion depend on badge wording.
// Queried by class rather than by role+name on purpose. A timing filter chip
// and a fold header both read "Opened a While Ago", which is right for a person
// looking at the screen and ambiguous for `getByRole`. These say which control
// each assertion means.
const visibleNames = () =>
  [...document.querySelectorAll('.dn-drow-name')].map((n) => n.firstChild.textContent.trim());
const folds = () => [...document.querySelectorAll('.dn-subhead.toggle')];
const foldFor = (label) => folds().find((b) => b.textContent.includes(label));
const chip = (label) =>
  [...document.querySelectorAll('.dn-chip')].find((b) => b.textContent.includes(label));
const tab = (label) =>
  [...document.querySelectorAll('.dn-tab')].find((b) => b.textContent.includes(label));

describe('what you see on arrival', () => {
  it('shows only the rows that plausibly need a decision', async () => {
    await paint();
    // Two "opening soon" rows out of fourteen. The other twelve are folded.
    expect(visibleNames()).toEqual(['Chipotle', 'Soon In Brooklyn']);
  });

  it('says how many it is hiding rather than hiding that too', async () => {
    await paint();
    const folded = folds().filter((b) => b.textContent.includes('While Ago'));
    expect(folded).toHaveLength(3);           // one per area
    expect(folded[0]).toHaveAttribute('aria-expanded', 'false');
    expect(folded[0].textContent).toContain('6');
  });

  it('counts every area in the tabs, not just the visible rows', async () => {
    await paint();
    expect(screen.getByRole('tab', { name: /All/ }).textContent).toContain('15');
    expect(screen.getByRole('tab', { name: /Greenpoint/ }).textContent).toContain('7');
  });
});

describe('moving between areas', () => {
  it('a tab narrows to one area', async () => {
    const user = userEvent.setup();
    await paint();
    await user.click(tab('Manhattan'));
    // Manhattan has no "opening soon" rows, so its only bucket is the folded
    // one — and it still gets a header, because a header-free fold has no
    // control to unfold it.
    expect(visibleNames()).toEqual([]);
    expect(foldFor('While Ago').textContent).toContain('3');
  });

  it('the area heading disappears once a tab has already said it', async () => {
    const user = userEvent.setup();
    await paint();
    expect(document.querySelectorAll('.dn-bhead')).toHaveLength(3);
    await user.click(tab('Greenpoint'));
    expect(document.querySelectorAll('.dn-bhead')).toHaveLength(0);
  });

  it('clicking the selected tab again clears it', async () => {
    const user = userEvent.setup();
    await paint();
    const greenpoint = tab('Greenpoint');
    await user.click(greenpoint);
    await user.click(greenpoint);
    expect(document.querySelectorAll('.dn-bhead')).toHaveLength(3);
  });
});

describe('narrowing by timing', () => {
  it('a chip shows that bucket expanded, without a second click', async () => {
    const user = userEvent.setup();
    await paint();
    await user.click(chip('Opened a While Ago'));
    expect(visibleNames()).toHaveLength(13);
  });

  it('an empty combination says so and offers a way out', async () => {
    const user = userEvent.setup();
    await paint();
    // Chip first, then tab. The other order is impossible by design: the
    // chips only offer timings that exist in the current area, so there is no
    // dead filter to click once Manhattan is selected.
    await user.click(chip('Opening Soon'));
    await user.click(tab('Manhattan'));
    expect(screen.getByText(/Nothing matches those filters/)).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /Clear them/ }));
    expect(visibleNames().length).toBeGreaterThan(0);
  });
});

describe('folding', () => {
  it('expanding one area does not expand the same bucket in the others', async () => {
    // The bug this replaced: the open/closed state was keyed on the bucket
    // alone, so one click on Greenpoint's "Opened a while ago" opened
    // Brooklyn's and Manhattan's too — 2 visible rows became 14.
    const user = userEvent.setup();
    await paint();
    await user.click(folds().filter((b) => b.textContent.includes('While Ago'))[0]);

    const after = folds().filter((b) => b.textContent.includes('While Ago'));
    expect(after.map((b) => b.getAttribute('aria-expanded'))).toEqual(['true', 'false', 'false']);
    expect(visibleNames()).toHaveLength(2 + 6);
  });

  it('a bucket that starts open can be closed and stays closed', async () => {
    const user = userEvent.setup();
    await paint();
    const soon = foldFor('Opening Soon');
    expect(soon).toHaveAttribute('aria-expanded', 'true');
    await user.click(soon);
    expect(soon).toHaveAttribute('aria-expanded', 'false');
    // Greenpoint's only, not Brooklyn's — the fold state is per area.
    expect(visibleNames()).toEqual(['Soon In Brooklyn']);
  });
});

describe('a row', () => {
  it('carries the two verdicts most rows get without expanding', async () => {
    await paint();
    const first = document.querySelector('.dn-drow');
    expect(within(first).getByRole('button', { name: 'Approve' })).toBeTruthy();
    expect(within(first).getByRole('button', { name: 'Dismiss' })).toBeTruthy();
    // The rest is behind the expand, so the collapsed row stays two lines.
    expect(within(first).queryByRole('button', { name: 'Snooze' })).toBeNull();
  });

  it('expands to the detail and the less common actions', async () => {
    const user = userEvent.setup();
    await paint();
    const first = document.querySelector('.dn-drow');
    await user.click(within(first).getByRole('button', { expanded: false }));
    expect(within(first).getByText(/Why Chipotle is interesting/)).toBeTruthy();
    expect(within(first).getByRole('button', { name: 'Snooze' })).toBeTruthy();
    expect(within(first).getByRole('link', { name: /Source/ })).toBeTruthy();
  });

  it('approving hands off to the add-restaurant form rather than saving', async () => {
    // Nothing is marked approved here — that happens only once the restaurant
    // is actually saved, so canceling the form leaves the discovery as it was.
    const user = userEvent.setup();
    await paint();
    const first = document.querySelector('.dn-drow');
    await user.click(within(first).getByRole('button', { name: 'Approve' }));
    expect(window.location.hash).toMatch(/^#admin\?discovery=\d+$/);
  });

  it('dismissing calls through with that row', async () => {
    const user = userEvent.setup();
    api.dismissDiscovery.mockResolvedValue({});
    await paint();
    const first = document.querySelector('.dn-drow');
    await user.click(within(first).getByRole('button', { name: 'Dismiss' }));
    await waitFor(() => expect(api.dismissDiscovery).toHaveBeenCalled());
  });
});

describe('when everything is folded', () => {
  it('says nothing needs a decision rather than showing a bare triangle', async () => {
    // The triage design folds buckets that do not need a decision, which is
    // right. But a tier whose only bucket is one of those rendered as a single
    // closed heading and nothing else — on a phone, the whole screen — and an
    // empty page reads as broken rather than as clear.
    api.discoveries.mockResolvedValue([
      row('Old One', 'brooklyn'),
      row('Old Two', 'brooklyn'),
    ]);
    render(<DiscoveriesScreen onBack={() => {}} say={say} />);

    expect(await screen.findByText(/Nothing needs a decision right now/)).toBeTruthy();
    // Folded, not gone.
    expect(screen.queryByText('Old One')).toBeNull();
    expect(folds().length).toBeGreaterThan(0);   // still reachable behind a heading
  });

  it('says nothing of the sort while something is open', async () => {
    render(<DiscoveriesScreen onBack={() => {}} say={say} />);
    await screen.findByText(/Discoveries/);
    await waitFor(() => expect(visibleNames().length).toBeGreaterThan(0));
    expect(screen.queryByText(/Nothing needs a decision right now/)).toBeNull();
  });
});


describe('running a check', () => {
  /* POST /run used to block for the whole pipeline — several tiers of web
     search and model extraction, which Cloudflare cuts off at 100 seconds
     while the run carries on and succeeds. It starts the run and returns now,
     so the poll is no longer decoration: it is how the answer arrives. */

  const runButton = () =>
    [...document.querySelectorAll('button')].find((b) => /check now/i.test(b.textContent));

  // Call counts accumulate across this file — nothing clears them, and the
  // assertions below are about how many times *this* test polled. `clearMocks`
  // rather than `resetMocks`, so the outer `beforeEach`'s resolved values
  // survive.
  beforeEach(() => { vi.clearAllMocks(); });

  it('starts the run and waits for the answer by polling', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      api.runDiscoveries.mockResolvedValue({ running: true, tier_total: 3 });
      api.discoveryProgress
        .mockResolvedValueOnce({ running: true, tier: 'greenpoint', tier_index: 1, tier_total: 3 })
        .mockResolvedValue({
          running: false,
          result: { ok: true, message: '3 new discoveries found', errors: [] },
        });

      await paint();
      await user.click(runButton());

      expect(api.runDiscoveries).toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(3000);
      // The result came from the poll, not from the POST.
      await waitFor(() => expect(api.discoveryProgress).toHaveBeenCalled());
      await waitFor(() => expect(api.discoveries).toHaveBeenCalledTimes(2));
    } finally {
      vi.useRealTimers();
    }
  });

  // Not in the late-effects run: vitest.late.config.js LATE_SKIPS says why.
  it.skipIf(globalThis.__LATE_EFFECTS__)('stops polling rather than following a lost run for ever', async () => {
    /* This screen gets opened on a phone. A run that never reports finished
       must not leave it polling until the tab is closed. */
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      api.runDiscoveries.mockResolvedValue({ running: true });
      api.discoveryProgress.mockResolvedValue({ running: true, tier: 'brooklyn', tier_total: 3 });

      await paint();
      await user.click(runButton());
      await vi.advanceTimersByTimeAsync(1000 * (20 * 60 + 5));

      const settled = api.discoveryProgress.mock.calls.length;
      await vi.advanceTimersByTimeAsync(60000);
      expect(api.discoveryProgress.mock.calls.length).toBe(settled);
    } finally {
      vi.useRealTimers();
    }
  });

  it('a refused second run says so instead of pretending to start', async () => {
    const user = userEvent.setup();
    api.runDiscoveries.mockRejectedValue(new Error('dining:discovery is already running'));
    const said = [];
    render(<DiscoveriesScreen onClose={() => {}} say={(m, bad) => said.push([m, bad])} />);
    await screen.findByRole('tab', { name: /Greenpoint/ });

    await user.click(runButton());
    await waitFor(() => expect(said.some(([m]) => /already running/.test(m))).toBe(true));
    expect(api.discoveryProgress).not.toHaveBeenCalled();
  });
});
