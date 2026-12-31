/** What the online checks found, and the buttons that start them. */
import Icon from '../../shared/Icon.jsx';
import {
  ago, dayLabel, eventOf, findingOf, hostOf, linkProps, openOf, runOutcome, runProgress, twelveHour,
} from './lib.js';
import { Chip, Fold, Linked } from './parts.jsx';

/**
 * What one online check found, shown as a proposal: the verdict, the hours as
 * the source states them, the source's own words, and where they came from.
 * Nothing here changes the plan — Notion does.
 */
export function Finding({ finding, compact = false }) {
  if (!finding) return null;
  const state = findingOf(finding.status);
  const quiet = ['unsupported', 'not-found', 'no-results', 'error'].includes(finding.status);
  return (
    <div className={`trip-finding${quiet ? ' is-quiet' : ''}`}>
      <p className="trip-finding-head">
        <Chip tone={state.tone}>{state.label}</Chip>
        {finding.found && !quiet && <span className="trip-finding-found">{finding.found}</span>}
      </p>
      {!compact && finding.detail?.why && <p className="trip-dim">{finding.detail.why}</p>}
      {finding.quote && !quiet && <blockquote className="trip-quote">{finding.quote}</blockquote>}
      <p className="trip-meta">
        {finding.source_url && !quiet ? (
          <a className="trip-link" href={finding.source_url} {...linkProps(finding.source_url)}>
            {finding.source_title || hostOf(finding.source_url)} →
          </a>
        ) : null}
        {finding.source_url && !quiet ? ' · ' : ''}
        checked {ago(finding.created_at)}
        {finding.as_of ? ` · source dated ${finding.as_of}` : ''}
      </p>
    </div>
  );
}

/** A research button with its one line of state underneath. */
function ResearchControl({ label, run, noun, available, onStart, starting }) {
  const progress = runProgress(run, noun);
  const reason = available && !available.ok ? available.reasons.join('; ') : '';
  return (
    <div className="trip-research">
      {/* No onStart: nothing to start here, only what was found. */}
      {onStart && (
        <button
          type="button"
          className="btn"
          onClick={onStart}
          disabled={Boolean(progress) || starting || Boolean(reason)}
        >
          <Icon name="search" /> {progress ? 'Checking…' : label}
        </button>
      )}
      <p className="trip-meta" role="status">
        {reason ? `Can’t run here: ${reason}.` : progress || runOutcome(run)}
      </p>
    </div>
  );
}

export function Events({ events, run, available, onStart, starting }) {
  return (
    <Fold id="events" headingId="trip-events-title" title="Found online"
      count={events.length}>
      <p className="trip-dim">
        Events in your dates found by searching, from sources that date them 2026, set against the plan.
      </p>
      <ResearchControl
        label="Find events"
        run={run}
        noun="searches"
        available={available}
        onStart={onStart}
        starting={starting}
      />
      {events.length > 0 && (
        <ul className="trip-tasks is-status">
          {events.map((event) => {
            const info = event.detail?.event || {};
            const state = eventOf(event.status);
            return (
              <li key={event.id} className="trip-task">
                <Chip tone={state.tone}>{state.label}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">{event.name}</p>
                  <p className="trip-meta">
                    {dayLabel(info.date)}{info.time ? ` · ${twelveHour(info.time)}` : ''}
                    {info.place ? ` · ${info.place}` : ''}
                  </p>
                  {/* Only a mismatch needs a sentence; the chip already says the rest. */}
                  {['time-differs', 'date-differs'].includes(event.status) && event.detail?.why && (
                    <p className="trip-task-detail"><Linked text={event.detail.why} /></p>
                  )}
                  {event.quote && <blockquote className="trip-quote">{event.quote}</blockquote>}
                </div>
                {event.source_url && (
                  <a className="trip-link" href={event.source_url} {...linkProps(event.source_url)}>
                    {hostOf(event.source_url) || 'Source'} →
                  </a>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Fold>
  );
}

export function HoursCheck({ issues, unchecked, run, available, onStart, starting }) {
  return (
    <Fold id="hours" headingId="trip-hours-title" title="Hours to check"
      count={issues.length}>
      <ResearchControl
        label="Check online"
        run={run}
        noun="places"
        available={available}
        onStart={onStart}
        starting={starting}
      />
      {issues.length === 0 ? (
        <p className="trip-dim">
          Every stop with readable hours is open when the plan has you there.
        </p>
      ) : (
        <ul className="trip-tasks is-status">
          {issues.map((issue) => {
            const state = openOf(issue.status);
            return (
              <li key={`${issue.stop_id}-${issue.place}`} className="trip-task">
                <Chip tone={state.tone}>{state.label}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">{issue.stop}</p>
                  <p className="trip-meta">
                    {dayLabel(issue.date)}{issue.time ? ` · ${twelveHour(issue.time)}` : ''}
                    {issue.place && issue.place !== issue.stop ? ` · ${issue.place}` : ''}
                  </p>
                  <p className="trip-task-detail"><Linked text={issue.detail} /></p>
                  {issue.finding && <Finding finding={issue.finding} compact />}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {unchecked > 0 && (
        <p className="trip-footnote">
          {unchecked} {unchecked === 1 ? 'stop has' : 'stops have'} hours that could not be read
          or none recorded.
        </p>
      )}
    </Fold>
  );
}
