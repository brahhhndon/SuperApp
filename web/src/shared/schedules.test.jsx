/**
 * The schedules screen.
 *
 * The assertions that carry it are the two readings: what a stored schedule
 * says in English, and what the editor sends back. Those are the only places a
 * mistake is silent — a wrong label reads as a schedule you did not set, and a
 * wrong payload sets one.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Schedules, {
  MirrorLine, POLL_LIMIT, POLL_MS, readSchedule, shapeOf, sinceWhen, titleOf,
} from './Schedules.jsx';

const JOBS = {
  jobs: [
    { id: 'city_backup', feature: 'city', trigger: 'cron',
      kwargs: { hour: 4, minute: 45 }, enabled: true,
      description: 'nightly at 04:45, keeping 14',
      next_run: '2026-09-24T04:45:00-04:00',
      last_result: { ok: true, message: 'wrote 3 files',
                      ran_at: '2026-09-24T04:45:00' } },
    { id: 'kitchen_backup', feature: 'kitchen', trigger: 'cron',
      kwargs: { day_of_week: 'sun', hour: 6 }, enabled: false,
      description: 'weekly', next_run: null, last_result: null },
    { id: 'google_calendar_sync', feature: 'dining', trigger: 'interval',
      kwargs: { minutes: 30 }, enabled: true, description: 'every half hour',
      next_run: '2026-09-23T23:30:00-04:00',
      last_result: { ok: false, message: 'token expired' } },
  ],
  overridden: ['kitchen_backup'],
};

function stub(overrides = {}) {
  const calls = [];
  global.fetch = vi.fn(async (url, options = {}) => {
    calls.push([String(url), options]);
    return { ok: true, status: 200, json: async () => (overrides.body || JOBS) };
  });
  return calls;
}

beforeEach(() => { vi.restoreAllMocks(); });

describe('reading a schedule', () => {
  it.each([
    [{ trigger: 'cron', kwargs: { hour: 4, minute: 45 } }, 'daily at 4:45am'],
    [{ trigger: 'cron', kwargs: { day_of_week: 'sun', hour: 6 } }, 'Sundays at 6:00am'],
    [{ trigger: 'cron', kwargs: { day: 1, hour: 9, minute: 0 } }, 'day 1 of the month at 9:00am'],
    [{ trigger: 'interval', kwargs: { minutes: 30 } }, 'every 30 minutes'],
    [{ trigger: 'interval', kwargs: { hours: 1 } }, 'every 1 hour'],
  ])('%o reads as "%s"', (job, expected) => {
    expect(readSchedule(job)).toBe(expected);
  });

  it('picks the editor shape from what is already set', () => {
    expect(shapeOf({ trigger: 'cron', kwargs: { hour: 3 } })).toBe('daily');
    expect(shapeOf({ trigger: 'cron', kwargs: { day_of_week: 'fri', hour: 3 } })).toBe('weekly');
    expect(shapeOf({ trigger: 'interval', kwargs: { minutes: 5 } })).toBe('interval');
    expect(shapeOf({ trigger: 'cron', kwargs: { day: 1 } })).toBe('other');
    // The one that mattered: `career_review` is day=1, hour=9 and runs
    // monthly. Matching on `hour` alone called it daily, and saving would have
    // dropped the `day` and made the monthly digest a daily one.
    expect(shapeOf({ trigger: 'cron', kwargs: { day: 1, hour: 9, minute: 0 } })).toBe('other');
    expect(shapeOf({ trigger: 'cron', kwargs: {} })).toBe('other');
  });
});

describe('the screen', () => {
  it('groups every section together, which is the whole point of it', async () => {
    stub();
    render(<Schedules />);

    expect(await screen.findByText('NYC Today')).toBeInTheDocument();
    expect(screen.getByText('Recipe Box')).toBeInTheDocument();
    expect(screen.getByText('Date Night')).toBeInTheDocument();
  });

  it('says when each next runs and how it last went', async () => {
    stub();
    render(<Schedules />);

    expect(await screen.findByText(/daily at 4:45am/)).toBeInTheDocument();
    expect(screen.getByText(/last run fine/)).toBeInTheDocument();
    expect(screen.getByText(/token expired/)).toBeInTheDocument();
    expect(screen.getByText(/not scheduled/)).toBeInTheDocument();   // the paused one
  });

  it('says when the last run was, so a run can be told from the one before it', async () => {
    /* "last run fine" alone is not attributable: press Run now on a job that
       also runs at 09:10 and the row reads the same either way, so you cannot
       tell your run from this morning's. That is the one question pressing the
       button was meant to answer. */
    const base = new Date('2026-09-24T04:45:00').getTime();
    expect(sinceWhen('2026-09-24T04:45:00', base + 20 * 1000)).toBe('just now');
    expect(sinceWhen('2026-09-24T04:45:00', base + 6 * 60000)).toBe('6 min ago');
    expect(sinceWhen('2026-09-24T04:45:00', base + 3 * 3600000)).toBe('3 h ago');
    expect(sinceWhen('2026-09-24T04:45:00', base + 5 * 86400000)).toMatch(/Sep/);
    // Absent or unparseable adds nothing rather than "Invalid Date".
    expect(sinceWhen(undefined)).toBe('');
    expect(sinceWhen('not a date')).toBe('');

    stub();
    render(<Schedules />);
    const row = (await screen.findByText(/daily at 4:45am/)).closest('li');
    expect(row.textContent).toMatch(/last run fine, /);
  });

  it('titles a row by what it is, not by a description that states a time', async () => {
    /* Every description in the app says "nightly at 03:00" or similar, because
       they were written when a schedule could not move. Used as a title, one
       contradicts the schedule printed under it the moment you change
       anything — so the description is shown below, labeled as the built-in,
       where it is still true. */
    expect(titleOf({ id: 'kitchen_backup' })).toBe('Kitchen backup');

    stub();
    render(<Schedules />);

    const row = (await screen.findByText(/Sundays at 6:00am/)).closest('li');
    expect(within(row).getByText('Kitchen backup')).toBeInTheDocument();
    expect(within(row).getByText(/built in: weekly/)).toBeInTheDocument();
  });

  it('marks what has been changed and what is paused', async () => {
    stub();
    render(<Schedules />);

    const row = (await screen.findByText(/Sundays at 6:00am/)).closest('li');
    expect(within(row).getByText('changed')).toBeInTheDocument();
    expect(within(row).getByText('paused')).toBeInTheDocument();
  });

  it('does not print a next run beside the word paused', async () => {
    /* The row prints "paused" and "next …" side by side, so a paused job
       carrying a fire time is a row that contradicts itself — and that is
       exactly what the server used to send after a restart, because `start()`
       ignored `enabled`. The fixture's `next_run: null` is the corrected
       shape; this is what makes it load-bearing rather than incidental. */
    stub();
    render(<Schedules />);

    const row = (await screen.findByText(/Sundays at 6:00am/)).closest('li');
    expect(within(row).getByText('paused')).toBeInTheDocument();
    expect(row.textContent).toContain('next not scheduled');

    const live = (await screen.findByText(/daily at 4:45am/)).closest('li');
    expect(within(live).queryByText('paused')).toBeNull();
    expect(live.textContent).not.toContain('not scheduled');
  });
});

