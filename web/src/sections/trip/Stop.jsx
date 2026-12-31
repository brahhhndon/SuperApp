/** One stop of a day: its row, its reservation and tickets, its notes, and the forms that edit it. */
import { Fragment, useContext, useEffect, useRef, useState } from 'react';
import { timeColumn } from '../../shared/time.js';
import { trip as api } from '../../shared/api.js';
import Icon from '../../shared/Icon.jsx';
import SharedFold from '../../shared/Fold.jsx';
import {
  bookingOf, clockLabel, dayLabel, directionsUrl, durationLabel, HOURS_CHECK, hoursFor, isBooked, isPast,
  linkProps, needsBackup, nowAndNext, openOf, plainLabel, readBring, stopBookingLinks, stopTarget, timeLabel,
  TRAVEL, twelveHour, uberUrl, worstOpen, writeBring,
} from './lib.js';
import { EditContext } from './editing.js';
import { changedFields, drafts, keepDraft, onSaved, rebaseDraft, recallDraft, savedDraft } from './drafts.js';
import { StopLiveCheck } from './LiveCheck.jsx';
import { TripConfigContext } from './tripConfig.js';
import AddToDay from './AddToDay.jsx';
import { BookLinks, Chip, Linked, PlaceFacts, PlaceLink, Prose, WriteUp } from './parts.jsx';
import { PlaceContext } from './places.js';
import { AlsoNear, DayHeading, DayStrip } from './Guide.jsx';
import { legLabel, useLegs } from './transit.js';
import { Finding } from './Research.jsx';

/**
 * The buttons a stop needs on a phone: get there, book or manage it, and see
 * it in Notion. Booking links come from the stop's own Link and notes and its
 * places' "How to book" — OpenTable, Tock, Resy, Ticketmaster, WhatsApp — and
 * a platform link opens that platform's app when the phone has it.
 */
export function Actions({ stop }) {
  // A booked stop is bought: "Find on Ticketmaster" would lead to buying it
  // again. Real links (Manage booking, the order's page) stay.
  const { mapCity } = useContext(TripConfigContext);
  const booked = stop.booking?.status === 'booked';
  const links = stopBookingLinks(stop, mapCity).filter((l) => !(booked && l.kind === 'search'));
  return (
    <div className="trip-actions">
      <GoButtons target={stopTarget(stop)} />
      <BookLinks links={links} />
      {stop.url && (
        <a className="btn" href={stop.url} {...linkProps(stop.url)}>
          Notion →
        </a>
      )}
    </div>
  );
}

/**
 * Getting there: a walk by default, with transit, a drive and an Uber beside
 * it. Coyoacán and Teotihuacán are not walks, and a phone in the street
 * should not have to retype the destination into another app.
 */
export function GoButtons({ target }) {
  const { mapCity } = useContext(TripConfigContext);
  const walk = directionsUrl(target, 'walking', { city: mapCity });
  if (!walk) return null;
  const uber = uberUrl(target);
  return (
    <span className="trip-go" role="group" aria-label="Get there">
      <a className="btn btn-primary" href={walk} {...linkProps(walk)}><Icon name="place" /> Walk</a>
      {TRAVEL.filter((t) => t.id !== 'walking').map((t) => {
        const href = directionsUrl(target, t.id, { city: mapCity });
        return <a key={t.id} className="btn trip-go-alt" href={href} {...linkProps(href)}>{t.label}</a>;
      })}
      {uber && <a className="btn trip-go-alt" href={uber} {...linkProps(uber)}>Uber</a>}
    </span>
  );
}

/**
 * The stop's tickets, fetched when wanted: Notion signs file links for an
 * hour, so the plan carries only the count and this asks for fresh ones.
 */
