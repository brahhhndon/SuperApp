import NeedsActions, { NeedsTitle, UndoNotice } from './NeedsActions.jsx';
import { twelveHour } from './time.js';

/**
 * The bell's list, loaded the first time it opens (Bell.jsx keeps the count,
 * which every screen shows). Also drawn on /__states.
 */

const LEVEL_NAMES = { now: 'Now', today: 'Today', fyi: 'For your information' };

export function NeedsList({ items, onDone, loaded = true, failed = false }) {
  if (!items.length) {
    // An empty list means nothing only once the server has answered.
    const words = loaded ? 'Nothing needs you.' : failed ? 'Couldn’t check what needs you.' : 'Checking…';
    return <><UndoNotice /><p className="shell-display-note" role="status">{words}</p></>;
  }
  return [<UndoNotice key="undo" />, ...['now', 'today', 'fyi'].map((level) => {
    const here = items.filter((i) => i.level === level);
    if (!here.length) return null;
    return (
      // A group, not a <section>: a labeled section is a landmark, and the
      // same level twice on a page (the states page) is two landmarks alike.
      <div key={level} className="shell-needs-group" role="group" aria-label={LEVEL_NAMES[level]}>
        <p className="shell-display-label">{LEVEL_NAMES[level]}</p>
        <ul className="shell-needs-items">
          {here.map((item) => (
            <li key={item.id} className={`shell-needs-item is-${level}`}>
              {/* Words from Notion as typed, so "(22:30)" arrives here; the
                  app reads 12-hour everywhere (Oct 25, from the phone). */}
              <p className="shell-needs-title">
                <NeedsTitle item={item} onDone={onDone}>{twelveHour(item.title)}</NeedsTitle>
              </p>
              {item.detail && <p className="shell-display-note">{twelveHour(item.detail)}</p>}
              <NeedsActions item={item} onDone={onDone} answersOnly />
            </li>
          ))}
        </ul>
      </div>
    );
  })];
}

export default NeedsList;
