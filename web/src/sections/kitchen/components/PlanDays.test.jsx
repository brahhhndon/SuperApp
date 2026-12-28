/** Plan, on a recipe: the next seven days, one tap, with an Undo. */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { addDays, iso, midday } from '../week.js';
import PlanDays from './PlanDays.jsx';

const RECIPE = { id: 'r1', title: 'Example dal' };
const day = (n) => iso(addDays(midday(iso(new Date())), n));
let planned;
let strip;
let refuse;

beforeEach(() => {
  planned = [{ id: 'p0', date: day(1), recipeId: 'r2', title: 'Example soup' }];
  strip = { days: [{ date: day(2), has_dining: true, dining_locked: true }, { date: day(3), has_block: true }, { date: day(4), has_trip: true }], errors: {} };
  refuse = '';
  globalThis.fetch = vi.fn(async (url, options = {}) => {
    const ok = (body, status = 200) => ({ ok: true, status, json: async () => body });
    if (refuse && options.method === refuse) return { ok: false, status: 500, json: async () => ({ error: 'no' }) };
    if (options.method === 'POST') { planned.push({ id: 'p1', ...JSON.parse(options.body) }); return ok(planned.at(-1), 201); }
    if (options.method === 'DELETE') { planned = planned.filter((m) => !String(url).endsWith(m.id)); return ok(null, 204); }
    if (String(url).includes('/week-strip')) return strip ? ok(strip) : { ok: false, status: 500, json: async () => ({}) };
    return ok([...planned]);
  });
});
afterEach(() => vi.restoreAllMocks());

const buttons = () => screen.getAllByRole('listitem').map((li) => li.textContent.trim());

describe('planning from the recipe', () => {
  it('offers seven days from today and says what is on them', async () => {
    render(<PlanDays recipe={RECIPE} />);
    await screen.findByText('Example soup');
    const shown = buttons();
    expect(shown).toHaveLength(7);
    expect(shown[0]).toBe('Today');
    expect(shown[2]).toMatch(/Busy$/);                // a surprise night says no more than that
    expect(shown[3]).toMatch(/Busy$/);
    expect(shown[4]).toMatch(/Trip$/);
  });

  it('plans with one tap, and Undo takes it off', async () => {
    const user = userEvent.setup();
    render(<PlanDays recipe={RECIPE} />);
    await screen.findByText('Example soup');
    await user.click(screen.getByRole('button', { name: 'Today' }));
    expect(await screen.findByText(/Planned for today/)).toBeTruthy();
    expect(planned.at(-1)).toEqual({ id: 'p1', date: day(0), recipeId: 'r1', title: 'Example dal' });
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(screen.queryByText(/Planned for/)).toBeNull());
    expect(planned.map((m) => m.id)).toEqual(['p0']);
    expect(buttons()[0]).toBe('Today');
  });

  it('keeps a quick tap when the calendar answers after it, and says it planned', async () => {
    const answer = globalThis.fetch;
    let release;
    const held = new Promise((r) => { release = r; });
    globalThis.fetch = vi.fn(async (url, options) => {
      if (options?.method === 'POST') return answer(url, options);
      const got = String(url).includes('/planned?') ? await answer(url, options) : null;    // as it was before the tap
      await held;
      return got || answer(url, options);
    });
    const onPlanned = vi.fn();
    const user = userEvent.setup();
    render(<PlanDays recipe={RECIPE} onPlanned={onPlanned} />);
    await user.click(screen.getByRole('button', { name: 'Today' }));
    await screen.findByText(/Planned for today/);
    expect(onPlanned).toHaveBeenCalledTimes(1);
    release();
    await screen.findByText('Example soup');
    expect(buttons()[0]).toBe('Today Example dal');
  });

  it('does not plan the recipe twice on one day', async () => {
    const user = userEvent.setup();
    render(<PlanDays recipe={RECIPE} />);
    await screen.findByText('Example soup');
    await user.click(screen.getByRole('button', { name: 'Today' }));
    await screen.findByText(/Planned for today/);
    const again = screen.getByRole('button', { name: /^Today Example dal/ });
    expect(again).toHaveAttribute('aria-disabled', 'true');
    await user.click(again);
    expect(planned.filter((m) => m.recipeId === 'r1')).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Today' })).not.toHaveAttribute('aria-disabled'));
  });

  it('names everything on a day, and a second meal beside this recipe', async () => {
    planned.push({ id: 'p2', date: day(1), recipeId: 'r1', title: 'Example dal' });
    strip.days = [{ date: day(4), has_trip: true, has_dining: true, dining_label: 'Example trattoria', dining_time: '19:30', has_block: true },
      { date: day(5), has_dining: true, dining_locked: true, dining_label: 'Busy', has_trip: true }];
    render(<PlanDays recipe={RECIPE} />);
    await screen.findByText('Example soup');
    const on = (n) => [...screen.getAllByRole('listitem')[n].querySelectorAll('.plan-day-on')].map((s) => s.textContent);
    expect(on(1)).toEqual(['Example soup', 'Example dal']);
    expect(on(4)).toEqual(['Date Night', 'Trip']);
    expect(on(5)).toEqual(['Busy', 'Trip']);
    expect(screen.getAllByRole('button')[1]).toHaveAttribute('aria-disabled', 'true');
  });

  it('brings what it says into view', async () => {
    const shown = [];
    Element.prototype.scrollIntoView = function into(how) { shown.push([this.textContent, how]); };
    try {
      const user = userEvent.setup();
      render(<PlanDays recipe={RECIPE} />);
      expect(shown).toEqual([]);
      await user.click(screen.getByRole('button', { name: 'Today' }));
      await screen.findByText(/Planned for today/);
      await waitFor(() => expect(shown.at(-1)).toEqual([expect.stringMatching(/^Planned for today/), { block: 'nearest' }]));
    } finally {
      delete Element.prototype.scrollIntoView;
    }
  });

  it('says when it did not plan', async () => {
    refuse = 'POST';
    const user = userEvent.setup();
    render(<PlanDays recipe={RECIPE} />);
    await user.click(screen.getByRole('button', { name: 'Today' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/^Not planned/);
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull();
  });

  it('still plans when the calendar cannot be read, and says so', async () => {
    strip = null;
    render(<PlanDays recipe={RECIPE} />);
    expect(await screen.findByText(/Could not read everything/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Today' })).toBeEnabled();
  });
});