export function Tickets({ stop }) {
  const [state, setState] = useState('closed');
  const [files, setFiles] = useState([]);
  const [error, setError] = useState('');
  if (!stop.tickets) {
    // Booked through a ticket platform, nothing attached in Notion: say where
    // the tickets are and how to make them one tap here. The phone showed a
    // "Find on Ticketmaster" button leading to the box office instead.
    const platform = stop.reservation?.platform;
    if (stop.booking?.status === 'booked' && platform && /ticketmaster|tock|tour/i.test(platform)) {
      return (
        <p className="trip-dim">
          Tickets are in the {platform} app. Add a screenshot or the PDF to this stop’s <strong>Tickets</strong> in Notion
          and an “Open tickets” button appears here.
        </p>
      );
    }
    return null;
  }
  const fetchThem = async () => {
    setState('loading');
    setError('');
    try {
      const got = await api.get(`/stops/${stop.id}/tickets`);
      setFiles(got.tickets || []);
      setState('open');
    } catch (err) {
      setState('closed');
      setError(err.message || 'Could not fetch the tickets.');
    }
  };
  return (
    <div className="trip-tickets">
      {state === 'open' ? (
        <div className="trip-actions">
          {files.map((f) => (
            <a key={f.url} className="btn btn-primary" href={f.url} target="_blank" rel="noopener noreferrer">
              <Icon name="calendar" /> {f.name}
            </a>
          ))}
          {files.length === 0 && <p className="trip-dim">No files on the page after all.</p>}
        </div>
      ) : (
        <div className="trip-actions">
          <button type="button" className="btn btn-primary" onClick={fetchThem} disabled={state === 'loading'}>
            <Icon name="calendar" /> {state === 'loading' ? 'Fetching…' : `Open ${stop.tickets === 1 ? 'the ticket' : `${stop.tickets} tickets`}`}
          </button>
        </div>
      )}
      {error && <p className="trip-meta" role="alert">{error}</p>}
    </div>
  );
}

const TERMS_INLINE = 120;   // characters of policy and deposit shown without a tap
/** One fact of a stop: its label in a column of its own, the value beside it. */
function Fact({ label, className, children }) {
  return <div className={className}><dt>{label}</dt><dd>{children}</dd></div>;
}

/** Whether Notion's Confirmation only repeats the booking line (the same number). */
function repeatsBooking(confirmation, reservation) {
  const number = reservation?.number;
  return Boolean(confirmation && number && String(confirmation).includes(String(number)));
}

/**
 * A booking as the venue will ask for it: the number, where it lives, how many
 * and under whose name, then what it costs to change — from Notion's
 * reservation columns. Empty columns are simply left out.
 *
 * The owner on the phone (2026-10-29): the open stop said the same booking
 * twice and its cancel terms four times, under labels too small to find. So
 * one labeled list: the booking, the deadlines, the cost and who to call. A
 * Confirmation that repeats the booking's number is not said again; the full
 * policy, and the deposit when the cost already says what is charged, fold
 * under one tap, there but out of the way. `level` is that fold's heading: 3
 * under a day, 4 where the stop's own name is the h3 (Tonight).
 */
export function Reservation({ stop, full = true, level = 3 }) {
  const r = stop.reservation || {};
  const head = [r.number && `#${r.number}`, r.platform, r.party && `${r.party} ${r.party === 1 ? 'person' : 'people'}`,
    r.name && `under ${r.name}`].filter(Boolean).join(' · ');
  const until = (d) => `${dayLabel(d.date)}${d.minute != null ? `, ${timeLabel(d.minute)}` : ''}`;
  const confirmation = repeatsBooking(stop.confirmation, r) ? '' : stop.confirmation;
  const deposit = r.deposit && r.deposit !== 'None' ? r.deposit : '';
  const terms = full ? [r.policy && ['Policy', r.policy], deposit && stop.cost && ['Deposit', deposit]].filter(Boolean) : [];
  // A short policy ("No refunds.") is a line like the rest; a long one folds.
  const folded = terms.reduce((n, [, text]) => n + text.length, 0) > TERMS_INLINE ? terms : [];
  if (!head && !confirmation && !stop.cost && !r.policy && !deposit && !r.cancel_by && !r.reconfirm_by && !r.contact) return null;
  return (
    <div className="trip-res">
      <dl className="trip-kv">
        {head && <Fact label="Booking" className="is-booking">{head}</Fact>}
        {confirmation && <Fact label="Confirmation"><Linked text={confirmation} /></Fact>}
        {r.reconfirm_by && <Fact label="Reconfirm by">{until(r.reconfirm_by)}</Fact>}
        {r.cancel_by && <Fact label="Free to cancel until">{until(r.cancel_by)}</Fact>}
        {stop.cost && <Fact label="Cost"><Linked text={stop.cost} /></Fact>}
        {full && deposit && !stop.cost && <Fact label="Deposit"><Linked text={deposit} /></Fact>}
        {!folded.length && terms.map(([label, text]) => <Fact key={label} label={label}><Linked text={text} /></Fact>)}
        {r.contact && <Fact label="Contact"><Linked text={r.contact} /></Fact>}
      </dl>
      {folded.length > 0 && (
        <SharedFold id={`trip:terms:${stop.id}`} level={level} defaultOpen={false}
          title={folded.map(([label], i) => (i ? label.toLowerCase() : label)).join(' and ')} className="trip-terms" titleClassName="trip-terms-title">
          <dl className="trip-kv">
            {folded.map(([label, text]) => <Fact key={label} label={label}><Linked text={text} /></Fact>)}
          </dl>
        </SharedFold>
      )}
    </div>
  );
}

