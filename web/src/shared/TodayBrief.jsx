import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { dining, today } from './api.js';
import './today-brief.css';

/**
 * Today's brief, by mode (docs/specs/today.md: "Modes", "Phone, top to
 * bottom", "Card anatomy", "Shutdown").
 *
 * The server chooses the mode and builds every card (server/today_mode.py,
 * server/today_brief.py) and sends them in /api/day?brief=true, so the phone
 * draws all of it from its local copy offline. This file draws them and sends
 * back what the person did: Done, Dismiss, "Less like this" with a reason, the
 * mode chip's tap and "Done for the day" (server/today_store.py, kept per
 * person). Nothing here pushes.
 */

export const REASONS = [
  { id: 'not-relevant', label: 'Not relevant' },
  { id: 'already-knew', label: 'Already knew' },
  { id: 'wrong-info', label: 'Wrong info' },
  { id: 'wrong-time', label: 'Wrong time' },
];

/** Where a mode puts the brief: open in the morning, folded to its count after. */
export function briefOpenFor(mode) {
  return mode === 'morning';
}

/** "Brief · 3 of 4 handled", or "All clear · 4 done" once every card is. */
export function briefSummary(brief) {
  const total = brief?.total || 0;
  const handled = brief?.handled_count || 0;
  if (!total) return 'Brief · nothing needs you';
  if (handled >= total) return `All clear · ${handled} done`;
  return `Brief · ${handled} of ${total} handled`;
}

/** What the folded brief still holds: its first card by name and how many more, or null. */
export function briefNext(brief) {
  const cards = [...(brief?.top || []), ...(brief?.ahead || [])];
  if (!cards.length) return null;
  return `${cards[0].headline}${cards.length > 1 ? ` · ${cards.length - 1} more` : ''}`;
}

export function ModeChip({ mode, onChoose }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (event) => { if (box.current && !box.current.contains(event.target)) setOpen(false); };
    const esc = (event) => { if (event.key === 'Escape') setOpen(false); };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); };
  }, [open]);
  if (!mode) return null;
  const pick = (id) => { setOpen(false); onChoose(id); };
  return (
    <div className="today-mode" ref={box}>
      <button type="button" className={`today-mode-chip mode-${mode.id}`} aria-expanded={open} aria-haspopup="true"
        aria-label={`Mode: ${mode.label}${mode.overridden ? ', chosen for today' : ''}`}
        onClick={() => setOpen((o) => !o)} title={mode.reason}>
        {mode.label}
      </button>
      {open && (
        <div className="today-mode-menu" role="group" aria-label="Today's mode">
          <p className="today-mode-why">{mode.reason}</p>
          {mode.modes.map((m) => (
            <button type="button" key={m.id} className="btn btn-ghost" aria-pressed={m.id === mode.id}
              onClick={() => pick(m.id)}>{m.label}</button>
          ))}
          {mode.overridden && (
            <button type="button" className="btn" onClick={() => pick(null)}>Back to automatic</button>
          )}
        </div>
      )}
    </div>
  );
}

function Action({ action }) {
  if (!action?.href) return null;
  return <Link className="btn btn-ghost" to={action.href}>{action.label}</Link>;
}

/** The plans the hero names: its own, and the one on its "Then" line. */
const inHero = (hero) => [hero?.title, hero?.then_title].filter(Boolean);

/** Whether the lead card only repeats the hero above it: the same plan, and nothing to buy or read besides. */
export function repeatsHero(lead, hero) {
  return Boolean(lead && inHero(hero).some((title) => lead.title?.includes(title)) && !lead.why && !lead.missing?.length);
}

/**
 * The day's sentence under the hero, less what the hero already names ("Dinner
 * 8:00pm at Lilia · nothing else planned here." under Lilia is "Nothing else
 * planned here."). Whole when nothing is repeated, and from a copy saved before
 * the server sent its pieces (server/brief.py `answer`).
 */
export function sentenceUnder(brief, hero) {
  const shown = inHero(hero);
  const left = brief.parts.filter((_, i) => !shown.includes(brief.titles?.[i]));
  if (left.length === brief.parts.length || !brief.ending) return brief.sentence;
  const text = `${[...left, brief.ending].join(' · ')}.`;
  return left.length ? text : text.charAt(0).toUpperCase() + text.slice(1);
}

export function LeadCard({ lead }) {
  if (!lead) return null;
  return (
    <section className={`today-lead kind-${lead.kind}`} aria-label={lead.eyebrow}>
      <p className="today-lead-eyebrow">{lead.eyebrow}</p>
      <p className="today-lead-title">{lead.title}</p>
      {lead.facts && <p className="today-lead-facts">{lead.facts}</p>}
      {lead.why && <p className="today-lead-why">{lead.why}</p>}
      {lead.missing?.length > 0 && (
        <ul className="today-lead-missing" aria-label="Still to buy">
          {lead.missing.map((item) => <li key={item}>{item}</li>)}
        </ul>
      )}
      <Action action={lead.action} />
    </section>
  );
}

