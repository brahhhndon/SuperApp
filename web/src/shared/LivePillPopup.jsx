import { Popover } from '@base-ui/react/popover';
import Icon from './Icon.jsx';
import { remaining } from './store/timers.js';

export default function LivePillPopup({
  anchor,
  timers,
  nowMs,
  drop,
  trip,
  formatClock,
  onClose,
  onOpenRoute,
  onPause,
  onResume,
  onAddMinute,
  onStop,
}) {
  const dropTargetId = drop?.key ?? drop?.id;
  const dropHref = dropTargetId != null ? `/dining#board?drop=${encodeURIComponent(dropTargetId)}` : '/dining#board';

  return (
    <Popover.Root
      open
      onOpenChange={(open, details) => {
        if (!open) {
          if (details?.reason === 'outside-press' && anchor?.current?.contains?.(details?.event?.target)) {
            details.cancel?.();
            return;
          }
          onClose?.(details?.reason);
        }
      }}
    >
      <Popover.Portal>
        <Popover.Positioner
          anchor={anchor}
          side="bottom"
          align="end"
          sideOffset={8}
          collisionPadding={12}
          className="live-pill-positioner"
        >
          <Popover.Popup className="live-pill-popover" aria-label="Live activity">
            {timers.length > 0 && (
              <ul className="live-pill-list">
                {timers.map((t) => {
                  const left = remaining(t, nowMs);
                  const isDone = t.done || left === 0;
                  const running = t.endsAt != null && !isDone;
                  return (
                    <li key={t.id} className={`live-pill-row${isDone ? ' is-done' : ''}`}>
                      <div className="live-pill-row-info">
                        <span className="live-pill-row-name">{t.name}</span>
                        <span className="live-pill-row-clock" role="timer" aria-live="off">
                          {isDone ? 'Time' : formatClock(left)}
                        </span>
                      </div>
                      <div className="live-pill-row-actions">
                        {!isDone && (
                          <button
                            type="button"
                            className="btn btn-icon"
                            aria-label={`${running ? 'Pause' : 'Resume'} ${t.name}`}
                            onClick={() => (running ? onPause?.(t.id) : onResume?.(t.id))}
                          >
                            <Icon name={running ? 'pause' : 'play'} />
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn"
                          aria-label={`+1 min for ${t.name}`}
                          onClick={() => onAddMinute?.(t.id)}
                        >
                          +1 min
                        </button>
                        <button
                          type="button"
                          className="btn btn-icon btn-ghost"
                          aria-label={`Stop ${t.name}`}
                          onClick={() => onStop?.(t.id)}
                        >
                          <Icon name="close" />
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}

            {drop && (
              <div className="live-pill-section">
                <div className="live-pill-row-info">
                  <span className="live-pill-row-name">{drop.restaurant_name}</span>
                  <span className="live-pill-meta">{drop.drop_label || 'Drop imminent'}</span>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => onOpenRoute?.(dropHref)}
                >
                  Open Drop Mode
                </button>
              </div>
            )}

            {trip && (
              <div className="live-pill-section">
                <div className="live-pill-row-info">
                  <span className="live-pill-row-name">{trip.title}</span>
                  {trip.detail && <span className="live-pill-meta">{trip.detail}</span>}
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => onOpenRoute?.(trip.href || '/trip#plan')}
                >
                  Open stop
                </button>
              </div>
            )}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
