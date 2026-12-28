import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import CookMode, { clock, readPlace, timerFor, timersFor } from './CookMode.jsx';
import { __testing as timerStore, allTimers } from '../../../shared/store/timers.js';
import { __testing as shortcutStore, installShortcuts, listShortcuts, setSingleKey } from '../../../shared/shortcuts.js';

const RECIPE = {
  id: 'r1',
  title: 'Chicken tinga',
  equipment: ['Dutch oven'],
  tools: ['Tongs'],
  ingredients: '2 lb chicken thighs\n1 onion',
  instructions: '1. Sear the thighs in batches.\n2. Simmer, covered, for 20 minutes.\n3. Shred and serve.',
};

let uninstallShortcuts = () => {};

beforeEach(() => {
  globalThis.localStorage.clear();
  timerStore.reset();
  shortcutStore.reset();
  uninstallShortcuts = installShortcuts(document);
  globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) }));
});
afterEach(() => {
  uninstallShortcuts();
  shortcutStore.reset();
  vi.restoreAllMocks();
});

const start = () => userEvent.click(screen.getByRole('button', { name: 'Start cooking' }));

describe('reading a time out of a step', () => {
  it('minutes, hours, ranges to the longer, nothing when there is none', () => {
    expect(timerFor('Simmer for 20 minutes')).toBe(1200);
    expect(timerFor('Rest 1–2 hours')).toBe(7200);
    expect(timerFor('Blanch 30 seconds')).toBe(30);
    expect(timerFor('Shred and serve')).toBeNull();
    expect(clock(1200)).toBe('20:00');
    expect(clock(3725)).toBe('1:02:05');
  });
});

// #21: fractions, compound times, ranges and more than one time in a step.
// A range times its longer end (the spec's "5–7 minutes" → 7); past the
// twelve-hour cap it falls back to the shorter end.
const MIN = 60;
const HR = 3600;
describe.each([
  ['Let rest 1/2 hour', [30 * MIN]],
  ['Let rest ½ hour', [30 * MIN]],
  ['Braise 1 1/2 hours', [90 * MIN]],
  ['Braise 1½ hours', [90 * MIN]],
  ['Simmer 1.5 hours', [90 * MIN]],
  ['Simmer 1,5 hours', [90 * MIN]],
  ['Bake 1 hr 10 min', [70 * MIN]],
  ['Roast 1 hour and 15 minutes', [75 * MIN]],
  ['Roast 1 hour, 15 minutes', [75 * MIN]],
  ['Smoke 2h30m', [150 * MIN]],
  ['Microwave 1 min 30 sec', [90]],
  ['Bake 25 minutes', [25 * MIN]],
  ['Cook 5–7 minutes', [7 * MIN]],
  ['Bake 10 to 12 minutes', [12 * MIN]],
  ['Bake 10-12 min', [12 * MIN]],
  ['Rest 1 to 1 1/2 hours', [90 * MIN]],
  ['Let it rise 1-1/2 hours', [90 * MIN]],
  ['Marinate 2 to 24 hours', [2 * HR]],
  ['Rest a 10-minute stretch', [10 * MIN]],
  ['Rest 10 minutes, then bake 25 minutes', [10 * MIN, 25 * MIN]],
  ['Bake 1 hr 10 min, then rest 15 minutes', [70 * MIN, 15 * MIN]],
  ['Marinate overnight, 24 hours', []],
  ['Cut into 1/2-inch pieces and add 2 slices of lime', []],
  ['Bake at 425°F in a 9x13 pan', []],
])('times in %j', (step, expected) => {
  it(`are ${JSON.stringify(expected)} seconds`, () => {
    expect(timersFor(step).map((t) => t.seconds)).toEqual(expected);
    expect(timerFor(step)).toBe(expected[0] ?? null);
  });
});

describe('a step with two times', () => {
  it('names each timer after its own clause', () => {
    expect(timersFor('Rest 10 minutes, then bake 25 minutes', 'Bread').map((t) => t.name)).toEqual(['Rest', 'Bake']);
    expect(timersFor('Cook 5 minutes, flip, cook 5 minutes more').map((t) => t.name)).toEqual(['Cook', 'Flip cook']);
  });

  it('offers a button for each', async () => {
    render(<CookMode recipe={{ ...RECIPE, instructions: '1. Rest 10 minutes, then bake 25 minutes.' }} onClose={() => {}} />);
    await start();
    await userEvent.click(screen.getByRole('button', { name: 'Start timer · Bake · 25 min' }));
    expect(screen.getByRole('button', { name: 'Start timer · Rest · 10 min' })).toBeInTheDocument();
    expect(allTimers().map((t) => [t.name, t.total])).toEqual([['Bake', 25 * MIN]]);
  });
});

