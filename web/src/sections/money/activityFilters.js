/**
 * Activity's filters (2026-11-05: "There's no way to sort or
 * filter?"): what lives in the address, what goes to the server, and how
 * each is said back in words.
 *
 * Filters live in the address (CLAUDE.md rule 7), so Back, a reload and a
 * link from Spending all land on the same list. The words typed in the search
 * box never do: they go only in POST /search's body, which keeps them out of
 * every address and log (apps/money/routes.py), as Money has from the start.
 */
import { categoryLabel } from './categories.js';
import { OWNERS, accountLine, isoDay, newYorkDay, parseDay, partnerName, shortDate, usd } from './lib.js';

export const SORTS = [
  { id: 'newest', label: 'Newest first' },
  { id: 'oldest', label: 'Oldest first' },
  { id: 'largest', label: 'Largest first' },
  { id: 'smallest', label: 'Smallest first' },
];

export const WHENS = [
  { id: 'month', label: 'This month' },
  { id: 'last-month', label: 'Last month' },
  { id: '30d', label: 'Last 30 days' },
  { id: '90d', label: 'Last 90 days' },
  { id: 'year', label: 'This year' },
];

// One row of "what to show": a kind, or one of the server's flags.
export const SHOWS = [
  { id: 'spending', label: 'Spending', params: { kind: 'spend,refund' } },
  { id: 'income', label: 'Income', params: { kind: 'income' } },
  { id: 'moving', label: 'Moving money', params: { kind: 'transfer,card_payment,saving' } },
  { id: 'need-you', label: 'Need you', params: { flag: 'need_you' } },
  { id: 'unsorted', label: 'Not sorted', params: { flag: 'unsorted' } },
  { id: 'pending', label: 'Pending', params: { flag: 'pending' } },
  { id: 'private', label: 'Private', params: { flag: 'private' } },
  { id: 'shared', get label() { return `Shared with ${partnerName()}`; }, params: { flag: 'shared' } },
  { id: 'noted', label: 'With a note', params: { flag: 'noted' } },
  // Flagged as work expenses (work.py): the ones Spending's own totals leave out.
  { id: 'work', label: 'Work expenses', params: { work: 'only' } },
];

// Whose accounts (apps/money migrations 011 and 021): the address says
// `whose=partner`, the server is asked for `owner=partner`, the chip says
// "Sam’s accounts" (the name as set, read when drawn). An address or a saved
// search from before 021 may say the old value; fromSearch renames it.
export const WHOSE = OWNERS.map((o) => ({ id: o.id, get label() { return o.accounts; } }));

// The address's names, in the order they're written.
// `tag` is a tag's id (roadmap X7): its words never reach an address.
const KEYS = ['when', 'from', 'to', 'show', 'whose', 'account', 'category', 'tag', 'least', 'most', 'shop', 'shopname', 'worktrip', 'sort'];

export const EMPTY = Object.freeze(Object.fromEntries(KEYS.map((k) => [k, ''])));

// A real day: "2026-13-45" parses (Dates roll over) but doesn't come back the same.
const isDay = (v) => /^\d{4}-\d{2}-\d{2}$/.test(v || '') && isoDay(parseDay(v)) === v;
const isAmount = (v) => v !== '' && Number.isFinite(Number(v)) && Number(v) >= 0;

/** The filters an address holds; anything it doesn't recognize is dropped. */
export function fromSearch(search) {
  const params = new URLSearchParams(search || '');
  const out = { ...EMPTY };
  for (const key of KEYS) out[key] = (params.get(key) || '').trim();
  if (!WHENS.some((w) => w.id === out.when)) out.when = '';
  if (!SHOWS.some((s) => s.id === out.show)) out.show = '';
  if (!WHOSE.some((w) => w.id === out.whose)) out.whose = '';
  if (!SORTS.some((s) => s.id === out.sort) || out.sort === 'newest') out.sort = '';
  if (!isDay(out.from)) out.from = '';
  if (!isDay(out.to)) out.to = '';
  if (!isAmount(out.least)) out.least = '';
  if (!isAmount(out.most)) out.most = '';
  if (!/^[1-9]\d*$/.test(out.tag)) out.tag = '';
  if (out.when) { out.from = ''; out.to = ''; }
  if (!/^[1-9]\d*$/.test(out.worktrip)) out.worktrip = '';
  if (!out.shop) out.shopname = '';
  return out;
}

