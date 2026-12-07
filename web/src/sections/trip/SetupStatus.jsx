import { useState } from 'react';

/**
 * A trip being made, said plainly (the owner, 2026-11-11): a bar and the step while the server builds its Notion
 * page, or what stopped and what to do. Its own module: the trips list draws it on first paint, and the sheet code
 * (Base UI's drawer) must not come with it (NewTrip.jsx and EditTrip.jsx load when they are opened).
 */

// What each setup step is called while it runs (creation.STEPS).
export const STEP_WORDS = {
  columns: 'Preparing Travel Plans', row: 'Making the trip page', callout: 'Adding a start note',
  places: 'Making Places', itinerary: 'Making the Itinerary', days: 'Making Trip days', crawl_stops: 'Making Crawl stops',
  crawls: 'Making Crawls', day_rows: 'Adding a row for each day', finish: 'Reading it back',
};

export const setupWords = (setup) => {
  if (!setup) return '';
  if (setup.state === 'failed') return setup.error || 'A step stopped.';
  const step = STEP_WORDS[setup.step] || 'Setting up';
  return `${step}… (${Math.min(setup.done + 1, setup.total)} of ${setup.total})`;
};

/**
 * A trip's setup, said plainly: a bar while it runs, and Try again and the trash when it stopped. Each is offered only
 * when it is given (the partner is given neither: the server refuses her), and the trash asks first, as Edit trip's
 * does: it moves the trip's page and its databases to Notion's trash.
 *
 * Its parts are apart for a screen reader: the progress words are a status, a refusal is an alert, and the buttons
 * are neither (a status that holds buttons is announced as one long sentence).
 */
export function SetupStatus({ setup, onRetry, onTrash, busy = false, error = '' }) {
  const [sure, setSure] = useState(false);
  if (!setup || setup.state === 'done') return null;
  const failed = setup.state === 'failed';
  const canTrash = Boolean(setup.by_app && onTrash);
  return (
    <div className="trip-setup-status">
      <div role="status">
        {!failed && <progress className="trip-setup-bar" max={setup.total} value={setup.done} aria-label="Setting up the trip" />}
        <p className={failed ? 'trip-error' : 'trip-meta'}>{setupWords(setup)}</p>
      </div>
      {failed && (onRetry || canTrash) && (sure ? (
        <>
          <p className="trip-meta">This moves the trip's page databases and its row in Travel Plans to Notion's trash, where they can be restored. Continue?</p>
          <div className="trip-actions">
            <button type="button" className="btn" onClick={() => { setSure(false); onTrash(); }} disabled={busy}>Yes, move it to the trash</button>
            <button type="button" className="btn" onClick={() => setSure(false)} disabled={busy}>No, keep it</button>
          </div>
        </>
      ) : (
        <div className="trip-actions">
          {onRetry && <button type="button" className="btn btn-primary" onClick={onRetry} disabled={busy}>Try again</button>}
          {canTrash && <button type="button" className="btn" onClick={() => setSure(true)} disabled={busy}>Move to the trash</button>}
        </div>
      ))}
      {error && <p className="trip-meta" role="alert">{error}</p>}
    </div>
  );
}
