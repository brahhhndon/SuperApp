import PullToRefresh from './PullToRefresh.jsx';
import { useCallback, useEffect, useState } from 'react';
import { twelve, twelveHour } from './time.js';
import { schedules as api } from './api.js';
import { SECTIONS } from './sections.js';
import Fold from './Fold.jsx';

/**
 * When everything runs, and how to change it.
 *
 * In the shell rather than in a section, like Today and for the same reason:
 * there are four `Scheduler` instances in this process — a leftover from four
 * containers — and the point of this screen is seeing all of them at once.
 *
 * The editor offers three shapes rather than a cron field, because three cover
 * everything here: daily at a time, weekly on a day at a time, and every N
 * minutes. Anything already set to something else is shown as it is and left
 * alone — the API speaks APScheduler's own vocabulary, so a schedule this
 * screen cannot draw is still a schedule that runs.
 */

const DAYS = [
  ['mon', 'Monday'], ['tue', 'Tuesday'], ['wed', 'Wednesday'], ['thu', 'Thursday'],
  ['fri', 'Friday'], ['sat', 'Saturday'], ['sun', 'Sunday'],
];

const SECTION_NAME = Object.fromEntries(SECTIONS.map((s) => [s.id, s.name]));

// How a started job is followed. `POST /run` answers at once now — these jobs
// do web searches and model calls, and Cloudflare abandons a request after 100
// seconds — so the result arrives on `last_result` and this is what goes back
// to look for it.
//
// Bounded on purpose. A job that hangs would otherwise leave a phone polling
// until the tab was closed, and this screen is one someone opens on a phone.
// Five minutes, then it says so and stops.
export const POLL_MS = 3000;
export const POLL_LIMIT = 100;

/**
 * Which of the three shapes an existing schedule is, or `other`.
 *
 * Decided by the exact set of keys, not by looking for one. The first version
 * checked `day_of_week`, then `hour`, and fell through to `daily` — so
 * `career_review`, which is `day=1, hour=9` and runs monthly, opened the
 * editor on "Every day", and saving dropped the `day` and quietly turned a
 * monthly digest into a daily one.
 *
 * Anything carrying a key the three shapes do not cover is `other`: shown as
 * it is, and left alone unless you deliberately replace it.
 */
const DAILY_KEYS = ['hour', 'minute'];
const WEEKLY_KEYS = ['day_of_week', 'hour', 'minute'];

export function shapeOf(job) {
  const keys = Object.keys(job.kwargs || {});
  if (job.trigger === 'interval') return 'interval';
  if (!keys.length) return 'other';
  if (keys.every((key) => DAILY_KEYS.includes(key))) return 'daily';
  if (keys.every((key) => WEEKLY_KEYS.includes(key))) return 'weekly';
  return 'other';
}

/** "Sundays at 06:00", "every 30 minutes" — what a row says at a glance. */
export function readSchedule(job) {
  const k = job.kwargs || {};
  const at = twelve(Number(k.hour ?? 0), Number(k.minute ?? 0));   // 12-hour, like every time shown
  if (job.trigger === 'interval') {
    const parts = ['days', 'hours', 'minutes', 'seconds']
      .filter((unit) => k[unit])
      .map((unit) => `${k[unit]} ${k[unit] === 1 ? unit.slice(0, -1) : unit}`);
    return parts.length ? `every ${parts.join(', ')}` : 'on an interval';
  }
  if (k.day_of_week !== undefined) {
    const named = DAYS.find(([id]) => id === String(k.day_of_week));
    return `${named ? `${named[1]}s` : String(k.day_of_week)} at ${at}`;
  }
  if (k.day !== undefined) return `day ${k.day} of the month at ${at}`;
  if (k.hour !== undefined) return `daily at ${at}`;
  return job.trigger;
}

/** "kitchen_backup" -> "Kitchen backup".
 *
 *  The title, rather than the job's `description`. Every description in this
 *  app states a time — "nightly at 03:00, keeping 14" — because they were
 *  written when a schedule was a line of code and could not move. Now that one
 *  can, a description used as a title contradicts the schedule printed under
 *  it the moment you change anything. It is still shown, below and muted,
 *  where it is true: it is what the *built-in* schedule is.
 */
