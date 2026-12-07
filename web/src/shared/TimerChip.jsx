import Icon from './Icon.jsx';
import { clearLocal } from './store/attention.js';
import {
  addMinute, dismissTimer, pauseTimer, remaining, resumeTimer,
} from './store/timers.js';
import './timer-chip.css';

/** Format remaining seconds as `m:ss` or `h:mm:ss`. */
export function clock(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}`;
}

export function TimerChip({ timer, nowMs }) {
  const left = remaining(timer, nowMs);
  const done = timer.done || left === 0;
  const running = timer.endsAt != null && !done;
  return (
    <li className={`timer-chip${done ? ' is-done' : ''}${running ? '' : ' is-held'}`}>
      <span className="timer-chip-name">{timer.name}</span>
      <span className="timer-chip-clock" role="timer" aria-live="off">{done ? 'Time' : clock(left)}</span>
      {!done && (
        <button type="button" className="timer-chip-button" aria-label={`${running ? 'Pause' : 'Resume'} ${timer.name}`}
          onClick={() => (running ? pauseTimer(timer.id) : resumeTimer(timer.id))}>
          <Icon name={running ? 'pause' : 'play'} />
        </button>
      )}
      <button type="button" className="timer-chip-button is-text" aria-label={`+1 min for ${timer.name}`}
        onClick={() => { clearLocal(`timer-${timer.id}`); addMinute(timer.id); }}>
        +1
      </button>
      <button type="button" className="timer-chip-button" aria-label={`Stop ${timer.name}`}
        onClick={() => { clearLocal(`timer-${timer.id}`); dismissTimer(timer.id); }}>
        <Icon name="close" />
      </button>
    </li>
  );
}
