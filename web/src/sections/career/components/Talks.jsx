import { useState } from 'react';
import { career } from '../../../shared/api.js';
import DropFile from './DropFile.jsx';
import FactsFrom from './FactsFrom.jsx';
import Reorder, { moved } from './Reorder.jsx';
import Fold from '../../../shared/Fold.jsx';

/**
 * Talks, interviews and writing — a body of work that grows.
 *
 * Its own tab because of how it is used. A role is entered once and corrected
 * rarely; this list gains a row every time you speak somewhere, which for
 * thirty conferences a year is often. It was sharing a tab with education and
 * the never-emit list, which is three unrelated things in one drawer — a
 * biographical fact, a safety rule, and the thing you actually came to add.
 *
 * The link box is first for the same reason. Most of these have a page
 * somewhere, and typing a title that already exists on that page is work the
 * tool should be doing.
 */

export const TALK_KINDS = [
  'keynote', 'panel', 'workshop', 'podcast', 'interview', 'article',
  'publication', 'talk',
];

const FIELDS = [
  { key: 'title', label: 'Title', wide: true },
  { key: 'venue', label: 'Venue', hint: 'The conference, publication or channel' },
  { key: 'url', label: 'Link', wide: true },
  { key: 'happened_on', label: 'First time', hint: 'YYYY or YYYY-MM' },
  { key: 'through', label: 'Last time', hint: 'Blank if it was a one-off' },
  { key: 'times', label: 'How many times', type: 'number' },
  { key: 'regions', label: 'How many regions', type: 'number' },
];

/* No `transcript` key here on purpose. An editor opened on an existing talk
   spreads this over the row, and the row from `/profile` carries only
   `transcript_chars` — a blank default would spread an empty string over a
   loaded talk and the next save would erase the text. Absent means "not
   loaded", and the server only writes fields it was sent. */
function blank() {
  return { title: '', venue: '', kind: 'talk', url: '',
           happened_on: '', through: '', times: 1, regions: 0, archived: 0 };
}

/** What a read page becomes in the editor: every field there to correct, and its
 *  text kept as the transcript, which is the same thing for a written piece. */
export function talkFrom(found) {
  return { ...blank(), ...found, transcript: found.text || '' };
}

/** Mirrors render.talk_detail on the server, so the editor shows what the
 *  résumé will say rather than a different arrangement of the same numbers. */
export function detailOf(talk) {
  const start = (talk.happened_on || '').trim();
  const end = (talk.through || '').trim();
  const times = Number(talk.times || 1);
  const regions = Number(talk.regions || 0);

  const when = start && end && end !== start ? `${start}–${end}` : start;
  const counts = [];
  if (times > 1) counts.push(`${times}×`);
  if (regions > 1) counts.push(`${regions} regions`);
  return [when, counts.join(', ')].filter(Boolean).join(', ');
}