export function titleOf(job) {
  const words = String(job.id || '').replace(/_/g, ' ').trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : job.id;
}

/** "just now", "6 min ago", "3 h ago", "Sep 22" — when the last run happened.
 *
 * `last run fine` on its own is not attributable. Press "Run now" on a job that
 * also runs at 09:10 and the row says "last run fine" either way, so you cannot
 * tell your run from this morning's — which is the one question you pressed the
 * button to answer.
 */
export function sinceWhen(iso, now = Date.now()) {
  if (!iso) return '';
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return '';
  const minutes = Math.round((now - at.getTime()) / 60000);
  if (minutes < 0) return '';
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return at.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

function whenNext(iso) {
  if (!iso) return 'not scheduled';
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return iso;
  // The day as the browser writes it, the time as the app does ("2:40am"):
  // its own '2-digit' hour said "02:40 AM" beside "daily at 2:40am" (Oct 29).
  const day = at.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
  return `${day} at ${twelve(at.getHours(), at.getMinutes())}`;
}

export default function Schedules() {
  const [jobs, setJobs] = useState(null);
  const [overridden, setOverridden] = useState([]);
  const [error, setError] = useState('');
  const [health, setHealth] = useState(null);

  const load = useCallback(async () => {
    // Asked alongside, and never in the way: a status that cannot be read
    // leaves the schedule as it was.
    api.sectionStatus().then(setHealth).catch(() => setHealth(null));
    try {
      const body = await api.list();
      setJobs(body.jobs || []);
      setOverridden(body.overridden || []);
      setError('');
    } catch (err) {
      setError(err.message || 'Could not read the schedule.');
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  if (error) return <div className="sched-empty"><p className="sched-error">{error}</p></div>;
  if (!jobs) return <div className="sched-empty"><p>Reading the schedule…</p></div>;

  const byFeature = jobs.reduce((acc, job) => {
    (acc[job.feature] = acc[job.feature] || []).push(job);
    return acc;
  }, {});

  return (
    <div className="sched">
      <PullToRefresh onRefresh={load} />
      <header className="sched-head">
        <p className="sched-eyebrow">Every section</p>
        <h1>Schedules</h1>
        <p className="sched-sub">
          {jobs.length} jobs. A change takes effect immediately and survives a
          restart — the code keeps its default and this remembers what you chose
          instead.
        </p>
      </header>

      <Degraded health={health} />
      <MirrorLine mirror={health?.mirror} />

      {Object.entries(byFeature).map(([feature, rows]) => (
        <Fold key={feature} id={`schedules:${feature}`} className="sched-group" title={SECTION_NAME[feature] || feature}>
          <ul className="sched-list">
            {rows.map((job) => (
              <JobRow
                key={job.id}
                job={job}
                overridden={overridden.includes(job.id)}
                onChanged={load}
              />
            ))}
          </ul>
        </Fold>
      ))}
    </div>
  );
}

/**
 * One section failing, said where the jobs are (#30). The container's own
 * check no longer restarts the app over it, so this is where it shows.
 */
export function Degraded({ health }) {
  if (!health || health.status !== 'degraded') return null;
  const failed = health.failed || [];
  const named = failed.map((id) => {
    const why = health.sections?.[id]?.error;
    return `${SECTION_NAME[id] || id}${why ? ` (${why})` : ''}`;
  });
  return (
    <p className="sched-degraded" role="status">
      <strong>Degraded:</strong> {named.join(', ') || 'a section'}{' '}
      {failed.length > 1 ? 'cannot read their data' : 'cannot read its data'}. Everything else is running.
    </p>
  );
}

/**
 * The Notion mirror in one line (docs/runbooks/mirror.md): off, on and not
 * running, or how many sources and rows and when it last asked Notion.
 */
export function MirrorLine({ mirror, now }) {
  if (!mirror) return null;
  let said;
  if (!mirror.enabled) {
    said = 'off (MIRROR_SYNC_ENABLED is not true).';
  } else if (!mirror.running) {
    said = mirror.configured ? 'on, but not running: restart the app.' : 'on, but not running: no Notion token.';
  } else if (!mirror.sources) {
    said = 'on; the first read of Notion starts within 5 minutes.';
  } else {
    const polled = sinceWhen(mirror.polled_at, now);   // now: tests; left out, sinceWhen reads the clock
    said = `${mirror.sources} ${mirror.sources === 1 ? 'source' : 'sources'}, `
      + `${Number(mirror.rows || 0).toLocaleString('en-US')} rows`
      + (polled ? `, last read ${polled}` : '')
      + (mirror.failing ? `; ${mirror.failing} cannot be read` : '')
      + '.';
  }
  const hook = { 'set up': 'Webhook set up.', waiting: 'Webhook waiting for its token.' }[mirror.webhook];
  return (
    <p className="sched-sub" role="status">
      <strong>Notion mirror:</strong> {said}{hook ? ` ${hook}` : ''}
    </p>
  );
}

function JobRow({ job, overridden, onChanged }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [stalled, setStalled] = useState(false);

  // Look again while it runs, and stop when it stops. `job.running` is set for
  // the whole of a run — scheduled or started here — so this also follows a
  // nightly job that happens to be running while the screen is open.
  useEffect(() => {
    if (!job.running) {
      setStalled(false);
      return undefined;
    }
    let left = POLL_LIMIT;
    const timer = setInterval(() => {
      left -= 1;
      if (left <= 0) {
        clearInterval(timer);
        setStalled(true);
        return;
      }
      onChanged();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [job.running, onChanged]);

  async function act(what, fn) {
    setBusy(what);
    setError('');
    try {
      const out = await fn();
      await onChanged();
      return out;
    } catch (err) {
      setError(err.message || 'That did not work.');
      return null;
    } finally {
      setBusy('');
    }
  }

  const last = job.last_result;

  return (
    <li className={`sched-row${job.enabled === false ? ' is-off' : ''}`}>
      <div className="sched-what">
        <p className="sched-name">
          {titleOf(job)}
          {overridden && <span className="sched-badge">changed</span>}
          {job.enabled === false && <span className="sched-badge off">paused</span>}
        </p>
        <p className="sched-meta">
          <strong>{readSchedule(job)}</strong>
          {' · next '}{whenNext(job.next_run)}
          {last && (
            <span className={last.ok ? 'sched-ok' : 'sched-bad'}>
              {' · last run '}{last.ok ? 'fine' : `failed: ${last.message}`}
              {sinceWhen(last.ran_at) && `, ${sinceWhen(last.ran_at)}`}
            </span>
          )}
        </p>
        {job.description && (
          <p className="sched-built-in">built in: {twelveHour(job.description)}</p>
        )}
        {job.running && !stalled && (
          <p className="sched-note">Running now — this updates itself.</p>
        )}
        {stalled && (
          <p className="sched-note">
            Still running after five minutes. It carries on without this screen;
            reopen it to see how it went.
          </p>
        )}
        {error && <p className="sched-error">{error}</p>}
        {open && (
          <Editor
            job={job}
            busy={busy}
            // Only closed when it worked. `act` returns null on failure, and
            // closing regardless threw away the schedule just typed — so
            // correcting a refused trigger meant entering it all again.
            onSave={(body) => act('save', () => api.change(job.id, body))
              .then((out) => { if (out) setOpen(false); })}
            onReset={overridden ? () => act('reset', () => api.reset(job.id)) : null}
          />
        )}
      </div>

      <div className="sched-actions">
        <button type="button" className="btn" aria-expanded={open}
                onClick={() => setOpen(!open)}>
          {open ? 'Close' : 'Change'}
        </button>
        <button type="button" className="btn" disabled={!!busy}
                onClick={() => act('enable', () =>
                  api.change(job.id, { enabled: job.enabled === false }))}>
          {job.enabled === false ? 'Resume' : 'Pause'}
        </button>
        {/* Started in the background and followed by the effect above. The
            result lands on `last_result`, which this row already prints, so
            there is no second place saying how the run went. */}
        <button type="button" className="btn"
                disabled={!!busy || job.running}
                onClick={() => act('run', () => api.runNow(job.id))}>
          {busy === 'run' || job.running ? 'Running…' : 'Run now'}
        </button>
      </div>
    </li>
  );
}

function Editor({ job, busy, onSave, onReset }) {
  const initial = shapeOf(job);
  const k = job.kwargs || {};
  const [shape, setShape] = useState(initial === 'other' ? 'daily' : initial);
  const [hour, setHour] = useState(Number(k.hour ?? 3));
  const [minute, setMinute] = useState(Number(k.minute ?? 0));
  const [day, setDay] = useState(String(k.day_of_week ?? 'sun'));
  const [every, setEvery] = useState(Number(k.minutes ?? k.hours ?? 30));
  const [unit, setUnit] = useState(k.hours ? 'hours' : 'minutes');

  // `min="1"` on a number input is a hint, not a rule: clearing the field
  // gives `Number('') === 0`, and an interval of zero is not rejected by
  // APScheduler but *clamped* to one second — which turned a nightly backup
  // into one that ran 86,400 times a day. The server refuses it now; this
  // stops the button offering to try.
  const everyIsSane = shape !== 'interval' || Number(every) >= 1;

  function body() {
    if (shape === 'interval') return { trigger: 'interval', kwargs: { [unit]: Number(every) } };
    if (shape === 'weekly') {
      return { trigger: 'cron',
               kwargs: { day_of_week: day, hour: Number(hour), minute: Number(minute) } };
    }
    return { trigger: 'cron', kwargs: { hour: Number(hour), minute: Number(minute) } };
  }

  return (
    <div className="sched-editor">
      {initial === 'other' && (
        <p className="sched-note">
          This one is set to something this editor does not draw
          (<code>{JSON.stringify(job.kwargs)}</code>). Saving here replaces it.
        </p>
      )}

      <div className="sched-shapes">
        {[['daily', 'Every day'], ['weekly', 'Once a week'], ['interval', 'On an interval']]
          .map(([id, label]) => (
            <button key={id} type="button"
                    className={`sched-shape${shape === id ? ' on' : ''}`}
                    aria-pressed={shape === id} onClick={() => setShape(id)}>
              {label}
            </button>
          ))}
      </div>

      <div className="sched-fields">
        {shape === 'weekly' && (
          <label className="sched-field">
            <span>On</span>
            <select value={day} onChange={(e) => setDay(e.target.value)}>
              {DAYS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>
          </label>
        )}
        {shape !== 'interval' ? (
          <label className="sched-field">
            <span>At</span>
            <input type="time"
                   value={`${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`}
                   onChange={(e) => {
                     const [h, m] = e.target.value.split(':');
                     setHour(Number(h)); setMinute(Number(m));
                   }} />
          </label>
        ) : (
          <>
            <label className="sched-field">
              <span>Every</span>
              <input inputMode="numeric" type="number" min="1" value={every}
                     onChange={(e) => setEvery(e.target.value)} />
            </label>
            <label className="sched-field">
              <span aria-hidden="true">&nbsp;</span>
              <select value={unit} aria-label="Unit" onChange={(e) => setUnit(e.target.value)}>
                <option value="minutes">minutes</option>
                <option value="hours">hours</option>
              </select>
            </label>
            {!everyIsSane && (
              <p className="sched-note">
                An interval needs a length — one minute is the shortest this sets.
              </p>
            )}
          </>
        )}
      </div>

      <div className="sched-actions">
        <button type="button" className="btn btn-primary"
                disabled={busy === 'save' || !everyIsSane}
                onClick={() => onSave(body())}>
          {busy === 'save' ? 'Saving…' : 'Save'}
        </button>
        <span className="sched-note">Will read: {readSchedule({ ...job, ...body() })}</span>
        {/* Only where there is something to put back. */}
        {onReset && (
          <button type="button" className="btn" disabled={!!busy} onClick={onReset}>
            Back to the default
          </button>
        )}
      </div>
    </div>
  );
}
