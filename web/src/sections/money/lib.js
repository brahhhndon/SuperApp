/**
 * Money's words and numbers: amounts, dates, and the day groups Activity draws.
 *
 * Amounts arrive with Plaid's sign (apps/money/store.py): positive is money
 * leaving, negative is money arriving. Screens show money arriving with a
 * plus and money leaving bare, as a bank statement does.
 */

import { clockAt } from '../../shared/time.js';
import { getViewer, isPartner } from '../../shared/viewer.js';

const DOLLARS = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const WHOLE = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });

/** "$1,284.16"; with `whole`, "$1,284". Never a minus sign: the caller words direction. */
export function usd(amount, { whole = false } = {}) {
  const value = Math.abs(Number(amount) || 0);
  return (whole ? WHOLE : DOLLARS).format(value);
}

/** A transaction's amount as Activity shows it: "+$3,450.00" arriving, "$16.42" leaving. */
export function txAmount(amount) {
  return Number(amount) < 0 ? `+${usd(amount)}` : usd(amount);
}

const WEEKDAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const MONTH_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
  'October', 'November', 'December'];

/** "2026-11-05" as a local date, never shifted by the device's zone. */
export function parseDay(iso) {
  const [y, m, d] = String(iso || '').slice(0, 10).split('-').map(Number);
  return y ? new Date(y, m - 1, d) : null;
}

export function isoDay(date) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/**
 * The server's day: its dates (a purchase's, a bill's next, a month's) are New York's
 * (apps/money/store.py's TZ), so "today" and "this month" are too, wherever the device is. On
 * the Lisbon trip at 9pm New York time on Oct 31 the device's day was Nov 1: Spending opened on
 * an empty November and Oct 31 was "Yesterday" (review Nov 20, L3).
 *
 * `newYorkDay` is that day as a local Date at midnight, for date arithmetic; `serverToday` its
 * "2026-11-20".
 */
export const SERVER_ZONE = 'America/New_York';
export function newYorkDay(now = new Date()) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    timeZone: SERVER_ZONE, year: 'numeric', month: 'numeric', day: 'numeric',
  }).formatToParts(now).map((p) => [p.type, p.value]));
  return new Date(Number(parts.year), Number(parts.month) - 1, Number(parts.day));
}
export function serverToday(now = new Date()) {
  return isoDay(newYorkDay(now));
}

/** "Thu Nov 5". */
export function shortDate(iso) {
  const d = parseDay(iso);
  return d ? `${WEEKDAY[d.getDay()]} ${MONTH[d.getMonth()]} ${d.getDate()}` : '';
}

/**
 * "Fri Nov 5, 2027": a date that may be in another year, so the year is said.
 * Without it a renewal a year out read as today (2026-11-05: "renew
 * by Fri Nov 5", on Thu Nov 5).
 */
export function dateWithYear(iso) {
  const d = parseDay(iso);
  return d ? `${shortDate(iso)}, ${d.getFullYear()}` : '';
}

/**
 * When a server timestamp (UTC) happened, here: "today at 6:12pm",
 * "yesterday at 9:05am", "Tue Nov 3 at 5:00am". The day is the local one: a
 * sync at 8pm in New York is already tomorrow in UTC, and slicing the
 * timestamp's date said so.
 */
export function whenLocal(ts, now = new Date()) {
  const d = new Date(ts);
  if (!ts || Number.isNaN(d.getTime())) return '';
  const day = isoDay(d);
  const today = isoDay(now);
  const yesterday = isoDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1));
  const at = clockAt(d);
  if (day === today) return `today at ${at}`;
  if (day === yesterday) return `yesterday at ${at}`;
  return `${shortDate(day)} at ${at}`;
}

/**
 * "Dec 12": the local day an old balance was read (the server's `as_of`,
 * freshness.py), with its year once that is another one.
 */
export function asOfDay(ts, now = new Date()) {
  const d = new Date(ts);
  if (!ts || Number.isNaN(d.getTime())) return '';
  return `${MONTH[d.getMonth()]} ${d.getDate()}${d.getFullYear() === now.getFullYear() ? '' : `, ${d.getFullYear()}`}`;
}