/** The line over a form that was filled back in with typing left before, and the way to drop it. */
function Recalled({ words, onDiscard, busy }) {
  if (!words) return null;
  return (
    <div className="trip-recalled">
      <p className="trip-meta" role="status">{words}</p>
      <button type="button" className="btn" onClick={onDiscard} disabled={busy}>Discard it</button>
    </div>
  );
}

/**
 * Changing a stop from the app: mark it booked, change its time or notes, or —
 * for one added here — take it back out. Each change goes to Notion at once.
 */
function StopEdits({ stop }) {
  const { act, reload } = useContext(EditContext);
  const [mode, setMode] = useState(null);
  // What is typed is kept as it is typed (drafts.js), until Save, Cancel or Discard: closing the stop or changing
  // the day used to drop it. `recalled` is the line that says it was filled back in.
  const editKey = `${stop.id}:edit`;
  const bookedKey = `${stop.id}:booked`;
  const [recalled, setRecalled] = useState('');
  const firstField = useRef(null);
  const [confirmation, setConfirmation] = useState('');
  // The confirmation this person has seen: a save leaves it out when it was not changed, and otherwise sends both,
  // so one written in Notion since is not written over unseen. Typing filled back in is over the one it began from.
  const [opened, setOpened] = useState('');
  const openBooked = () => {
    const now = { confirmation: stop.confirmation || '' };
    const kept = recallDraft(bookedKey, now);
    setOpened((kept?.initial || now).confirmation);
    setConfirmation((kept?.values || now).confirmation);
    setRecalled(kept?.words || '');
    setMode('booked');
  };
  const typeConfirmation = (value) => {
    setConfirmation(value);
    keepDraft(bookedKey, { confirmation: opened }, { confirmation: value });
  };
  // One typed before the stop was booked elsewhere can still be reached. Not on a reconfirmed stop, which saving
  // would take back to Booked.
  const [leftTyped, setLeftTyped] = useState(() => drafts.has(bookedKey));
  // What the form opened with: a save sends only the fields changed from it, so an untouched Date keeps its
  // end and untouched Notes keep their formatting and anyone else's newer words (review 2026-11-15, #2).
  const [base, setBase] = useState({ clock: '', time: '', notes: '' });
  const [values, setValues] = useState(base);
  const { clock, time, notes } = values;
  const openEdit = () => {
    const now = { clock: stop.exact && stop.starts != null ? clockLabel(stop.starts) : '',
      time: stop.time || '', notes: stop.notes || '' };
    const kept = recallDraft(editKey, now);
    setBase(now);
    setValues(kept?.values || now);
    setRecalled(kept?.words || '');
    setMode('edit');
  };
  const typeEdit = (field) => (e) => {
    const next = { ...values, [field]: e.target.value };
    setValues(next);
    keepDraft(editKey, base, next);
  };
  const cancel = () => {
    drafts.delete(mode === 'booked' ? bookedKey : editKey);
    setLeftTyped(drafts.has(bookedKey));
    setMode(null);
  };
  const discard = () => {
    if (mode === 'booked') {
      drafts.delete(bookedKey);
      openBooked();
    } else {
      drafts.delete(editKey);
      openEdit();
    }
    firstField.current?.focus();
  };
  // A save may finish after its form was closed and opened again: this hears of it either way. Typed over since,
  // the newer typing and its form stay, over what was saved.
  useEffect(() => onSaved((key, changes, done) => {
    if (key !== editKey && key !== bookedKey) return;
    const form = key === editKey ? 'edit' : 'booked';
    if (done) {
      setMode((m) => (m === form ? null : m));
      if (form === 'booked') setLeftTyped(false);
    } else if (form === 'edit') setBase((b) => ({ ...b, ...changes }));
    else setOpened((was) => changes.confirmation ?? was);
  }), [editKey, bookedKey]);
  const here = useRef(false);
  useEffect(() => {
    here.current = true;
    return () => { here.current = false; };
  }, []);
  const changed = changedFields(base, values);
  const back = Object.fromEntries(Object.keys(changed).map((k) => [k, base[k]]));
  // Taking the time out drops the stop's end too, and an edit cannot write an end back. A stop with no end counts as
  // an hour, so only one of another length would come back changed: that one gets no Undo.
  const lostEnd = changed.clock === '' && stop.ends - stop.starts !== 60;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // `save`: the form this is for, by its key, and the fields it sends.
  const run = async (fn, save) => {
    const entry = save && drafts.get(save.key);
    setBusy(true);
    setError('');
    try {
      await fn();
      // Trimmed, as Notion answers them: a space at the end is not a change someone made since.
      if (save) savedDraft(save.key, entry, Object.fromEntries(Object.entries(save.changes).map(([k, v]) => [k, v.trim()])));
    } catch (err) {
      setError(err.message || 'That did not save.');
      // Refused for a confirmation Notion has now: the message names it, so the next press has seen it.
      const now = err.body?.detail?.confirmation;
      if (typeof now === 'string' && here.current) {
        setOpened(now);
        rebaseDraft(bookedKey, { confirmation: now });
        await reload?.();
      }
    } finally {
      setBusy(false);
    }
  };

  const booked = isBooked(stop);
  const sentBooked = confirmation === opened ? {} : { confirmation, opened };
  const needsReconfirm = Boolean(stop.reservation?.reconfirm_by) && stop.reservation?.status !== 'Reconfirmed';
  return (
    <div className="trip-edit">
      {mode === 'booked' && (
        <div className="trip-edit-form" role="group" aria-label="Mark booked">
          <Recalled words={recalled} onDiscard={discard} busy={busy} />
          <label className="trip-field">
            <span className="trip-key">Confirmation</span>
            <input ref={firstField} autoComplete="off" type="text" value={confirmation} placeholder="Number, name on the booking…"
              onChange={(e) => typeConfirmation(e.target.value)} />
          </label>
          <div className="trip-actions">
            <button type="button" className="btn btn-primary" disabled={busy}
              onClick={() => run(() => act(() => api.post(`/stops/${stop.id}/booked`, sentBooked),
                `${stop.name}: booked`,
                ({ undo }) => api.post(`/stops/${stop.id}/booked/undo`, { undo })),
              { key: bookedKey, changes: { confirmation } })}>
              {busy ? 'Saving…' : 'Save as booked'}
            </button>
            <button type="button" className="btn" onClick={cancel} disabled={busy}>Cancel</button>
          </div>
        </div>
      )}
      {mode === 'edit' && (
        <div className="trip-edit-form" role="group" aria-label="Edit time and notes">
          <Recalled words={recalled} onDiscard={discard} busy={busy} />
          <label className="trip-field">
            <span className="trip-key">Time</span>
            <input ref={firstField} type="time" value={clock} onChange={typeEdit('clock')} />
          </label>
          <label className="trip-field">
            <span className="trip-key">Time, in words</span>
            <input autoComplete="off" type="text" value={time} placeholder="Dinner, after the show…" onChange={typeEdit('time')} />
          </label>
          <label className="trip-field">
            <span className="trip-key">Notes</span>
            <textarea rows={4} value={notes} onChange={typeEdit('notes')} />
          </label>
          <div className="trip-actions">
            <button type="button" className="btn btn-primary" disabled={busy}
              onClick={() => (Object.keys(changed).length
                ? run(() => act(() => api.patch(`/stops/${stop.id}`, changed), `${stop.name}: saved`,
                  lostEnd ? undefined : () => api.patch(`/stops/${stop.id}`, back)), { key: editKey, changes: changed })
                : cancel())}>
              {busy ? 'Saving…' : 'Save'}
            </button>
            <button type="button" className="btn" onClick={cancel} disabled={busy}>Cancel</button>
          </div>
        </div>
      )}
      {!mode && (
        <div className="trip-actions">
          {(!booked || (leftTyped && stop.reservation?.status !== 'Reconfirmed')) && <button type="button" className="btn" onClick={openBooked}>Mark booked</button>}
          {needsReconfirm && (
            <button type="button" className="btn" disabled={busy}
              onClick={() => run(() => act(() => api.post(`/stops/${stop.id}/reservation`, { status: 'Reconfirmed' }),
                `${stop.name}: reconfirmed`, () => api.post(`/stops/${stop.id}/reservation`, { status: 'Booked' })))}>
              Mark reconfirmed
            </button>
          )}
          <button type="button" className="btn" onClick={openEdit}>Edit time &amp; notes</button>
          {stop.added_here && (
            <button type="button" className="btn" disabled={busy}
              onClick={() => run(() => act(() => api.del(`/stops/${stop.id}`), `${stop.name}: removed`,
                () => api.post(`/stops/${stop.id}/restore`)))}>
              Remove
            </button>
          )}
        </div>
      )}
      {error && <p className="trip-meta" role="alert">{error}</p>}
    </div>
  );
}

