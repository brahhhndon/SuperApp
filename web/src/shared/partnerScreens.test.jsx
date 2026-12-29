/**
 * What the owner's partner sees (2026-11-11): the shell without Career and without
 * the owner's own pages, Money's labels from her side, Settings without his private
 * lists, and a surprise night as "Busy". Each part loads its modules after the viewer
 * is set, as the app does, and checks the owner is unchanged beside it.
 */
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const PARTNER = { person: 'partner', known: true, ownerName: 'Robin',
  sections: ['today', 'dining', 'kitchen', 'city', 'trip', 'money'] };
const OWNER = { person: 'owner', known: true, ownerName: 'Robin',
  sections: ['today', 'dining', 'kitchen', 'city', 'trip', 'money', 'career'] };

/** A fresh module graph with this person looking, as a page load has. */
async function as(person) {
  vi.resetModules();
  const viewer = await import('./viewer.js');
  viewer.setViewer(person);
  return viewer;
}

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: true, status: 200, json: async () => ({}), text: async () => '{}', headers: new Headers() })));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('the sections', () => {
  it('are all of them for the owner', async () => {
    await as(OWNER);
    const { SECTIONS, CLOSED_SECTIONS } = await import('./sections.js');
    expect(SECTIONS.map((s) => s.id)).toEqual(['dining', 'kitchen', 'city', 'career', 'trip', 'money']);
    expect(CLOSED_SECTIONS).toEqual([]);
  });

  it('are all but Career for his partner, and Career is the one closed', async () => {
    await as(PARTNER);
    const { SECTIONS, CLOSED_SECTIONS, DEFAULT_SECTION } = await import('./sections.js');
    expect(SECTIONS.map((s) => s.id)).toEqual(['dining', 'kitchen', 'city', 'trip', 'money']);
    expect(CLOSED_SECTIONS.map((s) => s.id)).toEqual(['career']);
    expect(DEFAULT_SECTION.id).toBe('dining');
  });

  it('are the same everywhere they are listed: the palette’s go-to list has no Career', async () => {
    await as(PARTNER);
    const { goItems } = await import('./paletteItems.js');
    const labels = goItems().map((i) => i.label).join('|');
    expect(labels).not.toMatch(/Career/);
    expect(labels).toMatch(/Money: Spending/);
  });
});

describe('the palette', () => {
  it('has no owner-only pages and no Add for his partner, and has them for him', async () => {
    await as(PARTNER);
    let items = await import('./paletteItems.js');
    const hers = [...items.goItems(), ...items.doItems({})].map((i) => i.id);
    for (const id of ['go-schedules', 'go-review', 'go-ai-log', 'go-vitals', 'go-widgets', 'do-add']) expect(hers).not.toContain(id);
    expect(hers).toContain('go-today');

    await as(OWNER);
    items = await import('./paletteItems.js');
    const his = [...items.goItems(), ...items.doItems({})].map((i) => i.id);
    for (const id of ['go-schedules', 'go-review', 'go-ai-log', 'go-vitals', 'go-widgets', 'do-add']) expect(his).toContain(id);
  });
});

describe('an address she may not open', () => {
  it('says so, plainly, instead of sending her somewhere else', async () => {
    await as(PARTNER);
    const App = (await import('../App.jsx')).default;
    render(<MemoryRouter initialEntries={['/career/history']}><App /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: 'Career isn’t available' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Go to Today' }).getAttribute('href')).toBe('/today');
    // Never loaded, never asked for.
    const asked = fetch.mock.calls.map(([url]) => String(url));
    expect(asked.some((u) => u.includes('/api/career'))).toBe(false);
  });

  it('is closed for the owner’s own pages too', async () => {
    await as(PARTNER);
    const App = (await import('../App.jsx')).default;
    render(<MemoryRouter initialEntries={['/schedules']}><App /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: 'Not available' })).toBeTruthy();
  });
});