function Card({ card, onAct, busy }) {
  const [more, setMore] = useState(false);
  const [asking, setAsking] = useState(false);
  const act = (action, extra) => { setMore(false); setAsking(false); onAct(card, action, extra); };
  return (
    <li className={`today-card section-${card.section}`} data-card={card.id}>
      <p className="today-card-headline">{card.headline}</p>
      {card.facts && <p className="today-card-facts">{card.facts}</p>}
      {card.why && <p className="today-card-why">{card.why}</p>}
      <div className="today-card-actions">
        {card.primary?.op === 'confirm-night' ? (
          <button type="button" className="btn btn-primary" disabled={busy}
            onClick={() => act('done', { confirmNight: card.primary.night })}>{card.primary.label}</button>
        ) : <Action action={card.action} />}
        <button type="button" className="btn" disabled={busy} onClick={() => act('done')}>Done</button>
        <button type="button" className="btn btn-ghost" aria-expanded={more}
          aria-label={`More for ${card.headline}`} onClick={() => setMore((m) => !m)}>More</button>
      </div>
      {more && !asking && (
        <div className="today-card-more">
          {card.primary && <Action action={card.action} />}
          <button type="button" className="btn btn-ghost" onClick={() => act('dismiss')}>Dismiss</button>
          <button type="button" className="btn btn-ghost" onClick={() => setAsking(true)}>Less like this…</button>
        </div>
      )}
      {asking && (
        <div className="today-card-more" role="group" aria-label="Why less like this?">
          {REASONS.map((r) => (
            <button type="button" key={r.id} className="btn btn-ghost" onClick={() => act('less', { reason: r.id })}>
              {r.label}
            </button>
          ))}
          <button type="button" className="btn btn-ghost" onClick={() => setAsking(false)}>Cancel</button>
        </div>
      )}
    </li>
  );
}

export function EndCard({ end }) {
  if (!end) return null;
  return (
    <section className="today-end" aria-label={end.title}>
      <p className="today-end-title">{end.title}</p>
      <p className="today-end-label">{end.label}</p>
      <ul>{end.lines.map((line) => <li key={line}>{line}</li>)}</ul>
    </section>
  );
}

export function Brief({ brief, end, open, onToggle, onAct, busy }) {
  if (!brief) return null;
  const cards = [...(brief.top || []), ...(brief.ahead || [])];
  // Folded after the morning, it still names what is waiting: a count alone hid
  // "Lisbon tomorrow" behind "0 of 2 handled".
  const next = open ? null : briefNext(brief);
  return (
    <section className="today-brief" aria-label="Brief">
      <button type="button" className="today-brief-toggle" aria-expanded={open} onClick={onToggle}>
        <span>{briefSummary(brief)}</span>
        {next && <span className="today-brief-next">{next}</span>}
      </button>
      {open && (
        <>
          {brief.empty && <p className="today-brief-empty">{brief.empty}</p>}
          {brief.top?.length > 0 && (
            <>
              <h2 className="today-brief-head">Top of mind</h2>
              <ul className="today-cards">
                {brief.top.map((c) => <Card key={c.id} card={c} onAct={onAct} busy={busy} />)}
              </ul>
            </>
          )}
          {brief.ahead?.length > 0 && (
            <>
              <h2 className="today-brief-head">Looking ahead</h2>
              <ul className="today-cards">
                {brief.ahead.map((c) => <Card key={c.id} card={c} onAct={onAct} busy={busy} />)}
              </ul>
            </>
          )}
          {cards.length > 0 || brief.empty ? <EndCard end={end} /> : null}
        </>
      )}
    </section>
  );
}

export function Shutdown({ shutdown, onConfirmDinner, onDone, busy }) {
  // Nothing today and nothing tomorrow (server/today_brief.py): there is no day to wrap up.
  if (!shutdown || (shutdown.quiet && !shutdown.done)) return null;
  const { dinner, first } = shutdown;
  if (shutdown.done) {
    return (
      <section className="today-shutdown is-done" aria-label="Evening wrap-up">
        <p className="today-shutdown-title">Done for the day</p>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onDone(false)}>Undo</button>
      </section>
    );
  }
  return (
    <section className="today-shutdown" aria-label="Evening wrap-up">
      <h2 className="today-shutdown-title">Wrap up the day</h2>
      <ol className="today-shutdown-steps">
        <li>
          <p className="today-step-head">What happened today</p>
          <ul>{shutdown.happened.map((line) => <li key={line}>{line}</li>)}</ul>
        </li>
        {shutdown.planned?.length > 0 && (
          <li>
            <p className="today-step-head">Also planned today</p>
            <ul>{shutdown.planned.map((line) => <li key={line}>{line}</li>)}</ul>
          </li>
        )}
        <li>
          <p className="today-step-head">Tomorrow's dinner</p>
          {!dinner && <p>Nothing planned yet. <Link to="/kitchen#week">Plan a meal</Link> or <Link to="/dining">book a night out</Link>.</p>}
          {dinner?.kind === 'taken' && <p>{dinner.title}</p>}
          {dinner?.kind === 'night' && (
            <p>
              {dinner.title}{dinner.time ? ` · ${dinner.time}` : ''}
              {dinner.confirmed && ' · Confirmed'}
              {dinner.can_confirm && (
                <button type="button" className="btn btn-primary" disabled={busy}
                  onClick={() => onConfirmDinner(dinner.id)}>Confirm</button>
              )}
            </p>
          )}
          {dinner?.kind === 'meal' && (
            <>
              <p>{dinner.title}</p>
              {dinner.missing.length > 0 ? (
                <p>
                  On the shopping list: {dinner.missing.join(', ')}.{' '}
                  <Link to={dinner.href}>Open the list</Link>
                </p>
              ) : <p>Everything is on hand.</p>}
            </>
          )}
        </li>
        <li>
          <p className="today-step-head">Tomorrow's first plan</p>
          <p>{first ? <Link to={first.href}>{first.title}{first.time ? ` · ${first.time}` : ''}</Link> : 'Nothing planned here tomorrow'}</p>
        </li>
      </ol>
      <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onDone(true)}>Done for the day</button>
    </section>
  );
}

