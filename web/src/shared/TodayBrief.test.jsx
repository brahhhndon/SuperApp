/**
 * Today by mode (TodayBrief.jsx in Today.jsx): the chip, the lead card, the
 * brief that ends, card triage and its feedback log, and the evening wrap-up.
 * The server chooses the mode and builds the cards (server/today_mode.py,
 * server/today_brief.py); these tests give Today its answer and check what it
 * draws and what it sends back.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Today from './Today.jsx';
import { briefNext, briefOpenFor, briefSummary, repeatsHero } from './TodayBrief.jsx';

const today = (now = new Date()) =>
  new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);

const MODES = ['release', 'travel', 'morning', 'day', 'evening', 'closed']
  .map((id) => ({ id, label: id[0].toUpperCase() + id.slice(1) }));

const mode = (id, extra = {}) => ({
  id, label: id[0].toUpperCase() + id.slice(1), auto: id, reason: 'By the clock', overridden: false, modes: MODES, ...extra,
});

const CONFIRM = {
  id: 'confirm:7', kind: 'confirm', section: 'dining', slot: 'top', headline: "Tonight at Lilia isn't confirmed",
  facts: '8:00pm', why: "It's still a plan: confirm it once the table is booked.",
  action: { label: 'Open Date Night', href: '/dining' }, primary: { label: 'Confirm', op: 'confirm-night', night: 7 },
};
const DROP = {
  id: 'drop:3:x', kind: 'release', section: 'dining', slot: 'top', headline: 'Torrisi releases tables at 10:00am',
  facts: '10:00am · in 40 min', why: '', action: { label: 'Book', href: '/dining' }, primary: null,
};
const AHEAD = {
  id: 'trip-soon:2026-12-01', kind: 'anticipation', section: 'trip', slot: 'ahead', headline: 'Lisbon in 12 days',
  facts: '', why: '2 stops still to book.', action: { label: 'Open the trip', href: '/trip#plan' }, primary: null,
};
const END = { title: "That's it for today", label: 'Tomorrow, Sun Nov 15', lines: ['Dinner 8:00pm at Lilia'] };

function answer(modeId, extra = {}) {
  return {
    mode: mode(modeId, extra.mode),
    today: {
      brief: { top: [DROP, CONFIRM], ahead: [AHEAD], handled: [], total: 3, handled_count: 0, empty: '', ...extra.brief },
      lead: extra.lead ?? null,
      end: END,
      shutdown: extra.shutdown,
    },
  };
}

let calls;
let day;

function stub(body) {
  day = body;
  calls = [];
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const method = (init.method || 'GET').toUpperCase();
    calls.push({ url: String(url), method, body: init.body ? JSON.parse(init.body) : undefined });
    if (String(url).startsWith('/api/day/')) {
      const date = String(url).split('?')[0].split('/').pop();
      const extra = date === today() && String(url).includes('brief=true') ? day : {};
      return { ok: true, status: 200, json: async () => ({
        date, dining: { planned: null, block: null }, kitchen: { meals: [] }, city: { saved: [] }, trip: { stops: [] }, ...extra,
      }) };
    }
    if (String(url) === '/api/today/feedback') {
      return { ok: true, status: 200, json: async () => ({ rows: [
        { id: 4, day: '2026-11-13', card_id: 'drop:1', action: 'less', reason: 'wrong-time', reason_label: 'Wrong time',
          headline: 'Don Angie releases tables at 9:00am' }] }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  });
}

const show = () => render(<MemoryRouter><Today /></MemoryRouter>);
const sent = (method, url) => calls.filter((c) => c.method === method && c.url === url);

beforeEach(() => stub(answer('morning')));

describe('the mode', () => {
  it('shows on a chip, and a tap chooses another for the rest of the day', async () => {
    show();
    const chip = await screen.findByRole('button', { name: 'Mode: Morning' });
    await userEvent.click(chip);
    await userEvent.click(within(screen.getByRole('group', { name: "Today's mode" })).getByRole('button', { name: 'Evening' }));
    expect(sent('PUT', '/api/today/mode')[0].body).toEqual({ day: today(), mode: 'evening' });
  });

  it('offers the way back to automatic once one was chosen', async () => {
    stub(answer('evening', { mode: { auto: 'morning', overridden: true } }));
    show();
    await userEvent.click(await screen.findByRole('button', { name: 'Mode: Evening, chosen for today' }));
    await userEvent.click(screen.getByRole('button', { name: 'Back to automatic' }));
    expect(sent('PUT', '/api/today/mode')[0].body).toEqual({ day: today(), mode: null });
  });

  it('is not on another day', async () => {
    show();
    await screen.findByRole('button', { name: 'Mode: Morning' });
    const page = document.querySelector('.today-page');
    fireEvent.pointerDown(page, { clientX: 300, clientY: 200, pointerType: 'touch' });
    fireEvent.pointerUp(page, { clientX: 120, clientY: 205, pointerType: 'touch' });
    expect(screen.queryByRole('button', { name: /^Mode:/ })).toBeNull();
    expect(screen.queryByText('Top of mind')).toBeNull();
  });
});

describe('the brief that ends', () => {
  it('in the morning it is open: top of mind, looking ahead, then the end card', async () => {
    show();
    expect(await screen.findByText('Top of mind')).toBeInTheDocument();
    expect(screen.getByText('Looking ahead')).toBeInTheDocument();
    expect(screen.getByText('Lisbon in 12 days')).toBeInTheDocument();
    const end = screen.getByRole('region', { name: "That's it for today" });
    expect(within(end).getByText('Dinner 8:00pm at Lilia')).toBeInTheDocument();
  });

  it('after the morning it folds to its count and what is first, and opens on a tap', async () => {
    stub(answer('day', { brief: { handled_count: 1 }, lead: { kind: 'city', eyebrow: 'Next', title: 'Matinee', facts: '2:00pm · in 1 hr 30 min', action: null } }));
    show();
    const toggle = await screen.findByRole('button', { name: /^Brief · 1 of 3 handled/ });
    expect(toggle).toHaveTextContent('Torrisi releases tables at 10:00am · 2 more');
    expect(screen.queryByText('Top of mind')).toBeNull();
    expect(screen.getByRole('region', { name: 'Next' })).toHaveTextContent('Matinee');
    await userEvent.click(toggle);
    expect(screen.getByText('Top of mind')).toBeInTheDocument();
    expect(toggle).not.toHaveTextContent('2 more');   // open, the cards say it themselves
  });

  it('zero cards says nothing needs you, and still ends', async () => {
    // With a plan: a day with nothing planned draws no brief at all (today.test.jsx).
    stub({ ...answer('morning', { brief: { top: [], ahead: [], total: 0, empty: 'Nothing needs you today.' } }),
      kitchen: { meals: [{ id: 'm1', title: 'Short ribs' }] } });
    show();
    expect(await screen.findByText('Nothing needs you today.')).toBeInTheDocument();
    expect(screen.getByText("That's it for today")).toBeInTheDocument();
  });

  it('names a trip tomorrow when that is all that is left', () => {
    expect(briefNext({ top: [], ahead: [{ headline: 'Lisbon tomorrow' }] })).toBe('Lisbon tomorrow');
    expect(briefNext({ top: [], ahead: [] })).toBeNull();
  });

  it('words its count', () => {
    expect(briefSummary({ total: 4, handled_count: 3 })).toBe('Brief · 3 of 4 handled');
    expect(briefSummary({ total: 4, handled_count: 4 })).toBe('All clear · 4 done');
    expect(briefSummary({ total: 0 })).toBe('Brief · nothing needs you');
    expect(briefOpenFor('morning')).toBe(true);
    expect(briefOpenFor('evening')).toBe(false);
  });
});

describe('card triage', () => {
  it('Done is sent with the card, and the day is read again', async () => {
    show();
    const card = (await screen.findByText(DROP.headline)).closest('li');
    const before = calls.filter((c) => c.url.startsWith('/api/day/')).length;
    await userEvent.click(within(card).getByRole('button', { name: 'Done' }));
    expect(sent('POST', '/api/today/triage')[0].body).toEqual({
      day: today(), card_id: DROP.id, action: 'done', kind: 'release', headline: DROP.headline });
    expect(calls.filter((c) => c.url.startsWith('/api/day/')).length).toBeGreaterThan(before);
    expect(await screen.findByRole('status')).toHaveTextContent('Done');
  });

  it('Less like this asks why, with the four reasons', async () => {
    show();
    const card = (await screen.findByText(DROP.headline)).closest('li');
    await userEvent.click(within(card).getByRole('button', { name: `More for ${DROP.headline}` }));
    await userEvent.click(within(card).getByRole('button', { name: 'Less like this…' }));
    const why = within(card).getByRole('group', { name: 'Why less like this?' });
    expect(within(why).getAllByRole('button').map((b) => b.textContent)).toEqual(
      ['Not relevant', 'Already knew', 'Wrong info', 'Wrong time', 'Cancel']);
    await userEvent.click(within(why).getByRole('button', { name: 'Wrong time' }));
    expect(sent('POST', '/api/today/triage')[0].body).toMatchObject({ action: 'less', reason: 'wrong-time' });
  });

  it('Dismiss has an Undo', async () => {
    show();
    const card = (await screen.findByText(DROP.headline)).closest('li');
    await userEvent.click(within(card).getByRole('button', { name: `More for ${DROP.headline}` }));
    await userEvent.click(within(card).getByRole('button', { name: 'Dismiss' }));
    await userEvent.click(within(await screen.findByRole('status')).getByRole('button', { name: 'Undo' }));
    expect(sent('POST', '/api/today/triage/undo')[0].body).toEqual({ day: today(), card_id: DROP.id });
  });

  it("Confirm on tonight's table is Date Night's own edit, then the card is done", async () => {
    show();
    const card = (await screen.findByText(CONFIRM.headline)).closest('li');
    await userEvent.click(within(card).getByRole('button', { name: 'Confirm' }));
    expect(sent('PATCH', '/api/dining/planned-nights/7')[0].body).toEqual({ status: 'confirmed' });
    expect(sent('POST', '/api/today/triage')[0].body).toMatchObject({ card_id: 'confirm:7', action: 'done' });
  });

  it('Undo after Confirm takes back the table as well as the card', async () => {
    show();
    const card = (await screen.findByText(CONFIRM.headline)).closest('li');
    await userEvent.click(within(card).getByRole('button', { name: 'Confirm' }));
    await userEvent.click(within(await screen.findByRole('status')).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(sent('POST', '/api/today/triage/undo')).toHaveLength(1));
    expect(sent('PATCH', '/api/dining/planned-nights/7').map((c) => c.body.status)).toEqual(['confirmed', 'planned']);
  });

  it('what was handled is folded under Done and dismissed, each with Undo', async () => {
    stub(answer('day', { brief: { top: [DROP], handled: [{ ...CONFIRM, state: 'done', action_taken: 'done' }], handled_count: 1 } }));
    show();
    expect(await screen.findByText('Done and dismissed (1)')).toBeInTheDocument();
    await userEvent.click(screen.getByText('Done and dismissed (1)'));
    await userEvent.click(screen.getByRole('button', { name: `Undo ${CONFIRM.headline}` }));
    expect(sent('POST', '/api/today/triage/undo')[0].body).toEqual({ day: today(), card_id: 'confirm:7' });
  });

  it('the feedback log is read when opened, and a row can be deleted', async () => {
    show();
    await userEvent.click(await screen.findByText('Your feedback'));
    expect(await screen.findByText('Don Angie releases tables at 9:00am')).toBeInTheDocument();
    expect(screen.getByText(/Less like this: Wrong time/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Delete Don Angie releases tables at 9:00am' }));
    expect(sent('DELETE', '/api/today/feedback/4')).toHaveLength(1);
    // The row goes once the server has deleted it, a render later: waited for (the late-effects run,
    // Nov 20).
    await waitFor(() => expect(screen.queryByText('Don Angie releases tables at 9:00am')).toBeNull());
  });
});

describe('the evening wrap-up', () => {
  const SHUTDOWN = {
    happened: ['Brief · 2 of 3 handled', 'Dinner at Lilia'],
    dinner: { kind: 'meal', title: 'Cooking Short ribs', missing: ['thyme', 'shallots'], list: 'on', href: '/kitchen#week' },
    first: { title: 'Yoga', time: '8:00am', href: '/city' }, done: false,
  };

  it('walks what happened, tomorrow’s dinner and what to buy, and the first plan', async () => {
    stub(answer('evening', { shutdown: SHUTDOWN, lead: { kind: 'dining', eyebrow: 'Tonight', title: 'Dinner at Lilia', facts: '8:00pm', action: null } }));
    show();
    const wrap = await screen.findByRole('region', { name: 'Evening wrap-up' });
    expect(within(wrap).getByText('Dinner at Lilia')).toBeInTheDocument();
    expect(within(wrap).getByText(/On the shopping list: thyme, shallots/)).toBeInTheDocument();
    expect(within(wrap).getByRole('link', { name: 'Yoga · 8:00am' })).toHaveAttribute('href', '/city');
    await userEvent.click(within(wrap).getByRole('button', { name: 'Done for the day' }));
    expect(sent('PUT', '/api/today/shutdown')[0].body).toEqual({ day: today(), done: true });
  });

  it('keeps a show still ahead out of what happened', async () => {
    stub(answer('evening', { shutdown: { ...SHUTDOWN, happened: ['Brief · 2 of 3 handled'], planned: ['Jazz on the Roof · 8:00pm'] } }));
    show();
    const wrap = await screen.findByRole('region', { name: 'Evening wrap-up' });
    const steps = within(wrap).getAllByRole('listitem').filter((li) => li.querySelector('.today-step-head'));
    expect(steps[0]).toHaveTextContent('What happened today');
    expect(steps[0]).not.toHaveTextContent('Jazz');
    expect(steps[1]).toHaveTextContent('Also planned todayJazz on the Roof · 8:00pm');
  });

  it("confirms tomorrow's table in one tap", async () => {
    stub(answer('evening', { shutdown: { ...SHUTDOWN, dinner: { kind: 'night', id: 9, title: 'Dinner at Lilia', time: '8:00pm', confirmed: false, can_confirm: true } } }));
    show();
    const wrap = await screen.findByRole('region', { name: 'Evening wrap-up' });
    await userEvent.click(within(wrap).getByRole('button', { name: 'Confirm' }));
    expect(sent('PATCH', '/api/dining/planned-nights/9')[0].body).toEqual({ status: 'confirmed' });
    await userEvent.click(within(await screen.findByRole('status')).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(sent('PATCH', '/api/dining/planned-nights/9')).toHaveLength(2));
    expect(sent('PATCH', '/api/dining/planned-nights/9')[1].body).toEqual({ status: 'planned' });
  });

  it('closed says done for the day, with tomorrow first and an undo', async () => {
    stub(answer('closed', { shutdown: { ...SHUTDOWN, done: true },
      lead: { kind: 'today', eyebrow: 'Done for the day', title: 'Yoga', facts: 'Tomorrow · 8:00am', action: null } }));
    show();
    expect(await screen.findByRole('region', { name: 'Done for the day' })).toHaveTextContent('Yoga');
    await userEvent.click(within(screen.getByRole('region', { name: 'Evening wrap-up' })).getByRole('button', { name: 'Undo' }));
    expect(sent('PUT', '/api/today/shutdown')[0].body).toEqual({ day: today(), done: false });
  });
});


describe('the lead card under the hero', () => {
  it('is left out when it says the same thing, and stays when it adds something', () => {
    const lead = { title: 'Dinner at Lilia', why: '' };
    expect(repeatsHero(lead, { title: 'Lilia' })).toBe(true);
    expect(repeatsHero({ ...lead, title: 'Cooking Lilia', missing: ['thyme'] }, { title: 'Lilia' })).toBe(false);
    expect(repeatsHero({ ...lead, why: 'Resy, 30 days out' }, { title: 'Lilia' })).toBe(false);
    expect(repeatsHero(lead, { title: 'Torrisi' })).toBe(false);
    expect(repeatsHero(lead, { title: 'Noon show', then_title: 'Lilia' })).toBe(true);      // on its "Then" line
    expect(repeatsHero(lead, null)).toBe(false);
  });
});