describe('changing one', () => {
  it('sends the trigger and kwargs the scheduler speaks', async () => {
    /* APScheduler's own vocabulary rather than a cron string this app would
       have to parse — inventing a second grammar over it is a parser to get
       wrong plus a translation to keep in step. */
    const calls = stub();
    render(<Schedules />);

    const row = (await screen.findByText(/daily at 4:45am/)).closest('li');
    await userEvent.click(within(row).getByRole('button', { name: 'Change' }));
    await userEvent.click(within(row).getByRole('button', { name: 'Once a week' }));
    await userEvent.selectOptions(within(row).getByRole('combobox'), 'fri');
    await userEvent.click(within(row).getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(calls.some(([, o]) => o.method === 'PUT')).toBe(true));
    const [url, options] = calls.find(([, o]) => o.method === 'PUT');
    expect(url).toBe('/api/schedules/city_backup');
    expect(JSON.parse(options.body)).toEqual({
      trigger: 'cron', kwargs: { day_of_week: 'fri', hour: 4, minute: 45 },
    });
  });

  it('will not offer to save an interval with no length', async () => {
    /* `min="1"` on a number input is a hint: clearing the field gives
       `Number('') === 0`, and APScheduler does not reject a zero interval — it
       clamps it to one second, which turned a nightly backup into one that ran
       86,400 times a day. */
    const calls = stub();
    const user = userEvent.setup();
    render(<Schedules />);

    const row = (await screen.findByText(/every 30 minutes/)).closest('li');
    await user.click(within(row).getByRole('button', { name: 'Change' }));
    await user.clear(within(row).getByRole('spinbutton'));

    expect(within(row).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(within(row).getByText(/needs a length/)).toBeInTheDocument();
    expect(calls.some(([, o]) => o.method === 'PUT')).toBe(false);

    await user.type(within(row).getByRole('spinbutton'), '15');
    expect(within(row).getByRole('button', { name: 'Save' })).toBeEnabled();
  });

  it('pauses without naming a schedule, so the one it had survives', async () => {
    const calls = stub();
    render(<Schedules />);

    const row = (await screen.findByText(/daily at 4:45am/)).closest('li');
    await userEvent.click(within(row).getByRole('button', { name: 'Pause' }));

    await waitFor(() => expect(calls.some(([, o]) => o.method === 'PUT')).toBe(true));
    const [, options] = calls.find(([, o]) => o.method === 'PUT');
    expect(JSON.parse(options.body)).toEqual({ enabled: false });
  });

  it('offers "back to the default" only where something was changed', async () => {
    stub();
    render(<Schedules />);

    const changed = (await screen.findByText(/Sundays at 6:00am/)).closest('li');
    await userEvent.click(within(changed).getByRole('button', { name: 'Change' }));
    expect(within(changed).getByRole('button', { name: /default/ })).toBeInTheDocument();

    const untouched = screen.getByText(/daily at 4:45am/).closest('li');
    await userEvent.click(within(untouched).getByRole('button', { name: 'Change' }));
    expect(within(untouched).queryByRole('button', { name: /default/ })).not.toBeInTheDocument();
  });

  /* `POST /run` used to run the job in the request's thread and answer with its
     result. These jobs do web searches and model calls, and Cloudflare gives up
     on a request after 100 seconds — so through the tunnel a long run answered
     524 while the job carried on and succeeded, which is what makes someone
     press the button a second time. It starts the job and answers now; the
     result arrives where a scheduled run's does. */
  const RUNNING = { ...JOBS.jobs[0], running: true, last_result: null };
  const FINISHED = {
    ...JOBS.jobs[0], running: false,
    last_result: { ok: false, message: 'nothing to back up' },
  };
  const listing = (first) => ({ ...JOBS, jobs: [first, ...JOBS.jobs.slice(1)] });

  it('starts a run in the background and follows it to a result', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      // idle until the run is asked for, then running, then finished — so the
      // button really is "Run now" when it is pressed.
      let phase = 'idle';
      const calls = [];
      global.fetch = vi.fn(async (url, options = {}) => {
        calls.push([String(url), options]);
        if (String(url).endsWith('/run')) {
          phase = 'running';
          return { ok: true, status: 200, json: async () => ({ started: true, job: RUNNING }) };
        }
        const first = { idle: JOBS.jobs[0], running: RUNNING, done: FINISHED }[phase];
        return { ok: true, status: 200, json: async () => listing(first) };
      });
      render(<Schedules />);

      const row = (await screen.findByText(/daily at 4:45am/)).closest('li');
      await user.click(within(row).getByRole('button', { name: 'Run now' }));

      expect(calls.some(([u, o]) => u.endsWith('/api/schedules/city_backup/run')
                                    && o.method === 'POST')).toBe(true);
      // Answered without the result, and the row says what is happening.
      expect(await screen.findByText(/Running now/)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Running…' })).toBeDisabled();

      // The job finishes. The next look picks the result up off `last_result`,
      // which is the same field a scheduled run writes.
      phase = 'done';
      await vi.advanceTimersByTimeAsync(POLL_MS + 100);

      expect(await screen.findByText(/nothing to back up/)).toBeInTheDocument();
      expect(screen.queryByText(/Running now/)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('stops looking eventually rather than following a hung job forever', async () => {
    /* This screen gets opened on a phone. A job that never finishes must not
       leave it polling until the tab is closed. */
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const calls = [];
      global.fetch = vi.fn(async (url, options = {}) => {
        calls.push([String(url), options]);
        return { ok: true, status: 200, json: async () => listing(RUNNING) };
      });
      render(<Schedules />);
      // Nothing was pressed: a scheduled run in flight is followed the same way.
      expect(await screen.findByText(/Running now/)).toBeInTheDocument();

      await vi.advanceTimersByTimeAsync(POLL_MS * (POLL_LIMIT + 2));
      expect(await screen.findByText(/Still running after five minutes/)).toBeInTheDocument();

      const settled = calls.length;
      await vi.advanceTimersByTimeAsync(POLL_MS * 20);
      expect(calls.length).toBe(settled);
    } finally {
      vi.useRealTimers();
    }
  });

  it('says so rather than starting a second run alongside the first', async () => {
    global.fetch = vi.fn(async (url) => (String(url).endsWith('/run')
      ? { ok: false, status: 409,
          json: async () => ({ detail: 'city_backup is already running' }) }
      : { ok: true, status: 200, json: async () => JOBS }));
    render(<Schedules />);

    const row = (await screen.findByText(/daily at 4:45am/)).closest('li');
    await userEvent.click(within(row).getByRole('button', { name: 'Run now' }));

    expect(await screen.findByText(/already running/)).toBeInTheDocument();
  });

  it('says so when a schedule is one it cannot draw', async () => {
    /* The API speaks APScheduler, so a schedule this editor has no shape for
       is still a schedule that runs. Better to admit it than to silently show
       the wrong one. */
    stub({ body: { jobs: [{ id: 'career_review', feature: 'career', trigger: 'cron',
                            kwargs: { day: 1, hour: 9, minute: 0 }, enabled: true,
                            description: 'monthly', next_run: null, last_result: null }],
                   overridden: [] } });
    render(<Schedules />);

    const row = (await screen.findByText(/day 1 of the month/)).closest('li');
    await userEvent.click(within(row).getByRole('button', { name: 'Change' }));
    expect(within(row).getByText(/does not draw/)).toBeInTheDocument();
  });
});

describe('a section that cannot read its data', () => {
  function stubWithStatus(status) {
    global.fetch = vi.fn(async (url) => ({
      ok: true, status: 200,
      json: async () => (String(url).includes('/api/status') ? status : JOBS),
    }));
  }

  it('says which one is degraded, beside the jobs (#30)', async () => {
    stubWithStatus({ status: 'degraded', failed: ['kitchen'],
      sections: { kitchen: { error: 'OperationalError' }, dining: { restaurants: 4 } } });
    render(<Schedules />);
    const note = await screen.findByRole('status');
    expect(note).toHaveTextContent('Degraded: Recipe Box (OperationalError) cannot read its data');
    expect(note).toHaveTextContent('Everything else is running');
  });

  it('says nothing when every section answers', async () => {
    stubWithStatus({ status: 'ok', failed: [], sections: {} });
    render(<Schedules />);
    await screen.findByText('NYC Today');
    expect(screen.queryByText(/Degraded/)).not.toBeInTheDocument();
  });
});

describe('the Notion mirror line', () => {
  const NOW = Date.parse('2026-11-14T15:00:00Z');
  const on = { enabled: true, running: true, configured: true, sources: 14, rows: 1203, failing: 0,
    polled_at: '2026-11-14T14:57:00.000Z', webhook: 'off' };

  it('says it is off, and why', () => {
    render(<MirrorLine mirror={{ ...on, enabled: false, running: false }} now={NOW} />);
    expect(screen.getByRole('status')).toHaveTextContent('Notion mirror: off (MIRROR_SYNC_ENABLED is not true).');
  });

  it('says when it is on and not running', () => {
    render(<MirrorLine mirror={{ ...on, running: false, configured: false }} now={NOW} />);
    expect(screen.getByRole('status')).toHaveTextContent('on, but not running: no Notion token.');
  });

  it('counts sources and rows and says when it last read Notion', () => {
    render(<MirrorLine mirror={on} now={NOW} />);
    expect(screen.getByRole('status')).toHaveTextContent('Notion mirror: 14 sources, 1,203 rows, last read 3 min ago.');
  });

  it('says how many sources cannot be read, and the webhook when it is set up', () => {
    render(<MirrorLine mirror={{ ...on, failing: 2, webhook: 'set up' }} now={NOW} />);
    expect(screen.getByRole('status')).toHaveTextContent('2 cannot be read. Webhook set up.');
  });

  it('before its first read, says when that comes', () => {
    render(<MirrorLine mirror={{ ...on, sources: 0, rows: 0, polled_at: null }} now={NOW} />);
    expect(screen.getByRole('status')).toHaveTextContent('the first read of Notion starts within 5 minutes');
  });

  it('draws nothing without a status', () => {
    const { container } = render(<MirrorLine mirror={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});