/** The stop's Bring list as boxes to tick; the ticks stay on this phone. */
function BringList({ stop }) {
  const [ticks, setTicks] = useState(() => readBring()[stop.id] || []);
  if (!stop.bring?.length) return null;
  const toggle = (item) => {
    const next = ticks.includes(item) ? ticks.filter((t) => t !== item) : [...ticks, item];
    setTicks(next);
    writeBring({ ...readBring(), [stop.id]: next });
  };
  return (
    <fieldset className="trip-bring">
      <legend className="trip-key">Bring</legend>
      {stop.bring.map((item) => (
        <label key={item} className="trip-bring-item">
          <input type="checkbox" checked={ticks.includes(item)} onChange={() => toggle(item)} />
          <span>{item}</span>
        </label>
      ))}
    </fieldset>
  );
}

/** Why a stop's Backup is showing, in a few words. */
function backupReason(stop) {
  const state = stop.hours_check?.state;
  if (state === 'closed') return 'the hours check says it is closed then';
  if (state === 'warning') return 'the hours check has a warning';
  return 'outdoors, and rain is likely';
}

function StopRow({ stop, todayIso, minute, isNow, weather = null }) {
  const { isDefault } = useContext(TripConfigContext);        // Día de Muertos hours are Mexico City's (review M5)
  const { open: openPlace } = useContext(PlaceContext);
  const [open, setOpen] = useState(Boolean(isNow));
  const booking = bookingOf(stop.booking.status);
  const worst = worstOpen(stop.open);
  // The research's own check, written in Notion, where there is one; it knew
  // the holiday hours and the booking. The app's reading of Hours otherwise.
  const researched = stop.hours_check ? HOURS_CHECK[stop.hours_check.state] : null;
  const hours = stop.hours_check ? null : (worst ? openOf(worst.status) : null);
  const backup = needsBackup(stop, weather);
  const solo = (stop.who || []).length === 1;
  const zone = stop.places.map((p) => plainLabel(p.zone)).find(Boolean);
  const detailId = `trip-stop-${stop.id}`;

  return (
    <li className={`trip-stop${stop.optional ? ' is-optional' : ''}${isPast(stop, todayIso, minute) ? ' is-past' : ''}${isNow ? ' is-now' : ''}${open ? ' is-open' : ''}`}>
      <button
        type="button"
        className="trip-stop-row"
        aria-expanded={open}
        aria-controls={detailId}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="trip-time">{stop.time ? timeColumn(stop.time, stop.starts) : '—'}</span>
        <span className="trip-stop-main">
          <span className="trip-stop-name">{stop.name}</span>
          <span className="trip-meta">
            {[plainLabel(stop.kind), zone, durationLabel(stop.duration), solo ? `${stop.who[0]} only` : '',
              stop.optional ? 'optional' : ''].filter(Boolean).join(' · ')}
          </span>
          {/* The note, cut to two lines, so a day reads without opening every
              stop; the whole of it, and the rest, is one tap away. */}
          {!open && stop.notes && <span className="trip-stop-preview">{twelveHour(stop.notes)}</span>}
        </span>
        <span className="trip-stop-marks">
          {researched && researched.tone !== 'positive' && researched.tone !== 'quiet' && (
            <Chip tone={researched.tone}>{researched.label}</Chip>
          )}
          {hours && worst.status !== 'open' && worst.status !== 'unknown' && (
            <Chip tone={hours.tone}>{hours.label}</Chip>
          )}
          <Chip tone={booking.tone}>{booking.label}</Chip>
        </span>
        {/* Which way it goes, as every folding card in the app says it. */}
        <span className="fold-mark trip-stop-chev" aria-hidden="true" />
      </button>
      {open && (
        <div className="trip-stop-detail" id={detailId}>
          {researched && (
            <p className="trip-hourscheck"><Chip tone={researched.tone}>{researched.label}</Chip> {twelveHour(stop.hours_check.text)}</p>
          )}
          {backup && (
            <p className="trip-backup" role="note"><span className="trip-key">Backup</span> <Linked text={stop.backup} />
              <span className="trip-dim"> — {backupReason(stop)}</span></p>
          )}
          <Reservation stop={stop} />
          {stop.booking.status !== 'booked' && stop.booking.status !== 'none-needed' && (
            <dl className="trip-kv"><Fact label="Booking">{stop.booking.detail}</Fact></dl>
          )}
          {/* Where. Who goes and for how long are on the row above ("the partner
              only", "1 h 45 min"), so not again here. */}
          {(stop.address || stop.getting_there) && (
            <dl className="trip-kv">
              {stop.address && <Fact label="Address">{stop.address}</Fact>}
              {stop.getting_there && <Fact label="Getting there">{twelveHour(stop.getting_there)}</Fact>}
            </dl>
          )}
          <BringList stop={stop} />
          {stop.places.map((place) => {
            const check = stop.open.find((c) => c.place === place.name);
            return (
              <div key={place.id} className="trip-place">
                <p className="trip-place-name">
                  <PlaceLink place={place} onOpen={openPlace} />
                  {place.priority && <span className="trip-dim"> · {plainLabel(place.priority)}</span>}
                </p>
                {/* The hours check above already says whether it is open then. */}
                {check && !researched && <p className="trip-dim">{twelveHour(check.detail)}</p>}
                {place.hours && !hoursFor(place, stop.date, isDefault).holiday && <p><span className="trip-key">Hours</span> {twelveHour(place.hours)}</p>}
                {hoursFor(place, stop.date, isDefault).holiday && place.hours && (
                  <p className="trip-dim"><span className="trip-key">Regular hours</span> {twelveHour(place.hours)}</p>
                )}
                <PlaceFacts place={place} date={stop.date} />
                <Finding finding={place.finding} />
                {/* Once it is booked, how to book is the booking above. */}
                {place.how_to_book && stop.booking.status !== 'booked' && (
                  <p><span className="trip-key">How to book</span> <Linked text={place.how_to_book} /></p>
                )}
                {place.friends?.map((f) => (
                  <blockquote key={f.who} className="trip-quote">{f.said} <cite>— {f.who}</cite></blockquote>
                ))}
              </div>
            );
          })}
          {stop.notes && (
            <div className="trip-stop-notes">
              <p className="trip-label">Notes</p>
              <Prose text={stop.notes} pageId={stop.id} />
            </div>
          )}
          <Tickets stop={stop} />
          <Actions stop={stop} />
          <StopLiveCheck stop={stop} />
          <WriteUp pageId={stop.id} label="The plan for this stop" />
          <StopEdits stop={stop} />
        </div>
      )}
    </li>
  );
}