describe('the frame', () => {
  const shell = async (person) => {
    await as(person);
    const App = (await import('../App.jsx')).default;
    render(<MemoryRouter initialEntries={['/kitchen']}><App /></MemoryRouter>);
    await screen.findByRole('navigation', { name: 'Sections' });
  };

  it('has Career, Add and Schedules for the owner', async () => {
    await shell(OWNER);
    const nav = screen.getByRole('navigation', { name: 'Sections' });
    expect(within(nav).getByRole('link', { name: 'Career' })).toBeTruthy();
    expect(screen.getByTitle('Add a link, a note, or say it')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Schedules' })).toBeTruthy();
  });

  it('has none of the three for his partner, and keeps the rest', async () => {
    await shell(PARTNER);
    const nav = screen.getByRole('navigation', { name: 'Sections' });
    expect(within(nav).queryByRole('link', { name: 'Career' })).toBeNull();
    expect(within(nav).getByRole('link', { name: 'Money' })).toBeTruthy();
    expect(within(nav).getByRole('link', { name: 'Today' })).toBeTruthy();
    expect(screen.queryByTitle('Add a link, a note, or say it')).toBeNull();
    expect(screen.queryByRole('link', { name: 'Schedules' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Search' })).toBeTruthy();
    const dock = document.querySelector('nav.shell-dock[aria-label="Primary"]');
    expect(dock).not.toBeNull();
    const labels = [...dock.querySelectorAll('.shell-dock-label')].map((n) => n.textContent);
    expect(labels).toEqual(['Today', 'Money', 'Date Night', 'Recipes', 'More']);
  });
});

describe('the Display menu (Nov 15: "That felt slow" was drawn for her and /api/usage refuses her)', () => {
  const menu = async (person) => {
    await as(person);
    const DisplayMenu = (await import('./DisplayMenu.jsx')).default;
    render(<MemoryRouter><DisplayMenu /></MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: /Display/ }));
    await screen.findByText('Section colors');
  };

  it('has no Speed group for his partner', async () => {
    await menu(PARTNER);
    expect(screen.queryByRole('button', { name: 'That felt slow' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Speed on your devices' })).toBeNull();
    expect(screen.queryByText('Speed')).toBeNull();
  });

  it('keeps it for the owner', async () => {
    await menu(OWNER);
    expect(screen.getByRole('button', { name: 'That felt slow' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Speed on your devices' })).toBeTruthy();
  });
});

describe('a restaurant’s cost line (the safe-to-spend read is refused to her)', () => {
  const asks = async (person) => {
    await as(person);
    const { useNightCosts, resetCosts } = await import('../sections/dining/costs.js');
    resetCosts();
    function Probe() { useNightCosts(); return null; }
    render(<Probe />);
    await Promise.resolve();
    return fetch.mock.calls.some(([url]) => String(url).includes('/api/nights/costs'));
  };

  it('is never asked for by his partner’s cards', async () => {
    expect(await asks(PARTNER)).toBe(false);
  });

  it('is asked for by his', async () => {
    expect(await asks(OWNER)).toBe(true);
  });
});

describe('Money’s words, from the side of whoever is looking', () => {
  it('reads "Mine" for his accounts on his screen and for hers on hers', async () => {
    await as(OWNER);
    let lib = await import('../sections/money/lib.js');
    lib.setPartnerName('Jordan');
    expect(lib.OWNERS.map((o) => [o.id, o.accounts])).toEqual([
      ['me', 'My accounts'], ['partner', 'Jordan’s accounts'], ['both', 'Joint accounts']]);
    expect(['me', 'partner', 'both'].map((o) => lib.ownerLabel(o))).toEqual(['', 'Jordan’s', 'Joint']);
    expect(lib.accountLine('Chase', '1234', 'partner')).toBe('Chase ••1234 · Jordan’s');
    expect([lib.viewerOwner(), lib.otherOwner(), lib.partnerName()]).toEqual(['me', 'partner', 'Jordan']);

    await as({ ...PARTNER, ownerName: 'Sam' });
    lib = await import('../sections/money/lib.js');
    lib.setPartnerName('Jordan');                  // her own name never shows on her screen
    expect(lib.OWNERS.map((o) => [o.id, o.accounts])).toEqual([
      ['partner', 'My accounts'], ['me', 'Sam’s accounts'], ['both', 'Joint accounts']]);
    expect(['me', 'partner', 'both'].map((o) => lib.ownerLabel(o))).toEqual(['Sam’s', '', 'Joint']);
    expect(lib.accountLine('Chase', '1234', 'me')).toBe('Chase ••1234 · Sam’s');
    expect(lib.accountLine('Chase', '1234', 'partner')).toBe('Chase ••1234');
    expect([lib.viewerOwner(), lib.otherOwner(), lib.partnerName()]).toEqual(['partner', 'me', 'Sam']);
    expect(lib.labelOf('partner')).toBe('Mine');
    expect(lib.partnerOwn()).toBe('My');
  });

  it('lists hers first on her Who paid, and says only hers have anything in her words', async () => {
    await as({ ...PARTNER, ownerName: 'Sam' });
    const { default: OwnerSplit, ORDER } = await import('../sections/money/OwnerSplit.jsx');
    expect(ORDER).toEqual(['partner', 'me', 'both']);
    const owner = (spent) => ({ spent });
    const history = Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`,
      owners: { me: owner(0), partner: owner(40), both: owner(0) } }));
    render(<OwnerSplit month="2026-12" owners={history[11].owners} history={history} value={(o) => o.spent}
      intro={() => 'December'} none="Nothing" sub={() => ''} label="purchases by account" />);
    const rows = screen.getAllByRole('listitem').slice(0, 3).map((li) => li.textContent);
    expect(rows[0]).toMatch(/^My accounts/);
    expect(rows[1]).toMatch(/^Sam’s accounts/);
    expect(screen.getByText('Only accounts that are yours have anything here yet.')).toBeTruthy();
    expect(screen.queryByText(/In Settings, under Accounts/)).toBeNull();
  });

  it('turns the partner’s tile around: "With Sam", what he sent her, and her half', async () => {
    await as({ ...PARTNER, ownerName: 'Sam' });
    const money = (await import('../shared/api.js')).money;
    vi.spyOn(money, 'get').mockResolvedValue({
      owed: [{ id: 1, name: 'Rent', amount: 2500, paid: 1825, payments: 1, left: 1825, settled: false }],
      shared: { total: 80, count: 2, split: true, half: 40 } });
    const WithPartner = (await import('../sections/money/WithPartner.jsx')).default;
    render(<MemoryRouter><WithPartner month="2026-10" /></MemoryRouter>);
    expect(await screen.findByRole('region', { name: /With Sam/ })).toBeTruthy();
    expect(screen.getByText(/\$1,825\.00 received in 1 payment/)).toBeTruthy();
    expect(screen.getByText('Your half')).toBeTruthy();
    expect(screen.queryByRole('switch', { name: /Split shared purchases/ })).toBeNull();
  });
});

describe('Money Settings', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off', claude_joint: 'off', partner_name: 'Jordan' },
    '/overview': { accounts: [{ id: 'chk', name: 'Checking', role: 'checking', owner: 'me', institution_name: 'Chase' }] },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [
      { id: 1, institution_name: 'Chase', status: 'ok', owner: 'me' },
      { id: 2, institution_name: 'Capital One', status: 'ok', owner: 'partner' }] },
    '/categories': { items: [] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 0, items: [] },
  };
  const show = async (person) => {
    await as(person);
    const { money } = await import('./api.js');
    vi.spyOn(money, 'get').mockImplementation((path) => Promise.resolve(SET[path]));
    const Settings = (await import('../sections/money/Settings.jsx')).default;
    render(<MemoryRouter><Settings /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'Connections' }, { timeout: 5000 });
  };
  const heading = (name) => screen.queryByRole('heading', { name });

  it('has every card for the owner', async () => {
    await show(OWNER);
    for (const name of ['Something private coming?', 'Safe to spend', 'Private purchases', 'Connections']) {
      expect(heading(name)).toBeTruthy();
    }
    expect(screen.getByText('Chase', { selector: '.money-row-name' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Connect Coinbase' })).toBeTruthy();
    expect(screen.getAllByRole('combobox', { name: /^What .* is$/ }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('switch', { name: 'Shown' }).length).toBeGreaterThan(0);
  });

  it('hides his private cards, his connections and the owner switch from her', async () => {
    await show(PARTNER);
    for (const name of ['Something private coming?', 'Private purchases']) expect(heading(name)).toBeNull();
    // Safe to spend is her own since 2026-11-14: her cushion and payday, worked out from her banks.
    expect(heading('Safe to spend')).toBeTruthy();
    expect(screen.getByText(/the checking on the banks you connected/)).toBeTruthy();
    expect(screen.queryByText('Your changes')).toBeNull();
    expect(screen.queryByRole('heading', { name: /Renamed shops|Merged shops/ })).toBeNull();
    // Connections: hers only, and the way to add her own.
    expect(screen.queryByText('Chase', { selector: '.money-row-name' })).toBeNull();
    expect(screen.getByText('Capital One', { selector: '.money-row-name' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Connect a bank or card' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Connect Coinbase' })).toBeNull();
    // Not the owner switch, the partner's name or the joint and auto-accept switches.
    expect(screen.queryByRole('group', { name: /^Whose / })).toBeNull();
    expect(screen.queryByRole('textbox', { name: /^Partner’s name/ })).toBeNull();
    expect(screen.queryByRole('switch', { name: 'Let Claude see joint accounts' })).toBeNull();
    expect(screen.queryByRole('switch', { name: /Accept Claude’s sorting/ })).toBeNull();
    // What an account is and whether it shows are his; she takes Paid from, on a card.
    expect(screen.queryByRole('combobox', { name: /^What .* is$/ })).toBeNull();
    expect(screen.queryByRole('switch', { name: 'Shown' })).toBeNull();
  });
});

describe('a surprise night, to his partner', () => {
  const locked = { id: 7, date: '2026-12-05', date_label: 'Sat Dec 5', display_name: 'Busy', locked: true,
    status: 'planned', reservation_time: null, calendar_event_id: null, surprise: false };
  const plain = { id: 8, date: '2026-12-12', date_label: 'Sat Dec 12', display_name: 'Carbone', surprise: false,
    reservation_time: null, calendar_event_id: null };

  it('is a date and "Busy", with nothing to open, change or remove', async () => {
    await as(PARTNER);
    const PlannedNights = (await import('../sections/dining/components/PlannedNights.jsx')).default;
    const handlers = { onJump: vi.fn(), onRemove: vi.fn(), onHold: vi.fn(), onRemoveHold: vi.fn(), onConfirm: vi.fn(), onSurprise: vi.fn() };
    render(<MemoryRouter><PlannedNights plans={[locked, plain]} googleReady {...handlers} /></MemoryRouter>);
    const busy = (await screen.findByText('Sat Dec 5')).closest('.dn-prow');
    expect(within(busy).getByText('Busy')).toBeTruthy();
    expect(within(busy).queryAllByRole('button')).toHaveLength(0);
    // His partner may record a table and remove an ordinary plan, but not hold it or make a surprise of it.
    const ordinary = screen.getByText('Sat Dec 12').closest('.dn-prow');
    expect(within(ordinary).queryByRole('button', { name: /Surprise|hold/ })).toBeNull();
    expect(within(ordinary).getByRole('button', { name: 'Got it?' })).toBeTruthy();
    expect(within(ordinary).getByRole('button', { name: /Remove the plan/ })).toBeTruthy();
  });

  it('is what it was for the owner: a surprise he can toggle, a hold he can add', async () => {
    await as(OWNER);
    const PlannedNights = (await import('../sections/dining/components/PlannedNights.jsx')).default;
    render(<MemoryRouter><PlannedNights plans={[plain]} googleReady onJump={() => {}} onRemove={() => {}}
      onHold={() => {}} onRemoveHold={() => {}} onConfirm={() => {}} onSurprise={() => {}} /></MemoryRouter>);
    const row = (await screen.findByText('Sat Dec 12')).closest('.dn-prow');
    expect(within(row).getByRole('button', { name: 'Surprise' })).toBeTruthy();
    expect(within(row).getByRole('button', { name: 'Add hold' })).toBeTruthy();
    expect(within(row).getByRole('button', { name: 'Got it?' })).toBeTruthy();
  });

  it('opens as one line, "already taken", with no restaurants to plan onto it', async () => {
    await as(PARTNER);
    const NightDetail = (await import('../sections/dining/components/NightDetail.jsx')).default;
    const night = { date: '2026-12-05', date_label: 'Sat Dec 5', days_out: 24, plan: locked, block: null, scans: [],
      alarm: [], open_now: [], out: [], clashes: [] };
    render(<NightDetail night={night} onPlan={vi.fn()} />);
    expect(screen.getByText('That evening is already taken.')).toBeTruthy();
    expect(screen.queryByText('Set an alarm')).toBeNull();
    expect(screen.queryByRole('button', { name: /Save|Delete/ })).toBeNull();
  });
});

describe('Date Night’s tools, to his partner (2026-11-13: "Let her use the date night tools")', () => {
  const night = (block) => ({ date: '2026-12-19', date_label: 'Sat Dec 19', days_out: 38, plan: null, block, scans: [],
    alarm: [], open_now: [], out: [], clashes: [] });

  it('marks a free evening busy or maybe, and changes a mark typed in the app', async () => {
    await as(PARTNER);
    const NightDetail = (await import('../sections/dining/components/NightDetail.jsx')).default;
    const { unmount } = render(<NightDetail night={night(null)} onPlan={vi.fn()} onSaveBlock={vi.fn()} onDeleteBlock={vi.fn()} openBuckets={{}} onToggleBucket={vi.fn()} />);
    expect(screen.getByRole('button', { name: '+ Mark this night busy or maybe' })).toBeTruthy();
    unmount();
    render(<NightDetail night={night({ id: 3, date: '2026-12-19', block_type: 'busy', label: null, source: 'manual' })}
      onPlan={vi.fn()} onSaveBlock={vi.fn()} onDeleteBlock={vi.fn()} openBuckets={{}} onToggleBucket={vi.fn()} />);
    expect(screen.getByRole('button', { name: /^Edit this night.s calendar block$/ })).toBeTruthy();
  });

  it('leaves a day from his Google Calendar as it is', async () => {
    await as(PARTNER);
    const NightDetail = (await import('../sections/dining/components/NightDetail.jsx')).default;
    render(<NightDetail night={night({ id: 4, date: '2026-12-19', block_type: 'busy', label: null, source: 'google_sync' })}
      onPlan={vi.fn()} onSaveBlock={vi.fn()} onDeleteBlock={vi.fn()} openBuckets={{}} onToggleBucket={vi.fn()} />);
    expect(screen.queryByRole('button', { name: /calendar block|Mark this night/ })).toBeNull();
  });
});

describe('Trip, to his partner', () => {
  it('draws the live check for her too (2026-11-14: "Let her use the AI budget wherever it is applicable")', async () => {
    await as(PARTNER);
    const LiveCheck = (await import('../sections/trip/LiveCheck.jsx')).default;
    const { EditContext } = await import('../sections/trip/editing.js');
    const { container } = render(<EditContext.Provider value={{ tripDays: ['2099-01-01'] }}>
      <LiveCheck place={{ id: 'p', name: 'Contramar', live_check: true }} /></EditContext.Provider>);
    expect(container.innerHTML).not.toBe('');
  });
});