describe('gathering first', () => {
  it('lists the cookware and the ingredients to check off, at the servings chosen', async () => {
    render(<CookMode recipe={RECIPE} onClose={() => {}} />);
    expect(screen.getByRole('heading', { name: 'Gather' })).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Dutch oven' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '×2' }));
    const thighs = screen.getByRole('checkbox', { name: '4 lb chicken thighs' });
    await userEvent.click(thighs);
    expect(thighs).toBeChecked();
    await start();
    expect(screen.getByText(/Step 1 of 3/)).toHaveTextContent('Step 1 of 3 · ×2');
  });
});

describe('cooking', () => {
  it('one step at a time, its ingredients scaled under it, the screen kept on', async () => {
    const release = vi.fn();
    const request = vi.fn(async () => ({ release, addEventListener: vi.fn() }));
    Object.defineProperty(globalThis.navigator, 'wakeLock', { configurable: true, value: { request } });
    const onClose = vi.fn();
    const { unmount } = render(<CookMode recipe={RECIPE} onClose={onClose} />);
    await start();
    expect(screen.getByText('Sear the thighs in batches.')).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'Uses' })).getByText('2 lb chicken thighs')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Start timer/ })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Next ›' }));
    expect(screen.getByRole('button', { name: 'Start timer · 20 min' })).toBeInTheDocument();
    expect(request).toHaveBeenCalledWith('screen');
    await screen.findByText('Screen on');
    await userEvent.click(screen.getByRole('button', { name: 'Next ›' }));
    await userEvent.click(screen.getByRole('button', { name: 'Serve' }));
    expect(onClose).toHaveBeenCalled();
    unmount();
    expect(release).toHaveBeenCalled();
    delete globalThis.navigator.wakeLock;
  });

  it('a timer is named after its step, keeps running on the next step, and asks the server to push', async () => {
    render(<CookMode recipe={RECIPE} onClose={() => {}} />);
    await start();
    fireEvent.keyDown(document, { key: 'ArrowRight' });
    await userEvent.click(screen.getByRole('button', { name: 'Start timer · 20 min' }));
    expect(allTimers().map((t) => t.name)).toEqual(['Simmer covered']);
    const [url, init] = globalThis.fetch.mock.calls.find(([u]) => String(u).startsWith('/api/timers/'));
    expect(init.method).toBe('PUT');
    expect(JSON.parse(init.body)).toMatchObject({ name: 'Simmer covered', url: '/kitchen' });
    expect(url).toMatch(/^\/api\/timers\/t/);
    fireEvent.keyDown(document, { key: 'ArrowRight' });
    expect(screen.getByText('Shred and serve.')).toBeInTheDocument();
    expect(screen.getByRole('timer')).toHaveTextContent(/^(20:00|19:5\d)$/);
  });

  it('a tap on the right third moves on, the left third back, a swipe too', async () => {
    render(<CookMode recipe={RECIPE} onClose={() => {}} />);
    await start();
    const step = screen.getByText('Sear the thighs in batches.').parentElement;
    step.getBoundingClientRect = () => ({ left: 0, width: 300, top: 0, height: 100 });
    fireEvent.click(step, { clientX: 280 });
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    fireEvent.click(screen.getByText(/Simmer/), { clientX: 150 });  // the middle: nothing
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    const second = screen.getByText(/Simmer/).parentElement;
    second.getBoundingClientRect = () => ({ left: 0, width: 300, top: 0, height: 100 });
    fireEvent.click(second, { clientX: 20 });
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();
    const first = screen.getByText('Sear the thighs in batches.');
    fireEvent.pointerDown(first, { clientX: 250, clientY: 10 });
    fireEvent.pointerUp(first, { clientX: 100, clientY: 20 });
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
  });

  it('picks up at the same step after a reload, and forgets it once served', async () => {
    const { unmount } = render(<CookMode recipe={RECIPE} onClose={() => {}} />);
    await start();
    fireEvent.keyDown(document, { key: 'ArrowRight' });
    unmount();
    expect(readPlace(RECIPE)).toMatchObject({ step: 1, factor: 1 });
    render(<CookMode recipe={RECIPE} onClose={() => {}} />);
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'ArrowRight' });
    await userEvent.click(screen.getByRole('button', { name: 'Serve' }));
    expect(readPlace(RECIPE)).toBeNull();
    // Six hours later it starts again from Gather.
    globalThis.localStorage.setItem('superapp.cook.r1', JSON.stringify({ step: 2, factor: 1, at: Date.now() - 7 * 3600e3 }));
    expect(readPlace(RECIPE)).toBeNull();
  });

  it('the timer counts down and says Time', () => {
    vi.useFakeTimers();
    try {
      render(<CookMode recipe={{ ...RECIPE, id: 'r2', instructions: 'Rest 3 seconds' }} onClose={() => {}} />);
      fireEvent.click(screen.getByRole('button', { name: 'Start cooking' }));
      fireEvent.click(screen.getByRole('button', { name: 'Start timer · 3 sec' }));
      act(() => { vi.advanceTimersByTime(3100); });
      expect(screen.getByRole('alert')).toHaveTextContent('Time’s up');
    } finally {
      vi.useRealTimers();
    }
  });

  it('a finished timer fills the top on any step until it is answered', () => {
    vi.useFakeTimers();
    try {
      render(<CookMode recipe={{ ...RECIPE, id: 'r3', instructions: 'Rest 3 seconds\nBake 20 minutes' }} onClose={() => {}} />);
      fireEvent.click(screen.getByRole('button', { name: 'Start cooking' }));
      fireEvent.click(screen.getByRole('button', { name: 'Start timer · 3 sec' }));
      expect(screen.queryByRole('alert')).toBeNull();
      fireEvent.keyDown(document, { key: 'ArrowRight' });
      fireEvent.click(screen.getByRole('button', { name: 'Start timer · 20 min' }));
      act(() => { vi.advanceTimersByTime(3100); });
      const banner = screen.getByRole('alert');
      expect(banner).toHaveTextContent(/Rest.*Time’s up/);
      expect(within(screen.getByRole('list', { name: 'Timers' })).getAllByRole('listitem')).toHaveLength(1);

      const more = within(banner).getByRole('button', { name: /^\+1 min/ });
      more.focus();
      fireEvent.click(more);
      expect(screen.queryByRole('alert')).toBeNull();
      expect(screen.getByRole('dialog')).toHaveFocus();
      expect(screen.getAllByRole('timer')).toHaveLength(2);

      act(() => { vi.advanceTimersByTime(61500); });
      fireEvent.click(screen.getByRole('button', { name: /^OK, Rest/ }));
      expect(screen.queryByRole('alert')).toBeNull();
      expect(allTimers().map((t) => t.base)).toEqual(['Bake']);
    } finally {
      vi.useRealTimers();
    }
  });

  it('a timer left over from yesterday stays a chip, one that just ended does not', () => {
    const kept = (id, ago) => ({ id, name: id, base: id, url: '/kitchen', total: 60, left: 0, done: true, endsAt: null, doneAt: Date.now() - ago });
    globalThis.localStorage.setItem(timerStore.KEY, JSON.stringify([kept('Old', 20 * 3600e3), kept('Fresh', 60e3)]));
    timerStore.reload();
    render(<CookMode recipe={{ ...RECIPE, id: 'r4' }} onClose={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: 'Start cooking' }));
    expect(screen.getAllByRole('alert').map((a) => a.textContent)).toEqual([expect.stringMatching(/^Fresh/)]);
    expect(screen.getByRole('list', { name: 'Timers' })).toHaveTextContent('Old');
  });

  it('arrow keys move and Escape leaves', async () => {
    const onClose = vi.fn();
    render(<CookMode recipe={RECIPE} onClose={onClose} />);
    await start();
    fireEvent.keyDown(document, { key: 'ArrowRight' });
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('registers Space/Shift+Space/arrows via shortcuts.js, respects single-key off, and keeps arrows working after clicking Next', async () => {
    const onClose = vi.fn();
    render(<CookMode recipe={RECIPE} onClose={onClose} />);
    await start();

    expect(listShortcuts().some((s) => s.group === 'Cook mode' && s.keys === 'space')).toBe(true);

    const bar = screen.getByRole('progressbar', { name: 'Cooking progress' });
    expect(bar).toHaveAttribute('aria-valuenow', '1');
    expect(bar).toHaveAttribute('aria-valuemin', '1');
    expect(bar).toHaveAttribute('aria-valuemax', '3');

    const spaceEvent = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true });
    act(() => { document.dispatchEvent(spaceEvent); });
    expect(spaceEvent.defaultPrevented).toBe(true);
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    expect(bar).toHaveAttribute('aria-valuenow', '2');

    const shiftSpace = new KeyboardEvent('keydown', { key: ' ', shiftKey: true, bubbles: true, cancelable: true });
    act(() => { document.dispatchEvent(shiftSpace); });
    expect(shiftSpace.defaultPrevented).toBe(true);
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();

    // C5: focused Next button skips Space (so click handlers don't double-fire),
    // but ArrowRight still advances steps cleanly.
    const nextBtn = screen.getByRole('button', { name: 'Next ›' });
    const btnSpace = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true });
    act(() => { nextBtn.dispatchEvent(btnSpace); });
    expect(btnSpace.defaultPrevented).toBe(false);
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();

    fireEvent.keyDown(nextBtn, { key: 'ArrowRight' });
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    fireEvent.keyDown(nextBtn, { key: 'ArrowLeft' });
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();

    const input = document.createElement('input');
    const editable = document.createElement('div');
    editable.setAttribute('contenteditable', 'true');
    document.body.append(input, editable);
    try {
      fireEvent.keyDown(input, { key: ' ' });
      fireEvent.keyDown(input, { key: 'ArrowRight' });
      fireEvent.keyDown(editable, { key: ' ' });
      fireEvent.keyDown(editable, { key: 'ArrowLeft' });
      expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();
    } finally {
      input.remove();
      editable.remove();
    }

    // Disabling single-key shortcuts stops Space/arrows while keeping Escape active.
    setSingleKey(false);
    fireEvent.keyDown(document, { key: 'ArrowRight' });
    fireEvent.keyDown(document, { key: ' ' });
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });
});