/**
 * The plan, one day at a time: a strip of days, then the chosen day's
 * headline, its warnings, its stops in clock order, and what else is good
 * near them. During the trip it opens on today.
 */
export function PlanDays({ days, day, todayIso, minute, onDay, muertosDays, weather }) {
  const { now } = nowAndNext(days, todayIso, minute);
  const chosen = days.find((d) => d.date === day) || days[0];
  // The time between stops: Google's transit time where configured, the walk otherwise (transit.js).
  const legs = useLegs(chosen?.date, chosen?.stops);
  if (!chosen) return <p className="trip-dim">No days in the plan yet.</p>;
  return (
    <section className="trip-days" aria-label="Day by day">
      <DayStrip days={days} selected={chosen.date} todayIso={todayIso} onSelect={onDay} muertosDays={muertosDays} />
      <div className={`trip-card trip-day${chosen.date === todayIso ? ' is-today' : ''}`}>
        <DayHeading day={chosen} todayIso={todayIso} forecast={weather?.days?.[chosen.date] || null} />
        <ol className="trip-stops" aria-label={`Stops on ${dayLabel(chosen.date) || chosen.label}`}>
          {chosen.stops.map((stop) => (
            <Fragment key={stop.id}>
              <StopRow stop={stop} todayIso={todayIso} minute={minute} isNow={now?.id === stop.id}
                weather={chosen.weather} />
              {legs[stop.id] && <li className="trip-leg">{legLabel(legs[stop.id])}</li>}
            </Fragment>
          ))}
        </ol>
        {chosen.date !== 'undated' && <AddToDay day={chosen.date} empty={chosen.stops.length === 0} />}
      </div>
      <AlsoNear day={chosen} />
    </section>
  );
}