/** The names of what is old, each with its day: "Fabrikam (Dec 12) and Contoso (Dec 14)". */
export function asOfList(items) {
  const said = items.map((x) => `${x.name} (${asOfDay(x.since)})`);
  return said.length < 2 ? said.join('') : `${said.slice(0, -1).join(', ')} and ${said.at(-1)}`;
}

/**
 * Where a card's statement stands, as of `today`: what the Cards card says
 * first (2026-11-05: the old line was one long run of dim text).
 *
 * tone: 'none' (no statement yet), 'zero' (a $0 statement), 'paid',
 *       'late' (past its due date with money left), 'soon' (due within a
 *       week), 'due' (due later).
 */
export const DUE_SOON_DAYS = 7;
export function cardDue(card, today) {
  const st = card.statement;
  if (!st) return { tone: 'none' };
  if (!(Number(st.balance) > 0)) return { tone: 'zero', date: st.due };
  if (!(Number(card.left_to_pay) > 0)) return { tone: 'paid', amount: Number(st.balance), date: st.due };
  const days = st.due ? daysBetween(today, st.due) : null;
  const tone = days == null ? 'due' : days < 0 ? 'late' : days <= DUE_SOON_DAYS ? 'soon' : 'due';
  return { tone, amount: Number(card.left_to_pay), date: st.due, days, paidSoFar: Number(card.paid_since_statement) || 0 };
}

/** "today", "tomorrow", "in 6 days", "3 days ago". */
export function inDays(days) {
  if (days === 0) return 'today';
  if (days === 1) return 'tomorrow';
  if (days === -1) return 'yesterday';
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
}

/** "Oct": a chart's month label (three letters, 2026-11-05: one was too few). */
export function monthShort(month) {
  const [, m] = String(month || '').split('-').map(Number);
  return m ? MONTH[m - 1] : '';
}

/**
 * A period is a month ("2026-10") or a run of months ("2026-07..2026-09"): the
 * quarter, the year, the last twelve months (the owner, 2026-11-11). The
 * server answers for either (views._month_bounds) and Spending's address
 * carries it as `month`.
 */
export const isRun = (period) => String(period || '').includes('..');

/** A period's first and last month: ['2026-07', '2026-09'] (one month twice). */
export function periodEnds(period) {
  const [from, to] = String(period || '').split('..');
  return [from, to || from];
}

/** "October 2026", or a run as people say it: "Q3 2026", "2026", "Jan–Nov 2026", "Dec 2025 – Nov 2026". */
export function monthName(period) {
  const [from, to] = periodEnds(period);
  const [y, m] = String(from || '').split('-').map(Number);
  if (!y) return '';
  if (from === to) return `${MONTH_LONG[m - 1]} ${y}`;
  const [y2, m2] = String(to).split('-').map(Number);
  if (y === y2 && m === 1 && m2 === 12) return `${y}`;
  if (y === y2 && m2 - m === 2 && (m - 1) % 3 === 0) return `Q${(m - 1) / 3 + 1} ${y}`;
  if (y === y2) return `${MONTH[m - 1]}–${MONTH[m2 - 1]} ${y}`;
  return `${MONTH[m - 1]} ${y} – ${MONTH[m2 - 1]} ${y2}`;
}

