import { useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router';
import { money } from '../../shared/api.js';
import Icon from '../../shared/Icon.jsx';
import { isPartner } from '../../shared/viewer.js';
import { EMPTY, toSearch } from './activityFilters.js';
import RulePreview from './RulePreview.jsx';
import { partnerName, shortDate, usd } from './lib.js';

/**
 * Ask Money (apps/money/agent.py; the owner's pick on 2026-11-05; v2, roadmap X14).
 *
 * A question goes to Claude, which reads Money only through read-only tools
 * on the server (never a private purchase, never the partner's own accounts, a joint
 * account only with Settings' "Let Claude see joint accounts" on, accounts by
 * role only) and answers in a fixed shape: a sentence, a few figures, a short
 * list. The answer is shown as Claude's (dim, labeled) and kept nowhere: not
 * saved, not in this device's copies.
 *
 * v2: a follow-up carries the earlier turns (the server holds them with the
 * job, `thread`, for 15 minutes; "New question" starts over). Asked from a
 * screen, `context` ({ category, month, shop_key }) says which. A proposal
 * Claude makes is a preview: it opens the same preview every screen uses
 * (/rules/preview, /transactions/batch/preview) and changes nothing until
 * its button is pressed, with Undo after. "What was sent" lists every tool
 * that ran and the data it gave Claude. A chart is drawn here from a tool's
 * own numbers, never from Claude's.
 *
 * Answering takes several calls, so the server returns a job and this asks
 * after it every 1.5 s, naming each step as it runs.
 *
 * v3 (2026-12-07): balances, Safe and Left to spend, debts, investments and goals, with terms
 * explained in passing; and a figure or row that is a sum of purchases links to them ("See the
 * purchases": Activity with the filters the server checked, agent.activity_link). `onLeave` closes
 * the sheet it was asked from first, as every other link out of a sheet does.
 */

export const EXAMPLES = [
  'What did I spend eating out last month?',
  'Which subscriptions went up this year?',
  'What’s left before payday?',
  'What has my card’s interest cost me this year?',
];
const POLL_MS = 1500;
const GIVE_UP_MS = 120000;
const purchases = (n) => (n === 1 ? '1 purchase' : `${n.toLocaleString('en-US')} purchases`);

/** Activity's list of the purchases behind a figure or row, when the server could stand behind one. */
function PurchasesLink({ activity, label, onLeave }) {
  if (!activity) return null;
  return (
    <>
      <Link className="money-answer-link" to={{ search: toSearch({ ...EMPTY, ...activity }), hash: '#activity' }}
        onClick={onLeave} aria-label={`See the purchases behind ${label}`}>
        See the purchases
      </Link>
      {activity.differs && <span className="money-dim money-small"> That list adds up to a different total.</span>}
    </>
  );
}

export function AnswerView({ answer, onLeave }) {
  return (
    <div className="money-ai-block">
      <p className="money-ai-label">AI · Claude, from your Money data</p>
      <p className="money-answer-summary">{answer.summary}</p>
      {answer.figures?.length > 0 && (
        <dl className="money-answer-figures">
          {answer.figures.map((f, i) => (
            <div key={`${f.label}-${i}`}>
              <dt>{f.label}</dt>
              <dd>{usd(f.amount)}</dd>
              <dd><PurchasesLink activity={f.activity} label={f.label} onLeave={onLeave} /></dd>
            </div>
          ))}
        </dl>
      )}
      {answer.rows?.length > 0 && (
        <ul className="money-rows">
          {answer.rows.map((r, i) => (
            <li className="money-row" key={`${r.label}-${i}`}>
              <span className="money-row-main">
                <span className="money-row-name">{r.label}</span>
                {r.detail && <span className="money-row-sub">{r.detail}</span>}
                <PurchasesLink activity={r.activity} label={r.label} onLeave={onLeave} />
              </span>
              {r.amount != null && <span className="money-row-amount">{usd(r.amount)}</span>}
            </li>
          ))}
        </ul>
      )}
      {answer.worked_out?.length > 0 && (
        <p className="money-dim">Worked out by Claude, not read from Money: {answer.worked_out.join(', ')}.</p>
      )}
      {answer.caveat && <p className="money-dim">{answer.caveat}</p>}
    </div>
  );
}

/**
 * A small bar chart from a tool's series (agent.chart_from): one row a label,
 * a bar a series on one scale, each with its amount in words beside it, so
 * the numbers read without the bars and without color. Two series get a key.
 */
export function AnswerChart({ chart }) {
  const id = useId();
  const series = chart?.series || [];
  const labels = chart?.labels || [];
  if (!series.length || !labels.length) return null;
  const top = Math.max(1, ...series.flatMap((s) => s.values.map((v) => Math.abs(v || 0))));
  const tone = (i) => (series.length > 1 && i === 0 ? 'is-in' : 'is-out');
  return (
    <figure className="money-ask-chart" aria-labelledby={id}>
      <figcaption id={id} className="money-small">{chart.title}</figcaption>
      {series.length > 1 && (
        <p className="money-ask-key money-small">
          {series.map((s, i) => (
            <span key={s.name}><span className={`money-flow-swatch ${tone(i)}`} aria-hidden="true" />{s.name}</span>
          ))}
        </p>
      )}
      <ul className="money-ask-bars">
        {labels.map((label, row) => (
          <li key={label}>
            <span className="money-ask-bar-label">
              {label}{chart.partial_last && row === labels.length - 1 ? ' (so far)' : ''}
            </span>
            {series.map((s, i) => (
              <span className="money-ask-bar-line" key={s.name}>
                <span className={`money-ask-bar ${tone(i)}`} style={{ width: `${(Math.abs(s.values[row] || 0) / top) * 100}%` }}
                  aria-hidden="true" />
                <span className="money-ask-bar-value">
                  {series.length > 1 && <span className="money-sr">{s.name}: </span>}{usd(s.values[row], { whole: true })}
                </span>
              </span>
            ))}
          </li>
        ))}
      </ul>
    </figure>
  );
}

/** Every tool that ran and the data it returned, as Claude read it. */
export function WhatWasSent({ sent }) {
  if (!sent?.length) return null;
  const tools = sent.filter((s) => s.kind === 'tool');
  return (
    <details className="money-ask-sent">
      <summary>What was sent to Claude{tools.length ? ` · ${tools.length} ${tools.length === 1 ? 'lookup' : 'lookups'}` : ''}</summary>
      <p className="money-dim money-small">
        Money’s instructions and its list of lookups went too. Nothing else from your accounts did.
      </p>
      <ol className="money-ask-sent-list">
        {sent.map((s, i) => (
          <li key={`${s.label}-${i}`}>
            <details>
              <summary>{s.label}</summary>
              <pre className="money-ask-sent-data">{s.data}</pre>
            </details>
          </li>
        ))}
      </ol>
    </details>
  );
}

/**
 * One proposal: a preview through the routes every screen uses, then the
 * change on a press, then Undo. For the partner a rule's preview keeps only the
 * purchases Claude found on her own accounts.
 */
export function Proposal({ proposal }) {
  const [state, setState] = useState({ step: 'offer' });     // offer | preview | done
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const p = proposal;
  const fail = (err, words) => { setError(err?.message || words); setBusy(false); };

  const preview = async () => {
    setBusy(true);
    setError('');
    try {
      if (p.kind === 'rule') {
        const found = await money.post('/rules/preview', { transaction_id: p.transaction_id, category: p.category });
        const mine = new Set(p.ids || []);
        const items = isPartner() ? (found.items || []).filter((t) => mine.has(t.id)) : (found.items || []);
        const trimmed = items.length !== (found.items || []).length;
        setState({ step: 'preview', found: { ...found, items, would_change: trimmed ? items.length : found.would_change } });
      } else {
        const found = await money.post('/transactions/batch/preview', { ids: p.ids, category: p.category });
        setState({ step: 'preview', found });
      }
      setBusy(false);
    } catch (err) {
      fail(err, 'Could not preview that.');
    }
  };

  const saveRule = async (only) => {
    setBusy(true);
    setError('');
    try {
      const keep = only ?? (isPartner() ? state.found.items.map((t) => t.id) : null);
      const r = await money.post('/rules', { transaction_id: p.transaction_id, category: p.category,
        ...(keep ? { only: keep } : {}) });
      setState({ step: 'done', words: `Rule saved${r.changed ? `, ${purchases(r.changed)} moved` : ''}`, undo: r.undo });
      setBusy(false);
    } catch (err) {
      fail(err, 'Could not make the rule.');
    }
  };

  const move = async () => {
    setBusy(true);
    setError('');
    try {
      const r = await money.post('/transactions/batch', { action: 'category', ids: p.ids, category: p.category });
      setState({ step: 'done', words: `${purchases(r.changed)} moved to ${p.category_name}`, undo: r.undo });
      setBusy(false);
    } catch (err) {
      fail(err, 'Could not move them.');
    }
  };

  const undo = async () => {
    setBusy(true);
    setError('');
    try {
      await money.post('/transactions/batch/undo', { undo: state.undo });
      setState({ step: 'offer', words: 'Undone' });
      setBusy(false);
    } catch (err) {
      fail(err, 'Could not undo that.');
    }
  };

  return (
    <li className="money-ask-proposal">
      <p className="money-ask-proposal-title">{p.title}</p>
      <p className="money-dim money-small">
        {p.kind === 'rule'
          ? `Later purchases too. ${p.count ? `${purchases(p.count)} Claude found would move.` : 'None here would move.'}`
          : `${usd(p.total)} in all.${p.by_hand ? ` You sorted ${p.by_hand} of these yourself.` : ''}`}
        {p.reason ? ` ${p.reason}` : ''}
      </p>
      {state.step === 'offer' && (
        <>
          {p.examples?.length > 0 && (
            <ul className="money-rows">
              {p.examples.map((e, i) => (
                <li className="money-row money-row-tight" key={`${e.date}-${i}`}>
                  <span className="money-row-main">
                    <span className="money-row-name">{e.shop}</span>
                    <span className="money-row-sub">{shortDate(e.date)} · now in {e.now_in}</span>
                  </span>
                  <span className="money-row-amount">{usd(e.amount)}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="money-actions">
            <button type="button" className="btn" disabled={busy} onClick={preview}>
              {busy ? 'Opening…' : 'Preview'}
            </button>
            {state.words && <span className="money-said" role="status">{state.words}</span>}
          </div>
        </>
      )}
      {state.step === 'preview' && p.kind === 'rule' && (
        <RulePreview preview={state.found} to={p.category_name} busy={busy} onSave={saveRule}
          onCancel={() => setState({ step: 'offer' })} />
      )}
      {state.step === 'preview' && p.kind === 'category' && (
        <div className="money-rule-preview" role="group" aria-label={p.title}>
          <p>{purchases(state.found.count ?? p.ids.length)} would move to {p.category_name}. Nothing moves until you say.</p>
          <div className="money-actions">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={move}>
              {busy ? 'Moving…' : `Move ${purchases(state.found.count ?? p.ids.length)}`}
            </button>
            <button type="button" className="btn" disabled={busy} onClick={() => setState({ step: 'offer' })}>Cancel</button>
          </div>
        </div>
      )}
      {state.step === 'done' && (
        <p className="money-said" role="status">
          {state.words}
          {state.undo && (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={undo}>
              {busy ? 'Undoing…' : 'Undo'}
            </button>
          )}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
    </li>
  );
}

function Turn({ turn, onLeave }) {
  const job = turn.job;
  return (
    <li className="money-ask-turn">
      <p className="money-ask-question">{turn.question}</p>
      {job?.status === 'failed' && <p className="money-error" role="alert">Claude couldn’t answer: {job.error}</p>}
      {job?.status === 'done' && job.answer && (
        <>
          {job.fresh && <p className="money-dim money-small">The earlier answers had expired, so this one started over.</p>}
          <AnswerView answer={job.answer} onLeave={onLeave} />
          {(job.charts || []).map((c, i) => <AnswerChart key={`${c.title}-${i}`} chart={c} />)}
          {job.proposals?.length > 0 && (
            <ul className="money-ask-proposals" aria-label="Claude’s proposals">
              {job.proposals.map((p) => <Proposal key={p.id} proposal={p} />)}
            </ul>
          )}
          <WhatWasSent sent={job.sent} />
        </>
      )}
    </li>
  );
}

/**
 * `context`: the screen it is asked from ({ category, month, shop_key }), sent with every
 * question; `about` names it in the placeholder ("Coffee in October").
 */
export default function AskMoney({ context = null, about = '', onLeave }) {
  const [question, setQuestion] = useState('');
  const [turns, setTurns] = useState([]);              // [{ question, job }]
  const [error, setError] = useState('');
  const timer = useRef(null);
  const live = useRef(true);
  const headingId = useId();
  const inputId = useId();

  useEffect(() => {
    live.current = true;
    return () => { live.current = false; clearTimeout(timer.current); };
  }, []);

  const setLast = (job) => setTurns((was) => (was.length ? [...was.slice(0, -1), { ...was.at(-1), job }] : was));

  const follow = (id, started) => {
    timer.current = setTimeout(async () => {
      if (!live.current) return;
      try {
        const next = await money.get(`/ask/${encodeURIComponent(id)}`, { keep: false });
        if (!live.current) return;
        setLast(next);
        if (next.status === 'working') {
          if (Date.now() - started > GIVE_UP_MS) setError('That took too long. Try asking again.');
          else follow(id, started);
        }
      } catch (err) {
        if (live.current) setError(err?.message || 'Lost track of the answer. Ask again.');
      }
    }, POLL_MS);
  };

  const ask = async (words) => {
    const q = (words ?? question).trim();
    if (!q) return;
    clearTimeout(timer.current);
    // The answer this follows up: the last one that finished.
    const thread = [...turns].reverse().find((t) => t.job?.status === 'done')?.job?.id;
    setQuestion('');
    setError('');
    setTurns((was) => [...was, { question: q, job: { status: 'working', steps: [] } }]);
    try {
      const body = { question: q, ...(thread ? { thread } : {}), ...(context ? { context } : {}) };
      const started = await money.post('/ask', body, { keep: false });
      if (!live.current) return;
      setLast(started);
      follow(started.id, Date.now());
    } catch (err) {
      setTurns((was) => was.slice(0, -1));
      setQuestion(q);
      setError(err?.message || 'Could not ask that. Try again.');
    }
  };

  const startOver = () => {
    clearTimeout(timer.current);
    setTurns([]);
    setError('');
    setQuestion('');
  };

  const last = turns.at(-1)?.job;
  const working = last?.status === 'working' && !error;
  const following = turns.some((t) => t.job?.status === 'done');
  return (
    <section className={context ? 'money-card money-ask-here' : 'money-card'} aria-labelledby={headingId}>
      <div className="money-card-head">
        <h2 className="money-h2" id={headingId}><Icon name="spark" className="money-h2-icon" />Ask Money</h2>
        {turns.length > 0 && !working && (
          <button type="button" className="btn btn-ghost" onClick={startOver}>New question</button>
        )}
      </div>
      {turns.length > 0 && (
        <ol className="money-ask-thread" aria-label="This conversation">
          {turns.map((t, i) => <Turn key={`${i}-${t.question}`} turn={t} onLeave={onLeave} />)}
        </ol>
      )}
      {working && (
        <p className="money-dim" role="status" aria-live="polite">
          {last.steps?.length ? `${last.steps.at(-1)}…` : 'Thinking about it…'}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      <form className="money-ask" onSubmit={(e) => { e.preventDefault(); ask(); }}>
        <label className="money-sr" htmlFor={inputId}>
          {following ? 'A follow-up question' : 'A question about your money'}
        </label>
        <input id={inputId} className="money-input" type="text" maxLength={500} value={question}
          placeholder={following ? 'Ask a follow-up' : about ? `Ask about ${about}` : 'How much did we spend on takeout in October?'}
          enterKeyHint="send" onChange={(e) => setQuestion(e.target.value)} />
        <button type="submit" className="btn btn-primary" disabled={working || !question.trim()}>
          {working ? 'Asking…' : 'Ask'}
        </button>
      </form>
      {!turns.length && !error && !context && (
        <div className="money-chips" role="group" aria-label="Examples">
          {EXAMPLES.map((q) => (
            <button key={q} type="button" className="money-chip" onClick={() => ask(q)}>{q}</button>
          ))}
        </div>
      )}
      <p className="money-dim money-small">
        {isPartner()
          ? <>Claude sees your own accounts’ totals and purchases, never {partnerName()}’s accounts, a private purchase or
            account numbers, and joint accounts only if {partnerName()} lets it in Settings. It can only suggest a change;
            nothing moves until you press its button.</>
          : <>Claude sees totals and purchases, never a private purchase, {partnerName()}’s accounts or account numbers, and joint
            accounts only if you let it in Settings › Accounts. It can only suggest a change; nothing moves until you press
            its button.</>}
      </p>
    </section>
  );
}

/**
 * "Ask Money about this" on a screen (a category's sheet, a shop's): Ask Money
 * opens under it with the screen as its context, and closes with it.
 */
export function AskAbout({ context, about, onLeave }) {
  const [open, setOpen] = useState(false);
  if (!context) return null;
  return open ? <AskMoney context={context} about={about} onLeave={onLeave} /> : (
    <button type="button" className="btn money-explain" onClick={() => setOpen(true)}>
      <Icon name="spark" className="money-h2-icon" />Ask Money about {about || 'this'}
    </button>
  );
}
