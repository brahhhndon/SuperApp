/**
 * The payoff planner's arithmetic (roadmap X11): every debt paid down month
 * by month, the avalanche way (highest rate first) or the snowball way
 * (smallest balance first), with an extra amount a month on top.
 *
 * The plan most planners use (Monarch's Pay Down Goals, Undebt.it): the
 * total paid each month stays the same, every debt's minimum plus the extra.
 * Each month every balance takes a month's interest (APR ÷ 12), every debt
 * gets its minimum, and what is left goes to the first debt in the order
 * still owing. When a debt is paid off, its minimum rolls into the next, so
 * the payment never shrinks. The order is set once, from today's rates or
 * balances.
 *
 * Pure: the same debts and choices give the same plan, so the sheet answers
 * as you type. Assumes today's rates hold and nothing new is borrowed; a
 * plan, not a promise.
 */

// Fifty years: a plan whose payments don't outrun the interest stops here,
// said as never rather than drawn forever.
export const MAX_MONTHS = 600;

// A card's minimum when the bank shares none: 1% of the balance plus the
// month's interest, at least $25 (the formula most issuers print), or the
// whole balance when that is less.
export function estimatedMinimum(balance, rate) {
  const interest = (balance * (rate || 0)) / 1200;
  return Math.min(balance + interest, Math.max(25, balance * 0.01 + interest));
}

const cents = (n) => Math.round(n * 100) / 100;

/** "2026-12" for the month `n` months after `start` ("2026-11"). */
export function monthAfter(start, n) {
  const [y, m] = start.split('-').map(Number);
  const d = new Date(y, m - 1 + n, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** The order debts are paid in. Ties go to the other rule, then the name. */
export function payoffOrder(debts, method) {
  const rate = (d) => d.rate ?? 0;
  const byName = (a, b) => String(a.name).localeCompare(String(b.name));
  return [...debts].sort((a, b) => (method === 'snowball'
    ? a.balance - b.balance || rate(b) - rate(a) || byName(a, b)
    : rate(b) - rate(a) || a.balance - b.balance || byName(a, b)));
}

/**
 * debts: [{ id, name, balance, rate (APR %, or null when unknown), minimum (or null) }]
 * options: { method: 'avalanche' | 'snowball', extra (a month), start ('YYYY-MM', the month before the first payment) }
 *
 * Returns { method, extra, budget, done, months, debtFree, interest, paid,
 * order: [{ id, name, months, month }], schedule: [{ month, interest, paid, left, payments: {id: $} }],
 * estimated: [ids whose minimum was estimated], unrated: [ids planned at 0%] }.
 */
export function plan(debts, { method = 'avalanche', extra = 0, start } = {}) {
  const live = debts.filter((d) => Number(d.balance) > 0.005).map((d) => {
    const balance = Number(d.balance);
    const rate = d.rate == null || Number.isNaN(Number(d.rate)) ? null : Math.max(0, Number(d.rate));
    const given = d.minimum != null && Number(d.minimum) > 0 ? Number(d.minimum) : null;
    return { ...d, balance, rate, minimum: given ?? estimatedMinimum(balance, rate), estimated: given == null };
  });
  const more = Math.max(0, Number(extra) || 0);
  const budget = cents(live.reduce((s, d) => s + d.minimum, 0) + more);
  const order = payoffOrder(live, method);
  const balances = Object.fromEntries(live.map((d) => [d.id, d.balance]));
  const finished = {};
  const schedule = [];
  let interest = 0;
  let paid = 0;
  let month = 0;
  const owing = () => live.some((d) => balances[d.id] > 0.005);
  while (owing() && month < MAX_MONTHS) {
    month += 1;
    let monthInterest = 0;
    let left = budget;
    const payments = {};
    for (const d of live) {
      if (balances[d.id] <= 0.005) continue;
      const charge = (balances[d.id] * (d.rate || 0)) / 1200;
      balances[d.id] += charge;
      monthInterest += charge;
    }
    const pay = (d, most) => {
      const amount = Math.min(most, balances[d.id], left);
      if (amount <= 0) return;
      balances[d.id] -= amount;
      left -= amount;
      payments[d.id] = (payments[d.id] || 0) + amount;
    };
    for (const d of live) if (balances[d.id] > 0.005) pay(d, d.minimum);
    for (const d of order) if (balances[d.id] > 0.005 && left > 0.005) pay(d, left);
    for (const d of live) {
      if (balances[d.id] <= 0.005 && finished[d.id] == null && payments[d.id] != null) {
        balances[d.id] = 0;
        finished[d.id] = month;
      }
    }
    const spent = Object.values(payments).reduce((s, v) => s + v, 0);
    interest += monthInterest;
    paid += spent;
    schedule.push({
      month: start ? monthAfter(start, month) : String(month),
      interest: cents(monthInterest),
      paid: cents(spent),
      left: cents(live.reduce((s, d) => s + Math.max(0, balances[d.id]), 0)),
      payments: Object.fromEntries(Object.entries(payments).map(([id, v]) => [id, cents(v)])),
    });
  }
  const done = !owing();
  return {
    method,
    extra: more,
    budget,
    done,
    months: done ? month : null,
    debtFree: done && start ? monthAfter(start, month) : null,
    interest: cents(interest),
    paid: cents(paid),
    order: order.map((d) => ({
      id: d.id,
      name: d.name,
      months: finished[d.id] ?? null,
      month: finished[d.id] != null && start ? monthAfter(start, finished[d.id]) : null,
    })),
    schedule,
    estimated: live.filter((d) => d.estimated).map((d) => d.id),
    unrated: live.filter((d) => d.rate == null).map((d) => d.id),
  };
}
