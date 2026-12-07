/**
 * A Money screen that couldn't read what it needs: what went wrong, said
 * plainly, and Try again (the audit, Nov 6: tab errors had no way back but
 * leaving the tab). The demo copy's "Not in the demo copy" is a limit of the
 * recording, not a failure, so it is a neutral note, not red, and has nothing
 * to retry.
 */
export const DEMO_GAP = 'Not in the demo copy';

export default function Problem({ error, onRetry }) {
  if (error === DEMO_GAP) {
    return <p className="money-dim" role="status">The demo copy has no data for this.</p>;
  }
  return (
    <div className="money-problem" role="alert">
      <p className="money-error">{error}</p>
      {onRetry && <button type="button" className="btn money-explain" onClick={onRetry}>Try again</button>}
    </div>
  );
}
