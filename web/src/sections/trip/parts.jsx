import { useContext, useEffect, useState } from 'react';
import SharedFold from '../../shared/Fold.jsx';
import { trip as api } from '../../shared/api.js';
import { FxContext, withDollars } from './money.js';
import { TripConfigContext } from './tripConfig.js';
import {
  ago, citations, closedOn, dayLabel, homeLabel, isMuertosDay, isSaved, linkify, linkProps, metersLabel, openNowLabel, placeFacts, plainLabel,
  ratingLabel, noteParagraphs, sourceLetters, tierLabel, twelveHour, whatLabel,
} from './lib.js';

/**
 * The small pieces every part of the trip screen uses — a chip, text with its
 * contacts made tappable, booking buttons, a folding section — in one module
 * so the explorer and the place sheet, which load separately, use the same.
 */

export function Chip({ tone, children }) {
  return <span className={`trip-chip tone-${tone}`}>{children}</span>;
}

/**
 * What the research pass checked about a place, where it is read on the move:
 * how to pay, whether to book, what to order, and — on Oct 31, Nov 1 and
 * Nov 2 — its Día de Muertos hours, or that nobody could confirm them.
 */
export function PlaceFacts({ place, date }) {
  const { isDefault } = useContext(TripConfigContext);
  const facts = placeFacts(place);
  // Mexico City's season, not any trip's that falls on those dates (review M5).
  const muertos = isDefault && date && isMuertosDay(date);
  const shut = closedOn(place, date);
  if (!facts.length && !place?.order_this && !muertos && !shut) return null;
  return (
    <>
      {(facts.length > 0 || shut) && (
        <p className="trip-sheet-badges">
          {shut && <Chip tone="warning">Closed {dayLabel(date)}</Chip>}
          {facts.map((f) => <Chip key={f.key} tone={f.tone}>{f.label}</Chip>)}
        </p>
      )}
      {place.order_this && <p><span className="trip-key">Order</span> {place.order_this}</p>}
      {muertos && (
        place.holiday_hours
          ? <p><span className="trip-key">Día de Muertos</span> <Linked text={place.holiday_hours} /></p>
          : <p className="trip-dim">Día de Muertos hours unconfirmed</p>
      )}
    </>
  );
}

/** Text with its phone numbers, WhatsApp numbers, emails and links tappable,
 * every peso amount followed by its dollars when the rate is known, and its
 * 24-hour times read as 12-hour (only the plain text, never a link). */
export function Linked({ text, cite = false }) {
  const fx = useContext(FxContext);
  return linkify(text).map((part, i) => (part.type === 'text'
    ? (
      <span key={i}>
        {cite
          ? citations(withDollars(twelveHour(part.value), fx?.rate, fx?.symbol, fx?.quote)).map((run, j) => (run.cite
            ? <span key={j} className="trip-cite">{run.text}</span>
            : run.text))
          : withDollars(twelveHour(part.value), fx?.rate, fx?.symbol, fx?.quote)}
      </span>
    )
    : (
      <a key={i} className={`trip-inline trip-inline-${part.type}`} href={part.href}
        {...(part.type === 'url' || part.type === 'whatsapp' ? linkProps(part.href) : {})}>
        {part.type === 'whatsapp' ? `WhatsApp ${part.value}` : part.value}
      </a>
    )));
}

/**
 * A long note as short paragraphs, one sentence each, with its sources
 * ("(Publimetro, Oct 12, 2026)") set back so the facts read first. A short
 * note is one paragraph, as before.
 *
 * With `pageId`, a long note also gets its short version above it (phase
 * 4.11): one line from Claude Haiku, shown only when its quote was found in
 * the note (apps/trip/gist.py), dimmed and labeled as the model's.
 */
export function Prose({ text, className = '', pageId = null }) {
  const parts = noteParagraphs(text);
  const line = useGist(pageId, text);
  if (!parts.length) return null;
  return (
    <div className={`trip-prose${className ? ` ${className}` : ''}`}>
      {line && <p className="trip-gist"><Chip tone="quiet">AI</Chip> {twelveHour(line)}</p>}
      {parts.map((sentence, i) => <p key={i}><Linked text={sentence} cite /></p>)}
    </div>
  );
}

const GIST_AFTER = 160;     // the length at which a note breaks into sentences (lib.js)