export function Handled({ handled, onUndo, busy }) {
  if (!handled?.length) return null;
  return (
    <details className="today-handled">
      <summary>Done and dismissed ({handled.length})</summary>
      <ul>
        {handled.map((c) => (
          <li key={c.id}>
            <span>{c.headline}</span>
            <span className="today-handled-state">{c.action_taken === 'less' ? 'Less like this' : c.state === 'done' ? 'Done' : 'Dismissed'}</span>
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onUndo(c)}
              aria-label={`Undo ${c.headline}`}>Undo</button>
          </li>
        ))}
      </ul>
    </details>
  );
}

const ACTION_WORDS = { done: 'Done', dismiss: 'Dismissed', less: 'Less like this' };

/** The feedback log (acceptance: "stored and visible in a deletable feedback log"). Read when opened. */
export function FeedbackLog() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const read = () => today.get('/feedback').then((answer) => setRows(answer.rows), () => setError('Could not read your feedback.'));
  const remove = async (row) => {
    try {
      await today.del(`/feedback/${row.id}`);
      setRows((now) => now.filter((r) => r.id !== row.id));
    } catch { setError('Could not delete that.'); }
  };
  return (
    <details className="today-feedback" onToggle={(event) => { if (event.currentTarget.open && rows === null) read(); }}>
      <summary>Your feedback</summary>
      {error && <p role="alert">{error}</p>}
      {rows?.length === 0 && <p>Nothing yet. What you mark Done, Dismiss or Less like this shows here.</p>}
      {rows?.length > 0 && (
        <ul>
          {rows.map((row) => (
            <li key={row.id}>
              <span>{row.headline || row.card_id}</span>
              <span className="today-handled-state">
                {ACTION_WORDS[row.action]}{row.reason_label ? `: ${row.reason_label}` : ''} · {row.day}
              </span>
              <button type="button" className="btn btn-ghost" onClick={() => remove(row)}
                aria-label={`Delete ${row.headline || row.card_id}`}>Delete</button>
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}

/**
 * Today's writes, with `reload` after each so the screen is the server's answer.
 * `say` puts a short line in the status region ("Dismissed · Undo").
 */
export function useTodayActions(date, reload, say) {
  const [busy, setBusy] = useState(false);
  const run = async (work, message, undo) => {
    setBusy(true);
    try {
      await work();
      say(message, undo);
      await reload();
    } catch (err) {
      say(err?.message || 'That did not save.');
    } finally {
      setBusy(false);
    }
  };
  const setNight = (id, status) => dining.patch(`/planned-nights/${id}`, { status });
  // A card's Confirm made two changes, and Undo took back only the card: the night stayed confirmed.
  const undoCard = (card, night) => run(async () => {
    if (night) await setNight(night, 'planned');
    await today.post('/triage/undo', { day: date, card_id: card.id });
  }, 'Back in the brief');
  return {
    busy,
    act: (card, action, extra = {}) => run(async () => {
      if (extra.confirmNight) await setNight(extra.confirmNight, 'confirmed');
      await today.post('/triage', {
        day: date, card_id: card.id, action, reason: extra.reason, kind: card.kind, headline: card.headline,
      });
    }, extra.confirmNight ? 'Confirmed' : ACTION_WORDS[action], () => undoCard(card, extra.confirmNight)),
    undo: (card) => undoCard(card),
    chooseMode: (mode) => run(() => today.put('/mode', { day: date, mode }), mode ? 'Mode chosen for today' : 'Automatic again'),
    confirmDinner: (id, message = 'Tomorrow is confirmed') => run(
      () => setNight(id, 'confirmed'), message, () => run(() => setNight(id, 'planned'), 'Not confirmed')),
    shutdown: (done) => run(() => today.put('/shutdown', { day: date, done }), done ? 'Done for the day' : 'Wrap-up reopened'),
  };
}