/** The address for a set of filters: only what is set, in a steady order. */
export function toSearch(filters) {
  const params = new URLSearchParams();
  for (const key of KEYS) if (filters[key]) params.set(key, filters[key]);
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

/** The first and last day a "when" covers, as of `today` (a Date; New York's day, as the server's dates). */
export function range(when, today = newYorkDay()) {
  const y = today.getFullYear();
  const m = today.getMonth();
  const back = (days) => { const d = new Date(today); d.setDate(d.getDate() - days + 1); return isoDay(d); };
  switch (when) {
    case 'month': return { start: isoDay(new Date(y, m, 1)), end: isoDay(today) };
    case 'last-month': return { start: isoDay(new Date(y, m - 1, 1)), end: isoDay(new Date(y, m, 0)) };
    case '30d': return { start: back(30), end: isoDay(today) };
    case '90d': return { start: back(90), end: isoDay(today) };
    case 'year': return { start: isoDay(new Date(y, 0, 1)), end: isoDay(today) };
    default: return { start: '', end: '' };
  }
}

/** What the server is asked for: GET /activity's params, or POST /search's body with `q`. */
export function request(filters, q = '', today = newYorkDay()) {
  const dates = filters.when ? range(filters.when, today) : { start: filters.from, end: filters.to };
  const show = SHOWS.find((s) => s.id === filters.show);
  const out = {
    ...(show ? show.params : {}),
    owner: filters.whose,
    account: filters.account,
    category: filters.category,
    tag: filters.tag,
    start: dates.start,
    end: dates.end,
    least: filters.least,
    most: filters.most,
    shop: filters.shop,
    work_trip: filters.worktrip,
    sort: filters.sort || 'newest',
  };
  if (q.trim()) out.q = q.trim();
  return Object.fromEntries(Object.entries(out).filter(([, v]) => v !== '' && v != null));
}

/** Whether anything narrows the list (the sort alone doesn't). */
export function narrowed(filters, q = '') {
  return Boolean(q.trim()) || KEYS.some((k) => k !== 'sort' && k !== 'shopname' && filters[k]);
}

/**
 * Each filter that's set, in words, with what clears it: the chips under the
 * search box. `names` gives accounts and categories their names.
 */
export function described(filters, { accounts = [], categories = [], tags = [], trips = [] } = {}) {
  const out = [];
  const clear = (...keys) => Object.fromEntries(keys.map((k) => [k, '']));
  if (filters.when) out.push({ key: 'when', label: WHENS.find((w) => w.id === filters.when)?.label, clear: clear('when') });
  if (filters.from || filters.to) {
    const from = filters.from ? shortDate(filters.from) : 'the start';
    const to = filters.to ? shortDate(filters.to) : 'today';
    out.push({ key: 'dates', label: `${from} to ${to}`, clear: clear('from', 'to') });
  }
  if (filters.show) out.push({ key: 'show', label: SHOWS.find((s) => s.id === filters.show)?.label, clear: clear('show') });
  if (filters.shop) out.push({ key: 'shop', label: `From ${filters.shopname || 'one shop'}`, clear: clear('shop', 'shopname') });
  if (filters.whose) out.push({ key: 'whose', label: WHOSE.find((w) => w.id === filters.whose)?.label, clear: clear('whose') });
  if (filters.account) {
    const a = accounts.find((x) => x.id === filters.account);
    out.push({ key: 'account', label: a ? accountLine(a.name, a.mask, a.owner) : 'One account', clear: clear('account') });
  }
  if (filters.category) {
    // A type with its parent: "Bills › Phone".
    const known = categories.some((x) => x.id === filters.category);
    const label = filters.category === 'none' ? 'Not sorted yet' : known ? categoryLabel(filters.category, categories) : 'One category';
    out.push({ key: 'category', label, clear: clear('category') });
  }
  if (filters.tag) {
    const t = tags.find((x) => String(x.id) === String(filters.tag));
    out.push({ key: 'tag', label: t ? `Tagged ${t.name}` : 'One tag', clear: clear('tag') });
  }
  if (filters.worktrip) {
    const w = trips.find((x) => String(x.id) === String(filters.worktrip));
    out.push({ key: 'worktrip', label: w ? `On ${w.name}` : 'On one work trip', clear: clear('worktrip') });
  }
  if (filters.least && filters.most) {
    out.push({ key: 'amount', label: `${usd(filters.least, { whole: true })} to ${usd(filters.most, { whole: true })}`, clear: clear('least', 'most') });
  } else if (filters.least) {
    out.push({ key: 'amount', label: `${usd(filters.least, { whole: true })} or more`, clear: clear('least') });
  } else if (filters.most) {
    out.push({ key: 'amount', label: `Up to ${usd(filters.most, { whole: true })}`, clear: clear('most') });
  }
  return out;
}

/** A name to offer when saving this search: "Eating out, last month". */
export function suggestName(filters, q, names) {
  const parts = [];
  if (q.trim()) parts.push(`“${q.trim()}”`);
  for (const chip of described(filters, names)) parts.push(chip.label);
  const name = parts.join(', ');
  return name.length > 40 ? `${name.slice(0, 39)}…` : name;
}

/**
 * Views to start from while nothing is saved (roadmap X17: "this month,
 * dining"; "last 90 days, shared with Sam"). Each keeps its `when`, never
 * the days it meant when saved, so "This month" is always this month; a
 * saved search does the same, since a chosen `when` clears from and to.
 * One that needs a category is offered only while that category exists.
 */
export function suggestedViews(categories = []) {
  const has = (id) => !categories.length || categories.some((c) => c.id === id && !c.hidden);
  return [
    has('eating_out') && { name: 'This month, eating out', value: { when: 'month', show: 'spending', category: 'eating_out' } },
    { name: `Last 90 days, shared with ${partnerName()}`, value: { when: '90d', show: 'shared' } },
    { name: 'Last month, spending', value: { when: 'last-month', show: 'spending' } },
    { name: 'This year, $100 or more', value: { when: 'year', show: 'spending', least: '100' } },
  ].filter(Boolean);
}

/** A Spending row's purchases: that category in that month, spending only. */
export function spendingLink(categoryId, month) {
  return toSearch({ ...EMPTY, show: 'spending', category: categoryId || 'none', ...monthRange(month) });
}

/** A month, or a run of months ("2026-07..2026-09"), as Activity's from and to. */
function monthRange(period) {
  const [from, to] = String(period).split('..');
  const [y, m] = (to || from).split('-').map(Number);
  return { from: `${from}-01`, to: isoDay(new Date(y, m, 0)) };
}

/* Every number opens what makes it up (roadmap N11, Nov 7): a shop's row in
   Top shops or a category's shops, a month of cash flow, and the month's
   private purchases, by label only. */

/** Activity filtered to one shop in a month, within a category when given. */
export function shopLink(key, name, month, categoryId = '') {
  return toSearch({ ...EMPTY, show: 'spending', shop: key, shopname: name, category: categoryId, ...monthRange(month) });
}

/** One owner's purchases in a month: Who paid's "See them". */
export function whoPaidLink(owner, month) {
  return toSearch({ ...EMPTY, show: 'spending', whose: owner, ...monthRange(month) });
}

/** One owner's purchases in a category over a period: a category's Who paid share, "See them". */
export function categoryWhoLink(owner, categoryId, period) {
  return toSearch({ ...EMPTY, show: 'spending', whose: owner, category: categoryId || 'none', ...monthRange(period) });
}

/** A month's private purchases: the "Private purchases" row's tap. */
export function privateLink(month) {
  return toSearch({ ...EMPTY, show: 'private', ...monthRange(month) });
}

/** Everything in a month: Cash flow's tap on a month. */
export function monthLink(month) {
  return toSearch({ ...EMPTY, ...monthRange(month) });
}

/** Activity filtered to one day's spending: the calendar's tap (Spending). */
export function dayLink(day) {
  return toSearch({ ...EMPTY, show: 'spending', from: day, to: day });
}

/** One work trip's purchases (the Work trips list's "See them"): its flagged purchases, whenever bought. */
export function workTripLink(tripId) {
  return toSearch({ ...EMPTY, show: 'work', worktrip: String(tripId) });
}

/** The work expenses in a month: the chart's tap on a bar. */
export function workMonthLink(month) {
  return toSearch({ ...EMPTY, show: 'work', ...monthRange(month) });
}