/** The short version of a page's long note, or null; never an error on screen. */
export function useGist(pageId, text) {
  const long = String(text || '').replace(/\s+/g, ' ').trim().length > GIST_AFTER;
  const [got, setGot] = useState({ key: null, line: null });
  const key = long && pageId ? `${pageId}:${text}` : null;
  useEffect(() => {
    if (!key) return undefined;
    let live = true;
    api.get(`/gist/${encodeURIComponent(pageId)}`)
      .then((r) => { if (live) setGot({ key, line: r?.line || null }); })
      .catch(() => {});        // no line is the honest fallback: the note is still there
    return () => { live = false; };
  }, [key, pageId]);
  return got.key === key ? got.line : null;
}

/** Booking links as buttons: the page itself, or a labeled search. */
export function BookLinks({ links, limit = 3 }) {
  if (!links?.length) return null;
  return links.slice(0, limit).map((l) => (
    <a key={l.href} className={`btn${l.kind === 'search' ? ' btn-ghost' : ''}`}
      href={l.href} {...linkProps(l.href)}>
      {l.label} →
    </a>
  ));
}

/**
 * Folding: every section can be closed, and stays as you left it. The shared
 * Fold, with Trip's card look and the anchors (#trip-<id>) and heading ids
 * the rest of the screen links to.
 */
export function Fold({ id, className = '', headingId, ...rest }) {
  return (
    <SharedFold region id={`trip:${id}`} sectionId={`trip-${id}`} headingId={headingId || `trip-${id}-title`}
      className={`trip-card trip-panel trip-fold${className ? ` ${className}` : ''}`}
      headClassName="trip-panel-head" {...rest} />
  );
}

/** A place's name as a button that opens its sheet, with its tier beside it. */
export function PlaceLink({ place, onOpen, children }) {
  return (
    <button type="button" className="trip-placelink" onClick={() => onOpen(place)}>
      {children || place.name}
      <span className="trip-placelink-mark" aria-hidden="true">›</span>
    </button>
  );
}

/** One place in a list: what it is, how good, how far, and whose list. */
export function PlaceRow({ place, onOpen, aside, note, children }) {
  const tier = tierLabel(place.tier);
  const open = place.open && place.open !== 'unknown' ? openNowLabel({ status: place.open }) : null;
  const far = aside || (place.from_me != null ? metersLabel(place.from_me) : homeLabel(place));
  return (
    <li className="trip-result">
      <button type="button" className="trip-result-btn" onClick={() => onOpen(place)}>
        <span className={`trip-swatch trip-pin-${place.rec || 'research'}`} aria-hidden="true" />
        <span className="trip-result-main">
          <span className="trip-result-name">
            {place.name}
            {isSaved(place) && <span className="trip-saved" aria-label="Saved"> ♥</span>}
          </span>
          <span className="trip-meta">
            {[tier, place.standout && !tier ? 'Standout' : '', whatLabel(place), place.neighborhood || plainLabel(place.zone)]
              .filter(Boolean).join(' · ')}
          </span>
          {note && <span className="trip-meta">{note}</span>}
          {(place.days || []).length > 0 && (
            <span className="trip-result-plan">In the plan: {place.days.map(dayLabel).join(', ')}</span>
          )}
        </span>
        <span className="trip-result-side">
          {far && <span className="trip-meta">{far}</span>}
          {ratingLabel(place) && <span className="trip-meta">{ratingLabel(place)}</span>}
          <span className="trip-letters" aria-label={`From ${(place.lists || []).join(', ') || 'research'}`}>
            {sourceLetters(place).map((l) => <span key={l} className="trip-letter">{l}</span>)}
          </span>
          {open && <Chip tone={open.tone}>{open.label}</Chip>}
        </span>
      </button>
      {children}
    </li>
  );
}


// ── A page's write-up ───────────────────────────────────────────────────────

const SAFE_HREF = /^(https?:|mailto:|tel:)/i;

