import { usePullToRefresh } from './pull.js';

/**
 * Pull down from the top to refresh, with its indicator (phase 2.6: "pull to
 * refresh on Today and Date Night"; the trip has had it since the trip began).
 * The indicator grows with the pull and says when a release will refresh. It
 * follows the finger rather than animating, and is hidden from screen readers:
 * each screen keeps its own Refresh button, which is the accessible way.
 */
export default function PullToRefresh({ onRefresh, enabled = true }) {
  const { pull, ready } = usePullToRefresh(onRefresh, { enabled });
  return (
    <div className="pull" style={{ height: pull }} aria-hidden="true">
      {pull > 0 && <span className={`pull-label${ready ? ' is-ready' : ''}`}>{ready ? 'Release to refresh' : 'Pull to refresh'}</span>}
    </div>
  );
}