describe('Serve asks how it was', () => {
  const toServe = async (onServed, onClose = vi.fn()) => {
    render(<CookMode recipe={{ ...RECIPE, instructions: 'Shred and serve.' }} onClose={onClose} onServed={onServed} />);
    await start();
    await userEvent.click(screen.getByRole('button', { name: 'Serve' }));
    return onClose;
  };

  it('saves the stars and the note, then closes', async () => {
    const onServed = vi.fn(async () => {});
    const onClose = await toServe(onServed);
    expect(screen.getByRole('heading', { name: 'How was it?' })).toHaveFocus();
    expect(onClose).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: '4 stars' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Note for next time' }), 'Less salt ');
    await userEvent.click(screen.getByRole('button', { name: 'Save to the cook log' }));
    expect(onServed).toHaveBeenCalledWith({ rating: 4, notes: 'Less salt' });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(readPlace(RECIPE)).toBeNull();
  });

  it('writes nothing for "Don’t log it" or Escape', async () => {
    const onServed = vi.fn();
    const onClose = await toServe(onServed);
    fireEvent.keyDown(document, { key: 'Escape' });
    await userEvent.click(screen.getByRole('button', { name: 'Don’t log it' }));
    expect(onClose).toHaveBeenCalledTimes(2);
    expect(onServed).not.toHaveBeenCalled();
  });

  it.each(['Escape', 'Done cooking'])('left with %s, the stars and the note come back with Cook', async (way) => {
    const onServed = vi.fn(async () => {});
    const recipe = { ...RECIPE, instructions: 'Shred and serve.' };
    const props = { recipe, onClose: vi.fn(), onServed };
    const { unmount } = render(<CookMode {...props} />);
    await start();
    await userEvent.click(screen.getByRole('button', { name: 'Serve' }));
    await userEvent.click(screen.getByRole('button', { name: '4 stars' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Note for next time' }), 'Less salt');
    if (way === 'Escape') fireEvent.keyDown(document, { key: 'Escape' });
    else await userEvent.click(screen.getByRole('button', { name: way }));
    expect(props.onClose).toHaveBeenCalledTimes(1);
    expect(onServed).not.toHaveBeenCalled();
    unmount();
    render(<CookMode {...props} />);
    expect(screen.getByRole('button', { name: '4 stars' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('textbox', { name: 'Note for next time' })).toHaveValue('Less salt');
    await userEvent.click(screen.getByRole('button', { name: 'Save to the cook log' }));
    expect(onServed).toHaveBeenCalledWith({ rating: 4, notes: 'Less salt' });
    expect(readPlace(recipe)).toBeNull();
  });

  it('keeps stars not logged yet when Today’s Cook mode, which does not ask, is served', async () => {
    const recipe = { ...RECIPE, instructions: 'Shred and serve.' };
    const { unmount } = render(<CookMode recipe={recipe} onClose={vi.fn()} onServed={vi.fn()} />);
    await start();
    await userEvent.click(screen.getByRole('button', { name: 'Serve' }));
    await userEvent.click(screen.getByRole('button', { name: '4 stars' }));
    await userEvent.click(screen.getByRole('button', { name: 'Done cooking' }));
    unmount();
    const onClose = vi.fn();
    render(<CookMode recipe={recipe} onClose={onClose} />);
    await userEvent.click(screen.getByRole('button', { name: 'Serve' }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(readPlace(recipe).draft).toEqual({ rating: 4, notes: '' });
  });

  it('forgets the stars and the note for "Don’t log it"', async () => {
    await toServe(vi.fn());
    await userEvent.click(screen.getByRole('button', { name: '4 stars' }));
    expect(readPlace(RECIPE).draft).toEqual({ rating: 4, notes: '' });
    await userEvent.click(screen.getByRole('button', { name: 'Don’t log it' }));
    expect(readPlace(RECIPE)).toBeNull();
  });

  it('keeps what was typed when it does not save', async () => {
    const onClose = await toServe(vi.fn(async () => { throw new Error('offline'); }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Note for next time' }), 'Less salt');
    await userEvent.click(screen.getByRole('button', { name: 'Save to the cook log' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not logged: offline');
    expect(screen.getByRole('textbox', { name: 'Note for next time' })).toHaveValue('Less salt');
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe('desktop 3-pane cook workbench', () => {
  const originalMatchMedia = window.matchMedia;

  beforeEach(() => {
    window.matchMedia = vi.fn((query) => ({
      matches: query === '(width >= 1200px)',
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
  });

  afterEach(() => {
    if (originalMatchMedia === undefined) delete window.matchMedia;
    else window.matchMedia = originalMatchMedia;
  });

  it('renders 3-pane workbench with scaled checklist, active ingredient highlight, tap-to-advance center stage, and timer rail', async () => {
    render(<CookMode recipe={RECIPE} onClose={() => {}} />);
    await start();

    const workbench = document.querySelector('.cook-workbench');
    expect(workbench).toBeInTheDocument();
    const ingPane = document.querySelector('.cook-pane-ingredients');
    const stage = document.querySelector('.cook-stage');
    const timerPane = document.querySelector('.cook-pane-timers');
    expect(ingPane).toBeInTheDocument();
    expect(stage).toBeInTheDocument();
    expect(timerPane).toBeInTheDocument();

    // Left rail: scaled ingredients, tap-to-strike checkboxes, active ingredient highlight
    const thighsBox = within(ingPane).getByRole('checkbox', { name: '2 lb chicken thighs' });
    const onionBox = within(ingPane).getByRole('checkbox', { name: '1 onion' });
    expect(thighsBox.closest('label')).toHaveClass('is-active-ing');
    expect(onionBox.closest('label')).not.toHaveClass('is-active-ing');

    await userEvent.click(thighsBox);
    expect(thighsBox).toBeChecked();
    expect(thighsBox.closest('label')).toHaveClass('is-got');

    await userEvent.click(within(ingPane).getByRole('button', { name: '×2' }));
    expect(within(ingPane).getByRole('checkbox', { name: '4 lb chicken thighs' })).toBeInTheDocument();

    // Right rail: empty-state hint before any timer starts
    expect(within(timerPane).getByText('Timers you start from any step appear here')).toBeInTheDocument();

    // Center stage: <p className="cook-step"> stays a direct child of the onTap container
    const stepEl = screen.getByText('Sear the thighs in batches.');
    const tapTarget = stepEl.parentElement;
    tapTarget.getBoundingClientRect = () => ({ left: 0, width: 300, top: 0, height: 100 });
    fireEvent.click(tapTarget, { clientX: 280 });
    expect(screen.getByText(/Step 2 of 3/)).toBeInTheDocument();

    // Step 2 no longer mentions thighs, and offers a quick-start timer in the right rail
    expect(within(ingPane).getByRole('checkbox', { name: '4 lb chicken thighs' }).closest('label')).not.toHaveClass('is-active-ing');
    const startTimerBtn = within(timerPane).getByRole('button', { name: 'Start timer · 20 min' });
    await userEvent.click(startTimerBtn);

    expect(within(timerPane).queryByText('Timers you start from any step appear here')).toBeNull();
    expect(within(timerPane).getByRole('timer')).toHaveTextContent(/^(20:00|19:5\d)$/);
  });
});
