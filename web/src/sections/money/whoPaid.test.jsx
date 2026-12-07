/**
 * Who paid and Who saved (2026-11-10): a month by whose account paid, mine,
 * the partner's or joint, and by whose account the money left for savings and
 * investments, each with the twelve months to it.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import WhoPaid, { rentNote } from './WhoPaid.jsx';
import { setViewer } from '../../shared/viewer.js';
import WhoSaved from './WhoSaved.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const owner = (spent, bills = 0, count = 1) => ({ spent, bills, count });
const history = (owners) => [
  ...['2025-11', '2025-12', '2026-01', '2026-02', '2026-03', '2026-04', '2026-05', '2026-06', '2026-07', '2026-08', '2026-09']
    .map((month) => ({ month, owners: { me: owner(0, 0, 0), partner: owner(0, 0, 0), both: owner(0, 0, 0) } })),
  { month: '2026-10', owners },
];

let paid;
let saved;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  const owners = { me: owner(600, 100, 20), partner: owner(300, 0, 10), both: owner(100, 0, 4) };
  paid = { month: '2026-10', current: false, owners, history: history(owners) };
  const s = (saved_, savings, investments, count = 1) => ({ saved: saved_, savings, investments, elsewhere: 0, count });
  const kept = { me: s(500, 300, 200, 2), partner: s(250, 250, 0, 1), both: s(250, 0, 250, 1) };
  saved = { month: '2026-10', current: false, owners: kept, history: history(kept) };
  money.get.mockImplementation((path) => Promise.resolve(path === '/who-paid' ? paid : path === '/who-saved' ? saved : {}));
});

const card = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);

describe('Who paid', () => {
  it('says each owner’s dollars and share of the month, in the bar and the rows', async () => {
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(region).getByText(/October 2026: \$1,000 on purchases\./)).toBeTruthy();
    expect(within(region).getByText('$600 · 60%')).toBeTruthy();
    expect(within(region).getByText('$300 · 30%')).toBeTruthy();
    expect(within(region).getByText('$100 · 10%')).toBeTruthy();
    expect(within(region).getByRole('img', { name: /purchases by account: My accounts 60%, Partner’s accounts 30%, Joint accounts 10%/ })).toBeTruthy();
    expect(within(region).getByText(/20 purchases/)).toBeTruthy();
  });

  it('draws the twelve months, and opens the purchases behind a share', async () => {
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(within(region).getByRole('list', { name: 'Each month, purchases by account' })).getAllByRole('listitem')).toHaveLength(12);
    expect(within(region).getByRole('link', { name: 'See purchases on Partner’s accounts' }).getAttribute('href')).toBe('/?from=2026-10-01&to=2026-10-31&show=spending&whose=partner#activity');
  });

  it('leaves out bills when asked, and the shares are of what is left', async () => {
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    fireEvent.click(within(region).getByRole('switch', { name: /Leave out bills/ }));
    expect(within(region).getByText(/October 2026: \$900 on purchases, without bills\./)).toBeTruthy();
    expect(within(region).getByText('$500 · 56%')).toBeTruthy();
    // The count and the way to the list are of every purchase, bills too: not offered beside dollars that leave bills out.
    expect(within(region).queryByRole('link', { name: /See purchases/ })).toBeNull();
    expect(within(region).getAllByText('Without bills')).toHaveLength(3);
    fireEvent.click(within(region).getByRole('switch', { name: /Leave out bills/ }));
    expect(within(region).getAllByRole('link', { name: /See purchases/ })).toHaveLength(3);
  });

  it('shares what was spent when refunds take an account below zero', async () => {
    const odd = { me: owner(100, 0, 2), partner: owner(-150, 0, 1), both: owner(0, 0, 0) };
    paid = { ...paid, owners: odd, history: history(odd) };
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(region).getByRole('img', { name: /My accounts 100%, Partner’s accounts 0%/ })).toBeTruthy();
    expect(within(region).getByText(/Refunds take some accounts below zero/)).toBeTruthy();
    expect(within(region).queryByText('Nothing on any account this month yet.')).toBeNull();
  });

  it('says it is partway when it is this month', async () => {
    paid = { ...paid, current: true };
    card(<WhoPaid month="2026-10" />);
    expect(await screen.findByText(/So far in October 2026/)).toBeTruthy();
  });

  it('is drawn with every purchase on the owner’s accounts, and says how to split it', async () => {
    const only = { me: owner(600, 0, 20), partner: owner(0, 0, 0), both: owner(0, 0, 0) };
    paid = { ...paid, owners: only, history: history(only) };
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(region).getByText('$600 · 100%')).toBeTruthy();
    expect(within(region).getByText(/Only accounts marked as yours have anything here\. In Settings, under Accounts, mark one as Partner’s or joint/)).toBeTruthy();
  });

  it('does not say to mark accounts once the partner’s or a joint one has a purchase', async () => {
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(region).queryByText(/Only accounts marked as yours/)).toBeNull();
  });

  it('says so in the card when the server cannot answer, rather than vanishing', async () => {
    money.get.mockRejectedValue(new Error('no'));
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(region).getByText(/Couldn’t load this just now/)).toBeTruthy();
  });
});

describe('a slow answer for the month before', () => {
  it('draws nothing under the new month until its own answer comes', async () => {
    let next;
    const slow = new Promise((resolve) => { next = resolve; });
    money.get.mockImplementation((path, opts) => (opts?.params?.month === '2026-10' ? slow : Promise.resolve({ ...paid, month: '2026-09' })));
    const view = card(<WhoPaid month="2026-09" />);
    expect(await screen.findByText(/September 2026: \$1,000 on purchases\./)).toBeTruthy();
    view.rerender(<MemoryRouter><WhoPaid month="2026-10" /></MemoryRouter>);
    expect(screen.queryByText(/October 2026: \$1,000/)).toBeNull();
    next(paid);
    expect(await screen.findByText(/October 2026: \$1,000 on purchases\./)).toBeTruthy();
  });

  it('is not drawn under the new month', async () => {
    let late;
    const slow = new Promise((resolve) => { late = resolve; });
    money.get.mockImplementation((path, opts) => (opts?.params?.month === '2026-09' ? slow : Promise.resolve(paid)));
    const view = card(<WhoPaid month="2026-09" />);
    view.rerender(<MemoryRouter><WhoPaid month="2026-10" /></MemoryRouter>);
    expect(await screen.findByText(/October 2026: \$1,000 on purchases\./)).toBeTruthy();
    // September's answer arrives after October's, and must not replace it.
    late({ ...paid, month: '2026-09', owners: { me: owner(1), partner: owner(1), both: owner(1) } });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByText(/October 2026: \$1,000 on purchases\./)).toBeTruthy();
    expect(screen.queryByText(/\$3 on purchases/)).toBeNull();
  });
});

describe('Who saved', () => {
  it('says what each owner moved into savings and investments, and where it went', async () => {
    card(<WhoSaved month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who saved' });
    expect(within(region).getByText(/October 2026: \$1,000 moved into savings and investments\./)).toBeTruthy();
    expect(within(region).getByText('$500 · 50%')).toBeTruthy();
    expect(within(region).getByText(/2 transfers · \$300 to savings · \$200 to investments/)).toBeTruthy();
    expect(within(region).getByText(/1 transfer · \$250 to savings/)).toBeTruthy();
    expect(within(region).getByRole('img', { name: /savings by account: My accounts 50%, Partner’s accounts 25%, Joint accounts 25%/ })).toBeTruthy();
  });

  it('offers no list behind a share: Activity cannot show only the leg that left, so its count would differ', async () => {
    card(<WhoSaved month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who saved' });
    expect(within(region).queryByRole('link')).toBeNull();
  });

  it('says what could not be matched to an account', async () => {
    const owners = { ...saved.owners, me: { saved: 400, savings: 0, investments: 0, elsewhere: 400, count: 1 } };
    saved = { ...saved, owners, history: history(owners) };
    card(<WhoSaved month="2026-10" />);
    expect(await screen.findByText(/\$400 not matched to an account/)).toBeTruthy();
  });

  it('is drawn before anything has been read as saving in the year, and says there is nothing yet', async () => {
    const none = { me: { saved: 0, savings: 0, investments: 0, elsewhere: 0, count: 0 }, partner: { saved: 0, savings: 0, investments: 0, elsewhere: 0, count: 0 }, both: { saved: 0, savings: 0, investments: 0, elsewhere: 0, count: 0 } };
    saved = { ...saved, owners: none, history: history(none) };
    card(<WhoSaved month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who saved' });
    expect(within(region).getByText('Nothing moved into savings or investments this month yet.')).toBeTruthy();
  });

  it('says how to split it when only the owner’s accounts have saved anything', async () => {
    const mine = { me: { saved: 2500, savings: 0, investments: 2500, elsewhere: 0, count: 1 }, partner: { saved: 0, savings: 0, investments: 0, elsewhere: 0, count: 0 }, both: { saved: 0, savings: 0, investments: 0, elsewhere: 0, count: 0 } };
    saved = { ...saved, owners: mine, history: history(mine) };
    card(<WhoSaved month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who saved' });
    expect(within(region).getByText('$2,500 · 100%')).toBeTruthy();
    expect(within(region).getByText(/Only accounts marked as yours have anything here/)).toBeTruthy();
  });

  it('says so in the card when the server cannot answer, rather than vanishing', async () => {
    money.get.mockRejectedValue(new Error('no'));
    card(<WhoSaved month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who saved' });
    expect(within(region).getByText(/Couldn’t load this just now/)).toBeTruthy();
  });

  it('says so in the card when this month has nothing yet', async () => {
    const quiet = { me: { saved: 0, savings: 0, investments: 0, elsewhere: 0, count: 0 }, partner: { saved: 0, savings: 0, investments: 0, elsewhere: 0, count: 0 }, both: { saved: 0, savings: 0, investments: 0, elsewhere: 0, count: 0 } };
    saved = { ...saved, owners: quiet };
    card(<WhoSaved month="2026-10" />);
    expect(await screen.findByText('Nothing moved into savings or investments this month yet.')).toBeTruthy();
  });
});

describe('rent shared with the partner', () => {
  const NONE = { events: 0, landlord: 0, his: 0, hers: 0, alone: 0, alone_count: 0 };
  afterEach(() => setViewer({ person: 'owner', ownerName: 'Robin' }));

  it('says nothing when there is no rent to explain', () => {
    expect(rentNote(NONE)).toBeNull();
    expect(rentNote(undefined)).toBeNull();
  });

  it('says the rent was counted once and how it was shared, from his side', () => {
    expect(rentNote({ ...NONE, events: 1, landlord: 5000, his: 2500, hers: 2500 }))
      .toBe('Rent counted once: $5,000 from Partner’s account, $2,500 of it reimbursed by you.');
  });

  it('says so when nothing from him was found toward it', () => {
    expect(rentNote({ ...NONE, events: 1, landlord: 5000, his: 0, hers: 5000 }))
      .toBe('Rent counted once: $5,000 from Partner’s account. No payment toward it from you was found.');
  });

  it('says honestly that his half counts as his while her account does not show the rest', () => {
    expect(rentNote({ ...NONE, alone: 2500, alone_count: 2 }))
      .toBe('Your rent payments to Partner ($2,500) count as yours. The landlord’s payment is not on an account here, so the rest of the rent is not counted.');
  });

  it('says what is left over beside a matched rent', () => {
    expect(rentNote({ ...NONE, events: 1, landlord: 5000, his: 2500, hers: 2500, alone: 500, alone_count: 1 }))
      .toContain('Your rent payments to Partner with no landlord payment to match ($500) count as yours.');
  });

  it('is said from her side on her screen', () => {
    setViewer({ person: 'partner', ownerName: 'Robin' });
    expect(rentNote({ ...NONE, events: 1, landlord: 5000, his: 2500, hers: 2500 }))
      .toBe('Rent counted once: $5,000 from your account, $2,500 of it reimbursed by Robin.');
    expect(rentNote({ ...NONE, alone: 2500, alone_count: 2 })).toContain('Robin’s rent payments to you ($2,500) count as his.');
  });

  it('is drawn in the card under the rows, and not when there is none', async () => {
    paid = { ...paid, rent: { ...NONE, events: 1, landlord: 5000, his: 2500, hers: 2500 } };
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(region).getByText(/Rent counted once: \$5,000/)).toBeTruthy();
  });

  it('draws no rent line without rent', async () => {
    paid = { ...paid, rent: NONE };
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(region).queryByText(/Rent counted once/)).toBeNull();
  });
});

describe('why Joint can read $0', () => {
  it('says that a joint card paid from one person’s account counts for that person', async () => {
    card(<WhoPaid month="2026-10" />);
    const region = await screen.findByRole('region', { name: 'Who paid' });
    expect(within(region).getByText(/a joint card paid from one person’s account counts for that person, and Joint can read \$0/)).toBeTruthy();
  });
});
