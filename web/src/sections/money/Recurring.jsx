import { Fragment, useCallback, useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import { accountLine, cadenceWords, dayHeading, namesWords, serverToday, usd } from './lib.js';
import CategoryOptions from './CategoryOptions.jsx';
import { categoryLabel } from './categories.js';
import Yearly from './Yearly.jsx';
import SubscriptionCheck from './SubscriptionCheck.jsx';
import Pending, { usePending } from '../../shared/Pending.jsx';
import Problem from './Problem.jsx';
import { useBusy } from '../../shared/useBusy.js';
import Fold from '../../shared/Fold.jsx';
import ArrangeButton from '../../shared/ArrangeButton.jsx';
import { useArrangement } from '../../shared/arrange.js';
import StreamSheet from './StreamSheet.jsx';
import RowMenu, { PRESS_CLASS, useRowMenu } from '../../shared/RowMenu.jsx';
import BillsCalendar from './BillsCalendar.jsx';

/**
 * Recurring: what you pay for, found by the server's detector
 * (apps/money/recurring.py) rather than typed in.
 *
 * A new one (two charges on a rhythm) asks "A subscription?" until you answer.
 * A price change says what it was. One you cancelled stays watched, and
 * charging again raises a Needs-you item. Anything can be marked "Not a
 * subscription" (shopping somewhere often isn't one), with Undo, and the ones
 * you marked are listed so they can be put back (2026-11-06). Charges from a shop with a private
 * purchase never appear here: the server leaves them out.
 *
 * A shop can have several (Nov 6): Amazon Prime and Amazon Music are two
 * rows, each named with its amount and rhythm ("Amazon · $14.99 monthly")
 * wherever two share a name.
 *
 * Repeating Zelle payments (2026-11-06: "Zelle we can just use the
 * bank account with a notice for recurring transactions (rent)"): a payment
 * to the same person by Zelle, Venmo or Cash App on a rhythm is filed as a
 * transfer, so rent paid that way was missing from Bills. Above Next up, one
 * row per payee offers "Count it as a bill" in a category (Bills › Rent when
 * it is rent-sized) or "Not a bill", each with Undo
 * (apps/money/recurring.py, count_as_bill).
 *
 * A payment in parts (2026-11-06: a share of the rent goes to a person as
 * two Venmo payments, because of a transfer limit): a bill you
 * marked from one part counted half the rent. "Paid in parts" offers it as
 * the whole ("Count as one $2,400 payment"), with Undo; one counted whole
 * says "in 2 payments" under Next up (recurring.py, count_together).
 *
 * What's past is out of the way (2026-11-06: remove "Ended or
 * cancelled" and "Marked not recurring" from the main view "while still
 * storing the data and letting me optionally add back"). The cards below the
 * questions are arrangeable like Overview's; those two start hidden, and
 * "Arrange · 2 hidden" at the foot brings either back. Shown, each folds to
 * its title and count like every card in the app (Fold.jsx). Hiding is only
 * what this device draws: every answer and stream stays on the server, and a
 * cancelled one charging again still raises Needs you.
 *
 * Every list folds to its title, its count and one line (2026-11-07:
 * "This is a huge section to scroll through. Why can't I collapse it?"), and
 * stays as you left it on this device (Fold.jsx). The questions start open.
 *
 * A row's menu (roadmap X2): hold a row in Next up, right-click it or press
 * the context-menu key on its name for Change it, I cancelled it and Not
 * recurring (shared/RowMenu.jsx). The last two are the row's own buttons;
 * Change it opens its sheet with the form open.
 */

/** "Zelle", "Zelle and Venmo", or "app" when the bank's words don't say. */
function appsWords(list) {
  const names = [...new Set(list.map((p) => p.app || 'app'))];
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : names[0];
}

/** "$2,000" for whole dollars, "$120.50" otherwise. */
const amountWords = (p) => `${p.variable ? 'about ' : ''}${usd(p.amount, { whole: Number.isInteger(p.amount) })}`;

/** "Jordan Lee · $1,500 every month by Zelle"; "Venmo · $2,400 every
    month" when the bank names only the app. */
export const p2pLine = (p) => `${p.payee} · ${amountWords(p)} ${cadenceWords(p.cadence)}${
  p.payee === p.app ? '' : ` by ${p.app || 'app'}`}`;

/** "$1,500 + $900 go out together every month". */
export const partsLine = (o) => `${o.parts.map((a) => usd(a, { whole: Number.isInteger(a) })).join(' + ')} go out together ${
  cadenceWords(o.cadence)}`;

/* A row's amount sits near its name on a wide screen: across a 1000px card
   the two were a long eye-trip apart. The text measure, so a phone (narrower
   already) is untouched. Inline, as a token, to keep this tab's change to
   this file. */
const ROWS = { maxWidth: 'var(--measure)' };

/* The cards below the questions, in their usual order. The questions (New,
   maybe; Paid in parts; Repeating payments) stay on top and can't be hidden:
   each is something to answer. */
const CARDS = [
  { id: 'steady', name: 'Next up' },
  { id: 'calendar', name: 'Calendar' },
  { id: 'income', name: 'Coming in' },
  { id: 'check', name: 'Subscription check' },
  { id: 'yearly', name: 'Once a year' },
  { id: 'notones', name: 'Marked not recurring', startHidden: true },
  { id: 'gone', name: 'Ended or cancelled', startHidden: true },
];

const OFTEN = {
  weekly: 'weekly', biweekly: 'every 2 weeks', semimonthly: 'twice a month', monthly: 'monthly', yearly: 'yearly',
};

export default function Recurring() {
  const layout = useArrangement('money:recurring', CARDS);
  const [data, setData] = useState(null);
  // A wait shows after 200ms and stays 400ms once shown (Pending.jsx).
  const waiting = usePending(!data);
  const [error, setError] = useState('');
  const [said, setSaid] = useState(null);
  // The Undo waiting on the server (useBusy.js): "Undoing…", and one at a time.
  const { busy, run, props: busyProps } = useBusy();
  // A row's name opens its sheet: every charge, its prices (roadmap N14).
  const [openStream, setOpenStream] = useState(null);
  // Opened from a row's menu at "Change it": the sheet's form starts open.
  const [changing, setChanging] = useState(false);
  const menu = useRowMenu();

  const load = useCallback(async () => {
    try {
      setData(await money.get('/recurring'));
      setError('');
    } catch (err) {
      setError(err.message || 'Could not read Recurring.');
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  // Two streams from one shop are told apart by amount and rhythm.
  const names = {};
  for (const s of data?.items || []) names[s.name] = (names[s.name] || 0) + 1;
  const label = (s) => (names[s.name] > 1
    ? `${s.name} · ${s.variable ? 'about ' : ''}${usd(s.variable ? s.average : s.last_amount)} ${OFTEN[s.cadence] || s.cadence}`
    : s.name);

  // Each answer can be undone: it puts back the one it replaced.
  const answer = async (stream, value, words, name = label(stream)) => {
    setError('');
    try {
      await money.patch(`/recurring/${stream.id}`, { answer: value });
      const before = stream.answer || '';
      setSaid({ text: `${name}: ${words}`, back: () => money.patch(`/recurring/${stream.id}`, { answer: before }) });
      await load();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    }
  };
  // A repeating Zelle payment counted as a bill: Undo sends back what the
  // server said it changed (the stream, its payments, the payee's rule).
  const [billAs, setBillAs] = useState({});
  const countAsBill = async (p) => {
    const category = billAs[p.id] || p.suggested;
    setError('');
    try {
      const out = await money.post(`/recurring/${p.id}/bill`, { category });
      setSaid({
        text: `${p.payee}: counted as a bill (${categoryLabel(category, data.bill_categories)})`,
        back: () => money.post(`/recurring/${p.id}/bill/undo`, out.undo),
      });
      await load();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    }
  };
  // A bill paid in parts counted as the whole: Undo sends back the stream
  // as the server said it was.
  const countTogether = async (o) => {
    setError('');
    try {
      const out = await money.post(`/recurring/${o.id}/together`, {});
      setSaid({
        text: `${o.name}: counted as one ${usd(o.total, { whole: Number.isInteger(o.total) })} payment`,
        back: () => money.post(`/recurring/${o.id}/together/undo`, out.undo),
      });
      await load();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    }
  };
  // The Undo goes only once it has worked: cleared first, a failed one left the change standing
  // with no way to try again (review Nov 20, M5).
  const undo = () => run('undo', async () => {
    const back = said?.back;
    if (!back) return;
    setError('');
    try {
      await back();
      setSaid(null);
      await load();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    }
  });

  // Only a first read that failed takes the tab: a failed action (or Undo) says so in place,
  // under its status line, and the cards stay (review Nov 20, M5).
  if (error && !data) return <Problem error={error} onRetry={load} />;
  if (!data || waiting) return waiting ? <Pending label="Reading what recurs" /> : null;

  const today = serverToday();
  const live = data.items.filter((s) => s.status !== 'ended' && !['not_one', 'cancelled'].includes(s.answer));
  const asking = live.filter((s) => s.status === 'early' && !s.answer);
  const steady = live.filter((s) => !(s.status === 'early' && !s.answer));
  const gone = data.items.filter((s) => (s.status === 'ended' && s.answer !== 'not_one') || s.answer === 'cancelled');
  const notOnes = data.items.filter((s) => s.answer === 'not_one');
  const p2p = (data.p2p || []).filter((p) => !p.answer);
  const p2pNotBills = (data.p2p || []).filter((p) => p.answer === 'not_one');
  // Each card's line while folded: what's next, or who it's about.
  const soonest = steady.filter((s) => s.next_date && s.next_date >= today)
    .sort((a, b) => a.next_date.localeCompare(b.next_date))[0];
  const nextWords = soonest ? `Next: ${label(soonest)}, ${dayHeading(soonest.next_date, today)}` : '';

  const cards = {
    steady: (
      <Fold id="money:recurring-steady" title="Next up" count={steady.length || null} summary={nextWords}
        className="money-card" titleClassName="money-h2" headingId="money-steady" region>
        {steady.length === 0 && <p className="money-dim">Nothing recurring found yet. It takes two or three charges, or open a purchase in Activity and choose This repeats.</p>}
        <ul className="money-rows" style={ROWS}>
          {steady.map((s) => {
            // Held anywhere on the row; the keyboard's key on its name.
            const { onKeyDown, ...hold } = menu.bind(s);
            return (
            <li className={`money-row money-row-wrap ${PRESS_CLASS}`} key={s.id} {...hold}>
              <span className="money-row-main">
                <span className="money-row-name">
                  <button type="button" className="money-name-open" onClick={() => setOpenStream(s)} onKeyDown={onKeyDown}>
                    {label(s)}
                  </button>
                </span>
                <span className="money-row-sub">
                  {s.next_date && s.next_date < today ? `expected ${dayHeading(s.next_date, today)}, not seen yet`
                    : s.next_date ? dayHeading(s.next_date, today) : ''} · {cadenceWords(s.cadence)}
                  {s.variable ? ' · varies' : ''}
                  {s.together && s.parts > 1 ? ` · in ${s.parts} payments` : ''}
                </span>
                {s.previous_amount != null && (
                  <span className="money-change">was {usd(s.previous_amount)}, now {usd(s.last_amount)}</span>
                )}
                <span className="money-actions">
                  {s.kind === 'subscription' && (
                    <button type="button" className="btn money-quiet" onClick={() => answer(s, 'cancelled', 'watching for another charge')}>
                      I cancelled it
                    </button>
                  )}
                  <button type="button" className="btn money-quiet"
                    onClick={() => answer(s, 'not_one', s.kind === 'subscription' ? 'not a subscription' : 'not recurring')}>
                    {s.kind === 'subscription' ? 'Not a subscription' : 'Not recurring'}
                  </button>
                </span>
              </span>
              <span className="money-row-amount">{s.variable ? 'about ' : ''}{usd(s.variable ? s.average : s.last_amount)}</span>
            </li>
            );
          })}
        </ul>
      </Fold>
    ),
    // Paychecks and what else comes in on a rhythm (roadmap N17): they set
    // payday and feed the forecast, and were listed nowhere.
    income: (data.income || []).length > 0 && (
      <Fold id="money:recurring-income" title="Coming in" count={data.income.length}
        summary={`Next: ${data.income[0].name}${data.income[0].next_date ? `, ${dayHeading(data.income[0].next_date, today)}` : ''}`}
        className="money-card" titleClassName="money-h2" headingId="money-income" region>
        <p className="money-dim">
          About {usd(data.income.reduce((sum, i) => sum + i.monthly, 0), { whole: true })} a month
        </p>
        <ul className="money-rows" style={ROWS}>
          {data.income.map((i) => (
            <li className="money-row" key={i.id}>
              <span className="money-row-main">
                <span className="money-row-name">{i.name}</span>
                <span className="money-row-sub">
                  {i.next_date ? `next ${dayHeading(i.next_date, today)}` : ''} · {cadenceWords(i.cadence)}
                  {i.account_name ? ` · ${accountLine(i.account_name, i.account_mask, i.account_owner)}` : ''}
                  {i.variable ? ' · varies' : ''}
                </span>
              </span>
              <span className="money-row-amount money-in">+{i.variable ? 'about ' : ''}{usd(i.amount)}</span>
            </li>
          ))}
        </ul>
      </Fold>
    ),
    calendar: <BillsCalendar today={today} />,
    check: <SubscriptionCheck />,
    yearly: <Yearly />,
    notones: notOnes.length + p2pNotBills.length > 0 && (
      <Fold id="money:recurring-not-ones" title="Marked not recurring" count={notOnes.length + p2pNotBills.length}
        className="money-card" titleClassName="money-h2" headingId="money-not-ones" region defaultOpen={false}>
        <ul className="money-rows">
          {p2pNotBills.map((p) => (
            <li className="money-row" key={`p2p-${p.id}`}>
              <span className="money-row-main">
                <span className="money-row-name">{p2pLine(p)}</span>
                <span className="money-row-sub">You said it isn’t a bill</span>
              </span>
              <button type="button" className="btn money-quiet" onClick={() => answer(p, '', 'asked about again', p.payee)}>
                Put back
              </button>
            </li>
          ))}
          {notOnes.map((s) => (
            <li className="money-row" key={s.id}>
              <span className="money-row-main">
                <span className="money-row-name"><button type="button" className="money-name-open" onClick={() => setOpenStream(s)}>{label(s)}</button></span>
                <span className="money-row-sub">You said it doesn’t recur · {cadenceWords(s.cadence)}</span>
              </span>
              <button type="button" className="btn money-quiet" onClick={() => answer(s, '', 'counted again')}>Put back</button>
            </li>
          ))}
        </ul>
      </Fold>
    ),
    gone: gone.length > 0 && (
      <Fold id="money:recurring-gone" title="Ended or cancelled" count={gone.length}
        className="money-card" titleClassName="money-h2" headingId="money-gone" region defaultOpen={false}>
        <ul className="money-rows" style={ROWS}>
          {gone.map((s) => (
            <li className="money-row" key={s.id}>
              <span className="money-row-main">
                <span className="money-row-name"><button type="button" className="money-name-open" onClick={() => setOpenStream(s)}>{label(s)}</button></span>
                <span className="money-row-sub">
                  {s.answer === 'cancelled' ? 'You cancelled it; still watched' : `No charge since ${dayHeading(s.last_date, today)}`}
                </span>
              </span>
              <span className="money-row-amount">{usd(s.last_amount)}</span>
            </li>
          ))}
        </ul>
      </Fold>
    ),
  };

  return (
    <div className="money-stack">
      {/* Both totals lead. The headline was subscriptions alone ($31) while
          the bills ($2,488), most of what recurs, were the small print
          (section audit, 2026-11-06). */}
      <section className="money-card">
        <p className="money-big-2">
          {data.bills_monthly ? `Bills ${usd(data.bills_monthly, { whole: true })} · ` : ''}
          Subscriptions {usd(data.subscriptions_monthly, { whole: true })} a month
        </p>
        <p className="money-dim">
          {data.subscriptions_count} {data.subscriptions_count === 1 ? 'subscription' : 'subscriptions'}
          {/* The sum of the two as shown, so the line adds up on screen. */}
          {data.bills_monthly ? `; about ${usd(Math.round(data.bills_monthly) + Math.round(data.subscriptions_monthly), { whole: true })} a month in all` : ''}
        </p>
      </section>
      {said && (
        <p className="money-said" role="status">
          {said.text}
          <button type="button" className="btn money-quiet" {...busyProps('undo')} onClick={undo}>
            {busy === 'undo' ? 'Undoing…' : 'Undo'}
          </button>
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}

      {asking.length > 0 && (
        <Fold id="money:recurring-asking" title="New, maybe" count={asking.length}
          summary={`${namesWords(asking.map((s) => s.name))}: a subscription?`}
          className="money-card" titleClassName="money-h2" headingId="money-asking" region>
          <ul className="money-rows">
            {asking.map((s) => (
              <li className="money-row money-row-wrap" key={s.id}>
                <span className="money-row-main">
                  <span className="money-row-name">{s.name}, {usd(s.last_amount)} {cadenceWords(s.cadence)}?</span>
                  <span className="money-row-sub">Seen {s.count} times · {s.account_name}</span>
                </span>
                <span className="money-actions">
                  <button type="button" className="btn" onClick={() => answer(s, 'yes', 'kept as a subscription')}>Yes</button>
                  <button type="button" className="btn" onClick={() => answer(s, 'not_one', 'not a subscription')}>No</button>
                </span>
              </li>
            ))}
          </ul>
        </Fold>
      )}

      {(data.in_parts || []).length > 0 && (
        <Fold id="money:recurring-parts" title="Paid in parts" count={data.in_parts.length}
          summary={`${namesWords(data.in_parts.map((o) => o.name))}: one payment or several?`}
          className="money-card" titleClassName="money-h2" headingId="money-parts" region>
          <p className="money-dim">
            Each of these goes out in more than one payment, and Money counts only one of them.
          </p>
          <ul className="money-rows" style={ROWS}>
            {data.in_parts.map((o) => (
              <li className="money-row money-row-wrap" key={o.id}>
                <span className="money-row-main">
                  <span className="money-row-name">{o.name}</span>
                  <span className="money-row-sub">{partsLine(o)}</span>
                  <span className="money-actions">
                    <button type="button" className="btn btn-primary" onClick={() => countTogether(o)}>
                      Count as one {usd(o.total, { whole: Number.isInteger(o.total) })} payment
                    </button>
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </Fold>
      )}

      {p2p.length > 0 && (
        <Fold id="money:recurring-p2p" count={p2p.length}
          title={p2p.every((p) => !p.app) ? 'Repeating payments by app' : `Repeating ${appsWords(p2p)} payments`}
          summary={`${namesWords(p2p.map((p) => p.payee))}: a bill or not?`}
          className="money-card" titleClassName="money-h2" headingId="money-p2p" region>
          <p className="money-dim">
            Money files these as transfers, so they’re left out of Bills and Spending. Rent paid this way is a bill.
          </p>
          <ul className="money-rows" style={ROWS}>
            {p2p.map((p) => (
              <li className="money-row money-row-wrap" key={p.id}>
                <span className="money-row-main">
                  <span className="money-row-name">{p2pLine(p)}</span>
                  <span className="money-row-sub">
                    {accountLine(p.account_name, p.account_mask, p.account_owner)} · seen {p.count} times
                    {p.next_date ? ` · next ${dayHeading(p.next_date, today)}` : ''}
                  </span>
                  <span className="money-actions">
                    <label className="money-sr" htmlFor={`money-p2p-${p.id}`}>Category for {p.payee}</label>
                    <select id={`money-p2p-${p.id}`} className="money-select money-select-small" value={billAs[p.id] || p.suggested}
                      onChange={(e) => setBillAs({ ...billAs, [p.id]: e.target.value })}>
                      <CategoryOptions categories={data.bill_categories} kinds={['bills']} keep={p.suggested} />
                    </select>
                    <button type="button" className="btn btn-primary" onClick={() => countAsBill(p)}>Count it as a bill</button>
                    <button type="button" className="btn" onClick={() => answer(p, 'not_one', 'not a bill', p.payee)}>
                      Not a bill
                    </button>
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </Fold>
      )}

      {layout.shown.map(({ id }) => <Fragment key={id}>{cards[id]}</Fragment>)}
      <ArrangeButton arrangement={layout} title="Arrange Recurring" label="Recurring's cards" />
      <StreamSheet stream={openStream} startEditing={changing}
        onClose={() => { setOpenStream(null); setChanging(false); }} onAnswer={answer} onChanged={load} />
      <RowMenu menu={menu} label={menu.subject ? `${label(menu.subject)}: actions` : ''} items={menu.subject ? [
        { label: 'Change it…', onAct: () => { setChanging(true); setOpenStream(menu.subject); } },
        menu.subject.kind === 'subscription'
          && { label: 'I cancelled it', onAct: () => answer(menu.subject, 'cancelled', 'watching for another charge') },
        {
          label: menu.subject.kind === 'subscription' ? 'Not a subscription' : 'Not recurring',
          onAct: () => answer(menu.subject, 'not_one', menu.subject.kind === 'subscription' ? 'not a subscription' : 'not recurring'),
        },
      ].filter(Boolean) : []} />
    </div>
  );
}