export function shiftMonth(month, by) {
  const [y, m] = month.split('-').map(Number);
  const d = new Date(y, m - 1 + by, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** "Today · Thu Oct 22", "Yesterday · Wed Oct 21", or "Tue Oct 20". */
export function dayHeading(iso, todayIso) {
  const day = parseDay(iso);
  const today = parseDay(todayIso);
  if (!day || !today) return shortDate(iso);
  const diff = Math.round((today - day) / 86400000);
  if (diff === 0) return `Today · ${shortDate(iso)}`;
  if (diff === 1) return `Yesterday · ${shortDate(iso)}`;
  return shortDate(iso);
}

/** Days between two ISO dates, `to` minus `from`. */
export function daysBetween(fromIso, toIso) {
  const a = parseDay(fromIso);
  const b = parseDay(toIso);
  return a && b ? Math.round((b - a) / 86400000) : 0;
}

/**
 * Transactions grouped by day, newest first, each day with what was spent
 * (spending and refunds only: a paycheck or a card payment is not spending).
 */
export function byDay(items) {
  const days = [];
  const index = new Map();
  for (const tx of items || []) {
    let day = index.get(tx.date);
    if (!day) {
      day = { date: tx.date, items: [], spent: 0 };
      index.set(tx.date, day);
      days.push(day);
    }
    day.items.push(tx);
    if (tx.kind === 'spend' || tx.kind === 'refund') day.spent = Math.round((day.spent + (Number(tx.amount) || 0)) * 100) / 100;
  }
  return days;
}

const KIND_WORDS = {
  income: 'Income',
  transfer: 'Between your accounts',
  card_payment: 'Card payment',
  saving: 'Saving',
  refund: 'Refund',
};

/**
 * What a purchase is called: the name the server says it shows by
 * (`shown_name`: one you gave it, else its shop's, else Plaid's), else
 * Plaid's cleaned merchant name ("Blue Bottle") over the bank's own words
 * ("SQ *BLUE BOTTLE 0423 NEW YORK NY"). A private purchase has no other name
 * here at all: the server sends its label as `name` and `shown_name`.
 */
export function txName(tx) {
  return tx.shown_name || tx.merchant_name || tx.name || 'A purchase';
}

/** The bank's own words for a purchase (Activity's "Show the bank's text",
    roadmap X5): its original description when sync had it, else the bank's
    line. A private purchase's label, always: its bank text would name the
    shop it hides (P1). */
export function txBankText(tx) {
  if (tx.private) return txName(tx);
  return tx.original_description || tx.name || txName(tx);
}

/** Its shop's name, not this purchase's own: for "Every purchase from …". */
export function txShop(tx) {
  return tx.shop_rename || tx.merchant_name || tx.name || 'this shop';
}

/** Whether a purchase shows by a name you gave it or its shop (X5). */
export function isRenamed(tx) {
  return Boolean(!tx.private && (tx.own_name || tx.shop_rename));
}

/**
 * A list after its shop was renamed from one purchase (`tx`, as the server
 * sent it back): that purchase as sent, and every other ordinary purchase
 * from the shop with the shop's new name, under any name of its own, as the
 * server reads them. Nothing moves or drops.
 */
export function withShopName(list, tx) {
  if (!list) return list;
  const key = tx.merchant_key;
  return list.map((t) => {
    if (t.id === tx.id) return tx;
    if (!key || t.private || t.merchant_key !== key) return t;
    const shopRename = tx.shop_rename || null;
    return { ...t, shop_rename: shopRename, shown_name: t.own_name || shopRename || t.merchant_name || t.name };
  });
}

/**
 * Whose an account is (apps/money migrations 011 and 021), in the words its
 * rows carry. The owner's own say nothing: the label marks only what isn't
 * his alone, so his rows stay as quiet as before. `accounts` names a whose
 * filter ("My accounts").
 *
 * The partner is written by the name set in Settings (the server's
 * `partner_name`, "Partner" until then). Money reads it with /status before
 * any tab draws and hands it to setPartnerName, which rewrites her entry in
 * place, so every import of OWNERS reads the name as it now is.
 */
const PARTNER = 'Partner';
let partner = PARTNER;

/*
 * Whose, from the side of the person looking (2026-11-11). The server's owner
 * values never change: `me` is the account owner's (his), `partner` the partner's
 * (hers), `both` joint. On HIS screen `me` says "Mine" and `partner` says her
 * name; on HERS `partner` says "Mine" and `me` says his name. This is the one
 * place that turns an owner value into words, so every label, filter and share
 * in Money reads the same way for whoever is looking; nothing else compares
 * an owner to 'me' to mean "the viewer's own". Her order lists hers first.
 */
const ENTRIES = {
  me: { id: 'me', choice: 'Me', label: 'Mine', accounts: 'My accounts' },
  partner: { id: 'partner', choice: PARTNER, label: `${PARTNER}’s`, accounts: `${PARTNER}’s accounts` },
  both: { id: 'both', choice: 'Both', label: 'Joint', accounts: 'Joint accounts' },
};

/** The owner value of the viewer's own accounts ('me' for the owner, 'partner' for his partner). */
export const viewerOwner = () => (isPartner() ? 'partner' : 'me');
/** The owner value of the other person's accounts. */
export const otherOwner = () => (isPartner() ? 'me' : 'partner');

function paint() {
  const them = isPartner() ? getViewer().ownerName : partner;
  const own = { choice: 'Me', label: 'Mine', accounts: 'My accounts' };
  const theirs = { choice: them, label: `${them}’s`, accounts: `${them}’s accounts` };
  Object.assign(ENTRIES[viewerOwner()], own);
  Object.assign(ENTRIES[otherOwner()], theirs);
}
paint();

export const OWNERS = isPartner() ? [ENTRIES.partner, ENTRIES.me, ENTRIES.both] : [ENTRIES.me, ENTRIES.partner, ENTRIES.both];

/**
 * The other person's name as the viewer calls them: the partner's name (Settings'
 * `partner_name`, "Partner" until set) on his screen, his name on hers. It is what
 * every "Shared with …" and "With …" says.
 */
export function partnerName() {
  return isPartner() ? getViewer().ownerName : partner;
}

/** Take the name /status carries; anything blank keeps "Partner". */
export function setPartnerName(name) {
  partner = (typeof name === 'string' && name.trim().replace(/\s+/g, ' ')) || PARTNER;
  paint();
}

/** An owner's label whoever is looking, never quiet: "Mine", "Sam’s", "Joint". */
export const labelOf = (owner) => ENTRIES[owner]?.label || '';

/** "My" or "Sam’s", for "… own accounts are left out" (the partner's own, from the owner's side). */
export const partnerOwn = () => (isPartner() ? 'My' : ENTRIES.partner.label);

/** "Sam’s", "Joint", or '' for the viewer's own (and an unknown owner): what marks only what isn't theirs alone. */
export function ownerLabel(owner) {
  const id = owner;
  return id && id !== viewerOwner() ? ENTRIES[id]?.label || '' : '';
}

/** An account's name with its mask and, when not only the owner's, whose: "Ally ••0042 · Sam’s". */
export function accountLine(name, mask, owner) {
  const who = ownerLabel(owner);
  return `${mask ? `${name} ••${mask}` : name}${who ? ` · ${who}` : ''}`;
}

/** The line under a transaction: "Eating out · Amex ••1004 · pending", and whose when not the owner's ("· Sam’s"). */
export function txMeta(tx) {
  // A split purchase (roadmap X6) is in its lines' categories, so the row says Split.
  const what = tx.kind === 'spend' || tx.kind === 'refund'
    ? (tx.split ? 'Split' : tx.category_name || (tx.guess ? 'Not sorted yet' : ''))
    : KIND_WORDS[tx.kind] || '';
  const parts = [];
  if (tx.private) parts.push('Private');
  if (what) parts.push(what);
  if (tx.account_name) parts.push(accountLine(tx.account_name, tx.account_mask, tx.account_owner));
  if (tx.pending) parts.push('pending');
  return parts.join(' · ');
}

/** "every month", "every 2 weeks", "every year". */
export function cadenceWords(cadence) {
  return {
    weekly: 'every week', biweekly: 'every 2 weeks', semimonthly: 'twice a month',
    monthly: 'every month', yearly: 'every year',
  }[cadence] || cadence;
}

/** How much of a bar a value is, 0 to 1, safe against zeros. */
export function share(part, whole) {
  const p = Number(part) || 0;
  const w = Number(whole) || 0;
  return w > 0 ? Math.max(0, Math.min(1, p / w)) : 0;
}

/**
 * A holding's second line: "Bitcoin · 0.0512 BTC · Coinbase",
 * "Apple · 5 shares · Robinhood", "US Dollar · Coinbase". A coin is counted in
 * its own unit, never "shares", to four places past its first digit.
 */
export function holdingLine(h, { account = true } = {}) {
  const parts = [h.name, units(h)];
  if (account && h.account_name && h.account_name !== h.name) parts.push(h.account_name);
  return parts.filter(Boolean).join(' · ');
}

/**
 * How much of a holding: "5 shares", "1 share", "0.0512 BTC"; '' for cash.
 * `quantity` overrides the holding's own (an activity row's).
 */
export function units(h, quantity = h.quantity) {
  const q = Math.abs(Number(quantity));
  if (quantity == null || !Number.isFinite(q) || h.type === 'cash') return '';
  const shown = q.toLocaleString('en-US', q >= 1 ? { maximumFractionDigits: 4 } : { maximumSignificantDigits: 4 });
  return h.type === 'cryptocurrency' ? `${shown} ${h.ticker || ''}`.trim() : `${shown} ${q === 1 ? 'share' : 'shares'}`;
}

/**
 * A price for one share or coin: cents from a dollar up, four significant
 * figures below it, so a coin worth $0.00001234 doesn't read as $0.00.
 */
export function unitPrice(price) {
  const p = Math.abs(Number(price) || 0);
  if (p >= 1 || p === 0) return usd(p);
  return `$${p.toLocaleString('en-US', { maximumSignificantDigits: 4 })}`;
}

/** "+12.3%", "−4.5%": a gain's share of its cost, signed. */
export function signedPct(fraction) {
  const n = Number(fraction) || 0;
  const shown = Math.abs(n * 100).toLocaleString('en-US', { maximumFractionDigits: 1 });
  return `${n < 0 ? '−' : '+'}${shown}%`;
}

/**
 * A gain or loss in words and signs, never color alone (tokens.css, "Money's
 * meanings"): "Up $1,234 (+12.3%)", "Down $56 (−4.5%)". Null when there is
 * no gain to say (no cost known).
 */
export function gainWords(gain, pct, { whole = false } = {}) {
  if (gain == null) return null;
  const g = Number(gain);
  if (Math.abs(g) < (whole ? 0.5 : 0.005)) return 'Even with what you paid';
  const percent = pct != null ? ` (${signedPct(pct)})` : '';
  return `${g > 0 ? 'Up' : 'Down'} ${usd(g, { whole })}${percent}`;
}

/**
 * A move in words and signs, never color alone: "Up $240 (+3.5%)", "Down
 * $12 (−0.4%)", "No change". For a day's change or a sale's gain, where
 * "what you paid" isn't the point.
 */
export function moveWords(change, pct, { whole = true } = {}) {
  if (change == null) return null;
  const c = Number(change);
  if (Math.abs(c) < (whole ? 0.5 : 0.005)) return 'No change';
  const percent = pct != null ? ` (${signedPct(pct)})` : '';
  return `${c > 0 ? 'Up' : 'Down'} ${usd(c, { whole })}${percent}`;
}

/** "12.5%": a share of a whole. */
export function sharePct(fraction) {
  return `${((Number(fraction) || 0) * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })}%`;
}

/** "Cost not shared by Robinhood": a missing cost said plainly, never $0. */
export function costMissing(institution) {
  return `Cost not shared by ${institution || 'the brokerage'}`;
}

/**
 * A folded card's line, by name: "Netflix", "Netflix and Hulu",
 * "Netflix, Hulu and 3 more". The first `shown` names, then how many more.
 */
export function namesWords(names, shown = 2) {
  const list = names.filter(Boolean);
  if (list.length <= shown) {
    return list.length > 1 ? `${list.slice(0, -1).join(', ')} and ${list.at(-1)}` : (list[0] || '');
  }
  return `${list.slice(0, shown).join(', ')} and ${list.length - shown} more`;
}

/** A file to keep: the CSV as a download, as Recipe Box's export does. */
export function saveCsv(filename, text) {
  // A byte-order mark, so Excel reads "Bills › Phone" and "••1004" as written.
  const blob = new Blob(['\ufeff', text], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  // Later: Safari on the phone reads the file after the click returns.
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