/** Inline Markdown as elements: **bold**, _italic_, `code`, [text](url). Never HTML. */
function inline(raw, keyBase) {
  // Notion's own pages mix 24-hour times ("18:00", "14:00–20:00") into the
  // 12-hour app (2026-10-25): read as 12-hour here too. Link targets
  // are untouched; only the words are.
  const text = String(raw ?? '');
  const out = [];
  const words = (t) => twelveHour(t);
  const re = /\*\*(.+?)\*\*|_(.+?)_|`(.+?)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0;
  let m;
  let i = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(words(text.slice(last, m.index)));
    const key = `${keyBase}-${i += 1}`;
    if (m[1]) out.push(<strong key={key}>{words(m[1])}</strong>);
    else if (m[2]) out.push(<em key={key}>{words(m[2])}</em>);
    else if (m[3]) out.push(<code key={key}>{m[3]}</code>);
    else if (m[4] && SAFE_HREF.test(m[5])) out.push(<a key={key} className="trip-inline" href={m[5]} {...linkProps(m[5])}>{words(m[4])}</a>);
    else out.push(words(m[4] || m[0]));
    last = re.lastIndex;
  }
  if (last < text.length) out.push(words(text.slice(last)));
  return out;
}

/**
 * The small Markdown body.py writes, as elements. Lines are grouped into
 * lists; everything else is one block per line. No HTML is ever interpreted:
 * the words come from a page anyone with the Notion link could edit.
 */
export function Markdown({ text }) {
  const lines = String(text || '').split('\n');
  const blocks = [];
  let list = null;
  const flush = () => { if (list) { blocks.push(list); list = null; } };
  lines.forEach((raw, n) => {
    const line = raw.replace(/^\s+/, '');
    const bullet = /^- (\[[ x]\] )?(.*)$/.exec(line);
    const numbered = /^\d+\. (.*)$/.exec(line);
    if (bullet || numbered) {
      const kind = bullet ? 'ul' : 'ol';
      if (!list || list.kind !== kind) { flush(); list = { kind, items: [] }; }
      list.items.push({ key: n, done: bullet?.[1]?.includes('x'), todo: Boolean(bullet?.[1]), text: bullet ? bullet[2] : numbered[1] });
      return;
    }
    flush();
    if (!line) return;
    const heading = /^(#{1,3}) (.*)$/.exec(line);
    if (heading) blocks.push({ kind: `h${heading[1].length}`, key: n, text: heading[2] });
    else if (line === '---') blocks.push({ kind: 'hr', key: n });
    else if (line.startsWith('> ')) blocks.push({ kind: 'quote', key: n, text: line.slice(2) });
    else blocks.push({ kind: 'p', key: n, text: line });
  });
  flush();
  return (
    <div className="trip-md">
      {blocks.map((b) => {
        if (b.kind === 'ul' || b.kind === 'ol') {
          const List = b.kind;
          return (
            <List key={`l${b.items[0].key}`}>
              {b.items.map((it) => (
                <li key={it.key} className={it.todo ? `trip-md-todo${it.done ? ' is-done' : ''}` : undefined}>
                  {it.todo && <span aria-hidden="true">{it.done ? '☑ ' : '☐ '}</span>}{inline(it.text, it.key)}
                </li>
              ))}
            </List>
          );
        }
        if (b.kind === 'hr') return <hr key={b.key} />;
        if (b.kind === 'quote') return <blockquote key={b.key} className="trip-quote">{inline(b.text, b.key)}</blockquote>;
        if (b.kind === 'p') return <p key={b.key}>{inline(b.text, b.key)}</p>;
        const H = { h1: 'h3', h2: 'h3', h3: 'h4' }[b.kind];
        return <H key={b.key} className="trip-md-h">{inline(b.text, b.key)}</H>;
      })}
    </div>
  );
}

/**
 * The write-up on a Notion page, read on the first tap and kept until Notion
 * edits the page (body.py). A button until then: 950 pages of prose is not
 * something to pull in with every plan.
 */
export function WriteUp({ pageId, label = 'Read the write-up' }) {
  const [state, setState] = useState('closed');
  const [got, setGot] = useState(null);
  const [error, setError] = useState('');
  if (!pageId) return null;
  const open = async () => {
    setState('loading');
    setError('');
    try {
      setGot(await api.get(`/pages/${pageId}/body`));
      setState('open');
    } catch (err) {
      setState('closed');
      setError(err.message || 'Could not read the page.');
    }
  };
  if (state === 'open' && got) {
    return (
      <section className="trip-writeup" aria-label="Write-up">
        {got.markdown ? <Markdown text={got.markdown} /> : <p className="trip-dim">Nothing written on the page yet.</p>}
        <p className="trip-meta">
          From the Notion page{got.cached ? '' : ', just now'}{got.fetched_at ? ` · read ${ago(got.fetched_at)}` : ''}
          {got.skipped > 0 ? ` · ${got.skipped} ${got.skipped === 1 ? 'thing' : 'things'} on the page the app does not show` : ''}
          {' · '}
          <button type="button" className="trip-textbtn" onClick={() => setState('closed')}>Hide</button>
        </p>
      </section>
    );
  }
  return (
    <div className="trip-writeup-open">
      <button type="button" className="btn" onClick={open} disabled={state === 'loading'}>
        {state === 'loading' ? 'Reading…' : label}
      </button>
      {error && <p className="trip-meta" role="alert">{error}</p>}
    </div>
  );
}