export default function Talks({ data, onChanged }) {
  const all = data.talks || [];
  const talks = all.filter((t) => !t.archived);
  const archived = all.filter((t) => t.archived);
  const roles = (data.roles || []).filter((r) => !r.archived);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  /* One request for the whole new order rather than one per row. A move
     renumbers every row after it, and five requests for one tap is both slow
     and a half-applied order away from nonsense if the third one fails. */
  async function move(from, to) {
    setBusy(true);
    setError('');
    try {
      await career.put('/talks/order', { ids: moved(talks, from, to).map((t) => t.id) });
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not save that order.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="career-panel">
      <DropLink roles={roles} onChanged={onChanged} />

      <Fold id="career:talks-writing" title={<>Talks &amp; writing</>} className="career-card">
        <p className="career-note">
          {talks.length} recorded, in the order a résumé will list them — this
          is the one list here whose order reaches paper. Rows rather than one
          summary line, so a tailored résumé can pick the two that suit a
          company instead of repeating the same sentence.
        </p>
        {error && <p className="career-error" role="alert">{error}</p>}
        <ul className="career-list">
          {talks.map((talk, i) => (
            <TalkRow
              key={talk.id}
              talk={talk}
              roles={roles}
              onChanged={onChanged}
              order={{ index: i, count: talks.length, onMove: move, busy }}
            />
          ))}
        </ul>
        <AddByHand onChanged={onChanged} />
      </Fold>

      {archived.length > 0 && (
        <ArchivedTalks talks={archived} roles={roles} onChanged={onChanged} />
      )}
    </section>
  );
}

/** Kept and off the page. Behind a disclosure for the same reason the archived
 *  roles are: real history that should not be the first thing you read. */
function ArchivedTalks({ talks, roles, onChanged }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="career-card">
      <button
        type="button"
        className="career-disclosure"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {talks.length} archived
        <span aria-hidden="true">{open ? ' ▾' : ' ▸'}</span>
      </button>
      {open && (
        <ul className="career-list">
          {talks.map((talk) => (
            <TalkRow key={talk.id} talk={talk} roles={roles} onChanged={onChanged} />
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * Paste a link, get a filled-in row.
 *
 * The whole affordance is one field, because that is what the task is. What
 * comes back is editable before it is saved — a page title is written for a
 * browser tab and is very often nearly right rather than right.
 */
function DropLink({ roles, onChanged }) {
  const [url, setUrl] = useState('');
  const [found, setFound] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function read() {
    setBusy(true);
    setError('');
    setFound(null);
    try {
      setFound(talkFrom(await career.post('/sources/read', { url })));
    } catch (err) {
      setError(err.message || 'Could not read that link.');
    } finally {
      setBusy(false);
    }
  }

  async function add(draft) {
    setBusy(true);
    try {
      await career.post('/talks', draft);
      setFound(null);
      setUrl('');
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not add it.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Fold id="career:add-one" title="Add one" className="career-card">
      <p className="career-note">
        Drop a link to anything you were in — a recording, an article, a
        podcast page. It fills the rest in, and you correct it before it saves.
      </p>
      <div className="career-url-row">
        <input
          autoComplete="off"
          type="url"
          value={url}
          aria-label="Link to the talk, article or recording"
          placeholder="https://…"
          onChange={(e) => { setUrl(e.target.value); setError(''); }}
          onKeyDown={(e) => { if (e.key === 'Enter' && url.trim()) read(); }}
        />
        <button type="button" className="btn btn-primary" disabled={busy || !url.trim()} onClick={read}>
          {busy ? 'Reading…' : 'Read it'}
        </button>
      </div>
      {error && <p className="career-error">{error}</p>}

      {found && (
        <>
          {found.already_recorded && (
            <p className="career-note career-found-note">You already have this one.</p>
          )}
          {/* The honest half. A video page gives a title and a channel and no
              transcript, and most recorded interviews are video — so this says
              what is missing rather than looking like a failed extraction. */}
          {found.note && <p className="career-note career-found-note">{found.note}</p>}
          <TalkEditor talk={found} roles={roles} busy={busy} onSave={add} saveLabel="Add it" fromPage />
        </>
      )}
    </Fold>
  );
}

function AddByHand({ onChanged }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function add(draft) {
    if (!(draft.title || '').trim()) { setError('It needs a title.'); return; }
    setBusy(true);
    setError('');
    try {
      await career.post('/talks', draft);
      setOpen(false);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not add it.');
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="career-actions">
        <button type="button" className="btn" onClick={() => setOpen(true)}>
          Add one by hand
        </button>
        <span className="career-note">
          For the ones with no page — a panel, a workshop, a user group.
        </span>
      </div>
    );
  }
  return (
    <>
      <TalkEditor talk={blank()} busy={busy} onSave={add} saveLabel="Add it" />
      {error && <span className="career-error">{error}</span>}
    </>
  );
}

function TalkRow({ talk, roles, onChanged, order }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function save(patch) {
    setBusy(true);
    setError('');
    try {
      await career.put(`/talks/${talk.id}`, patch);
      setOpen(false);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await career.del(`/talks/${talk.id}`);
      await onChanged();
    } catch (err) {
      setError(err.message || 'Could not remove it.');
      setBusy(false);
    }
  }

  return (
    <li className="career-row talk">
      <div>
        <p className="career-row-title">
          {talk.url ? (
            <a href={talk.url} target="_blank" rel="noreferrer">{talk.title}</a>
          ) : talk.title}
        </p>
        <p className="career-row-meta">
          <span className="career-badge">{talk.kind}</span>
          {talk.venue}
          {/* Which of these you can actually mine, without opening each one to
              find out. The count is inside the editor; this is just the fact
              that there is something there. */}
          {talk.transcript_chars > 0 && (
            <span className="career-badge">transcript</span>
          )}
        </p>
        {error && <p className="career-error">{error}</p>}
      </div>
      <button
        type="button"
        className="btn"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {detailOf(talk) || 'Add dates'}
      </button>
      {order && <Reorder {...order} what="talk" />}
      {open && (
        <TalkEditor
          talk={talk}
          roles={roles}
          busy={busy}
          onSave={save}
          onDelete={remove}
        />
      )}
    </li>
  );
}

/**
 * Everything about one talk, not just its dates.
 *
 * The first version edited four numbers and nothing else, so a title the link
 * reader got slightly wrong could not be corrected without a database client.
 * The same shape of gap the role editor had: the API held every verb and the
 * screen offered one of them.
 */
export function TalkEditor({ talk, roles, busy, onSave, onDelete, saveLabel = 'Save', fromPage = false }) {
  const [draft, setDraft] = useState(() => ({ ...blank(), ...talk }));
  const [confirming, setConfirming] = useState(false);
  // The kind and the date are the reader's guesses (every video is "an
  // interview"; an article's date is when it was posted), so they say so until
  // you change one or save them.
  const guess = (key) => fromPage && draft[key] && draft[key] === talk[key]
    && <span className="career-note"> from the page, check it</span>;

  return (
    <div className="career-talk-detail">
      <div className="career-fields">
        {FIELDS.map((f) => (
          <label key={f.key} className={`career-field${f.wide ? ' wide' : ''}`}>
            <span>{f.label}{f.key === 'happened_on' && guess('happened_on')}</span>
            <input
              type={f.type || 'text'}
              value={draft[f.key] ?? ''}
              placeholder={f.hint || ''}
              onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
            />
          </label>
        ))}
        <label className="career-field">
          <span>Kind{guess('kind')}</span>
          <select value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value })}>
            {TALK_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </label>
      </div>

      {onDelete && (
        <label className="career-checkbox">
          <input
            type="checkbox"
            checked={!!Number(draft.archived)}
            onChange={(e) => setDraft({ ...draft, archived: e.target.checked })}
          />
          <span>Archived — kept, but never offered to a résumé</span>
        </label>
      )}

      <Transcript
        talk={talk}
        roles={roles}
        text={draft.transcript}
        onText={(text) => setDraft({ ...draft, transcript: text })}
      />

      <div className="career-actions">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onSave(draft)}>
          {busy ? 'Saving…' : saveLabel}
        </button>
        <span className="career-note">Will read: {detailOf(draft) || '(no dates yet)'}</span>

        {/* Two clicks, and the second says what it destroys. A row removed by
            one misplaced click is a row you find missing weeks later with no
            idea what it said. */}
        {onDelete && (confirming ? (
          <>
            <button type="button" className="btn btn-danger" disabled={busy} onClick={onDelete}>
              Delete “{(draft.title || '').slice(0, 30)}”
            </button>
            <button type="button" className="btn" onClick={() => setConfirming(false)}>
              Keep it
            </button>
          </>
        ) : (
          <button type="button" className="btn" onClick={() => setConfirming(true)}>
            Remove
          </button>
        ))}
      </div>
    </div>
  );
}


/**
 * What was actually said.
 *
 * A talk row is eight fields of metadata about an hour of speaking, and the
 * hour is where anything worth putting on a résumé is. Before this, a
 * transcript could be pasted into the coach, mined, and thrown away — the
 * accepted claims survived and the source behind them did not, which is the
 * wrong half to keep.
 *
 * Loaded on request rather than with the row. `/profile` is re-read after
 * every edit anywhere in the app and carries `transcript_chars` instead;
 * thirty talks with an hour of speech each is a megabyte and a half on a
 * payload that has to move on a phone.
 */
function Transcript({ talk, roles, text, onText }) {
  const [state, setState] = useState('idle');   // idle | loading | open | failed
  const [error, setError] = useState('');
  const stored = Number(talk.transcript_chars || 0);
  const loaded = text !== undefined;

  async function open() {
    /* A new talk has nothing to fetch — and a talk with no stored text has
       nothing to fetch either, so opening the box is instant in both cases
       rather than a round trip that returns "". */
    if (!talk.id || !stored) { onText(text || ''); setState('open'); return; }
    setState('loading');
    try {
      const got = await career.get(`/talks/${talk.id}/transcript`);
      onText(got.transcript || '');
      setState('open');
    } catch (err) {
      setError(err.message || 'Could not load it.');
      setState('failed');
    }
  }

  if (!loaded && state !== 'loading') {
    return (
      <div className="career-actions">
        <button type="button" className="btn" onClick={open}>
          {stored ? `Transcript — ${stored.toLocaleString()} characters` : 'Add a transcript'}
        </button>
        <span className="career-note">
          {stored
            ? 'Kept with the talk, so it can be re-read later with a sharper question.'
            : 'Paste what was said. YouTube will not give you one; the platform’s own captions or a recording service will.'}
        </span>
        {error && <span className="career-error">{error}</span>}
      </div>
    );
  }

  if (state === 'loading') {
    return <p className="career-note">Loading the transcript…</p>;
  }

  return (
    <div className="career-transcript">
      <label className="career-field wide">
        <span>Transcript</span>
        <textarea
          rows={8}
          value={text || ''}
          placeholder="Paste what was said…"
          onChange={(e) => onText(e.target.value)}
        />
      </label>
      {/* A downloaded caption file, rather than forty thousand characters
          pasted on a phone. .vtt and .srt are what a platform exports. */}
      <DropFile
        label="Read a transcript file"
        hint="A .docx, .txt, .vtt or .srt from the platform"
        onText={(loaded) => onText(loaded)}
      />
      <p className="career-note">
        {(text || '').length.toLocaleString()} characters. Saved with the talk
        by the button below — the facts you keep from it go to your notes, and
        still have to be accepted one at a time.
      </p>
      {/* Only offered once there is something stored to mine. Extracting from
          an unsaved paste would spend a model call on text that vanishes if
          the save then fails. */}
      {talk.id && stored > 0 && (
        <FactsFrom body={text} roles={roles} label="Find facts in it" />
      )}
    </div>
  );
}
